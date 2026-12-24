"""以形狀已知的「船」檢查：選對模型、修正比例。"""
import numpy as np, torch, trimesh
from agree import mask_of, points, proportions, score, silhouettes
from build_model import align


def ship(w=.2, h=.12): parts = [trimesh.creation.box((1, w, h)), trimesh.creation.box((.12, w * .5, .22), trimesh.transformations.translation_matrix((-.25, w * .2, h / 2 + .11))), trimesh.creation.box((.2, w * 1.5, h * .4), trimesh.transformations.translation_matrix((.1, 0, h * .3)))]; return trimesh.sample.sample_surface(trimesh.util.concatenate(parts), 60000, seed=1)[0]
def shots(p, poses): return [m.cpu().numpy() > .5 for m in silhouettes(points(p, 60000), torch.tensor(poses, dtype=torch.float32, device=points(p).device))]


V = [[-60, 15, 0, .3], [10, 20, 0, .4], [130, 12, 0, .2], [200, 30, 0, .1]]


def test_right_shape_scores_higher():
    M = shots(ship(), V); good, bad = score(ship(), M), score(trimesh.sample.sample_surface(trimesh.creation.box((1, .35, .35)), 60000, seed=1)[0], M); assert min(good) > .93 and np.mean(good) > np.mean(bad) + .1


def test_rotated_model_scores_the_same():
    a = np.radians(77); R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]]); M = shots(ship(), V); assert abs(np.mean(score(ship() @ R.T, M)) - np.mean(score(ship(), M))) < .02


def test_proportions_are_recovered_from_several_photos():
    M = shots(ship(), V); w, h, s = proportions(ship() * [1, 1.3, .8], M); assert abs(w * 1.3 - 1) < .15 and abs(h * .8 - 1) < .1 and np.mean(s) > .93      # 實際精度約一成多，不是精密量測
    assert proportions(ship(), M[:1])[:2] == (1., 1.)


def test_align_puts_long_side_on_x():
    a = np.radians(30); R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]]); e = np.ptp(align(ship() @ R.T), axis=0); assert e[0] == 1 and abs(e[1] - .3) < .02


def test_cutout_keeps_only_the_main_target():
    from PIL import Image
    from build_model import cutout
    a = np.zeros((300, 500, 4), "uint8"); a[100:180, 100:400] = 200; a[20:40, 20:60] = 200; q, rest = cutout(Image.fromarray(a), None); m = mask_of(q); assert .02 < rest < .05 and np.asarray(q.convert("L"))[:300].max() < 10 and m.any()


def test_bow_direction_from_photo():
    """船頭朝 +x。各拍攝方位標明船頭在哪一側，正反兩種模型都要判對。"""
    from agree import bow_forward
    p = ship(); poses = [(-70, "right"), (-110, "right"), (80, "left"), (120, "left"), (20, "near"), (165, "far")]
    for m, (_, b) in zip(shots(p, [[y, 12, 0, .4] for y, _ in poses]), poses): assert bow_forward(p, m, b) and not bow_forward(p * [-1, -1, 1], m, b), b


def test_known_width_only_changes_height():
    M = shots(ship(), V); w, h, _ = proportions(ship() * [1, 1, .75], M, fixed_width=True); assert w == 1 and abs(h * .75 - 1) < .1


def test_mirror_removes_a_false_bulge():
    """右舷正確、左舷多一塊假凸塊的船：鏡射後左右對稱、凸塊消失，寬度回到實際值。"""
    from build_model import mirror
    p = np.array([[.5, 0], [.3, .07], [-.5, .07], [-.5, -.07], [.3, -.07]]); hull = trimesh.convex.convex_hull(np.concatenate([np.c_[p, np.zeros(5)], np.c_[p, np.full(5, .1)]])); bad = trimesh.util.concatenate([hull, trimesh.creation.box((.3, .1, .05), trimesh.transformations.translation_matrix((-.05, .1, .05)))]).subdivide().subdivide()
    a = np.radians(4); R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]]); v, f, c = mirror(bad.vertices @ R.T, bad.faces, np.zeros((len(bad.vertices), 3)), -1)
    assert abs(np.ptp(bad.vertices[:, 1]) - .22) < .01 and abs(np.ptp(v[:, 1]) - .14) < .01 and abs(np.ptp(v[:, 0]) - 1) < .01 and len(c) == len(v) and trimesh.Trimesh(v, f).volume > 0
