"""把模型放到真實影像上：方向、位置與範圍。用已知方位的假影像，不連網。"""
import base64, math
import cv2, numpy as np, pytest, trimesh
from place import geometry, metres, outline, overlay
PROPS = {"iceye:orientation": "shadows-down", "iceye:incidence_angle_near": 30., "iceye:incidence_angle_far": 40., "sar:resolution_range": 1., "sar:resolution_azimuth": 1., "sar:looks_azimuth": 8}
LON, LAT = 120., 24.


class Fake:
    """列往 away 方位遠離雷達，每像素 1 公尺；左視時行方向相反。"""
    shape, calibration, nodata = (2000, 2000), 1., 0

    def __init__(self, away=100., mirror=1): t = math.radians(away); self.k = np.array(metres(LAT)); self.r, self.c = np.array([math.sin(t), math.cos(t)]), mirror * np.array([-math.cos(t), math.sin(t)]); self.locator = self
    def to_lonlat(self, row, col): p = (np.asarray(row, float)[..., None] - 1000) * self.r + (np.asarray(col, float)[..., None] - 1000) * self.c; return LON + p[..., 0] / self.k[0], LAT + p[..., 1] / self.k[1]
    def to_pixel(self, lon, lat): e, n = (np.asarray(lon) - LON) * self.k[0], (np.asarray(lat) - LAT) * self.k[1]; return 1000 + e * self.r[0] + n * self.r[1], 1000 + e * self.c[0] + n * self.c[1]
    def sample(self, row, col): return np.where(np.hypot(row - 1000, col - 1000) < 6, 200, 50), np.ones(np.shape(row), bool)
    def display(self, dn, cal): return dn / 10. + 10 * np.log10(np.random.default_rng(0).gamma(8, 1 / 8, np.shape(dn)))
    def stretch(self, cal): return 0., 30.


def picture(u): return cv2.imdecode(np.frombuffer(base64.b64decode(u.split(",")[1]), "uint8"), cv2.IMREAD_UNCHANGED)
def box(): m = trimesh.creation.box((1, 1, 1)); return m.vertices, m.faces
def wedge(): return np.array([[0, -.5, 0], [0, .5, 0], [1, 0, 0], [0, -.5, 1], [0, .5, 1], [1, 0, 1]], float), np.array([[0, 2, 1], [3, 4, 5], [0, 1, 4], [0, 4, 3], [1, 2, 5], [1, 5, 4], [2, 0, 3], [2, 3, 5]])


@pytest.mark.parametrize("away,mirror", [(100., 1), (280., 1), (80., -1)])
def test_geometry_at_the_point(away, mirror):
    f = Fake(away, mirror); g = geometry(f, PROPS, LON, LAT); assert abs(g["away"] - away) < .1 and abs(g["incidence"] - 35) < .1 and g["looks"] == 8
    x, y = f.to_lonlat(500., 1000.); assert abs(geometry(f, PROPS, float(x), float(y))["incidence"] - 32.5) < .1


@pytest.mark.parametrize("away,mirror", [(100., 1), (200., -1)])
def test_shadow_lies_away_from_the_radar_on_the_map(away, mirror):
    R = overlay(Fake(away, mirror), PROPS, *box(), [20, 20, 20], LON, LAT, 0.); im = picture(R["image"]); (s, w), (n, e) = R["bounds"]; H, W = im.shape[:2]
    def patch(bearing, d): t = math.radians(bearing); x, y = LON + d * math.sin(t) / metres(LAT)[0], LAT + d * math.cos(t) / metres(LAT)[1]; c, q = int((x - w) / (e - w) * W), int((n - y) / (n - s) * H); return im[q - 3:q + 4, c - 3:c + 4, 0].mean()
    assert patch(away, 17) + 15 < patch(away, 45) and patch(away, 17) + 15 < patch(away + 180, 45)       # 陰影在遠離雷達側（10 到 24 公尺）


@pytest.mark.parametrize("heading", [0., 90., 215.])
def test_bow_points_to_the_true_bearing(heading):
    """楔形船頭尖、船尾寬：船尾方向的亮區較寬，且疊圖中心就是指定位置。"""
    R = overlay(Fake(100.), PROPS, *wedge(), [80, 40, 2], LON, LAT, heading, material="concrete"); im = picture(R["image"])[..., 0].astype(float); (s, w), (n, e) = R["bounds"]; H, W = im.shape; m = metres(LAT); t = math.radians(heading)
    y, x = np.mgrid[:H, :W]; E, N = (w + (x + .5) / W * (e - w) - LON) * m[0], (n - (y + .5) / H * (n - s) - LAT) * m[1]; fwd, side = E * math.sin(t) + N * math.cos(t), abs(E * math.cos(t) - N * math.sin(t)); bright = cv2.GaussianBlur(im, (0, 0), 3) > 90 + np.median(im)
    width = lambda a, b: side[bright & (fwd > a) & (fwd < b) & (side < 30)]; assert np.percentile(width(-35, -20), 95) > 2 * np.percentile(width(20, 33), 95) if width(20, 33).size else width(-35, -20).size


@pytest.mark.parametrize("heading", [10., 100., 230.])
def test_side_by_side_images_share_scale_and_real_target_is_centred(heading):
    R = overlay(Fake(100.), PROPS, *box(), [40, 20, 10], LON, LAT, heading); a, b = picture(R["real"])[..., 0], picture(R["simulated"])[..., 0]; assert a.shape == b.shape and R["geometry"]["matched"] and abs(float(np.median(a)) - float(np.median(b))) < 12
    y, x = np.argwhere(a > 150).mean(0); k = R["metres"][0] / a.shape[1]; assert abs(x - R["centre"][0]) * k < 1.5 and abs(y - R["centre"][1]) * k < 1.5


@pytest.mark.parametrize("heading", [100., 10., 190., 60.])
def test_beam_arrow_points_into_the_shadow(heading):
    """beam：對照圖上雷達波前進方向（向右為 0，順時針）；陰影必須在那一側。"""
    R = overlay(Fake(100.), PROPS, *box(), [20, 20, 20], LON, LAT, heading, surface="land"); b = cv2.GaussianBlur(picture(R["simulated"])[..., 0].astype("float32"), (0, 0), 3); k = R["metres"][0] / b.shape[1]; t = math.radians(R["beam"]); c = R["centre"]
    at = lambda d: b[int(c[1] + d * math.sin(t) / k), int(c[0] + d * math.cos(t) / k)]; assert at(18) + 15 < np.median(b) < at(-15)


def test_outline_has_the_bow_forward():
    p = np.array(outline(*wedge(), [80, 40, 2])); assert abs(p[:, 0].max() - 40) < .5 and abs(np.ptp(p[:, 1]) - 40) < .5 and np.abs(p[p[:, 0] > 35][:, 1]).max() < 4


def test_unusable_requests_are_refused():
    f = Fake()
    for p, a in ((dict(PROPS, **{"iceye:orientation": None}), (LON, LAT, 0.)), (PROPS, (LON + 1, LAT, 0.)), (PROPS, (LON, LAT, float("nan"))), (PROPS, (LON, LAT, "1")), ({"iceye:orientation": "shadows-down"}, (LON, LAT, 0.))):
        with pytest.raises(ValueError): overlay(f, p, *box(), [20, 10, 5], *a)
    with pytest.raises(ValueError): overlay(f, PROPS, *box(), [20, 10, 5], LON, LAT, 0., low=5, high=5)


def test_bright_neighbours_do_not_lift_the_background():
    """真實背景有六成是亮的船或碼頭時，模擬背景仍對到暗的水面。"""
    f = Fake(100.); f.sample = lambda row, col: (np.where(col > 990, 250, 50), np.ones(np.shape(row), bool)); R = overlay(f, PROPS, *box(), [40, 20, 10], LON, LAT, 10.); assert np.median(picture(R["simulated"])[..., 0]) < 5 / 30 * 255 + 20


@pytest.mark.parametrize("skew", [1., -1.])
def test_squinted_layover_moves_sideways_on_the_map(skew):
    """斜視場景：高處的亮點往行方向位移 skew × 高度。away=90° 時行方向為正北。"""
    f = Fake(90.); got = []
    for k in (0., skew):
        im = picture(overlay(f, dict(PROPS, **{"sarsim:skew": k}), *box(), [6, 6, 60], LON, LAT, 0., material="concrete")["image"])[..., 0].astype(float); R = overlay(f, dict(PROPS, **{"sarsim:skew": k}), *box(), [6, 6, 60], LON, LAT, 0., material="concrete"); (s, w), (n, e) = R["bounds"]; H, W = im.shape
        y, x = np.mgrid[:H, :W]; E, N = (w + (x + .5) / W * (e - w) - LON) * metres(LAT)[0], (n - (y + .5) / H * (n - s) - LAT) * metres(LAT)[1]; bright = (cv2.GaussianBlur(im, (0, 0), 1.5) > np.percentile(im, 98)) & (E < -35) & (E > -80); got.append(np.median(N[bright])); assert R["geometry"]["skew_m"] == 60 * k
    assert abs(got[0]) < 4 and 25 < (got[1] - got[0]) * skew < 60


def test_geocoded_image_uses_the_given_bearing():
    """北方朝上的影像：方位角取自 sarsim:away，陰影仍落在遠離雷達側。"""
    p = {"iceye:orientation": "shadows-down", "view:incidence_angle": 35., "sar:resolution_range": 1., "sar:resolution_azimuth": 1., "sar:looks_azimuth": 8, "sarsim:away": 60.}; f = Fake(180., -1); assert geometry(f, p, LON, LAT)["away"] == 60.
    R = overlay(f, p, *box(), [20, 20, 20], LON, LAT, 0.); im = picture(R["image"]); (s, w), (n, e) = R["bounds"]; H, W = im.shape[:2]
    def patch(b, d): t = math.radians(b); x, y = LON + d * math.sin(t) / metres(LAT)[0], LAT + d * math.cos(t) / metres(LAT)[1]; c, q = int((x - w) / (e - w) * W), int((n - y) / (n - s) * H); return im[q - 3:q + 4, c - 3:c + 4, 0].mean()
    assert patch(60, 17) + 15 < patch(60, 45) and patch(60, 17) + 15 < patch(240, 45)


def test_steep_scenes_are_refused_with_a_reason():
    p = {k: v for k, v in PROPS.items() if "incidence" not in k} | {"view:incidence_angle": 5.7}
    with pytest.raises(ValueError, match="5.7°.*10°–70°"): geometry(Fake(), p, LON, LAT)


@pytest.mark.parametrize("scene,status", [([], 400), ({}, 400), (5, 400), ("unknown", 404)])
def test_bad_scene_field_is_not_a_server_error(tmp_path, scene, status):
    from types import SimpleNamespace
    from flask import Flask
    import web
    app = Flask("x"); app.register_blueprint(web.blueprint(tmp_path)); app.extensions["iceye"] = {"catalog": SimpleNamespace(scenes={})}
    assert app.test_client().post("/api/sim/models/123456789abc/overlay", json=dict(scene=scene, lon=0, lat=0, heading=0)).status_code == status


def test_incidence_follows_the_model_position():
    """只有中心角度的影像：離雷達越遠入射角越大；與球面三角的直接計算一致。"""
    p = {"iceye:orientation": "shadows-down", "view:incidence_angle": 35., "sar:resolution_range": 1., "sar:resolution_azimuth": 1., "sarsim:away": 60., "sarsim:altitude_km": 500., "sarsim:centre": [LON, LAT]}; f = Fake(180., -1); k = metres(LAT); t = math.radians(60.)
    at = lambda d: geometry(f, p, LON + d * math.sin(t) / k[0], LAT + d * math.cos(t) / k[1])["incidence"]
    assert at(0) == 35. and at(-900) < 35 < at(900) and abs(at(900) - at(-900) - math.degrees(1800 * (math.cos(math.radians(35)) ** 2 / 500e3 + 1 / 6371e3))) < .02
    assert geometry(f, dict(p, **{"sarsim:altitude_km": None}), LON, LAT + 500 / k[1])["incidence"] == 35.
