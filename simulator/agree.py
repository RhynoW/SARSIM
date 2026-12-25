"""以輪廓檢查模型與每張照片是否吻合。照片的拍攝角度未知，因此逐一搜尋方位、仰角、傾斜與透視。

輪廓各自以外框置中並縮放到相同大小，因此與拍攝距離無關。分數為平均交併比（IoU，1 為完全吻合）。"""
import itertools, math
import numpy as np, torch

SIDE = 96


def mask_of(image, side=SIDE):
    """去背照片（黑底）→ 置中正規化的輪廓。"""
    import cv2
    a = np.asarray(image.convert("L")) > 6; a = cv2.morphologyEx(a.astype("uint8"), cv2.MORPH_CLOSE, np.ones((9, 9), "uint8")); y, x = np.nonzero(a)
    if len(x) < 50: raise ValueError("照片中的目標太小")
    s = (side - 4) / max(np.ptp(x), np.ptp(y)); M = np.float32([[s, 0, side / 2 - s * (x.min() + x.max()) / 2], [0, s, side / 2 - s * (y.min() + y.max()) / 2]]); return cv2.warpAffine(a.astype("float32"), M, (side, side), flags=cv2.INTER_AREA) > .5


def silhouettes(P, pose, side=SIDE):
    """點 (N,3) 與姿態 (B,4：方位、仰角、傾斜〔度〕、透視強度) → (B, side, side)。"""
    y, e, r = (torch.deg2rad(pose[:, k:k + 1]) for k in range(3)); c, s = torch.cos, torch.sin; X, Y, Z = (P[None, :, k] for k in range(3))
    u = -s(y) * X + c(y) * Y; d = c(y) * X + s(y) * Y; v = -s(e) * d + c(e) * Z; near = c(e) * d + s(e) * Z          # near：離相機較近為正
    w = 1 / (1 - pose[:, 3:4] * near); u, v = u * w, v * w; u, v = c(r) * u - s(r) * v, s(r) * u + c(r) * v
    lo, hi = (torch.stack([f(u, 1), f(v, 1)]) for f in (torch.amin, torch.amax)); k = (side - 4) / (hi - lo).amax(0)
    i = (side / 2 + (u - (lo[0] + hi[0])[:, None] / 2) * k[:, None]).long().clamp(0, side - 1); j = (side / 2 - (v - (lo[1] + hi[1])[:, None] / 2) * k[:, None]).long().clamp(0, side - 1)
    o = torch.zeros(len(pose), side * side, device=P.device); o.scatter_(1, j * side + i, 1.); return torch.nn.functional.max_pool2d(o.view(-1, 1, side, side), 3, 1, 1)[:, 0]      # 補點之間的縫


def iou(P, M, pose):
    o = torch.cat([silhouettes(P, q) for q in pose.split(48)]); M = torch.nn.functional.max_pool2d(M[None, None], 3, 1, 1)[0, 0]; return (o * M).sum((1, 2)) / torch.maximum(o, M).sum((1, 2))


def fit(P, M, start=None):
    """一張照片的最佳姿態與 IoU。"""
    if start is None:
        g = torch.tensor(list(itertools.product(range(0, 360, 10), (0, 10, 20, 35, 50), (0,), (.0, .5))), dtype=torch.float32, device=P.device); s = iou(P, M, g); keep = g[s.topk(4).indices]
    else: keep = start[None]
    best = (-1, None)
    for q in keep:
        step = torch.tensor([6., 6., 4., .25], device=P.device)
        for _ in range(7):
            c = q + torch.cat([torch.zeros(1, 4), torch.eye(4), -torch.eye(4), torch.tensor(list(itertools.product((-1, 1), (-1, 1), (0,), (0,))), dtype=torch.float32)]).to(P.device) * step
            c[:, 1] = c[:, 1].clamp(-10, 89); c[:, 2] = c[:, 2].clamp(-15, 15); c[:, 3] = c[:, 3].clamp(0, 1.2); s = iou(P, M, c); k = int(s.argmax())
            if k == 0: step = step / 2
            q = c[k]
            if float(s[k]) > best[0]: best = (float(s[k]), q)
    return best


def points(xyz, n=30000, device=None):
    """置中，水平最長約為 1（半徑 0.5），供透視計算使用。"""
    p = np.asarray(xyz, "float32"); p = p[np.random.default_rng(0).permutation(len(p))[:n]]; lo, hi = np.percentile(p, .1, 0), np.percentile(p, 99.9, 0); return torch.tensor((p - (lo + hi) / 2) / (hi - lo).max(), device=device or ("cuda" if torch.cuda.is_available() else "cpu"))


@torch.no_grad()
def score(xyz, masks):
    """模型對每張照片的 IoU。"""
    P = points(xyz); return [round(fit(P, torch.tensor(m, dtype=torch.float32, device=P.device))[0], 4) for m in masks]


BOWS = ("left", "right", "near", "far")


@torch.no_grad()
def bow_forward(aligned, mask, bow):
    """已知船頭在照片的哪一側（left、right、near 朝鏡頭、far 背鏡頭），判斷模型的船頭是否朝 +x；不是就該頭尾對調。"""
    P = points(aligned); _, q = fit(P, torch.tensor(mask, dtype=torch.float32, device=P.device)); a = math.radians(float(q[0])); return {"right": -math.sin(a), "left": math.sin(a), "near": math.cos(a), "far": -math.cos(a)}[bow] > 0


@torch.no_grad()
def proportions(aligned, masks, limit=1.6, fixed_width=False):
    """固定長度，調整寬、高倍率使全部照片的平均 IoU 最大。aligned 須已轉正（長軸沿 x）。回傳 (寬倍率, 高倍率, 每張 IoU)。
    寬度的實測誤差很大：12 級艦艇中位數 22%，最大 165%（experiments/simulator/results.json）；使用者知道實際尺寸時應以實際尺寸為準。只有一張照片時深度方向無從判斷，不調整。
    fixed_width：寬度已知並已套用，只調整高度。"""
    P = points(aligned); T = [torch.tensor(m, dtype=torch.float32, device=P.device) for m in masks]
    def at(w, h, pose=None): F = [fit(P * torch.tensor([1, w, h], device=P.device), m, None if pose is None else pose[k]) for k, m in enumerate(T)]; return [f[0] for f in F], [f[1] for f in F], w, h
    best = at(1., 1.)
    if len(masks) < 2: return 1., 1., [round(s, 4) for s in best[0]]
    base = best; grid = (.7, .84, 1., 1.2, 1.43)      # 拍攝角度會部分掩蓋比例誤差，只做局部調整容易卡住，因此先粗搜並重新找角度
    top = sorted([base] + [at(a, b) for a in ((1.,) if fixed_width else grid) for b in grid if (a, b) != (1., 1.)], key=lambda r: -np.mean(r[0]))[:3]; done = []
    for r in top:
        step = 1.1
        while step > 1.012:
            c = [at(r[2] * a, r[3] * b, r[1]) for a, b in ((step, 1), (1 / step, 1), (1, step), (1, 1 / step), (step, step), (1 / step, 1 / step), (step, 1 / step), (1 / step, step)) if (a == 1 or not fixed_width) and 1 / limit <= r[2] * a <= limit and 1 / limit <= r[3] * b <= limit]; n = max(c, key=lambda q: np.mean(q[0]))
            if np.mean(n[0]) > np.mean(r[0]) + 1e-4: r = n
            else: step = step ** .5
        done.append(r)
    now, _, w, h = max(done, key=lambda r: np.mean(r[0]))
    if np.mean(now) < np.mean(base[0]) + .003: now, _, w, h = base      # 改善不明顯就不動形狀
    return round(w, 4), round(h, 4), [round(s, 4) for s in now]
