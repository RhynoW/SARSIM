"""以有解析解的形狀檢查幾何：疊掩、陰影、二次反射位置、解析度與方向。"""
import math
import numpy as np, pytest, trimesh
from sar import Shot, detail, picture, place, simulate


def box(n=1): m = trimesh.creation.box((1, 1, 1)); return m.vertices, m.faces
def rows(R, lo, hi): r0 = R["extent"][0]; return slice(int((lo - r0) / R["px"][0]), int((hi - r0) / R["px"][0]))
def mid(R): a0, a1 = R["extent"][2:]; c = int(-a0 / R["px"][1]); return slice(c - 6, c + 7)


Q = dict(range_res=.5, azimuth_res=.5, looks=8, surface="land")


@pytest.mark.parametrize("inc", [25., 35., 50.])
def test_shadow_length_and_layover_edge(inc):
    """寬 20、高 12 的方塊：陰影止於後緣 + H·tanθ，疊掩起於前緣 − H/tanθ。"""
    R = simulate(*box(), (40, 20, 12), Shot(incidence=inc, **Q)); t = math.tan(math.radians(inc)); p = R["power"][:, mid(R)].mean(1); r = R["extent"][0] + (np.arange(len(p)) + .5) * R["px"][0]; back, front = 10., -10.
    ground = np.median(p[r < front - 12 / t - 2]); far = r[(r > back) & (p > .4 * ground)]; assert abs(far.min() - (back + 12 * t)) < 1.5 if (12 * t) > 0 else True
    near = r[p > 3 * ground]; assert abs(near.min() - (front - 12 / t)) < 1.5


def test_wall_ground_double_bounce_sits_at_wall_base():
    R = simulate(*box(), (40, 20, 12), Shot(incidence=35, **{**Q, "surface": "paved"})); d = R["parts"][1][:, mid(R)].mean(1); r = R["extent"][0] + (np.argmax(d) + .5) * R["px"][0]; assert abs(r - -10) < 1.


def test_double_bounce_fades_when_wall_is_turned():
    s = lambda h: simulate(*box(), (40, 20, 12), Shot(incidence=35, heading=h, **{**Q, "surface": "paved"}))["parts"][1].sum(); assert s(0) > 5 * s(25)


def test_flat_ground_is_uniform_with_fully_developed_speckle():
    R = simulate(*box(), (2, 2, .5), Shot(incidence=35, range_res=1, azimuth_res=1, surface="land", margin=60)); p = R["power"][10:80, 10:-10]; assert .85 < p.std() / p.mean() < 1.15
    R = simulate(*box(), (2, 2, .5), Shot(incidence=35, range_res=1, azimuth_res=1, looks=8, surface="land", margin=60)); p = R["power"][10:80, 10:-10]; assert .28 < p.std() / p.mean() < .43


def test_brightness_does_not_depend_on_resolution_grid():
    m = [simulate(*box(), (2, 2, .5), Shot(incidence=35, range_res=q, azimuth_res=q, looks=4, surface="land", margin=60))["power"][20:60].mean() for q in (.5, 1., 2.)]; assert max(m) / min(m) < 1.15


def test_heading_and_look_side():
    v = np.array([[0, 0, 0], [1, .1, 0], [1, -.1, 0], [0, .5, 1.]]); f = np.array([[0, 1, 2]]); bow = lambda h, l: place(v, f, (100, 20, 10), Shot(heading=h, look=l))[0][1:3].mean(0)
    assert np.allclose(bow(0, "right")[1], 50) and np.allclose(bow(90, "right")[0], 50, atol=3)      # 船頭朝右＝遠離右視雷達
    assert bow(90, "left")[0] < -45                                                               # 左視時同一船頭朝向雷達


def test_repeatable_and_limits():
    a, b = (simulate(*box(), (20, 10, 5), Shot(seed=3))["power"] for _ in range(2)); assert np.allclose(a, b, rtol=1e-3); assert picture(a).dtype == np.uint8
    for bad in (dict(incidence=80), dict(looks=2.5), dict(look="up"), dict(range_res=float("nan")), dict(surface="x"), dict(looks=True)):
        with pytest.raises(ValueError): simulate(*box(), (20, 10, 5), Shot(**bad))
    with pytest.raises(ValueError): simulate(*box(), (20, 10, 5000), Shot())


@pytest.mark.parametrize("res,px", [(1., .5), (3., 1.5), (1., .1)])
def test_impulse_width_matches_requested_resolution(res, px):
    from sar import window
    w = window(res, px); h = w ** 2; x = np.arange(len(h)) * px
    s = np.array([(w * np.sinc((t - x) / px)).sum() for t in np.linspace(x[len(x) // 2] - res, x[len(x) // 2] + res, 2001)]) ** 2; width = (s > s.max() / 2).sum() * 2 * res / 2001; assert abs(width / res - 1) < .06 and abs(h.sum() - 1) < 1e-9


def test_draft_hides_the_part_below_water():
    a, b = simulate(*box(), (40, 20, 12), Shot(incidence=35, draft=4, **Q)), simulate(*box(), (40, 20, 8), Shot(incidence=35, **Q)); assert a["info"]["shadow_m"] == b["info"]["shadow_m"] and abs(a["parts"][0].sum() / b["parts"][0].sum() - 1) < .03
    with pytest.raises(ValueError): simulate(*box(), (20, 10, 5), Shot(draft=5))


@pytest.mark.parametrize("skew", [0., .6, -.6])
def test_squint_moves_height_but_not_the_double_bounce(skew):
    """斜視：高 12 m 的牆，槽頂在方位向位移 skew·12；牆腳的二次反射不動。"""
    R = simulate(*box(), (40, 20, 12), Shot(incidence=35, skew=skew, **{**Q, "surface": "paved"})); a = R["extent"][2] + (np.arange(R["power"].shape[1]) + .5) * R["px"][1]; t = math.tan(math.radians(35))
    def span(p): on = a[p > .3 * np.median(p[p > .2 * p.max()])]; return on.min(), on.max()
    top = span(R["parts"][0][rows(R, -10 - 12 / t + .5, -10 - 12 / t + 2)].mean(0)); base = span(R["parts"][1][rows(R, -10.5, -9.5)].mean(0))
    assert np.allclose(top, (-20 + 12 * skew, 20 + 12 * skew), atol=1.2) and np.allclose(base, (-20, 20), atol=1.)


def test_flat_metal_is_dark_and_edges_stay_bright():
    """平坦的金屬頂面比同一塊的邊緣暗很多；不分平坦與否的材質維持原樣。"""
    top = lambda m: (lambda R: (R["parts"][0][rows(R, 0, 12), :][:, mid(R)].mean(), R["parts"][0][rows(R, -21.8, -20.2), :][:, mid(R)].mean()))(simulate(*box(), (60, 40, 2), Shot(incidence=45, material=m, **Q)))
    a, b = top("metal"); assert 10 * math.log10(b / a) > 10
    a, b = top("concrete"); assert abs(10 * math.log10(b / a)) < 6


def test_flatness_ignores_thin_plates_and_finds_edges():
    plate = trimesh.creation.box((40, 40, .05)); plate.apply_translation((0, 0, 10)); D, o, c = detail(plate.vertices, plate.faces); at = lambda *p: D[tuple(np.round((np.array(p) - o) / c).astype(int))]
    assert at(0, 0, 10) < .05
    b = trimesh.creation.box((40, 40, 20)); b.apply_translation((0, 0, 10)); D, o, c = detail(b.vertices, b.faces); assert D[tuple(np.round((np.array((0, 0, 20)) - o) / c).astype(int))] < .05 and D[tuple(np.round((np.array((20, 0, 20)) - o) / c).astype(int))] > .9
