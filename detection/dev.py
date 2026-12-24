"""開發集：python dev.py pick | fetch | run [圖檔資料夾]

開發集每個地點一景，固定種子抽樣，不含試標地點；抽中的地點之後不得放進測試集。"""
import csv, json, pickle, random, sys, time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
import cv2, numpy as np
from scipy import ndimage
from detect import H, Params, Scene, find, resources
CACHE, LIST = H / "cache", H / "dev_scenes.json"; MAXT = 6  # 每景最多幾塊


def pick():
    pilot = {t["group"] for t in json.loads((H.parent / "labeling/tasks.json").read_text(encoding="utf-8"))}; rng = random.Random("dev-1"); seen, out = set(), []
    R = [r for r in csv.DictReader((H.parent / "labeling/screening.csv").open(encoding="utf-8-sig")) if r["group"] not in pilot and r["mode"] != "scan" and r["ice_risk"] == "False" and float(r["offshore_km2"] or 0) >= 4]
    rng.shuffle(R); need = {"stripmap": 8, "spotlight": 16}
    for r in R:
        if need[r["mode"]] and r["group"] not in seen: need[r["mode"]] -= 1; seen.add(r["group"]); out.append({k: r[k] for k in ("scene", "group", "mode", "category", "place", "offshore_km2")})
    LIST.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"); print(len(out), "景"); [print(*r.values()) for r in out]


def fetch():
    S, v, o = resources(); CACHE.mkdir(exist_ok=True)
    def one(r):
        f = CACHE / f"{r['scene']}.pkl"; t = time.time(); have = pickle.loads(f.read_bytes())["tiles"] if f.exists() else {}
        s = Scene(S[r["scene"]], v, o); k = s.tiles(); n = len(k); k = sorted(random.Random(r["scene"]).sample(k, min(MAXT, n)))
        with ThreadPoolExecutor(3) as q: d = list(q.map(lambda a: have.get(a) or s.load(*a), k))
        P = s.product; tmp = f.with_suffix(".tmp")
        tmp.write_bytes(pickle.dumps(dict(tiles=dict(zip(k, d)), total=n, px=s.px, dist={a: s.distance(b[1], b[2], *b[0].shape) for a, b in zip(k, d)}, scale=P.scale, offset=P.offset, nodata=P.nodata))); tmp.replace(f)
        print(r["scene"][-26:], r["place"], f"{s.px:.2f} m，{len(k)}/{n} 塊（新讀 {sum(a not in have for a in k)}），海面位移 {s.lift(P.shape[0] / 2) * s.row_m:.0f} m，{time.time() - t:.0f} 秒", flush=True)
    with ThreadPoolExecutor(6) as pool: list(pool.map(one, json.loads(LIST.read_text(encoding="utf-8"))))


def old(power, valid, dist, px):
    """第一版試算的方法，加上相同的海陸遮罩，供比較。"""
    k = max(1, round(1 / px)); I = power; h, w = I.shape; g = max(1, round(32 / px / 4))
    small = cv2.resize(I, (w // g, h // g), interpolation=cv2.INTER_AREA); med = cv2.resize(cv2.medianBlur(np.clip(20 * np.log10(np.maximum(small, 1)), 0, 255).astype("uint8"), 101), (w, h)) / 2.
    m = ((10 * np.log10(np.maximum(I, 1)) - med > 10) & valid & (dist >= .3)).astype("uint8"); o = max(2, round(3 / px)); c = max(3, round(9 / px))
    m = cv2.morphologyEx(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((o, o), "uint8")), cv2.MORPH_CLOSE, np.ones((c, c), "uint8")); lab, n = ndimage.label(m, np.ones((3, 3))); area = np.bincount(lab.ravel())
    return [dict(x=(q[1].start + q[1].stop) / 2, y=(q[0].start + q[0].stop) / 2, length_m=max(q[0].stop - q[0].start, q[1].stop - q[1].start) * px) for i, q in enumerate(ndimage.find_objects(lab), 1) if area[i] * px * px >= 40]


def fake(power, valid, dist, px, avoid, contrast, rng, n=10):
    """植入理想化的船：橢圓船身、不均勻散射，平均亮度比附近海面中位數高 contrast dB。"""
    P = power.copy(); ok = np.argwhere(valid[::20, ::20] & (dist[::20, ::20] >= .4)) * 20; put = []; h, w = P.shape; core = 380 / px
    for y, x in ok[rng.permutation(len(ok))]:
        if len(put) >= n: break
        if not (core < y < h - core and core < x < w - core) or any(np.hypot(y - q[0], x - q[1]) * px < 400 for q in put + avoid): continue
        L = float(rng.choice([30, 50, 80, 120, 200])); a, b = L / 2 / px, max(L / 7, 8) / 2 / px; t = rng.uniform(0, np.pi); r = int(a + 2)
        yy, xx = np.mgrid[-r:r + 1, -r:r + 1]; u, v = xx * np.cos(t) + yy * np.sin(t), -xx * np.sin(t) + yy * np.cos(t); m = (u / a) ** 2 + (v / b) ** 2 <= 1
        tex = cv2.GaussianBlur(rng.normal(0, 1, m.shape).astype("float32"), (0, 0), max(.5, 3 / px)); tex = 10 ** (tex / max(tex.std(), 1e-6) * .5) * rng.exponential(1, m.shape); tex *= 1 / max(tex[m].mean(), 1e-9)
        s = (slice(y - r, y + r + 1), slice(x - r, x + r + 1)); near = P[max(0, y - 100):y + 100, max(0, x - 100):x + 100]; P[s] += np.where(m, tex * np.median(near[near > 0]) * 10 ** (contrast / 10), 0).astype("float32"); put.append((y, x, L))
    return P, put


def measure(f):
    p = Params(); cv2.setNumThreads(2)
    d = pickle.loads(f.read_bytes()); a, b, area, sec, chips, hit = [], [], 0, 0, [], []; rng = np.random.default_rng(7)
    for (ty, tx), (dn, y0, x0) in d["tiles"].items():
        valid = dn != (d["nodata"] or 0); P = np.square(dn.astype("float32") * d["scale"] + d["offset"]); D = d["dist"][ty, tx]; h, w = P.shape
        use = np.zeros_like(valid); use[ty - y0:ty - y0 + 2048, tx - x0:tx - x0 + 2048] = True; area += (use & valid & (D >= .3)).sum() * d["px"] ** 2 / 1e6; inside = lambda t: use[min(h - 1, max(0, int(t["y"]))), min(w - 1, max(0, int(t["x"])))]
        t = time.time(); q = [t_ for t_ in find(P, valid, D, d["px"], p) if inside(t_)]; sec += time.time() - t; a += q; b += [t_ for t_ in old(P, valid, D, d["px"]) if inside(t_)]
        for c in q: chips.append((c, crop(P, c, d["px"])))
        for contrast in (6, 9, 12, 16, 20):
            Q, put = fake(P, valid, D, d["px"], [(c["y"], c["x"]) for c in q], contrast, rng)
            got = find(Q, valid, D, d["px"], p)
            for y, x, L in put:
                near = [g for g in got if np.hypot(g["y"] - y, g["x"] - x) * d["px"] < max(15, L / 3)]; hit.append((contrast, L, bool(near), near[0]["length_m"] / L if near else np.nan))
    return f.stem, a, b, area, sec, chips, hit, d["px"], len(d["tiles"])


def run():
    """新舊方法的候選密度、植入目標的偵測率，以及候選截圖。"""
    rows = {r["scene"]: r for r in json.loads(LIST.read_text(encoding="utf-8"))}; out = Path(sys.argv[2]) if len(sys.argv) > 2 else None; p = Params()
    with ProcessPoolExecutor(6) as pool: R = list(pool.map(measure, [CACHE / f"{k}.pkl" for k in rows if (CACHE / f"{k}.pkl").exists()]))
    print("場景｜地點｜km²｜舊≥15m｜新（全部）｜未標記｜未標記≥50m｜每100km²｜秒/塊"); rep = []
    for k, a, b, area, sec, *_, n in R:
        good = [t for t in a if not t["flag"]]; big = sum(t["length_m"] >= 50 for t in good); print(k[-26:], rows[k]["place"], f"{area:.1f}", sum(t["length_m"] >= 15 for t in b), len(a), len(good), big, f"{big / max(area, .1) * 100:.0f}", f"{sec / n:.1f}", sep="｜"); rep.append(dict(scene=k, km2=round(area, 1), old=int(sum(t["length_m"] >= 15 for t in b)), new=len(a), unflagged=len(good), new50=int(big)))
    hits = [h for r in R for h in r[6]]; print("植入目標偵測率（列：平均對比 dB；欄：長度 m）"); Ls = sorted({h[1] for h in hits}); print("      ", *(f"{int(L):>5}" for L in Ls)); table = {}
    for c in sorted({h[0] for h in hits}):
        v = {int(L): [h for h in hits if h[0] == c and h[1] == L] for L in Ls}; table[c] = {L: [round(float(np.mean([h[2] for h in q])), 3), len(q)] for L, q in v.items() if q}; print(f"{c:>4} dB", *(f"{table[c][L][0]:5.2f}" if L in table[c] else "    -" for L in v))
    ratio = [h[3] for h in hits if h[2] and h[0] >= 12]; print(f"亮區長度／植入長度：中位 {np.median(ratio):.2f}，10–90 百分位 {np.percentile(ratio, 10):.2f}–{np.percentile(ratio, 90):.2f}（{len(ratio)} 個）")
    (H / "dev_results.json").write_text(json.dumps(dict(params=p.__dict__, scenes=rep, injected=table, length_ratio=[round(float(np.percentile(ratio, q)), 2) for q in (10, 50, 90)]), ensure_ascii=False, indent=1), encoding="utf-8")
    if out:
        rng = random.Random(3)
        for mode in ("stripmap", "spotlight"):
            C = [(k, c, im) for k, *_, chips, _, _, _ in R for c, im in rng.sample(chips, min(6, len(chips))) if rows[k]["mode"] == mode][:70]; W = []
            for k, c, im in C: im = im.copy(); cv2.putText(im, f"{k.split('_')[3][-6:]} {c['length_m']:.0f}m {c['contrast_db']:.0f}dB z{c['z']:.0f} {c['flag'] or ''}", (3, 14), 0, .42, (0, 255, 0), 1); W.append(im)
            while len(W) % 8: W.append(np.zeros_like(W[0]))
            cv2.imwrite(str(out / f"dev_{mode}.jpg"), np.vstack([np.hstack(W[i:i + 8]) for i in range(0, len(W), 8)]))


def crop(P, c, px, size=600):
    r = int(size / 2 / px); y, x = int(c["y"]), int(c["x"]); a = np.zeros((2 * r, 2 * r), "float32"); y0, x0 = max(0, y - r), max(0, x - r); b = P[y0:y + r, x0:x + r]; a[y0 - y + r:y0 - y + r + b.shape[0], x0 - x + r:x0 - x + r + b.shape[1]] = b
    v = 10 * np.log10(np.maximum(cv2.resize(a, (220, 220), interpolation=cv2.INTER_AREA), 1e-9)); u = v[v > -80]; lo = np.percentile(u, 20) - 3 if u.size else 0; im = cv2.cvtColor(np.clip((v - lo) / 28 * 255, 0, 255).astype("uint8"), cv2.COLOR_GRAY2BGR)
    cv2.polylines(im, [np.int32((c["corners"] - (x - r, y - r)) * 220 / (2 * r))], True, (255, 0, 255), 1); return im


if __name__ == "__main__": {"pick": pick, "fetch": fetch, "run": run}[sys.argv[1]]()
