"""Umbra 場景：只有檔案齊全才出現；有轉好的檔案時，檢查網站各功能。"""
import json
import math

import numpy as np
import pytest
import rasterio
from rasterio.control import GroundControlPoint
from rasterio.io import MemoryFile
from rasterio.transform import GCPTransformer

import umbra
from app import create_app

SCENES = umbra.load()
converted = pytest.mark.skipif(not SCENES, reason="本機沒有轉好的 Umbra 影像")


@pytest.fixture(scope="module")
def client():
    return create_app().test_client()


def test_scenes_without_files_are_hidden(tmp_path):
    assert umbra.load(tmp_path) == {}


def test_only_chinese_and_taiwanese_ports_and_islands():
    with open(umbra.HERE + "/umbra.json", encoding="utf-8") as f:
        entries = json.load(f)
    assert {s["site"] for s in entries} == {"三亞榆林港", "湛江港", "陽江河口", "永興島", "葫蘆島港", "麥寮港"}
    assert all(s["license"] == "CC-BY-4.0" and s["provider"] == "Umbra" for s in entries)


@converted
def test_search_by_site_and_country(client):
    find = lambda q: {s["site"] for s in client.get("/api/scenes", query_string={"q": q}).json["scenes"] if s.get("provider") == "Umbra"}
    assert find("湛江") == {"湛江港"} and find("永兴岛") == {"永興島"} and find("台灣") == {"麥寮港"} and len(find("umbra")) == len(SCENES)
    text = client.get("/api/scenes").get_data(as_text=True)
    assert "_folder" not in text


@converted
@pytest.mark.parametrize("scene", SCENES)
def test_image_point_and_export(client, scene):
    s = SCENES[scene]
    info = client.get(f"/api/scenes/{scene}/image/GRD").json
    assert info["calibrated"] == ("三亞" in s["site"] or s["site"] in ("湛江港", "永興島", "陽江河口")) and info["fit_error_pixels"] < 0.2
    assert client.get(f"/api/scenes/{scene}/image/QLK").status_code == 200
    n = 2 ** 14
    x, y = int((s["lon"] + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(s["lat"]))) / math.pi) / 2 * n)
    tile = client.get(f"/api/scenes/{scene}/image/GRD/14/{x}/{y}.png")
    assert tile.status_code == 200 and len(tile.data) > 5000
    point = client.get(f"/api/scenes/{scene}/image/GRD/point?lon={s['lon']}&lat={s['lat']}").json
    assert point["inside"] and point["dn"] > 0 and point["sea"] is None and (point["sigma0_db"] is not None) == info["calibrated"]
    box = f"{s['lon'] - .002},{s['lat'] - .002},{s['lon'] + .002},{s['lat'] + .002}"
    data = client.get(f"/api/scenes/{scene}/image/GRD/export.tif?bbox={box}").data
    with MemoryFile(data) as memory, memory.open() as d:
        assert d.tags()["SOURCE"].startswith("Umbra") and np.count_nonzero(d.read(1)) > 0.9 * d.width * d.height


@pytest.mark.parametrize("tagged", [True, False])
def test_control_points_follow_gdal_and_site_agrees(tmp_path, tagged):
    """已知像素：新檔的控制點採 GDAL 慣例，外部軟體與網站都回到同一點；沒有標籤的舊檔，網站定位不變。"""
    centre = 0.5 if tagged else 0
    place = lambda r, c: (120 + c * 1e-5 + r * 2e-6, 23 - r * 1e-5 + c * 2e-6)  # 像素中心 (r, c) 的真實位置
    points = [GroundControlPoint(r + centre, c + centre, *place(r, c), 0) for r in np.linspace(0, 799, 12) for c in np.linspace(0, 699, 12)]
    path = tmp_path / "GRD.tif"
    with rasterio.open(path, "w", driver="GTiff", width=700, height=800, count=1, dtype="uint16", nodata=0, tiled=True) as d:
        d.gcps = points, "EPSG:4326"
        if tagged:
            d.update_tags(GCP_PIXEL_CENTRE="0.5")
        d.write(np.ones((1, 800, 700), "uint16"))
    p = umbra.UmbraProduct(str(path), {"id": "x", "assets": {}}, "QLK")
    row, col = p.locator.to_pixel(*place(200, 300))
    assert abs(row - 200) < 0.01 and abs(col - 300) < 0.01
    if tagged:
        with rasterio.open(path) as d, GCPTransformer(d.gcps[0]) as t:
            assert np.allclose(t.xy(200, 300, offset="center"), place(200, 300), atol=1e-8)


@converted
@pytest.mark.parametrize("scene", SCENES)
@pytest.mark.parametrize("name", ["GRD", "QLK"])
def test_converted_files_match_gdal(scene, name):
    p = umbra.UmbraProduct(f"{SCENES[scene]['_folder']}/{name}.tif", SCENES[scene], "QLK")
    with rasterio.open(p.path) as d, GCPTransformer(d.gcps[0]) as t:
        assert d.tags()["GCP_PIXEL_CENTRE"] == "0.5"
        for r, c in ((d.height // 2, d.width // 2), (d.height // 5, d.width // 4)):
            x, y = t.xy(r, c, offset="center")
            lon, lat = p.locator.to_lonlat(float(r), float(c))
            assert math.hypot((lon - x) * 111320 * math.cos(math.radians(y)), (lat - y) * 110574) < 0.05  # 公尺


@converted
def test_files_and_thumbnails(client):
    scene = next(iter(SCENES))
    assert client.get(f"/api/umbra/{scene}/GRD.json").json["properties"]["platform"].startswith("Umbra")
    assert client.get(f"/api/umbra/{scene}/thumb.jpg").status_code == 404
    assert client.get("/api/umbra/none/GRD.tif").status_code == 404
    assert client.get(f"/api/scenes/{scene}/thumb.jpg").mimetype == "image/jpeg"
