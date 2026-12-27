"""照片 → 三維表面：python build_model.py <輸出資料夾> [--bow=left,right,…] [--wide=寬/長] [--symmetric=1] [--prefer=k] [--seed=n] <照片> [<照片> …]

由網站以獨立程序呼叫，結束時釋放全部 GPU 記憶體。每行輸出一個 JSON 進度。
TripoSplat 一次只收一張照片，因此每張各建一個模型，再選選擇分數最高者（輪廓吻合度扣掉拉伸，見 main）。
--bow 標明每張照片的船頭在哪一側（left、right、near、far），模型就會自動轉成船頭朝 +x；不確定的留空（left,,right），改用其他已標明的照片判斷。
--wide 是已知的寬長比。只有側面照片時，輪廓看不出寬度，形狀錯誤的模型也會很吻合；因此需要大幅拉伸才符合實際寬度的模型會被扣分。
--symmetric 表示目標左右對稱（一般艦船是，航艦與兩棲攻擊艦不是），須與 --bow 併用，見 mirror。
--prefer 是人工檢視後指定採用的照片（從 0 起算）：側面照片多時，輪廓分數分辨不出甲板形狀對錯。
--seed 是亂數起點：同一組照片換一個數字，會得到不同的結果。
某張照片建不出表面時略過，只要還有一張成功就繼續；該張仍用來比對輪廓。
輸出的候選資料：fit 為比例修正前對全部照片的平均吻合度，rank = fit − 0.12×|ln stretch| 是選擇依據（最高者勝出，不一定是 fit 最高者），mean 為修正後的平均，correct 為修正的寬、高倍率（只修正被選中的模型）。
輸出 mesh_XX.npz（頂點、三角形、顏色；z 向上，長軸沿 x，最長邊為 1）與 photo_XX.png（去背結果）。"""
import json, os, sys, time
from pathlib import Path
import numpy as np
H = Path(__file__).resolve().parent; X = H / "external"; CK = X / "ckpts"
WEIGHTS = {k: CK / v for k, v in dict(ckpt_path="diffusion_models/triposplat_fp16.safetensors", decoder_path="vae/triposplat_vae_decoder_fp16.safetensors", dinov3_path="clip_vision/dino_v3_vit_h.safetensors", flux2_vae_encoder_path="vae/flux2-vae.safetensors", rmbg_path="background_removal/birefnet.safetensors").items()}
GRID = 384        # 最長邊的格數。4 艘船實測：由 256 提高到 384，輪廓 IoU 平均由 0.862 升到 0.884；細桅杆、欄杆沒有改善，仍會消失（experiments/simulator/grid.json）
SAMPLES = 12      # 每個高斯的取樣次數；提高到 30 沒有幫助
STEPS, GUIDE, SHIFT = 20, 3.0, 3.0
TRIES = {1: 4, 2: 3}      # 照片少時，每張以不同亂數多試幾次，取最好的一次
STRETCH = .12      # 拉伸 e 倍扣 0.12 的吻合度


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
    for _ in range(SAMPLES):      # 以取樣點代表每個高斯的範圍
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


def mirror(v, f, c, side):
    """左右對稱的艦船：照片只拍到一側，另一側是猜的。沿中線切開，保留拍到的一側並鏡射。
    v 須船頭朝 +x；side：拍到右舷為 -1、左舷為 +1。中線由船頭、船尾的中點決定，不受中段假凸塊影響。"""
    import trimesh
    from scipy.spatial import cKDTree
    x, L = v[:, 0], np.ptp(v[:, 0]); mid = lambda m: (v[m].min(0) + v[m].max(0)) / 2; a, b = mid(x < x.min() + .03 * L), mid(x > x.max() - .03 * L); t = -np.arctan2(b[1] - a[1], b[0] - a[0])
    if abs(t) > np.radians(12): return v, f, c                       # 歪得太多，中線不可信
    k, s = np.cos(t), np.sin(t); w = (v - [*a[:2], 0]) @ np.array([[k, s, 0], [-s, k, 0], [0, 0, 1]])
    h = trimesh.intersections.slice_mesh_plane(trimesh.Trimesh(w, f, process=False), [0, side, 0], [0, 0, 0]); n = len(h.vertices)
    if n < 10: return v, f, c
    V = np.concatenate([h.vertices, h.vertices * [1, -1, 1]]); F = np.concatenate([h.faces, h.faces[:, ::-1] + n]); _, j = cKDTree(w).query(h.vertices); return V, F, np.concatenate([c[j], c[j]])


def sampled(v, f, n=60000):
    import trimesh
    return trimesh.sample.sample_surface(trimesh.Trimesh(v, f, process=False), n, seed=0)[0]


def gaussians(photos, out, seed=42, prefer=None):
    """逐張產生（照片編號, 高斯點）；先存好全部去背影像。模型只載入一次。"""
    import torch
    from PIL import Image
    sys.path.insert(0, str(X / "triposplat")); import triposplat as T
    say("載入模型", .02); P = T.TripoSplatPipeline(**{k: str(v) for k, v in WEIGHTS.items()}, device="cuda"); n = len(photos); Q = []
    for k, p in enumerate(photos):
        say(f"自動去背 {k + 1}/{n}", .08 + .07 * k / n)
        try: q, _ = cutout(Image.open(p), P.rmbg)
        except ValueError as e: raise ValueError(f"照片 {k + 1}：{e}") from None
        q.save(out / f"photo_{k:02}.png"); Q.append(q)
    tries = [4 if k == prefer else TRIES.get(n, 1) for k in range(n)]; todo = [(k, j) for k in range(n) for j in range(tries[k])]
    for i, (k, j) in enumerate(todo):
        at = lambda f: .15 + .6 * (i + f) / len(todo); q = Q[k]; g = torch.Generator(device="cuda").manual_seed(seed + j); C = P.encode_image(q, generator=g)
        z = P.sample_latent(C, steps=STEPS, guidance_scale=GUIDE, shift=SHIFT, generator=g, callback=lambda s, m: say(f"依照片 {k + 1}/{n} 建立立體形狀" + (f"（第 {j + 1}/{tries[k]} 次）" if tries[k] > 1 else ""), at(s / m))); G = P.decode_latent(z["latent"], num_gaussians=262144)
        rgb = np.clip(G._features_dc.detach().float().cpu().numpy().reshape(-1, 3) * .28209479 + .5, 0, 1); yield k, tuple(a.detach().float().cpu().numpy().reshape(len(rgb), -1) for a in (G.get_xyz, G.get_scaling, G._rotation + G.rots_bias[None])) + (G.get_opacity.detach().float().cpu().numpy().reshape(-1), rgb)


def main():
    """每張照片各建一個模型，以輪廓和全部照片比對，並扣掉符合已知寬度所需的拉伸，選分數最高者。
    不把多張照片直接合併：TripoSplat 的物體朝向跟著照片走，合併會讓不同朝向互相抵消（實測誤差反而變大）。"""
    from agree import BOWS, bow_forward, mask_of, proportions, score
    out = Path(sys.argv[1]); rest = sys.argv[2:]; opt = dict(rest.pop(0)[2:].split("=", 1) for _ in range(sum(a.startswith("--") for a in rest))); bows = opt["bow"].split(",") if opt.get("bow") else []; wide = float(opt.get("wide") or 0); prefer = int(opt["prefer"]) if opt.get("prefer") else None; photos = [Path(p) for p in rest]; t = time.time()
    if not photos or bows and (len(bows) != len(photos) or set(bows) - {*BOWS, ""}) or prefer is not None and not 0 <= prefer < len(photos): sys.exit(__doc__)
    from PIL import Image
    known = [k for k, b in enumerate(bows) if b]; A = list(gaussians(photos, out, seed=int(opt.get("seed") or 42), prefer=prefer)); masks = [mask_of(Image.open(out / f"photo_{k:02}.png")) for k in range(len(photos))]; best_of, R = {}, []
    for i, (k, a) in enumerate(A):
        say(f"建立表面並比對照片 {i + 1}/{len(A)}", .75 + .2 * i / len(A))
        try: v, f, c = surface(*a)
        except ValueError: continue
        v = align(v); j = k if k in known else known[0] if known else None
        if j is not None and not bow_forward(sampled(v, f), masks[j], bows[j]): v = v * [-1, -1, 1]
        if opt.get("symmetric") and bows and bows[k] in ("left", "right"): v, f, c = mirror(v, f, c, -1 if bows[k] == "right" else 1)      # 船頭在右：看到的是右舷
        r = wide * np.ptp(v[:, 0]) / np.ptp(v[:, 1]) if wide else 1.      # r < 1：斜拍使船長被低估，寬與高同比偏大；r > 1：側拍看不出寬度，高不受影響
        v = v * [1, r, min(r, 1.)]; x = abs(np.log(r)); s = score(sampled(v, f), masks); q = float(np.mean(s) - STRETCH * x)
        if k not in best_of or q > best_of[k][0]: best_of[k] = q, x, s, (v, f, c)
    if not best_of: raise ValueError("照片中沒有可用的立體形狀，請換用目標完整、背景單純的照片")
    done = sorted(best_of); rank, X, S, M = zip(*(best_of[k] for k in done)); best = done.index(prefer) if prefer in done else int(np.argmax(rank)); fits = [float(np.mean(s)) for s in S]; say("修正比例", .95)
    for k, (v, f, c) in enumerate(M):
        s, w, h = S[k], 1., 1.
        if k == best: w, h, s = proportions(sampled(v, f), masks, fixed_width=wide > 0); v = v * [1, w, h]      # 只修正選中的模型（約 15 秒）
        v = v / np.ptp(v, axis=0).max()
        np.savez_compressed(out / f"mesh_{done[k]:02}.npz", v=v.astype("float32"), f=f.astype("int32"), c=(c * 255).astype("uint8")); R.append(dict(photo=done[k], match=s, mean=round(float(np.mean(s)), 4), fit=round(fits[k], 4), stretch=round(float(np.exp(X[k])), 2), rank=round(rank[k], 4), correct=[w, h], triangles=len(f), extent=[round(float(x), 4) for x in np.ptp(v, axis=0)]))
    print(json.dumps(dict(text="完成", done=1, seconds=round(time.time() - t), candidates=R, chosen=done[best]), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    try: main()
    except ValueError as e: sys.exit(str(e))
