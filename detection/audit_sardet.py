"""稽核 SARDet-100K 船舶標註：python audit_sardet.py boxes|images|sheets。
檔名已重編，由 mapping.json 還原原始檔名，據此判定來源與所屬場景。"""
import hashlib, json, re, sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
H = Path(__file__).resolve().parent; D = H / "external/sardet/data/SARDet_100K"; O = H / "external/sardet/audit"

NAMES = {"1AIR": "AIR-SARShip-1", "2AIR": "AIR-SARShip-2", "3HRSID": "HRSID", "4MSAR": "MSAR", "5SADD": "SADD", "6SAR": "SAR-AIRcraft", "8SSDD": "SSDD", "9OGSOD": "OGSOD", "10SIVED": "SIVED"}

def origin(o):
    """原始檔名 → (來源, 場景)。無法判定場景時為 None。"""
    if m := re.match(r"7Shipdataset_(Sen|Gao)_ship_\w\w_0(20\d{6})", o): return f"ShipDataset {'Sentinel-1' if m[1] == 'Sen' else '高分三號'}", m[1] + m[2]
    if o.startswith("7Ship"): return "ShipDataset 未註明", None
    if m := re.match(r"3HRSID_(P\d+)", o): return "HRSID", m[1]
    if m := re.match(r"1AIR_SARShip_1_(\d+)__", o): return "AIR-SARShip-1", m[1]
    return NAMES[re.match(r"\d+[A-Za-z]+", o)[0]], None

def load():
    old = {v: k for k, v in json.load(open(D / "mapping.json")).items()}; out = []
    for split, p in (("train", "Annotations/train.json"), ("val", "Annotations/val.json"), ("test", "test.json")):
        j = json.load(open(D / p)); b = defaultdict(list)
        for a in j["annotations"]: b[a["image_id"]].append((a["category_id"], *a["bbox"]))
        for i in j["images"]:
            o = old[i["file_name"]]; g, sc = origin(o)
            out.append(dict(split=split, file=i["file_name"], orig=o, w=i["width"], h=i["height"], g=g, scene=sc, all=b[i["id"]], ship=np.array([x[1:] for x in b[i["id"]] if x[0] == 0], float).reshape(-1, 4)))
    return out

def iou(b):
    x1, y1, x2, y2 = b[:, 0], b[:, 1], b[:, 0] + b[:, 2], b[:, 1] + b[:, 3]
    i = np.clip(np.minimum(x2[:, None], x2) - np.maximum(x1[:, None], x1), 0, None) * np.clip(np.minimum(y2[:, None], y2) - np.maximum(y1[:, None], y1), 0, None)
    a = b[:, 2] * b[:, 3]; return i / np.maximum(a[:, None] + a - i, 1e-9)

def boxes(R):
    for sp in ("train", "val", "test"):
        q = [r for r in R if r["split"] == sp]; print(sp, "影像", len(q), "含船", sum(len(r["ship"]) > 0 for r in q), "船框", sum(len(r["ship"]) for r in q), "無任何標註", sum(not r["all"] for r in q), "同圖混類", sum(len(r["ship"]) > 0 and len(r["all"]) > len(r["ship"]) for r in q))
    print("來源 | 含船影像 | 船框 | 每圖中位/最多 | 長邊像素 P5/中位/P95 | 面積佔比中位 | 越界 | ≤0 | 短邊<4 | IoU>0.9 重複對 | 貼滿邊")
    for g in sorted({r["g"] for r in R}):
        q = [r for r in R if r["g"] == g and len(r["ship"])]
        if not q: continue
        b = np.concatenate([r["ship"] for r in q]); wh = np.concatenate([[(r["w"], r["h"])] * len(r["ship"]) for r in q]); n = [len(r["ship"]) for r in q]
        L = b[:, 2:].max(1); dup = sum(int((np.triu(iou(r["ship"]), 1) > .9).sum()) for r in q if len(r["ship"]) > 1)
        out = (b[:, :2] < -1).any(1) | (b[:, :2] + b[:, 2:] > wh + 1).any(1)
        print(g, len(q), len(b), f"{np.median(n):.0f}/{max(n)}", "/".join(f"{v:.0f}" for v in np.percentile(L, (5, 50, 95))), f"{np.median(b[:, 2] * b[:, 3] / wh.prod(1)):.2%}", out.sum(), (b[:, 2:] <= 0).any(1).sum(), (b[:, 2:].min(1) < 4).sum(), dup, ((b[:, 2:] >= wh * .98).all(1)).sum(), sep=" | ")

    print("場景洩漏：來源 | 場景數 | 驗證＋測試影像中，同場景也在訓練集的比例")
    for g in sorted({r["g"] for r in R if r["scene"]}):
        q = [r for r in R if r["g"] == g]; t = {r["scene"] for r in q if r["split"] == "train"}; e = [r["scene"] in t for r in q if r["split"] != "train"]
        print(g, len({r["scene"] for r in q}), f"{np.mean(e):.1%}（{sum(e)}/{len(e)}）", sep=" | ")

def check(r):
    import cv2
    f = D / "JPEGImages" / r["split"] / r["file"]
    a = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_GRAYSCALE) if f.exists() else None
    if a is None: return dict(bad="讀不到")
    d = cv2.resize(a, (17, 16), interpolation=cv2.INTER_AREA).astype(int); ph = np.packbits(d[:, 1:] > d[:, :-1]).tobytes().hex()
    c = []; f32 = a.astype(np.float32); full = np.zeros(a.shape, bool)
    for x, y, w, h in r["ship"].astype(int): full[max(y, 0):y + h, max(x, 0):x + w] = True
    for x, y, w, h in r["ship"].astype(int):
        x, y = max(x, 0), max(y, 0); m = max(4, max(w, h) // 2); ys, xs = slice(max(y - m, 0), y + h + m), slice(max(x - m, 0), x + w + m); ring = f32[ys, xs][~full[ys, xs]]; ins = f32[y:y + h, x:x + w]
        c.append(float(np.percentile(ins, 90) - np.median(ring)) if ring.size > 20 and ins.size else np.nan)
    return dict(bad=None if a.shape == (r["h"], r["w"]) else "尺寸不符", md5=hashlib.md5(a.tobytes()).hexdigest(), ph=ph, sd=float(a.std()), c=c)

def images(R):
    R = [r for r in R if len(r["ship"])]
    with ProcessPoolExecutor(8) as e: C = list(e.map(check, R, chunksize=200))
    print("讀取問題", Counter(c["bad"] for c in C if c["bad"])); V = [(r, c) for r, c in zip(R, C) if c.get("md5")]
    for key, name in (("md5", "像素完全相同"), ("ph", "縮圖雜湊相同（近似重複）")):
        k = defaultdict(list)
        for r, c in V: k[c[key]].append(r)
        m = [v for v in k.values() if len(v) > 1]; x = [v for v in m if len({r["split"] for r in v}) > 1]
        print(name, "組", len(m), "影像", sum(map(len, m)), "| 跨資料切分", len(x), "組", "| 同圖不同框", sum(len({r["ship"].tobytes() for r in v}) > 1 for v in m) if key == "md5" else "")
    print("來源 | 框亮度對比中位（灰階）| 對比<10 的比例 | 無法計算")
    for g in sorted({r["g"] for r, _ in V}):
        z = np.array([v for r, c in V if r["g"] == g for v in c["c"]]); y = z[~np.isnan(z)]; print(g, f"{np.median(y):.0f}", f"{(y < 10).mean():.1%}", int(np.isnan(z).sum()), sep=" | ")
    json.dump({f"{r['split']}/{r['file']}": c["c"] for r, c in V}, open(O / "contrast.json", "w"))

def sheets(R, n=20):
    """每種來源固定亂數抽 n 張；綠框為船舶標註。隨機抽樣，不挑圖。"""
    import cv2
    rng = np.random.default_rng(20261224); pick = {}
    for g in sorted({r["g"] for r in R}):
        q = [r for r in R if r["g"] == g and len(r["ship"])]
        if len(q) < 20: continue
        pick[g] = [q[i] for i in rng.choice(len(q), min(n, len(q)), replace=False)]; T = []
        for k, r in enumerate(pick[g]):
            a = cv2.imdecode(np.fromfile(D / "JPEGImages" / r["split"] / r["file"], np.uint8), 1); s = 400 / max(a.shape[:2]); a = cv2.resize(a, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_NEAREST)
            t = np.full((400, 400, 3), 60, np.uint8); t[:a.shape[0], :a.shape[1]] = a
            for x, y, w, h in r["ship"] * s: cv2.rectangle(t, (int(x), int(y)), (int(x + w), int(y + h)), (0, 255, 0), 1)
            cv2.putText(t, str(k + 1), (6, 28), 0, .9, (0, 200, 255), 2); T.append(cv2.copyMakeBorder(t, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=(255, 255, 255)))
        T += [np.zeros_like(T[0])] * (-len(T) % 5); cv2.imwrite(str(O / f"sheet_{len(pick)}.jpg"), np.vstack([np.hstack(T[i:i + 5]) for i in range(0, len(T), 5)]))
    json.dump({g: [f"{r['split']}/{r['file']}" for r in v] for g, v in pick.items()}, open(O / "samples.json", "w"), indent=1)

if __name__ == "__main__":
    O.mkdir(parents=True, exist_ok=True); R = load(); globals()[sys.argv[1]](R)
