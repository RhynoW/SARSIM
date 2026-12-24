"""以人工標註評分：python score.py <標註代號> <候選資料夾> [--min-length 50] [--z 門檻]

只計兩端都可判斷的目標：標為「不確定」或落在「不評分區」者不計。誤報以標完格子的海面面積為分母。
開發集用來調整；測試集在每階段結束時由 Codex 執行一次。"""
import argparse, json, math, random, sys
from pathlib import Path
import numpy as np
from scipy.optimize import linear_sum_assignment
from shapely.geometry import Polygon
H = Path(__file__).resolve().parent


def evaluate(label, found, cells, min_length=0, z=0):
    """min_length 只用來限定計分的目標：人工標的較短者不要求偵測到，程式多報的較短者也不罰。"""
    done = [c for c in cells if label["cells"].get(c["id"], {}).get("done")]; lon0, lat0 = cells[0]["bounds"][:2]; kx, ky = 111320 * math.cos(math.radians(lat0)), 110574
    poly = lambda b: Polygon([((x - lon0) * kx, (y - lat0) * ky) for x, y in b["corners"]]).buffer(0)
    def scored(b): x, y = (sum(p[i] for p in b["corners"]) / 4 for i in (0, 1)); return any(c["bounds"][0] <= x < c["bounds"][2] and c["bounds"][1] <= y < c["bounds"][3] for c in done)
    ships = [(b, poly(b)) for b in label["boxes"] if b["kind"] == "ship"]; skip = [poly(b) for b in label["boxes"] if b["kind"] == "ignore"]; D = [(b, poly(b)) for b in found if b["z"] >= z]
    cost = np.zeros((len(ships), len(D)))
    for i, (_, a) in enumerate(ships):
        for j, (_, b) in enumerate(D):
            iou = a.intersection(b).area / max(1e-6, a.union(b).area)
            if iou >= .3 or a.centroid.distance(b.centroid) <= 10 or (a.contains(b.centroid) and b.area > .1 * a.area) : cost[i, j] = -1 - iou
    m = {i: j for i, j in zip(*linear_sum_assignment(cost)) if cost[i, j] < 0}; used = set(m.values())
    judged = lambda i: ships[i][0]["sure"] and scored(ships[i][0]) and ships[i][0]["length_m"] >= min_length and not any(s.contains(ships[i][1].centroid) for s in skip)
    hit = sum(judged(i) for i in m); miss = sum(judged(i) for i in range(len(ships)) if i not in m)
    # 同一艘船拆成數個框：多出的框算誤報；落在不確定目標上的不算
    vague = skip + [p for b, p in ships if not b["sure"]]
    false = sum(scored(b) and b["length_m"] >= min_length and not any(v.intersects(p) for v in vague) for j, (b, p) in enumerate(D) if j not in used)
    km2 = sum((c["bounds"][2] - c["bounds"][0]) * kx * (c["bounds"][3] - c["bounds"][1]) * ky / 1e6 * c["sea"] for c in done)
    return dict(hit=hit, miss=miss, false=false, km2=km2)


def summary(R):
    t = {k: sum(r[k] for r in R) for k in ("hit", "miss", "false", "km2")}; n = t["hit"] + t["miss"]
    return t["hit"] / n if n else math.nan, t["false"] / t["km2"] * 100 if t["km2"] else math.nan, t["hit"] / max(1, t["hit"] + t["false"]), t


def interval(R, k, rng=random.Random(0)):
    v = [x for _ in range(2000) if not math.isnan(x := summary(rng.choices(R, k=len(R)))[k])]; return np.percentile(v, (2.5, 97.5)) if v else (math.nan, math.nan)


def main():
    a = argparse.ArgumentParser(description=__doc__); a.add_argument("who"); a.add_argument("folder"); a.add_argument("--min-length", type=float, default=50); a.add_argument("--z", type=float, default=0); a.add_argument("--all", action="store_true", help="連同被標記為可疑的候選一起計分"); a.add_argument("--labels", default=H.parent / "labeling/labels"); a.add_argument("--tasks", default=H.parent / "labeling/tasks.json"); a = a.parse_args(); R = []
    for t in json.loads(Path(a.tasks).read_text(encoding="utf-8")):
        l, d = Path(a.labels) / a.who.upper() / f"{t['scene']}.json", Path(a.folder) / f"{t['scene']}.geojson"
        if not l.exists() or not d.exists(): print(t["title"], "：缺", "標註" if not l.exists() else "偵測結果"); continue
        F = [dict(f["properties"], corners=f["geometry"]["coordinates"][0][:4]) for f in json.loads(d.read_text(encoding="utf-8"))["features"] if a.all or not (f["properties"]["flag"] or f["properties"]["ghost_of"] is not None)]; r = evaluate(json.loads(l.read_text(encoding="utf-8")), F, t["cells"], a.min_length, a.z); R.append(r); s = summary([r]); print(f"{t['title']}：找到 {r['hit']}，漏 {r['miss']}，誤報 {r['false']}，海面 {r['km2']:.0f} km²")
    if not R: sys.exit("沒有可評分的場景")
    s = summary(R); print(f"召回率 {s[0]:.0%}（95% 區間 {'–'.join(f'{v:.0%}' for v in interval(R, 0))}），每 100 km² 誤報 {s[1]:.1f}（{'–'.join(f'{v:.1f}' for v in interval(R, 1))}），精確率 {s[2]:.0%}；{len(R)} 景" + ("。景數太少，區間不可靠。" if len(R) < 10 else ""))


if __name__ == "__main__": main()
