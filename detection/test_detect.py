import json
import numpy as np
import pytest
import detect
from detect import Scene, find
from score import evaluate
PX = 2.0


def sea(h=900, w=900, seed=0): return np.random.default_rng(seed).gamma(4, 25, (h, w)).astype("float32")


def ship(P, y, x, length, width=20, db=18, angle=0.):
    yy, xx = np.mgrid[:P.shape[0], :P.shape[1]]; u = (xx - x) * np.cos(angle) + (yy - y) * np.sin(angle); v = -(xx - x) * np.sin(angle) + (yy - y) * np.cos(angle)
    P[(abs(u) * PX <= length / 2) & (abs(v) * PX <= width / 2)] *= 10 ** (db / 10); return P


def go(P, valid=None, dist=None): return find(P, np.ones(P.shape, bool) if valid is None else valid, np.full(P.shape, 5., "float32") if dist is None else dist, PX)


def test_finds_ships_with_position_and_size():
    P = ship(ship(sea(), 300, 300, 150, 24, angle=.5), 650, 600, 60, 14); r = sorted(go(P), key=lambda t: -t["length_m"])
    assert len(r) == 2
    for t, (y, x, L) in zip(r, ((300, 300, 150), (650, 600, 60))): assert np.hypot(t["y"] - y, t["x"] - x) * PX < 6 and abs(t["length_m"] - L) < 12


def test_empty_sea_and_slow_brightness_changes_give_nothing():
    ramp = 10 ** (np.linspace(0, 1.5, 900) / 1)[None].astype("float32")
    assert go(sea()) == [] and go(sea() * ramp) == []


def test_land_coast_and_nodata_are_ignored():
    P = ship(sea(), 450, 450, 100); P[:, :200] *= 300; d = np.full(P.shape, 5., "float32"); d[:, :200] = 0; d[:, 200:350] = .1
    P = ship(P, 200, 275, 80); assert len(go(P, dist=d)) == 1  # 近岸 0.3 km 內不收
    v = np.ones(P.shape, bool); v[:, :350] = False; P[:, :350] = 0; assert len(go(P, v)) == 1
    assert go(P, dist=np.zeros(P.shape, "float32")) == []


def test_new_land_is_excluded_but_a_large_ship_is_not():
    P = sea(); P[100:300, 100:400] *= 8; P[180:184, 200:210] *= 100  # 400 × 600 m 的新生地，上面有亮點
    r = go(ship(P, 650, 600, 400, 60, 25)); assert len(r) == 1 and abs(r[0]["length_m"] - 400) < 20


def test_low_contrast_and_azimuth_streaks_are_flagged():
    P = ship(ship(ship(sea(), 200, 300, 150, 40, 8.5), 450, 450, 120, 8, 14), 700, 600, 120, 20, 20); assert [t["flag"] for t in sorted(go(P), key=lambda t: t["y"])] == ["faint", "streak", None]


def test_sea_targets_move_toward_the_radar_when_reference_height_is_high():
    s = Scene.__new__(Scene); s.height, s.row_m = 229, 2.; s.meta = {"iceye:incidence_angle_near": 12.8, "iceye:incidence_angle_far": 17.2}; s.product = type("P", (), dict(shape=(1000, 1000)))
    assert abs(s.lift(500) * 2 - 229 / np.tan(np.radians(15))) < 1 and s.lift(0) > s.lift(999) > 0


def test_sea_lonlat_solves_the_rpc_at_sea_height():
    one = [1.] + [0.] * 19; rpc = dict(long_off=10., long_scale=1., lat_off=50., lat_scale=1., height_off=0., height_scale=1.)
    for k, a in (("line", (0, -1e5, -2)), ("samp", (1e5, 0, .9))): rpc |= {k + "_off": 0., k + "_scale": 1., k + "_num_coeff": [0., *a] + [0.] * 16, k + "_den_coeff": one}
    s = Scene.__new__(Scene); s.height, s.factor, s.meta = 30, (1, 1), {"iceye:rpc": rpc}
    s.product = type("P", (), dict(locator=type("L", (), dict(gcp_height=80., to_lonlat=staticmethod(lambda r, c: (10 + (c - 72) / 1e5, 50 - (r + 160) / 1e5))))()))
    lon, lat = s.sea_lonlat(np.array([500.]), np.array([700.])); L = s.product.locator.to_lonlat(500 - 60, 700 + 27)  # 高 30 m：列減 60、行加 27
    assert abs(lon[0] - L[0]) < 1e-8 and abs(lat[0] - L[1]) < 1e-8


@pytest.mark.parametrize("meta, message", [({"iceye:orientation": "shadows-down"}, "RPC"), ({"iceye:rpc": {"line_off": 0}}, "shadows-down")])
def test_scene_without_usable_metadata_is_refused_with_a_reason(monkeypatch, meta, message):
    class File:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def tags(self): return {"ICEYE_PROPERTIES": json.dumps(meta)}
    monkeypatch.setattr(detect.rasterio, "open", lambda *a, **k: File())
    monkeypatch.setattr(detect.screen, "surface", lambda *a: (None,) * 6)
    L = type("L", (), dict(center=(10., 50.), gcp_height=80., to_lonlat=staticmethod(lambda r, c: (10 + np.asarray(c) / 1e5, 50 - np.asarray(r) / 1e5))))()
    q = type("P", (), dict(locator=L, shape=(1000, 1000), levels=[1], level_shapes=[(1000, 1000)], path="x"))(); viewer = type("V", (), dict(product=lambda self, r, k: q))()
    box = dict(type="Polygon", coordinates=[[[10, 49.9], [10.1, 49.9], [10.1, 50], [10, 49.9]]])
    with pytest.raises(ValueError, match=message):
        Scene(dict(id="A", footprint=box, mode="stripmap"), viewer, None)


def test_very_bright_ship_with_uneven_body_stays_in_one_box():
    P = sea(); P[449:451, 250:650] *= 30; P[442:458, 390:510] = sea()[442:458, 390:510]; P = ship(P, 450, 450, 240, 32, 22)
    for x in (396, 420, 450, 480, 505): P[446:454, x - 2:x + 3] *= 10 ** 2.6  # 強散射點；船身比它們暗 26 dB
    r = go(P); assert len(r) == 1 and abs(r[0]["length_m"] - 240) < 30


def test_side_lobes_do_not_stretch_the_box():
    P = ship(sea(), 450, 450, 100, 20, 35); P[449:452, 200:700] *= 12
    t = max(go(P), key=lambda t: t["z"]); assert t["length_m"] < 130


def test_crowded_anchorage_does_not_raise_the_threshold():
    P = sea()
    for y in range(100, 900, 150):
        for x in range(100, 900, 150): P = ship(P, y, x, 120, 24, 25)
    assert len(go(P)) == 36


def test_ghost_is_flagged_not_removed():
    s = Scene.__new__(Scene); s.row_m = s.col_m = 1; s.factor = 2, 2
    s.meta = {"sar:center_frequency": 9.65e9, "iceye:range": 6e5, "iceye:acquisition_prf": 4000, "iceye:orbit_mean_altitude": 5.5e5, "iceye:orbit_states": [{"velocity": [0, 0, 7600]}]}
    a = dict(y=100, x=100, energy=1e6); f = [a]; shift = s.ghosts(f); f = [dict(a), dict(y=105, x=100 + shift / 2, energy=10), dict(y=105, x=100 + shift / 4, energy=10)]; s.ghosts(f)
    assert 3000 < shift < 6000 and [t["ghost_of"] for t in f] == [None, 0, None]


def test_score_counts_hits_misses_false_alarms_and_neutral():
    cells = [dict(id="a", bounds=[0, 0, .01, .01], sea=1.0), dict(id="b", bounds=[.01, 0, .02, .01], sea=1.0)]
    def box(x, y, L=100, kind="ship", sure=True, z=9): a, b = L / 111320 / 2, 10 / 110574; return dict(kind=kind, sure=sure, z=z, length_m=L, corners=[[x - a, y - b], [x + a, y - b], [x + a, y + b], [x - a, y + b]])
    label = dict(boxes=[box(.002, .002), box(.004, .004), box(.006, .006, sure=False), box(.008, .008, kind="other"), box(.015, .005)], cells=dict(a=dict(done=True)))
    r = evaluate(label, [box(.00201, .002), box(.006, .006), box(.008, .008), box(.015, .005), box(.002, .008)], cells)
    assert (r["hit"], r["miss"], r["false"]) == (1, 1, 2) and abs(r["km2"] - 1.23) < .02  # 未標完的格子不計；不確定者不計；「不是船」算誤報
