import math

import numpy as np
import pytest

import sealevel
from sealevel import INLAND, SeaLevel, geoid, ground_shift, rpc_pixel, sea_position
from test_imagery import H, W, pixels, scene, truth, viewer  # noqa: F401


UP, SIDE = 2.0, 0.9  # 每升高 1 公尺，影像位置往上、往右移的像素數（斜看時兩者都有）


def make_rpc():
    """與 test_imagery.truth 一致的線性 RPC，加上高度造成的列、行偏移。"""
    a = np.linalg.inv([[2e-6, 1e-5], [-9e-6, 2e-6]])  # (經度差, 緯度差) → (列, 行)
    one, rpc = [1.0] + [0.0] * 19, {"long_off": 121.0, "long_scale": 1.0, "lat_off": 23.0, "lat_scale": 1.0, "height_off": 50.0, "height_scale": 1.0}
    for k, (lon, lat), up in (("line", a[0], -UP), ("samp", a[1], SIDE)):
        rpc |= {k + "_off": 0.0, k + "_scale": 1.0, k + "_num_coeff": [0.0, lon, lat, up] + [0.0] * 16, k + "_den_coeff": one}
    return rpc


@pytest.fixture
def props(monkeypatch):
    p = {"iceye:rpc": make_rpc()}
    calls = []
    monkeypatch.setattr(sealevel, "product_properties", lambda s, path: calls.append(1) or p)
    p["calls"] = calls
    return p


def test_geoid_matches_published_values():
    # EGM96：幾內亞灣 17.2 m、印度洋低區約 -105 m、新幾內亞高區約 80 m
    assert abs(geoid(0, 0) - 17.2) < 0.2 and geoid(78.8, 4.7) < -100 and geoid(143, -6) > 70
    assert abs(geoid(180, 10) - geoid(-180, 10)) < 1e-6 and np.isfinite([geoid(0, 90), geoid(0, -90), geoid(179.99, -89.99)]).all()


def test_sea_target_moves_in_both_axes(viewer, scene, props):
    product = viewer.product(scene, "GRD")
    lon, lat = (float(v) for v in truth(600, 700))
    r = SeaLevel().at(scene, product, lon, lat)
    height = 50 - geoid(lon, lat)
    assert height > 0 and r["height_m"] == round(height, 1)
    row, col = product.locator.to_pixel(r["lon"], r["lat"])
    # 海面低於定位高度：影像把目標畫得太低、太左，修正要往上、往右
    assert abs(row - (600 - UP * height)) < 0.5 and abs(col - (700 + SIDE * height)) < 0.5
    d = math.hypot((r["lon"] - lon) * 111320 * math.cos(math.radians(lat)), (r["lat"] - lat) * 110574)
    assert abs(d - r["shift_m"]) < 0.1


def test_sea_position_inverts_the_rpc_and_crosses_the_antimeridian():
    rpc = make_rpc()
    lon, lat = np.array([121.001, 121.01]), np.array([22.999, 22.99])
    x, y = sea_position(rpc, lon, lat, 50, 20)
    assert np.allclose(rpc_pixel(rpc, x, y, 20), rpc_pixel(rpc, lon, lat, 50), atol=1e-4)
    assert np.allclose(sea_position(rpc, lon, lat, 50, 50), (lon, lat), atol=1e-9)
    rpc["long_off"] = 179.999
    a, b = (sea_position(rpc, v, 22.99, 50, 20)[0] for v in (180.001, -179.999))
    assert abs((a - b) - 360) < 1e-9


def test_degenerate_rpc_raises_instead_of_returning_a_wrong_position():
    flat, bad = make_rpc(), make_rpc()
    flat["samp_num_coeff"] = flat["line_num_coeff"]  # 列、行同向，無法求解
    bad["line_den_coeff"] = [0.0] * 20
    for rpc in (flat, bad):
        with pytest.raises(ValueError, match="收斂"):
            sea_position(rpc, np.array([121.001, 121.002]), np.array([22.999, 22.998]), 50, 20)


def test_shift_changes_sign_and_shrinks_with_range():
    assert ground_shift(100, 15, 30, 0) > ground_shift(100, 15, 30, 1) > 0 > ground_shift(-5, 15, 30, .5)


def test_not_applied_when_inland_or_without_rpc(viewer, scene, props):
    product = viewer.product(scene, "GRD")
    assert len(INLAND) > 300 and SeaLevel().at({**scene, "id": next(iter(INLAND))}, product, 121, 23) is None
    props["iceye:rpc"] = None
    assert SeaLevel().at(scene, product, 121.005, 22.995) is None
    assert SeaLevel().at({**scene, "assets": {}}, product, 121.005, 22.995) is None


def test_rpc_is_read_once_but_failures_are_retried(viewer, scene, props, monkeypatch):
    product, s = viewer.product(scene, "GRD"), SeaLevel()
    s.at(scene, product, 121.005, 22.995), s.at(scene, product, 121.006, 22.995)
    assert len(props["calls"]) == 1
    s, good = SeaLevel(), sealevel.product_properties
    monkeypatch.setattr(sealevel, "product_properties", lambda *a: (_ for _ in ()).throw(OSError("offline")))
    with pytest.raises(OSError):
        s.at(scene, product, 121.005, 22.995)
    monkeypatch.setattr(sealevel, "product_properties", good)
    assert s.at(scene, product, 121.005, 22.995)


def test_api_still_returns_pixel_when_correction_fails(viewer, scene, monkeypatch):
    from app import create_app
    client = create_app(type("C", (), {"scenes": {"S1": scene}})(), viewer).test_client()
    monkeypatch.setattr(sealevel, "product_properties", lambda *a: (_ for _ in ()).throw(OSError("offline")))
    lon, lat = (float(v) for v in truth(600, 700))
    r = client.get(f"/api/scenes/S1/image/GRD/point?lon={lon}&lat={lat}").json
    assert r["inside"] and r["dn"] and r["sea"] is None and r["sea_error"]
    assert client.get("/api/scenes/S1/image/GRD/point?lon=0&lat=0").json == {"inside": False}
