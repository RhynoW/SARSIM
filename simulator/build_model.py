"""照片 → 三維表面：python build_model.py <輸出資料夾> <照片> [<照片> …]

由網站以獨立程序呼叫，結束時釋放全部 GPU 記憶體。每行輸出一個 JSON 進度。
TripoSplat 一次只收一張照片，因此每張各建一個模型，再選與全部照片最吻合者（見 main）。
輸出 mesh_XX.npz（頂點、三角形、顏色；z 向上，長軸沿 x，最長邊為 1）與 photo_XX.png（去背結果）。"""
import json, os, sys, time
from pathlib import Path
import numpy as np
H = Path(__file__).resolve().parent; X = H / "external"; CK = X / "ckpts"
WEIGHTS = {k: CK / v for k, v in dict(ckpt_path="diffusion_models/triposplat_fp16.safetensors", decoder_path="vae/triposplat_vae_decoder_fp16.safetensors", dinov3_path="clip_vision/dino_v3_vit_h.safetensors", flux2_vae_encoder_path="vae/flux2-vae.safetensors", rmbg_path="background_removal/birefnet.safetensors").items()}
GRID = 256        # 最長邊的格數：小於長度約 0.5% 的構造（細桅杆、欄杆）會消失
STEPS, GUIDE, SHIFT = 20, 3.0, 3.0


def installed(): return (X / "triposplat/triposplat.py").exists() and all(p.exists() for p in WEIGHTS.values())


def say(text, done): print(json.dumps(dict(text=text, done=round(done, 3)), ensure_ascii=False), flush=True)


def cutout(image, rmbg, side=1024):
    """自動去背：只留主要目標（其他船隻、浮水印、碎浪等分離的區塊去除），置中於黑底正方形。回傳 (影像, 被去除區塊占比)。"""
    from PIL import Image, ImageFilter
    from scipy import ndimage
    im = image
    if not (im.mode == "RGBA" and np.asarray(im.getchannel(3)).min() < 255): im = rmbg.remove_background(im.convert("RGB"))
    a = np.asarray(im.getchannel(3)).copy(); solid = a > 127; lab, n = ndimage.label(solid)
    if not n: raise ValueError("找不到明顯的目標，請換一張背景較單純的照片")
    size = np.bincount(lab.ravel()); size[0] = 0; k = size.argmax(); rest = 1 - size[k] / size.sum()
    near = ndimage.binary_dilation(lab == k, iterations=max(2, round(max(a.shape) / 400))); a[~near] = 0      # 保留緊鄰的半透明邊緣
    im.putalpha(Image.fromarray(a).filter(ImageFilter.MinFilter(3))); y, x = np.nonzero(lab == k); cx, cy = (x.min() + x.max()) / 2, (y.min() + y.max()) / 2; h = max(np.ptp(x), np.ptp(y)) / 2 * 1.2
    im = im.crop([int(cx - h), int(cy - h), int(cx + h), int(cy + h)]).resize((side, side), Image.LANCZOS); bg = Image.new("RGB", (side, side)); bg.paste(im, mask=im.getchannel(3)); return bg, float(rest)


def surface(xyz, scale, rot, alpha, rgb, grid=GRID, seed=0):
    """高斯點雲 → 封閉三角網格。光線追蹤需要明確的表面；高斯點本身沒有。"""
    import trimesh
    from scipy import ndimage
    from scipy.spatial import cKDTree
    from skimage.measure import marching_cubes
    keep = alpha > .25; xyz, scale, rot, alpha, rgb = (a[keep] for a in (xyz, scale, rot, alpha, rgb))
    lo, hi = np.percentile(xyz, .05, axis=0), np.percentile(xyz, 99.95, axis=0); h = (hi - lo).max() / grid; pad = 6; n = np.ceil((hi - lo) / h).astype(int) + 2 * pad; rng = np.random.default_rng(seed); D = np.zeros(n, "float32")
    q = rot / np.linalg.norm(rot, axis=1, keepdims=True); w, x, y, z = q.T; R = np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y), 2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x), 2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], 1).reshape(-1, 3, 3)
    for _ in range(12):      # 以取樣點代表每個高斯的範圍
        p = xyz + np.einsum("nij,nj->ni", R, rng.normal(0, .7, xyz.shape) * np.minimum(scale, 4 * h)); i = np.floor((p - lo) / h).astype(int) + pad; ok = ((i >= 0) & (i < n)).all(1); np.add.at(D, tuple(i[ok].T), alpha[ok])
    D = ndimage.gaussian_filter(D, .8); solid = D > .35 * np.median(D[D > .2]) if (D > .2).any() else D > 0
    r = 3; big = np.pad(solid, r); solid = ndimage.binary_erosion(ndimage.binary_dilation(big, iterations=r), iterations=r)[r:-r, r:-r, r:-r]; solid = ndimage.binary_fill_holes(solid)   # 補小縫並填實內部
    lab, m = ndimage.label(solid)
    if not m: raise ValueError("照片中沒有可用的立體形狀")
    size = np.bincount(lab.ravel()); size[0] = 0; solid = np.isin(lab, np.flatnonzero(size > .005 * size.max()))
    v, f, _, _ = marching_cubes(np.pad(ndimage.gaussian_filter(solid.astype("float32"), .7), 1), .5); v = (v - 1 - pad + .5) * h + lo; M = trimesh.Trimesh(v, f[:, ::-1], process=True)
    trimesh.smoothing.filter_taubin(M, iterations=12)
    if M.volume < 0: M.invert()
    _, j = cKDTree(xyz).query(M.vertices); return np.asarray(M.vertices), np.asarray(M.faces), rgb[j]


def align(v):
    """水平面內轉到長軸沿 x、置中、底部為 z=0、最長邊為 1。船頭朝向無法自動判斷，由使用者在畫面上翻轉。"""
    import cv2
    (_, _), (a, b), t = cv2.minAreaRect(v[:, :2].astype("float32")); t = np.radians(t if a >= b else t + 90)
    if max(a, b) / max(min(a, b), 1e-9) < 1.15: t = 0.
    c, s = np.cos(-t), np.sin(-t); v = v @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]]); lo, hi = v.min(0), v.max(0); return (v - [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]]) / (hi - lo).max()


def gaussians(photos, out, seed=42):
    """逐張產生（高斯點, 去背影像）。模型只載入一次。"""
    import torch
    from PIL import Image
    sys.path.insert(0, str(X / "triposplat")); import triposplat as T
    say("載入模型", .02); P = T.TripoSplatPipeline(**{k: str(v) for k, v in WEIGHTS.items()}, device="cuda"); n = len(photos); Q = []
    for k, p in enumerate(photos):
        say(f"自動去背 {k + 1}/{n}", .08 + .07 * k / n); q, _ = cutout(Image.open(p), P.rmbg); q.save(out / f"photo_{k:02}.png"); Q.append(q)
    for k, q in enumerate(Q):
        at = lambda f: .15 + .6 * (k + f) / n; g = torch.Generator(device="cuda").manual_seed(seed); C = P.encode_image(q, generator=g)
        z = P.sample_latent(C, steps=STEPS, guidance_scale=GUIDE, shift=SHIFT, generator=g, callback=lambda i, m: say(f"依照片 {k + 1}/{n} 建立立體形狀", at(i / m))); G = P.decode_latent(z["latent"], num_gaussians=262144)
        rgb = np.clip(G._features_dc.detach().float().cpu().numpy().reshape(-1, 3) * .28209479 + .5, 0, 1); yield tuple(a.detach().float().cpu().numpy().reshape(len(rgb), -1) for a in (G.get_xyz, G.get_scaling, G._rotation + G.rots_bias[None])) + (G.get_opacity.detach().float().cpu().numpy().reshape(-1), rgb), q


def main():
    """每張照片各建一個模型，以輪廓和全部照片比對，選最吻合者。
    不把多張照片直接合併：TripoSplat 的物體朝向跟著照片走，合併會讓不同朝向互相抵消（實測誤差反而變大）。"""
    from agree import mask_of, proportions, score
    out = Path(sys.argv[1]); photos = [Path(p) for p in sys.argv[2:]]; t = time.time()
    if not photos: sys.exit(__doc__)
    A = list(gaussians(photos, out)); masks = [mask_of(q) for _, q in A]; R = []; S = [score(a[0][a[3] > .3], masks) for a, _ in A]; best = int(np.argmax([np.mean(s) for s in S]))
    for k, (a, _) in enumerate(A):
        say(f"建立表面 {k + 1}/{len(A)}", .75 + .24 * k / len(A)); v, f, c = surface(*a); v = align(v); s = S[k]
        if k == best: w, h, s = proportions(v, masks); v = v * [1, w, h]      # 只修正選中的模型（約 15 秒）
        v /= np.ptp(v, axis=0).max()
        np.savez_compressed(out / f"mesh_{k:02}.npz", v=v.astype("float32"), f=f.astype("int32"), c=(c * 255).astype("uint8")); R.append(dict(photo=k, match=s, mean=round(float(np.mean(s)), 4), triangles=len(f), extent=[round(float(x), 4) for x in np.ptp(v, axis=0)]))
    print(json.dumps(dict(text="完成", done=1, seconds=round(time.time() - t), candidates=R, chosen=best), ensure_ascii=False), flush=True)


if __name__ == "__main__": main()
