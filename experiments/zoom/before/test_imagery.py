import math
import os
import subprocess
import sys
import threading
import time

import numpy as np
import pytest
import rasterio
from rasterio.control import GroundControlPoint as GCP
from rasterio.io import MemoryFile

import imagery
from imagery import Cancelled, ImageError, Locator, Product, Viewer, tile_lonlat

H, W = 1200, 1500


def truth(row, col, lon0=121.0):
    """旋轉並帶輕微彎曲的合成幾何，約 1 公尺像素。"""
    r, c = np.asarray(row, float), np.asarray(col, float)
    lon = lon0 + 1e-5 * c + 2e-6 * r + 1e-11 * c * r
    lat = 23.0 - 9e-6 * r + 2e-6 * c + 1e-11 * c**2
    return lon, lat


def gcps(lon0=121.0):
    out = []
    for r in np.linspace(0, H - 1, 10):
        for c in np.linspace(0, W - 1, 10):
            lon, lat = truth(r, c, lon0)
            out.append(GCP(r, c, (float(lon) + 180) % 360 - 180, float(lat), 50.0))
    return out


@pytest.fixture(scope="module")
def pixels():
    return np.random.default_rng(0).integers(1, 5000, (H, W), dtype="uint16")


@pytest.fixture
def scene(tmp_path, pixels, monkeypatch):
    folder = tmp_path / "S1"
    folder.mkdir()
    with rasterio.open(folder / "a_GRD.tif", "w", driver="GTiff", width=W, height=H, count=1, dtype="uint16",
                       tiled=True, gcps=gcps(), crs="EPSG:4326") as d:
        d.write(pixels, 1)
        d.scales, d.offsets = (2.5,), (-3.0,)
        d.build_overviews([4, 8], rasterio.enums.Resampling.average)
    monkeypatch.setattr(imagery, "fetch_json", lambda url: {"properties": {
        "iceye:calibration_factor": 1e-4,
        "iceye:amplitude_mapping": {"function": "clip", "parameters": {"scale": 1, "exponent": 1}}}})
    return {"id": "S1", "mode": "spotlight", "datetime": "2026-01-01T00:00:00Z", "license": "CC-BY-4.0",
            "assets": {"grd-cog": "https://x/a_GRD.tif", "grd-json": "https://x/a.json"}}


@pytest.fixture
def viewer(tmp_path):
    return Viewer(str(tmp_path))


@pytest.mark.parametrize("lon0", [121.0, 179.995])
def test_locator_round_trip_including_antimeridian(lon0):
    locator = Locator(gcps(lon0), (H, W))
    lon, lat = truth(333, 777, lon0)
    row, col = locator.to_pixel((lon + 180) % 360 - 180, lat)
    assert abs(row - 333) < 0.01 and abs(col - 777) < 0.01
    assert locator.bounds[2] - locator.bounds[0] < 0.1


def test_locator_rejects_faulty_control_points():
    points = gcps()
    for i in (3, 50, 77):
        points[i].x += 0.8
    locator = Locator(points, (H, W))
    row, col = locator.to_pixel(*truth(333, 777))
    assert locator.rejected_gcps == 3 and abs(row - 333) < 0.01 and abs(col - 777) < 0.01
    for p in points[:30]:
        p.y += 0.5 * p.row / H + 0.1 * (p.col % 7)
    with pytest.raises(ImageError):
        Locator(points, (H, W))


def test_declared_nodata_is_transparent(viewer, scene):
    product = viewer.product(scene, "GRD")
    product.nodata = 0
    row, col = np.array([[5.0, 6.0]]), np.array([[5.0, 6.0]])
    assert product.sample(row, col, exact=True)[1].all()
    product.nodata = int(product.sample(row, col, exact=True)[0][0, 0])
    assert product.sample(row, col, exact=True)[1].tolist() == [[False, True]]


def test_point_returns_original_pixel_and_sigma0(viewer, scene, pixels):
    lon, lat = truth(100, 200)
    p = viewer.point(scene, "GRD", float(lon), float(lat))
    assert (p["row"], p["col"], p["dn"]) == (100, 200, pixels[100, 200])
    assert p["sigma0_db"] == pytest.approx(10 * math.log10(1e-4 * (p["dn"] * 2.5 - 3) ** 2), abs=1e-3)
    assert viewer.point(scene, "GRD", 0, 0) == {"inside": False}


def test_export_geotiff_matches_point_query(viewer, scene):
    lon, lat = truth(600, 700)
    box = [float(lon) - 5e-4, float(lat) - 5e-4, float(lon) + 5e-4, float(lat) + 5e-4]
    with MemoryFile(viewer.export(scene, "GRD", box, "tif")) as m, m.open() as d:
        data = d.read(1)
        assert d.scales == (2.5,) and d.offsets == (-3.0,)
        assert d.crs.to_epsg() == 32651 and d.tags()["VALUE_UNIT"] == "DN" and d.dataset_mask().all()
        for r, c in ((5, 5), (40, 60), (80, 20)):
            x, y = rasterio.warp.transform(d.crs, "EPSG:4326", *[[v] for v in d.xy(r, c)])
            assert viewer.point(scene, "GRD", x[0], y[0])["dn"] == data[r, c]


def test_tiles_align_with_pixels_at_overview_levels(viewer, scene, pixels):
    """平滑影像在各縮圖層都應落在正確位置。"""
    product = viewer.product(scene, "GRD")
    for step in (1, 3, 5, 9):
        row, col = np.meshgrid(np.arange(200, 800, step, float), np.arange(300, 900, step, float), indexing="ij")
        ramp = np.add.outer(np.arange(H), np.arange(W)).astype("uint16")
        original, seen = product.dataset, []

        class Fake:
            def read(self, _, window, out_shape):
                f = window.height / out_shape[0]
                seen.append(f)
                part = ramp[window.row_off:window.row_off + window.height, window.col_off:window.col_off + window.width]
                return imagery.cv2.resize(part, out_shape[::-1], interpolation=imagery.cv2.INTER_AREA)
        from contextlib import contextmanager
        product.dataset = contextmanager(lambda: (yield Fake()))
        dn, valid = product.sample(row, col)
        product.dataset = original
        assert valid.all() and np.abs(dn - (row + col)).max() <= 1.5, seen


def test_tile_png_and_cache(viewer, scene):
    product = viewer.product(scene, "GRD")
    lon, lat = product.locator.center
    z = 15
    x = int((lon + 180) / 360 * 2**z)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * 2**z)
    data = viewer.tile(scene, "GRD", z, x, y, None, None)
    image = imagery.cv2.imdecode(np.frombuffer(data, "uint8"), imagery.cv2.IMREAD_UNCHANGED)
    assert image.shape == (256, 256, 4) and image[..., 3].any()
    assert viewer.tile(scene, "GRD", z, x, y, None, None) is data
    far = viewer.tile(scene, "GRD", z, 0, 0, None, None)
    assert not imagery.cv2.imdecode(np.frombuffer(far, "uint8"), -1)[..., 3].any()


def test_scan_is_never_calibrated(scene):
    assert imagery.calibration({**scene, "mode": "scan"}, "/vsicurl/x")[0] is None


def test_unknown_mapping_is_not_calibrated(scene, monkeypatch):
    monkeypatch.setattr(imagery, "fetch_json", lambda u: {"properties": {
        "iceye:calibration_factor": 1e-4, "iceye:amplitude_mapping": None}})
    assert imagery.calibration(scene, "/vsicurl/x")[0] is None


@pytest.mark.parametrize("box", [[121, 22.9, 122, 23.9], [0, 0, 0.001, 0.001], [121, 23, 121, 23]])
def test_bad_export_is_reported(viewer, scene, box):
    with pytest.raises(ImageError):
        viewer.export(scene, "GRD", box, "tif")


def test_same_request_runs_once_and_survives_cancelled_leader(viewer):
    calls = []

    def make():
        calls.append(1)
        time.sleep(0.05)
        if len(calls) == 1:
            raise Cancelled
        return b"ok"

    results = []

    def run():
        try:
            results.append(viewer._once("k", make))
        except Cancelled:
            results.append(None)

    threads = [threading.Thread(target=run) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(calls) == 2 and results.count(b"ok") == 5


def test_tile_cache_is_bounded():
    v = Viewer(cache_bytes=100)
    for i in range(10):
        v._once(i, lambda: b"x" * 30)
    assert v._size <= 100 and len(v._tiles) == 3


def test_tile_centres():
    lon, lat = tile_lonlat(0, 0, 0)
    assert lon[0, 0] == pytest.approx(-180 + 360 / 512) and lat[0, 0] == pytest.approx(-lat[-1, 0])


def test_handle_in_use_is_closed_after_eviction(viewer, scene):
    product = viewer.product(scene, "GRD")
    with product.dataset() as handle:
        product.close()
        assert handle.read(1, window=((0, 1), (0, 1))).size == 1
    assert handle.closed and not product._free
    with product.dataset() as again:  # 仍持有此產品的要求可以完成
        assert not again.closed
    assert again.closed


def test_calibration_recovers_after_temporary_failure(viewer, scene, monkeypatch):
    working = imagery.fetch_json

    def offline(url):
        raise OSError("offline")
    monkeypatch.setattr(imagery, "fetch_json", offline)
    before = viewer.product(scene, "GRD").info()
    assert before["calibration_pending"] and not before["calibrated"] and before["unit"] == "振幅 dB"
    old = viewer.tile(scene, "GRD", 15, *centre_tile(viewer, scene), 40.0, 80.0, calibrated=False)
    monkeypatch.setattr(imagery, "fetch_json", working)
    after = viewer.product(scene, "GRD").info()
    assert after["calibrated"] and not after["calibration_pending"] and after["unit"] == "σ⁰ dB"
    assert after["low"] == pytest.approx(before["low"] - 40)  # CF = 1e-4
    # 舊分頁沿用振幅範圍時畫面不變
    assert viewer.tile(scene, "GRD", 15, *centre_tile(viewer, scene), 40.0, 80.0, calibrated=False) == old


def centre_tile(viewer, scene):
    lon, lat = viewer.product(scene, "GRD").locator.center
    n = 2**15
    return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)


def test_local_json_is_preferred(viewer, scene, tmp_path, monkeypatch):
    (tmp_path / "S1" / "a_GRD.json").write_text(
        '{"properties": {"iceye:calibration_factor": 0.01, "iceye:amplitude_mapping": {"function": "clip"}}}')

    def offline(url):
        raise OSError("offline")
    monkeypatch.setattr(imagery, "fetch_json", offline)
    assert viewer.product(scene, "GRD").calibration == 0.01


@pytest.mark.parametrize("points, crs", [
    ([], None), (gcps()[:5], "EPSG:4326"), (gcps(), None), (gcps()[:10], "EPSG:4326"),
    ([GCP(i, i, 121 + i * 1e-5, 23, 0) for i in range(0, 1200, 50)], "EPSG:4326")])
def test_unusable_control_points_are_explained(points, crs):
    with pytest.raises(ImageError):
        Locator(points, (H, W), crs)


def test_control_points_in_other_crs():
    points = gcps()
    xs, ys = rasterio.warp.transform("EPSG:4326", "EPSG:32651", [p.x for p in points], [p.y for p in points])
    moved = [GCP(p.row, p.col, x, y, p.z) for p, x, y in zip(points, xs, ys)]
    row, col = Locator(moved, (H, W), "EPSG:32651").to_pixel(*truth(333, 777))
    assert abs(row - 333) < 0.01 and abs(col - 777) < 0.01


def test_block_cache_size():
    from rasterio._env import get_gdal_config
    with rasterio.Env(**imagery.GDAL_OPTIONS):
        assert get_gdal_config("GDAL_CACHEMAX") == 512 * 1024**2


def test_large_export_is_seamless_and_memory_bounded(viewer, scene, pixels):
    import tracemalloc
    lon, lat = truth(np.array([0, 0, H, H]), np.array([0, W, 0, W]))
    box = [float(lon.min()), float(lat.min()), float(lon.max()), float(lat.max())]
    viewer.product(scene, "GRD")
    tracemalloc.start()
    data = viewer.export(scene, "GRD", box, "tif")
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 100e6
    with MemoryFile(data) as m, m.open() as d:
        assert min(d.shape) > imagery.EXPORT_BLOCK * 2
        mask = d.dataset_mask()
        assert 0.9 * H * W < (mask > 0).sum() < 1.15 * H * W
        out = d.read(1)
        for r, c in ((511, 700), (512, 700), (700, 511), (700, 512)):  # 區塊交界
            x, y = rasterio.warp.transform(d.crs, "EPSG:4326", *[[v] for v in d.xy(r, c)])
            assert viewer.point(scene, "GRD", x[0], y[0])["dn"] == out[r, c]


def test_failure_is_shared_then_retried(viewer):
    viewer.RETRY_AFTER = 0.2
    calls = []

    def fail():
        calls.append(1)
        time.sleep(0.05)
        raise OSError("boom")

    def run():
        with pytest.raises(OSError):
            viewer._once("k", fail)
    threads = [threading.Thread(target=run) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(calls) == 1
    time.sleep(0.25)
    assert viewer._once("k", lambda: b"ok") == b"ok"


STRESS = """
import sys, threading
sys.path.insert(0, sys.argv[1])
import numpy as np
import imagery, test_imagery as t
root = sys.argv[2]
imagery.fetch_json = lambda url: {"properties": {}}
errors = []
def run(i):
    try:
        scene = {"id": "S1", "mode": "spotlight", "assets": {"grd-cog": "https://x/a_GRD.tif", "grd-json": "x"}}
        # 每 8 個要求開一個新 Viewer，讓擬合與圖磚同時進行
        viewer = viewers[i % 8]
        for k in range(6):
            viewer.tile(scene, "GRD", 17, 109590 + (i + k) % 9, 57200 + i // 9, None, None)
    except Exception as e:
        errors.append(repr(e))
viewers = [imagery.Viewer(root) for _ in range(8)]
threads = [threading.Thread(target=run, args=(i,)) for i in range(64)]
[x.start() for x in threads]; [x.join() for x in threads]
assert not errors, errors[:2]
print("survived")
"""


def test_concurrent_tiles_do_not_crash_process(scene, tmp_path):
    """在獨立程序執行：原生程式庫當掉時會連同整個程序結束。"""
    here = os.path.dirname(os.path.abspath(__file__))
    for _ in range(3):
        result = subprocess.run([sys.executable, "-X", "utf8", "-c", STRESS, here, str(tmp_path)],
                                capture_output=True, text=True, timeout=30)
        assert result.returncode == 0 and "survived" in result.stdout, result.stderr[-500:]
