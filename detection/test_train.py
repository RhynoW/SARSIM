import math
import numpy as np, torch
import train as t


def blob(w=256, h=256, box=(100, 60, 40, 20)):
    a = np.zeros((h, w), np.uint8); x, y, bw, bh = box; a[y:y + bh, x:x + bw] = 255; return a, np.array([box], "float32")


def bright(a): y, x = np.nonzero(a > 127); return np.array([x.min(), y.min(), x.max() + 1, y.max() + 1])


def test_boxes_follow_pixels_through_scale_crop_and_turn():
    seen = 0
    for k in range(400):
        rng = np.random.default_rng(k); w, h = ((256, 256), (800, 800), (500, 330), (1000, 1000))[k % 4]; a, b = blob(w, h, (w // 3, h // 2, 40, 24)); s = t.base_scale(w, h) * rng.uniform(.6, 1.6)
        q, c = t.turn(*t.place(a, b, s, rng), rng); assert q.shape == (t.SIDE, t.SIDE)
        if len(c): seen += 1; assert abs(bright(q) - c[0]).max() <= 2, (k, bright(q), c)
        else: assert (q > 127).sum() < .35 * 40 * 24 * s * s
    assert seen > 330


def test_mosaic_and_normalised_boxes(monkeypatch):
    R = [dict(w=256, h=256, box=blob()[1]) for _ in range(4)]; monkeypatch.setattr(t, "read", lambda r: blob()[0]); n = []
    for k in range(60):
        a, b = t.sample(R, [0, 1, 2, 3], np.random.default_rng(k)); n.append(len(b)); assert a.shape == (512, 512) and b.min() >= 0 and b.max() <= 1
        for x, y, w, h in b * 512: assert a[int(y), int(x)] > 127     # 框中心在船上
    assert max(n) == 4 and min(n) <= 1


def test_batches_do_not_depend_on_threads(monkeypatch):
    R = [dict(w=256, h=256, box=blob()[1], weight=1.) for _ in range(9)]; monkeypatch.setattr(t, "read", lambda r: blob()[0])
    a, b = list(t.batches(R, 3, 4, 5, workers=1)), list(t.batches(R, 3, 4, 5, workers=8)); assert len(a) == 5 and all(torch.equal(x[0], y[0]) for x, y in zip(a, b))
    assert torch.equal(next(t.batches(R, 3, 4, 5, start=2))[0], a[2][0]) and not torch.equal(next(t.batches(R, 4, 4, 5))[0], a[0][0])


def test_ap_perfect_missed_and_false():
    R = [dict(id=k, w=256, h=256, box=np.array([[10, 10, 30, 20], [100, 100, 40, 40]], "float32")) for k in range(3)]; P = {k: (r["box"], np.array([.9, .8])) for k, r in enumerate(R)}; g = t.ap(R, P)
    assert g["ap50"] > .999 and g["recall"] == 1 and g["false_per_image"] == 0
    P = {k: (np.array([[10, 10, 30, 20], [200, 200, 20, 20]], "float32"), np.array([.9, .8])) for k in range(3)}; g = t.ap(R, P); assert abs(g["recall"] - .5) < 1e-9 and g["false_per_image"] == 1 and .4 < g["ap50"] < .6


def test_rate_schedule(): assert t.rate(0, 10000) < .01 and t.rate(499, 10000) > .98 and abs(t.rate(10000, 10000) - .02) < 1e-9


def test_photometric_range_and_order():
    x = torch.arange(256, dtype=torch.uint8).repeat(256, 1)[None].repeat(8, 1, 1); y = t.photometric(x, torch.Generator().manual_seed(0)); assert y.shape == (8, 3, 256, 256) and 0 <= y.min() and y.max() <= 1 and (y[:, 0, :, 200:].mean((1, 2)) > y[:, 0, :, :50].mean((1, 2))).all()


def test_main_loss_ignores_denoising_queries(monkeypatch):
    import transformers.loss.loss_d_fine as L; got = {}
    monkeypatch.setattr(L, "DFineForObjectDetectionLoss", lambda logits, labels, device, boxes, *a, **k: got.update(l=logits, b=boxes, m=k["denoising_meta_values"]))
    l, b, m = torch.arange(2 * 498.).view(2, 498, 1), torch.rand(2, 498, 4), dict(dn_num_split=[198, 300])
    t.loss_without_leak(l, None, None, b, denoising_meta_values=m); assert got["l"].shape == (2, 300, 1) and got["l"][0, 0, 0] == 198 and torch.equal(got["b"], b[:, 198:]) and got["m"] is m
    t.loss_without_leak(l[:, 198:], None, None, b[:, 198:]); assert got["l"].shape == (2, 300, 1)     # 評估時沒有去噪查詢
