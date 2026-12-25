"""Capella 場景：目錄內容、地理編碼影像的定位與校正。會連線讀取的測試標為 online（pytest -m "not online" 可略過）。"""
import json
import math

import numpy as np
import pytest
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from rasterio.warp import transform

import capella
from app import create_app
from imagery import BlockCache

SCENES = capella.load()


@pytest.fixture(scope="module")
def client():
    return create_app().test_client()


def test_catalogue_is_complete():
    assert len(SCENES) > 2000
    thumbs = capella.thumbs()
    for i, s in SCENES.items():
        assert i.startswith("CAPELLA_") and s["license"] == "CC-BY-4.0" and i in thumbs
        assert all(u.startswith(capella.BUCKET) for u in [*s["assets"].values(), s["stac"]]) and {"QLK", "GRD"} <= set(s["products"])
        e = s["_entry"]
        assert 5 < e["incidence"] < 80 and 0 <= e["away"] < 360 and abs(e["skew"]) < 3 and e["scale"] > 0


def test_compressed_list_and_search(client):
    r = client.get("/api/scenes?q=capella", headers={"Accept-Encoding": "gzip"})
    assert r.headers["Content-Encoding"] == "gzip" and len(r.data) < 1_500_000
    found = client.get("/api/scenes?q=capella").json
    assert found["total"] == len(SCENES) and "position_note" not in found["scenes"][0]
    taiwan = client.get("/api/scenes", query_string={"q": "capella 台灣"}).json["scenes"]
    assert taiwan and all(21 < s["lat"] < 27 and 116 < s["lon"] < 123 for s in taiwan)


def product(tmp_path, calibration):
    """北方朝上的小影像：已知位置、已知數值。"""
    path = str(tmp_path / f"{calibration}.tif")
    data = np.full((800, 700), 100, "uint16")
    data[200, 300] = 1000
    with rasterio.open(path, "w", driver="GTiff", width=700, height=800, count=1, dtype="uint16", nodata=0, crs="EPSG:32651", transform=from_origin(250000, 2600000, 2, 2), tiled=True) as d:
        d.write(data, 1)
    entry = {"scale": 0.001, "calibration": calibration}
    return capella.GeocodedProduct(path, {"id": "x", "assets": {}, "_entry": entry}, "GRD", BlockCache())


def test_pixel_centre_matches_the_geotransform(tmp_path):
    p = product(tmp_path, "full")
    lon, lat = transform("EPSG:32651", "EPSG:4326", [250000 + 300.5 * 2], [2600000 - 200.5 * 2])
    row, col = p.locator.to_pixel(lon[0], lat[0])
    assert abs(row - 200) < 0.01 and abs(col - 300) < 0.01
    dn, ok = p.sample(np.array([[float(row)]]), np.array([[float(col)]]), exact=True)
    assert ok.all() and dn[0, 0] == 1000
    assert abs(float(p.display(1000, p.calibration)) - 0) < 1e-6  # (0.001 × 1000)² = 1 → 0 dB


def test_only_full_calibration_is_shown_as_sigma0(tmp_path):
    assert product(tmp_path, "full").calibration == 1.0
    limited = product(tmp_path, "limited")
    assert limited.calibration is None and "limited" in limited.calibration_note


@pytest.mark.parametrize("forward", [0.0, 300e3])
def test_layover_keeps_range_and_doppler(forward):
    """高 50 公尺的點，與算出的地面點應同斜距、同都卜勒；forward 為衛星超前的距離（斜視）。"""
    from build_capella import look

    earth, height, velocity = 6378137.0, 500e3, np.array([0.0, 0.0, 7500.0])  # 目標在赤道、經度 0：上 = x、東 = y、北 = z
    position = np.array([earth + height, 400e3, forward])
    states = [{"time": f"2025-01-01T00:00:{s:02d}Z", "position": list(position + velocity * (s - 10)), "velocity": list(velocity)} for s in range(21)]
    from build_capella import seconds
    g = look({"center_pixel": {"target_position": [earth, 0, 0]}}, states, seconds("2025-01-01T00:00:10Z"))
    away = math.radians(g["away"])
    down, along = np.array([math.sin(away), math.cos(away)]), np.array([-math.cos(away), math.sin(away)])
    line = position - np.array([earth, 0, 0])
    assert abs(g["incidence"] - math.degrees(math.acos(line[0] / np.linalg.norm(line)))) < 0.01
    ground = 50 * (g["skew"] * along - down / math.tan(math.radians(g["incidence"])))
    raised, image = np.array([earth + 50, 0, 0]), np.array([earth, *ground])
    distance = lambda p: np.linalg.norm(position - p)
    doppler = lambda p: velocity @ (position - p) / distance(p)
    assert abs(distance(raised) - distance(image)) < 0.02 and abs(doppler(raised) - doppler(image)) < 7500 * 2e-7
    assert (abs(g["skew"]) < 1e-3) == (forward == 0)


def test_each_scene_uses_its_own_azimuth(tmp_path, monkeypatch):
    """中繼資料矛盾的場景改用產品標示的方位角；必須是該景自己的，不是前一景的。"""
    import build_capella as build

    when, keys, items, details = "2025-01-01T00:00:05Z", [], {}, {}
    stated = {f"CAPELLA_C01_SP_GEO_HH_2025010100000{i}_20250101000010": 40.0 + 100 * i for i in range(3)}
    for name, azimuth in stated.items():
        keys += [f"data/2025/1/1/{name}/{name}{end}" for end in (".tif", "_preview.tif", "_thumb.png", "_extended.json")]
        items[name] = {"use": [], "geometry": {"coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}, "properties": {
            "capella:collect_id": name, "proj:centroid": {"lat": 0, "lon": 0}, "platform": "x", "datetime": when, "start_datetime": when, "end_datetime": when,
            "sar:instrument_mode": "spotlight", "sar:polarizations": ["HH"], "view:azimuth": azimuth}}
        details[name] = {"states": [{"time": when, "position": [6878137.0, 0, 0]}], "image": {"radiometry": "sigma_nought", "scale_factor": 1, "calibration": "full", "ground_range_resolution": 1, "azimuth_resolution": 1,
                                                 "center_pixel": {"center_time": when, "incidence_angle": 40, "squint_angle": 0, "target_position": [6378137.0, 0, 0]}}}
    monkeypatch.setattr(build, "HERE", tmp_path)
    monkeypatch.setattr(build, "Where", lambda folder: lambda lon, lat: dict(place="", sea="", country="", place_original="", place_country="", place_km=0))
    monkeypatch.setattr(build, "cached", lambda folder, name, make: {"keys": keys, "stac": items, "extended": details}[name])
    monkeypatch.setattr(build, "look", lambda *a: {"incidence": 50.0, "away": 0.0, "skew": 0.5})
    monkeypatch.setattr(build, "fetch", lambda url: b"")
    monkeypatch.setattr(build, "shrink", lambda data: data)
    monkeypatch.setattr(build, "brighten", lambda data: data)
    build.build(tmp_path)
    made = capella.load(str(tmp_path / "capella.json.gz"))
    assert {i: s["_entry"]["away"] for i, s in made.items()} == {i: (a + 180) % 360 for i, a in stated.items()}
    details[name]["image"]["radiometry"] = "beta_nought"  # 其他亮度定義不可標成 σ⁰
    with pytest.raises(ValueError, match="beta_nought"):
        build.build(tmp_path)


@pytest.mark.online
@pytest.mark.parametrize("mode", ["spotlight", "stripmap", "sliding_spotlight"])
def test_streaming(client, mode):
    s = next(s for s in SCENES.values() if s["mode"] == mode and s["_entry"]["calibration"] == "full")
    base = f"/api/scenes/{s['id']}/image"
    info = client.get(base + "/GRD").json
    assert info["calibrated"] and info["fit_error_pixels"] < 0.2 and client.get(base + "/QLK").status_code == 200
    n = 2**15
    x, y = int((s["lon"] + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(s["lat"]))) / math.pi) / 2 * n)
    assert len(client.get(f"{base}/GRD/15/{x}/{y}.png").data) > 5000
    point = client.get(f"{base}/GRD/point?lon={s['lon']}&lat={s['lat']}").json
    assert point["inside"] and point["sea"] is None
    d = 0.0005
    data = client.get(f"{base}/GRD/export.tif?bbox={s['lon'] - d},{s['lat'] - d},{s['lon'] + d},{s['lat'] + d}").data
    with MemoryFile(data) as memory, memory.open() as f:
        assert f.tags()["SOURCE"].startswith("Capella") and "terrain corrected" in f.tags()["GEOLOCATION"] and f.read_masks(1).all()
