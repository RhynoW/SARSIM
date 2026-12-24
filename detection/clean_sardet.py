"""清理 SARDet-100K 船舶標註，依場景重新切分訓練／驗證：python clean_sardet.py build|verify。

原則：
1. 群組 = 檔名場景（全景編號、衛星＋日期）＋像素重疊（船周圍 40×40 紋理相關 ≥ LINK）。同群組不跨切分。
2. 場景無法由檔名判定的來源（MSAR、SSDD、AIR-SARShip-2、ShipDataset 未註明）只進訓練集，與其重疊的群組也是。
3. 不改動原始資料；輸出在 external/sardet/clean/，影像路徑相對於 JPEGImages/。
"""
import csv, hashlib, json, sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from audit_sardet import D, iou, load

H = Path(__file__).resolve().parent; O = H / "external/sardet/clean"
N = 40            # 紋理比對的邊長（像素）
LINK = .85        # 不同來源之間（不可能同圖）的相關值上限約 0.85；寧可多併，不可漏併
LEVELS = 16       # 小圖灰階種類少於此值即不比對：近全黑處只剩 JPEG 方塊雜紋，會誤配
VAL = .10         # 可驗證來源中，驗證集影像的目標比例
SEED = 20261224
MIN_SIDE = 2      # 裁切後短邊小於此值即刪
MIN_KEEP = .5     # 裁切後剩餘面積低於此比例即刪


def clean_boxes(b, w, h):
    """(框, 影像寬, 影像高) → (可用的框, 各項處理計數)。框為 x, y, 寬, 高。"""
    n = Counter(); out = []
    for x, y, bw, bh in np.asarray(b, float).reshape(-1, 4):
        if bw <= 0 or bh <= 0: n["零尺寸刪除"] += 1; continue
        x1, y1, x2, y2 = max(x, 0), max(y, 0), min(x + bw, w), min(y + bh, h)
        if min(x2 - x1, y2 - y1) < MIN_SIDE: n["過小或在影像外刪除"] += 1; continue
        if (x2 - x1) * (y2 - y1) < MIN_KEEP * bw * bh: n["大半在影像外刪除"] += 1; continue
        if (x1, y1, x2, y2) != (x, y, x + bw, y + bh): n["越界裁切"] += 1
        out.append((x1, y1, x2 - x1, y2 - y1))
    out = np.array(out, float).reshape(-1, 4)
    keep = []
    for i in np.argsort(-out[:, 2] * out[:, 3], kind="stable"):   # 重複框留較大者
        if keep and iou(out[[i] + keep])[0, 1:].max() > .9: n["重複框刪除"] += 1
        else: keep.append(int(i))
    return out[sorted(keep)], n


def components(n, edges):
    """n 個節點、邊的清單 → 每個節點的群組編號。"""
    e = np.asarray(edges, int).reshape(-1, 2)
    return connected_components(coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), (n, n)), directed=False)[1]


def same_key(keys):
    """鍵值相同（None 除外）者相連。"""
    first = {}; return [(first.setdefault(k, i), i) for i, k in enumerate(keys) if k is not None]


def choose_val(img, box, frac=VAL, seed=SEED, tries=5000):
    """{群組: 影像數}、{群組: 船框數} → 進驗證集的群組。需至少 3 個群組、任一群組不超過驗證集一半；做不到則回傳空集合。"""
    g = sorted(img); I = np.array([img[k] for k in g], float); B = np.array([box[k] for k in g], float); rng = np.random.default_rng(seed); best = (np.inf, [])
    for _ in range(tries if len(g) > 3 else 0):
        p = rng.permutation(len(g)); s = p[:np.searchsorted(np.cumsum(I[p]), frac * I.sum()) + 1]
        if len(s) < 3 or len(s) == len(g) or I[s].max() > .5 * I[s].sum(): continue
        d = abs(I[s].sum() / I.sum() - frac) + abs(B[s].sum() / B.sum() - frac)
        if d < best[0]: best = (d, s)
    return {g[i] for i in best[1]} if best[0] < frac else set()


def weights(source, cluster):
    """取樣權重（平均為 1）：同一片海面的重複影像合計算一份；來源占比取不重複數量的平方根，壓低大來源。"""
    size = Counter(cluster); u = defaultdict(set)
    for s, c in zip(source, cluster): u[s].add(c)
    w = np.array([1 / size[c] for c in cluster]); tot = defaultdict(float)
    for s, v in zip(source, w): tot[s] += v
    w = np.array([v / tot[s] * len(u[s]) ** .5 for s, v in zip(source, w)]); return w / w.mean()


def read(r):
    import cv2
    a = cv2.imdecode(np.fromfile(D / "JPEGImages" / r["split"] / r["file"], np.uint8), cv2.IMREAD_GRAYSCALE)
    if a is None or a.shape != (r["h"], r["w"]): raise ValueError(f"影像無法讀取或尺寸不符：{r['split']}/{r['file']}")
    return a


def patch_at(a, s, areas):
    """各區域內（模糊後）最亮點為中心的 N×N 小圖；以亮點對位，不受框的誤差影響。太靠邊或幾乎沒有紋理者略過。"""
    o = []
    for x, y, w, h in areas:
        b = s[y:y + h, x:x + w]
        if not b.size: continue
        j, i = np.unravel_index(b.argmax(), b.shape); j += y; i += x; m = N // 2
        if m <= j <= a.shape[0] - m and m <= i <= a.shape[1] - m and len(np.unique(p := a[j - m:j + m, i - m:i + m])) >= LEVELS: o.append(p)
    return o


def blur(a):
    import cv2
    return cv2.GaussianBlur(a.astype("float32"), (0, 0), 1.5)


def ship_patches(r):
    a = read(r); return hashlib.md5(repr(a.shape).encode() + a.tobytes()).hexdigest(), patch_at(a, blur(a), r["box"].astype(int))


def quadrant_patches(r):
    """不看標註：四個象限內部各取最亮點。供 verify 以不同錨點複查。"""
    a = read(r); m = N // 2; h, w = (a.shape[0] - 2 * m) // 2, (a.shape[1] - 2 * m) // 2
    return patch_at(a, blur(a), [(m + i * w, m + j * h, w, h) for i in (0, 1) for j in (0, 1)])


def pool(f, R):
    with ThreadPoolExecutor(12) as e: return list(e.map(f, R, chunksize=64))


def unit(P):
    import torch
    X = torch.from_numpy(np.stack(P)).to("cuda" if torch.cuda.is_available() else "cpu").float().add(1).log().flatten(1)
    X -= X.mean(1, keepdim=True); return X / X.norm(dim=1, keepdim=True).clamp(1e-3)


def matches(A, B, th):
    """兩組單位向量中相關 ≥ th 的配對 (i, j)。"""
    out = [((A[i:i + 2048] @ B.T >= th).nonzero().cpu().numpy() + [i, 0]) for i in range(0, len(A), 2048)]
    return np.concatenate(out) if out else np.empty((0, 2), int)


def build():
    R = [r for r in load() if len(r["ship"])]; log = Counter()
    for r in R: r["box"], n = clean_boxes(r["ship"], r["w"], r["h"]); log += n
    log["無可用框而刪除的影像"] = sum(not len(r["box"]) for r in R); R = [r for r in R if len(r["box"])]
    C = pool(ship_patches, R); md5 = [c[0] for c in C]; idx = np.repeat(np.arange(len(R)), [len(c[1]) for c in C]); X = unit([p for c in C for p in c[1]])
    pix = np.concatenate([idx[matches(X, X, LINK)], np.array(same_key(md5)).reshape(-1, 2)])
    cluster = components(len(R), pix)                                                    # 同一片海面
    group = components(len(R), np.concatenate([pix, np.array(same_key([r["scene"] for r in R])).reshape(-1, 2)]))   # 再併入同場景

    best = {}                                                                            # 完全相同的影像留船框最多的一張
    for i, r in enumerate(R):
        if md5[i] not in best or len(r["box"]) > len(R[best[md5[i]]]["box"]): best[md5[i]] = i
    keep = sorted(best.values()); log["重複影像刪除"] = len(R) - len(keep)

    unknown = {group[i] for i, r in enumerate(R) if r["scene"] is None}; img = defaultdict(Counter); box = defaultdict(Counter); src = {}
    for g, c in ((g, Counter(s for _, s in v)) for g, v in _by(group, [r["g"] for r in R]).items()): src[g] = c.most_common(1)[0][0]
    for i in keep:
        if group[i] not in unknown: img[src[group[i]]][group[i]] += 1; box[src[group[i]]][group[i]] += len(R[i]["box"])
    val = set().union(*(choose_val(img[s], box[s]) for s in sorted(img)))

    rows = [dict(file=f"{R[i]['split']}/{R[i]['file']}", split="val" if group[i] in val else "train", source=R[i]["g"], scene=R[i]["scene"] or "", group=int(group[i]), cluster=int(cluster[i]), boxes=len(R[i]["box"]), weight=0., original=R[i]["orig"]) for i in keep]
    tr = [k for k, r in enumerate(rows) if r["split"] == "train"]
    for k, w in zip(tr, weights([rows[k]["source"] for k in tr], [rows[k]["cluster"] for k in tr])): rows[k]["weight"] = round(float(w), 5)

    O.mkdir(parents=True, exist_ok=True)
    for sp in ("train", "val"):
        im, an = [], []
        for i, r in zip(keep, rows):
            if r["split"] != sp: continue
            im.append(dict(id=len(im), file_name=r["file"], width=R[i]["w"], height=R[i]["h"]))
            an += [dict(id=len(an) + k, image_id=im[-1]["id"], category_id=0, bbox=b.tolist(), area=float(b[2] * b[3]), iscrowd=0) for k, b in enumerate(R[i]["box"])]
        json.dump(dict(info=dict(description="SARDet-100K 船舶子集，已清理並依場景重新切分", license="CC BY-NC 4.0"), images=im, annotations=an, categories=[dict(id=0, name="ship")]), open(O / f"{sp}.json", "w", encoding="utf8"), ensure_ascii=False)
    with open(O / "manifest.csv", "w", newline="", encoding="utf-8-sig") as f: w = csv.DictWriter(f, rows[0]); w.writeheader(); w.writerows(rows)

    tw = sum(r["weight"] for r in rows); S = {}
    for s in sorted({r["source"] for r in rows}):
        q = [r for r in rows if r["source"] == s]; t = [r for r in q if r["split"] == "train"]; v = [r for r in q if r["split"] == "val"]
        S[s] = dict(訓練影像=len(t), 訓練船框=sum(r["boxes"] for r in t), 驗證影像=len(v), 驗證船框=sum(r["boxes"] for r in v), 不重複海面=len({r["cluster"] for r in q}), 驗證場景=sorted({r["scene"] for r in v}), 訓練取樣占比=round(sum(r["weight"] for r in t) / tw, 3))
    out = dict(參數=dict(N=N, LINK=LINK, VAL=VAL, SEED=SEED), 清理=dict(log), 來源=S, 合計={k: sum(v[k] for v in S.values()) for k in ("訓練影像", "訓練船框", "驗證影像", "驗證船框", "不重複海面")})
    (H / "sardet_split.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf8"); print(json.dumps(out, ensure_ascii=False, indent=1))


def _by(keys, vals):
    d = defaultdict(list)
    for i, (k, v) in enumerate(zip(keys, vals)): d[k].append((i, v))
    return d


def verify():
    """只讀輸出檔重新檢查；像素重疊改用不看標註的象限亮點，與 build 的錨點不同。有問題即以錯誤結束。"""
    rows = list(csv.DictReader(open(O / "manifest.csv", encoding="utf-8-sig"))); bad = []; J = {s: json.load(open(O / f"{s}.json", encoding="utf8")) for s in ("train", "val")}
    size = {}
    for s, j in J.items():
        ims = {i["id"]: i for i in j["images"]}; size |= {i["file_name"]: i for i in ims.values()}; n = Counter(a["image_id"] for a in j["annotations"])
        if {i["file_name"] for i in ims.values()} != {r["file"] for r in rows if r["split"] == s} or set(n) != set(ims): bad.append(f"{s}：影像清單與標註不一致")
        if len({a["id"] for a in j["annotations"]}) != len(j["annotations"]): bad.append(f"{s}：標註編號重複")
        e = sum(min(a["bbox"][2:]) < MIN_SIDE or min(a["bbox"][:2]) < 0 or a["bbox"][0] + a["bbox"][2] > ims[a["image_id"]]["width"] or a["bbox"][1] + a["bbox"][3] > ims[a["image_id"]]["height"] for a in j["annotations"])
        if e: bad.append(f"{s}：{e} 個不合格的框")
    for k in ("file", "scene", "group", "cluster"):
        x = {r[k] for r in rows if r["split"] == "train" and r[k]} & {r[k] for r in rows if r["split"] == "val" and r[k]}; print(k, "跨切分", len(x))
        if x: bad.append(f"{k} 跨切分 {len(x)}")
    if any(r["split"] == "val" and not r["scene"] for r in rows): bad.append("驗證集含場景不明的影像")
    Q = [dict(split=r["file"].split("/")[0], file=r["file"].split("/")[1], w=size[r["file"]]["width"], h=size[r["file"]]["height"]) for r in rows]
    P = pool(quadrant_patches, Q); own = np.repeat(np.arange(len(rows)), [len(p) for p in P]); X = unit([q for p in P for q in p])
    def overlap(is_eval):
        """評估側與訓練側像素重疊的影像對。"""
        e, t = np.where(is_eval[own])[0], np.where(~is_eval[own])[0]; m = matches(X[e], X[t], LINK); return {(int(own[e[a]]), int(own[t[b]])) for a, b in m}
    val = np.array([r["split"] == "val" for r in rows]); old = np.array([not r["file"].startswith("train/") for r in rows]); has = np.array([len(p) > 0 for p in P])
    pairs = sorted(overlap(val)); ctl = len({a for a, _ in overlap(old)})
    print(f"新切分：{(val & has).sum()}/{val.sum()} 張驗證影像可比對，與訓練集像素重疊 {len({a for a, _ in pairs})} 張")
    print(f"正對照（原切分）：{(old & has).sum()}/{old.sum()} 張評估影像可比對，與訓練集像素重疊 {ctl} 張")
    for a, b in pairs[:20]: print("  ", rows[a]["original"], rows[b]["original"])
    if pairs: bad.append(f"像素重疊 {len(pairs)} 對")
    if ctl < 1000: bad.append("正對照抓不到已知的洩漏，重疊檢查無效")
    print("未通過：" + "；".join(bad) if bad else "全部通過"); return not bad


if __name__ == "__main__":
    if sys.argv[1:] == ["build"]: build()
    elif sys.argv[1:] == ["verify"]: sys.exit(0 if verify() else 1)
    else: sys.exit(__doc__)
