import numpy as np
import clean_sardet as c


def test_boxes_are_clipped_and_bad_ones_removed():
    b, n = c.clean_boxes([[10, 10, 20, 20], [5, 5, 0, 9], [-4, 90, 20, 20], [95, 0, 40, 10], [200, 200, 9, 9]], 100, 100)
    assert b.tolist() == [[10, 10, 20, 20]] and n["零尺寸刪除"] == 1 and n["大半在影像外刪除"] == 2 and n["過小或在影像外刪除"] == 1
    b, n = c.clean_boxes([[-4, 85, 20, 20]], 100, 100); assert b.tolist() == [[0, 85, 16, 15]] and n["越界裁切"] == 1


def test_duplicate_box_keeps_larger_and_neighbours_survive():
    b, n = c.clean_boxes([[10, 10, 40, 40], [10, 10, 41, 41], [30, 10, 40, 40]], 100, 100)
    assert b.tolist() == [[10, 10, 41, 41], [30, 10, 40, 40]] and n["重複框刪除"] == 1


def test_empty_boxes(): assert c.clean_boxes(np.empty((0, 4)), 50, 50)[0].shape == (0, 4)


def test_groups_chain_through_scene_and_pixels():
    g = c.components(5, [(0, 1)] + c.same_key([None, "A", "A", None, None])); assert g[0] == g[1] == g[2] and len(set(g)) == 3   # None 不可互連
    assert len(set(c.components(3, []))) == 3


def test_choose_val_hits_target_and_is_repeatable():
    rng = np.random.default_rng(1); img = {k: int(v) for k, v in enumerate(rng.integers(20, 200, 40))}; box = {k: v * 2 for k, v in img.items()}
    v = c.choose_val(img, box); f = sum(img[k] for k in v) / sum(img.values()); assert abs(f - .1) < .02 and len(v) >= 3 and v == c.choose_val(img, box)


def test_choose_val_refuses_when_impossible():
    assert c.choose_val({1: 1000, 2: 3}, {1: 1, 2: 1}) == set() and c.choose_val({}, {}) == set()


def test_weights_count_repeated_views_once():
    w = c.weights(["a"] * 4 + ["b"], [0, 0, 0, 1, 2]); assert np.isclose(w[:3].sum(), w[3]) and np.isclose(w.mean(), 1)
    assert np.isclose(w[:4].sum() / w[4], 2 ** .5)


def test_shifted_crops_of_same_sea_match_but_new_speckle_does_not():
    a = np.clip(np.random.default_rng(0).gamma(4, 12, (300, 300)), 0, 255).astype("uint8"); a[140:150, 150:180] = 250; a[144, 165] = 255
    other = np.clip(np.random.default_rng(9).gamma(4, 12, (300, 300)), 0, 255).astype("uint8"); other[140:150, 150:180] = 250; other[144, 165] = 255
    p = lambda i, x, y: c.patch_at(i, c.blur(i), [(145 - x, 135 - y, 40, 20)])[0]
    X = c.unit([p(a[20:220, 20:220], 20, 20), p(a[60:260, 70:270], 70, 60), p(other[20:220, 20:220], 20, 20)])
    assert (0, 1) in map(tuple, c.matches(X, X, c.LINK)) and (0, 2) not in map(tuple, c.matches(X, X, c.LINK))


def test_textureless_or_edge_patches_are_skipped():
    a = np.zeros((100, 100), "uint8"); a[50, 50] = 9; assert c.patch_at(a, c.blur(a), [(40, 40, 20, 20)]) == []
    a = np.random.default_rng(0).integers(0, 200, (100, 100)).astype("uint8"); a[5, 5] = 255; assert c.patch_at(a, c.blur(a), [(4, 4, 3, 3)]) == []
