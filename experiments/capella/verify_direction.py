"""只用影像內容檢查 Capella 目錄的雷達方向：python verify_direction.py <快取資料夾> [ICEYE 景數] [對照景數]（需要網路）

1. 取場景中央約 3 公里（2 公尺像素），計算亮點周圍的明暗分布，只留下不對稱的部分 A(v) = C(v) − C(−v)。
2. 以 ICEYE 影像學出樣板：其影像由供應商註明陰影朝下，方向與 Capella 目錄無關。把每景的 A 轉到「上方＝雷達側」後平均。
3. 對一景試 72 個方位，取與樣板最相符者。ICEYE 以 5 折交叉驗證；樣板固定後才套用到 Capella。
   對照組是由軌道算出方向的場景（隨機抽樣，種子固定），檢查組是改用產品標示方位角的 57 景。
strength：四個象限各自估計的一致性（0–1）；0.9 以上才列入統計。結果寫入 verify_direction.json。

曾試過直接假設「暗區在亮點的遠側」：對孤立目標正確，但在 ICEYE 實景上多半反向，因此不用。"""
import gzip, json, random, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import cv2, numpy as np, rasterio
from rasterio.enums import Resampling
from rasterio.windows import Window
H = Path(__file__).resolve().parent; sys.path.insert(0, str(H.parents[1] / "iceye_web"))
BUCKET, STEP, SIDE, CLEAR, N = "https://capella-open-data.s3.us-west-2.amazonaws.com/", 2.0, 1536, .9, 40
y, x = np.mgrid[-N:N + 1, -N:N + 1]; RING = (np.hypot(x, y) >= 2) & (np.hypot(x, y) <= N - 1)
gap = lambda a, b: abs((a - b + 180) % 360 - 180)


def uneven(image):
    """亮點（最亮 0.3%、3%）周圍平均對數亮度的不對稱部分。"""
    valid = image > 0
    if valid.mean() < .9: return None
    a = np.log(np.maximum(image.astype(float), 1)); a[~valid] = np.median(a[valid]); a = cv2.GaussianBlur(a, (0, 0), 1); a -= cv2.GaussianBlur(a, (0, 0), 50); a /= a.std(); F = np.fft.fft2(np.clip(a, -3, 3)); out = []
    for q in (99.7, 97):
        b = (a > np.percentile(a, q)).astype(float); c = np.fft.ifft2(np.conj(np.fft.fft2(b - b.mean())) * F).real / b.sum(); m = (c[y, x] - c[-y, -x]) * RING; out.append(m / (np.sqrt((m ** 2).sum()) + 1e-30))
    return np.array(out)


def turn(m, angle):
    """把圖順時針轉 angle 度。"""
    M = cv2.getRotationMatrix2D((N, N), -angle, 1); return np.array([cv2.warpAffine(k, M, (2 * N + 1,) * 2) for k in m])


def views(image): h = min(image.shape) // 2; return uneven(image), [m for m in (uneven(image[i:i + h, j:j + h]) for i in (0, h) for j in (0, h)) if m is not None]


def estimate(v, bank):
    whole, parts = v
    if len(parts) < 3: return None
    best = lambda m: 5 * int(np.argmax((bank * m).sum((1, 2, 3)))); whole = sum(parts) if whole is None else whole; e = np.radians([best(p) for p in parts])
    return best(whole), float(np.hypot(np.sin(e).mean(), np.cos(e).mean()))


def bank_of(maps): t = np.mean(maps, 0); return np.array([turn(t, k) for k in range(0, 360, 5)])      # 樣板的 0 度：遠離雷達方向朝上（北）


def cached(folder, name, read):
    f = folder / (name + ".npy")
    if not f.exists(): np.save(f, read().astype("uint16"))
    return np.load(f)


def read_capella(url):
    with rasterio.open("/vsicurl/" + url) as d:
        k = STEP / d.transform.a; n = min(SIDE, int(min(d.width, d.height) / k * .7)); s = n * k
        return d.read(1, window=Window((d.width - s) / 2, (d.height - s) / 2, s, s), out_shape=(n, n), resampling=Resampling.average)


def read_iceye(p):
    """列往下為遠離雷達；上下翻轉後「遠離雷達」朝上。左右視的鏡射不影響遠離方向。"""
    from imagery import Locator      # noqa: F401  由 viewer 建立
    from pyproj import Geod
    h, w = p.shape; lon, lat = p.locator.to_lonlat(np.array([h / 2, h / 2 + 100, h / 2]), np.array([w / 2, w / 2, w / 2 + 100])); g = Geod(ellps="WGS84"); dr, dc = (g.inv(lon[0], lat[0], lon[k], lat[k])[2] / 100 for k in (1, 2)); n = min(SIDE, int(min(h * dr, w * dc) / STEP * .7)); a, b = n * STEP / dr, n * STEP / dc
    with rasterio.open(p.path) as d: return d.read(1, window=Window((w - b) / 2, (h - a) / 2, b, a), out_shape=(n, n), resampling=Resampling.average)[::-1]


def report(rows):
    q = [r["gap"] for r in rows if r.get("strength", 0) >= CLEAR]
    return dict(scenes=len(rows), clear=len(q), within_45=sum(v <= 45 for v in q), over_135=sum(v >= 135 for v in q), median_gap=round(float(np.median(q)), 1) if q else None)


def main(folder, learn, count):
    from app import create_app
    folder.mkdir(parents=True, exist_ok=True); site = create_app().extensions["iceye"]; viewer = site["viewer"]
    ice = [s for s in site["catalog"].scenes.values() if s["id"].startswith("ICEYE") and "grd-cog" in s["assets"] and not s["id"].endswith("_SC")]; ice = random.Random(1).sample(ice, min(learn, len(ice)))
    scenes = json.loads(gzip.decompress((H.parents[1] / "iceye_web/capella.json.gz").read_bytes())); chosen = random.Random(0).sample([s for s in scenes if not s.get("stated") and abs(s["skew"]) < .1 and s["incidence"] >= 15], count) + [s for s in scenes if s.get("stated")]

    def load(s):
        try: return views(cached(folder, s["id"], (lambda: read_capella(BUCKET + s["files"]["GEO"])) if "files" in s else (lambda: read_iceye(viewer.product(s, "GRD")))))
        except Exception as e: print("略過", s["id"], str(e)[:120], flush=True)
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY=3, GDAL_HTTP_RETRY_DELAY=2), ThreadPoolExecutor(16) as pool: got = list(pool.map(load, ice + chosen))
    known = [(s, v) for s, v in zip(ice, got) if v and v[0] is not None]; rows = []
    for k in range(5):      # 交叉驗證：受測景不參與樣板；先各自隨機旋轉，避免方法偏好某個方向
        bank = bank_of([v[0] for i, (_, v) in enumerate(known) if i % 5 != k])
        for i, (s, v) in enumerate(known):
            if i % 5 != k: continue
            spin = 5 * random.Random(s["id"]).randrange(72); e = estimate((turn(v[0], spin), [turn(p, spin) for p in v[1]]), bank)
            rows.append(dict(id=s["id"], group="iceye", **({} if e is None else dict(image=e[0], strength=round(e[1], 3), gap=gap(e[0], spin)))))
    bank = bank_of([v[0] for _, v in known])
    for s, v in zip(chosen, got[len(ice):]):
        e = estimate(v, bank) if v else None
        rows.append(dict(id=s["id"], place=s["place"], group="stated" if s.get("stated") else "control", incidence=s["incidence"], away=s["away"], **({} if e is None else dict(image=e[0], strength=round(e[1], 3), gap=round(gap(e[0], s["away"]), 1)))))
    summary = {g: report([r for r in rows if r["group"] == g]) for g in ("iceye", "control", "stated")}
    (H / "verify_direction.json").write_text(json.dumps(dict(summary=summary, rows=rows), ensure_ascii=False, indent=1), encoding="utf8"); print(json.dumps(summary, indent=1))
    for r in rows:
        if r["group"] != "iceye" and r.get("strength", 0) >= CLEAR and (r["group"] == "stated" or r["gap"] > 45): print(*r.values())


if __name__ == "__main__": main(Path(sys.argv[1]), *(int(v) for v in (sys.argv[2:4] + ["150", "120"][len(sys.argv) - 2:])))
