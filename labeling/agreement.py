"""比較兩位標註者：python agreement.py A B

只比較兩人都標完的格子。任一方標為「不確定」或落在「不評分區」的目標不計分。"""
import json, math, sys
from pathlib import Path
import numpy as np
from scipy.optimize import linear_sum_assignment
from shapely.geometry import Point, Polygon
H = Path(__file__).resolve().parent
BANDS = [("< 50 m", 0, 50), ("≥ 50 m", 50, 1e9)]


def boxes(doc, origin):
    kx = 111320 * math.cos(math.radians(origin[1]))
    return [dict(b, poly=Polygon([((x - origin[0]) * kx, (y - origin[1]) * 110574) for x, y in b["corners"]]).buffer(0)) for b in doc["boxes"]]


def cell_of(b, cells, origin):
    lon, lat = (np.mean([p[i] for p in b["corners"]]) for i in (0, 1))
    return next((c["id"] for c in cells if c["bounds"][0] <= lon < c["bounds"][2] and c["bounds"][1] <= lat < c["bounds"][3]), None)


def compare(a, b, cells):
    """回傳 dict：matched [(長度平均)]、only_a、only_b（各為長度清單）、skipped。"""
    both = {c["id"] for c in cells if a["cells"].get(c["id"], {}).get("done") and b["cells"].get(c["id"], {}).get("done")}
    origin = cells[0]["bounds"][:2]; A, B = boxes(a, origin), boxes(b, origin)
    ignore = [x["poly"] for x in A + B if x["kind"] == "ignore"]
    A, B = ([x for x in s if x["kind"] == "ship"] for s in (A, B))
    cost = np.zeros((len(A), len(B)))
    for i, x in enumerate(A):
        for j, y in enumerate(B):
            iou = x["poly"].intersection(y["poly"]).area / max(1e-6, x["poly"].union(y["poly"]).area); d = x["poly"].centroid.distance(y["poly"].centroid)
            if iou >= .3 or d <= 10: cost[i, j] = -(1 + iou)  # 10 m：小船框稍有偏移時仍視為同一目標
    pairs = [(i, j) for i, j in zip(*linear_sum_assignment(cost)) if cost[i, j] < 0]
    ma, mb = dict(pairs), {j: i for i, j in pairs}
    out = dict(matched=[], only_a=[], only_b=[], skipped=0, cells=len(both))
    counted = lambda x: cell_of(x, cells, origin) in both
    hidden = lambda x: any(z.contains(Point(x["poly"].centroid)) for z in ignore)
    for i, j in pairs:
        x, y = A[i], B[j]
        if not (counted(x) or counted(y)): continue
        if not (x["sure"] and y["sure"]) or hidden(x) or hidden(y): out["skipped"] += 1
        else: out["matched"].append((x["length_m"] + y["length_m"]) / 2)
    for s, m, k in ((A, ma, "only_a"), (B, mb, "only_b")):
        for i, x in enumerate(s):
            if i in m or not counted(x): continue
            if not x["sure"] or hidden(x): out["skipped"] += 1
            else: out[k].append(x["length_m"])
    return out


def score(m, a, b): return 2 * m / (2 * m + a + b) if m + a + b else float("nan")


def main():
    who = [w.upper() for w in sys.argv[1:3]]; tasks = {t["scene"]: t for t in json.loads((H / "tasks.json").read_text(encoding="utf-8"))}; total = dict(matched=[], only_a=[], only_b=[]); seconds = {w: [] for w in who}
    for scene, t in tasks.items():
        f = [H / "labels" / w / f"{scene}.json" for w in who]
        if not all(x.exists() for x in f): print(t["title"], "：尚未兩人都標"); continue
        d = [json.loads(x.read_text(encoding="utf-8")) for x in f]; r = compare(*d, t["cells"])
        for w, x in zip(who, d): seconds[w] += [c["seconds"] for c in x["cells"].values() if c.get("done")]
        for k in total: total[k] += r[k]
        n = [len(r[k]) for k in ("matched", "only_a", "only_b")]; print(f"{t['title']}：共同 {r['cells']} 格，一致 {n[0]}，只有 {who[0]} {n[1]}，只有 {who[1]} {n[2]}，不計分 {r['skipped']}，F1 {score(*n):.2f}")
    for name, lo, hi in [("全部", 0, 1e9), *BANDS]:
        n = [sum(lo <= v < hi for v in total[k]) for k in ("matched", "only_a", "only_b")]; print(f"{name}：一致 {n[0]}，只有 {who[0]} {n[1]}，只有 {who[1]} {n[2]}，F1 {score(*n):.2f}")
    for w, s in seconds.items():
        if s: print(f"{w} 每格時間：中位 {np.median(s):.0f} 秒，合計 {sum(s) / 60:.0f} 分鐘（{len(s)} 格）")


if __name__ == "__main__": main()
