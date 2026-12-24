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
