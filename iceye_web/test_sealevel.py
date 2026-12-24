import math

import numpy as np
import pytest

import sealevel
from sealevel import INLAND, SeaLevel, geoid, ground_shift
from test_imagery import H, W, pixels, scene, truth, viewer  # noqa: F401


@pytest.fixture
def angles(monkeypatch):
    p = {"iceye:incidence_angle_near": 20.0, "iceye:incidence_angle_far": 24.0, "iceye:orientation": "shadows-down"}
    calls = []
    monkeypatch.setattr(sealevel, "product_properties", lambda s, path: calls.append(1) or p)
    p["calls"] = calls
    return p


def test_geoid_matches_published_values():
    # EGM96：幾內亞灣 17.2 m、印度洋低區約 -105 m、新幾內亞高區約 80 m
    assert abs(geoid(0, 0) - 17.2) < 0.2 and geoid(78.8, 4.7) < -100 and geoid(143, -6) > 70
    assert abs(geoid(180, 10) - geoid(-180, 10)) < 1e-6 and np.isfinite([geoid(0, 90), geoid(0, -90), geoid(179.99, -89.99)]).all()


def test_sea_target_moves_toward_the_radar(viewer, scene, angles):
    product = viewer.product(scene, "GRD")
    lon, lat = (float(v) for v in truth(600, 700))
    r = SeaLevel().at(scene, product, lon, lat)
    height = 50 - geoid(lon, lat)
    assert height > 0 and abs(r["shift_m"] - height / math.tan(math.radians(22))) < 1
    row, col = product.locator.to_pixel(r["lon"], r["lat"])
    assert row < 600 and abs(col - 700) < 0.1  # 近距離在第一列，海面低於定位高度時往上移
    d = math.hypot((r["lon"] - lon) * 111320 * math.cos(math.radians(lat)), (r["lat"] - lat) * 110574)
    assert abs(d - r["shift_m"]) < 1


def test_shift_changes_sign_and_shrinks_with_range():
    assert ground_shift(100, 15, 30, 0) > ground_shift(100, 15, 30, 1) > 0 > ground_shift(-5, 15, 30, .5)


def test_not_applied_when_inland_or_unknown_geometry(viewer, scene, angles):
    product = viewer.product(scene, "GRD")
    assert len(INLAND) > 300 and SeaLevel().at({**scene, "id": next(iter(INLAND))}, product, 121, 23) is None
    angles["iceye:orientation"] = "other"
    assert SeaLevel().at(scene, product, 121.005, 22.995) is None
    assert SeaLevel().at({**scene, "assets": {}}, product, 121.005, 22.995) is None


def test_angles_are_read_once_but_failures_are_retried(viewer, scene, angles, monkeypatch):
    product, s = viewer.product(scene, "GRD"), SeaLevel()
    s.at(scene, product, 121.005, 22.995), s.at(scene, product, 121.006, 22.995)
    assert len(angles["calls"]) == 1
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
