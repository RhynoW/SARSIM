"""表面格數的比較：python -X utf8 grid.py（需要 GPU 與 simulator/models/ 內的四個艦級，約 3 分鐘）

四艘船各取目前採用的那張照片，產生一次高斯點，再以不同格數與取樣次數轉成表面。
每個表面各自找出最吻合的拍攝角度，以 384 像素的輪廓計算 IoU；thin 為照片輪廓中細構造（寬度不到約 7 像素）被模型蓋到的比例。
這只比較同一張輸入照片的輪廓，不代表三維尺寸的精度。"""
import json, sys, tempfile
from pathlib import Path
import numpy as np, torch
from PIL import Image
from scipy import ndimage
H = Path(__file__).resolve().parent; sys.path.insert(0, str(H.parents[1] / "simulator"))
import agree as A, build_model as B
MODELS, SHIPS, SETTINGS, SIDE = H.parents[1] / "simulator/models", ("055", "903", "075", "908"), ((256, 12), (384, 12), (384, 30)), 384


@torch.no_grad()
def compare(v, f, image):
    P = A.points(B.sampled(v, f)); q = A.fit(P, torch.tensor(A.mask_of(image), dtype=torch.float32, device=P.device))[1]; P = A.points(B.sampled(v, f, 600000), 600000); m = torch.tensor(A.mask_of(image, SIDE), dtype=torch.float32, device=P.device)
    draw = lambda q: A.silhouettes(P, q[None], SIDE)[0]; score = lambda o: float((o * m).sum() / torch.maximum(o, m).sum()); best = score(draw(q)); g = torch.Generator().manual_seed(0); step = torch.tensor([3., 3, 2, .1], device=P.device)
    for r in range(240):
        c = q + torch.randn(4, generator=g).to(P.device) * step * .985 ** r; c[3] = c[3].clamp(0, 1.2); s = score(draw(c))
        if s > best: best, q = s, c
    o, m = draw(q).cpu().numpy() > 0, m.cpu().numpy() > 0; thin = m & ~ndimage.binary_opening(m, np.ones((7, 7))); return dict(iou=round(best, 4), thin=round(float((o & thin).sum() / max(1, thin.sum())), 3), triangles=len(f))


if __name__ == "__main__":
    found = {}
    for p in sorted(MODELS.glob("*/meta.json")):
        m = json.loads(p.read_text(encoding="utf8"))
        if m.get("fleet") in SHIPS and not m.get("source") and m["state"] == "ready": found[m["fleet"]] = p.parent / f"photo_in_{m['chosen']:02}.png"
    out = Path(tempfile.mkdtemp()); R = {f"{g}/{n}": {} for g, n in SETTINGS}
    for k, a in B.gaussians([found[s] for s in SHIPS], out):
        for g, n in SETTINGS: B.SAMPLES = n; v, f, _ = B.surface(*a, grid=g); R[f"{g}/{n}"][SHIPS[k]] = compare(B.align(v), f, Image.open(out / f"photo_{k:02}.png"))
    S = {k: dict(iou=round(float(np.mean([x["iou"] for x in v.values()])), 4), thin=round(float(np.mean([x["thin"] for x in v.values()])), 3)) for k, v in R.items()}
    (H / "grid.json").write_text(json.dumps(dict(mean=S, ships=R), indent=1), encoding="utf8"); print(json.dumps(S, indent=1))
