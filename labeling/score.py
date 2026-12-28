"""偵測器正式計分：python score.py 工作清單.json 參考標註資料夾 偵測結果.json [偵測結果2.json …]

參考標註：每景一個 <景號>.json，格式和標註工具相同（兩人整理分歧後的定稿，由 finalize.py 產生）。
偵測結果：{"name": "AI", "scenes": {"<景號>": [{"corners": [[經, 緯] × 4], "length_m": 80} 或 {"point": [經, 緯]}, …]}}；門檻須事先套用，沒有偵測的景也要列出空清單。
規則在 score_rules.json，所有方法共用。狀態不是 frozen 時，拒絕計算測試景。

1. 先去掉中心在影像範圍外的船和偵測，再只看標完的格子。中心在不評分區裡的也不計。面積同樣扣除影像範圍外與不評分區。
   缺少影像範圍時報錯（虛構例題除外）。在格子外、但仍在影像內的偵測，可以配到格內的船。
2. 聚束、條帶：旋轉框 IoU（交集 ÷ 聯集）達標，或中心距離達標，才可以配對。掃描：只看中心距離。
3. 確定的船先做一對一配對，先求配對數最多，再求中心總距離最小。
4. 格內剩下的偵測，依序判斷，符合前一項就不再往下看：
   (1) 符合已命中的船：重複偵測，算誤報，即使旁邊也有不確定目標。(2) 符合「不確定」目標：不論幾個都不計分。
   (3) 符合格子外已標的船：不計分。(4) 其餘：誤報。"""
import json, math, sys
from pathlib import Path
import numpy as np
from scipy.optimize import linear_sum_assignment
from shapely.geometry import Point, Polygon, box, shape
from shapely.ops import unary_union
import shapely
H = Path(__file__).resolve().parent; MODES = {"spotlight": "聚束", "stripmap": "條帶", "scan": "掃描（只看位置）"}
COUNTS = "命中", "漏檢", "誤報", "落在不確定目標", "落在不評分區", "配到格外的船", "誤報中屬於已標的非船", "誤報中屬於重複偵測", "其中也靠近不確定目標", "落在影像外"
SUB = "其中也靠近不確定目標"  # 重複偵測的子集，不可再加總


def planar(origin):
    kx = 111320 * math.cos(math.radians(origin[1])); return lambda x, y, z=None: ((x - origin[0]) * kx, (y - origin[1]) * 110574)


def transform(f, g): return shapely.transform(g, lambda c: np.column_stack(f(c[:, 0], c[:, 1])))


def item(b, f):
    if b.get("point"): c = Point(f(*b["point"])); return dict(centre=c, poly=None, length=None)
    p = Polygon([f(*q) for q in b["corners"]]).buffer(0); return dict(centre=p.centroid, poly=p, length=b.get("length_m"))


def fits(a, b, rule, scan):
    """可以配對時傳回中心距離，否則 None。"""
    d = a["centre"].distance(b["centre"])
    if scan: return d if d <= rule["tol"] else None
    if d <= rule["centre_m"]: return d
    if a["poly"] is None or b["poly"] is None: raise ValueError("聚束與條帶的目標必須有框")
    return d if a["poly"].intersection(b["poly"]).area >= rule["iou"] * a["poly"].union(b["poly"]).area > 0 else None


def match(R, D, rule, scan):
    if not R or not D: return []
    C = [[fits(r, d, rule, scan) for d in D] for r in R]; ok = [c for q in C for c in q if c is not None]
    if not ok: return []
    big = (max(ok) + 1) * (min(len(R), len(D)) + 1); i, j = linear_sum_assignment([[big if c is None else c for c in q] for q in C]); return [(a, b) for a, b in zip(i.tolist(), j.tolist()) if C[a][b] is not None]


def scene_score(task, ref, found, rules, footprint=None):
    f = planar(task["cells"][0]["bounds"][:2]); scan = task["mode"] == "scan"; rule = dict(rules, tol=rules["scan_tolerance_m"][task["scene"].rsplit("_", 1)[1]] if scan else None)
    done = [transform(f, box(*c["bounds"])) for c in task["cells"] if ref["cells"].get(c["id"], {}).get("done")]; area = unary_union(done)
    skip = unary_union([item(b, f)["poly"] for b in ref["boxes"] if b["kind"] == "ignore"]); seen = transform(f, shape(footprint)) if footprint else None; valid = (area.intersection(seen) if seen else area).difference(skip)
    inside = lambda q: area.covers(q["centre"]); visible = lambda q: seen is None or seen.covers(q["centre"]); hidden = lambda q: skip.covers(q["centre"]) if not skip.is_empty else False
    R = [dict(item(b, f), kind=b["kind"], sure=b["sure"]) for b in ref["boxes"] if b["kind"] != "ignore"]; R = [r for r in R if visible(r) and not hidden(r)]; D = [item(b, f) for b in found]; n = dict.fromkeys(COUNTS, 0); n["落在影像外"] = sum(not visible(d) for d in D); D = [d for d in D if visible(d)]; n["落在不評分區"] = sum(hidden(d) and inside(d) for d in D); D = [d for d in D if not hidden(d)]
    ships = [r for r in R if r["kind"] == "ship" and r["sure"] and inside(r)]; m = match(ships, D, rule, scan); hit, used = {a for a, _ in m}, {b for _, b in m}; n["命中"], n["漏檢"] = len(m), len(ships) - len(m)
    unsure, outer, other = [r for r in R if r["kind"] == "ship" and not r["sure"]], [r for r in R if r["kind"] == "ship" and r["sure"] and not inside(r)], [r for r in R if r["kind"] == "other"]; near = lambda d, L: any(fits(r, d, rule, scan) is not None for r in L)
    for k, d in enumerate(D):
        if k in used or not inside(d): continue
        if near(d, [ships[a] for a in hit]): n["誤報"] += 1; n["誤報中屬於重複偵測"] += 1; n["其中也靠近不確定目標"] += near(d, unsure); n["誤報中屬於已標的非船"] += near(d, other)
        elif near(d, unsure): n["落在不確定目標"] += 1
        elif near(d, outer): n["配到格外的船"] += 1
        else: n["誤報"] += 1; n["誤報中屬於已標的非船"] += near(d, other)
    bands = {} if scan else {name: [sum(lo <= ships[a]["length"] < hi for a in hit), sum(lo <= s["length"] < hi for s in ships)] for name, lo, hi in rules["bands_m"]}
    return dict(n, 確定的船=len(ships), 完成格=len(done), 抽到格=len(task["cells"]), 面積=valid.area / 1e6, 依長度=bands)


def rates(r):
    div = lambda a, b: a / b if b else None; return dict(召回率=div(r["命中"], r["確定的船"]), 精確率=div(r["命中"], r["命中"] + r["誤報"]), 每百平方公里誤報=div(100 * r["誤報"], r["面積"]))


def total(L):
    out = {k: sum(r[k] for r in L) for k in (*COUNTS, "確定的船", "完成格", "抽到格", "面積")}; out["依長度"] = {b: [sum(r["依長度"][b][i] for r in L) for i in (0, 1)] for b in (L[0]["依長度"] if L else {})}; return dict(out, 景數=len(L), **rates(out))


def score(tasks, refs, found, rules, footprints={}):
    """找不到某景的偵測結果時報錯，不當成零個偵測。各模式分開，不合計。"""
    if any(t.get("use") == "test" for t in tasks) and (rules["status"] != "frozen" or not rules.get("frozen_at")): raise ValueError("計分規則還沒凍結，不能計算測試景")
    if any(t.get("use") == "test" and not refs[t["scene"]].get("final") for t in tasks): raise ValueError("測試景只能用 finalize.py 產生的定稿計分，不能用單一標註者的結果")
    if miss := [t["scene"] for t in tasks if t["scene"] not in found["scenes"]]: raise ValueError(f"{found['name']} 缺少 {len(miss)} 景的結果：{miss[0]}")
    if miss := [t["scene"] for t in tasks if t.get("use") != "example" and not footprints.get(t["scene"])]: raise ValueError(f"{len(miss)} 景缺少影像範圍：{miss[0]}")
    S = {t["scene"]: dict(標題=t["title"], 模式=t["mode"], **(lambda r: dict(r, **rates(r)))(scene_score(t, refs[t["scene"]], found["scenes"][t["scene"]], rules, footprints.get(t["scene"])))) for t in tasks}
    return dict(name=found["name"], 模式={MODES[m]: total([r for r in S.values() if r["模式"] == m]) for m in MODES if any(r["模式"] == m for r in S.values())}, 各景=S)


def text(r):
    pc = lambda v: "無法計算" if v is None else f"{v:.0%}"; return f"{r['完成格']}/{r['抽到格']} 格，{r['面積']:.1f} 平方公里，確定的船 {r['確定的船']}｜命中 {r['命中']}　漏檢 {r['漏檢']}　誤報 {r['誤報']}｜召回率 {pc(r['召回率'])}　精確率 {pc(r['精確率'])}　每百平方公里誤報 " + ("無法計算" if r["每百平方公里誤報"] is None else f"{r['每百平方公里誤報']:.1f}") + "".join(f"｜{k} {a}/{b}" for k, (a, b) in r["依長度"].items()) + "".join(f"｜{k} {r[k]}" + (f"（{SUB} {r[SUB]}）" if k == "誤報中屬於重複偵測" else "") for k in COUNTS[3:] if r[k] and k != SUB)


def main():
    if len(sys.argv) < 4: raise SystemExit(__doc__)
    sys.path.insert(0, str(H.parent / "iceye_web")); from catalog import find_data_dir, load_local
    tasks = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")); refs = {t["scene"]: json.loads((Path(sys.argv[2]) / f"{t['scene']}.json").read_text(encoding="utf-8")) for t in tasks}; rules = json.loads((H / "score_rules.json").read_text(encoding="utf-8")); S = load_local(find_data_dir()); fp = {t["scene"]: S[t["scene"]]["footprint"] for t in tasks}
    for f in sys.argv[3:]:
        try: r = score(tasks, refs, json.loads(Path(f).read_text(encoding="utf-8")), rules, fp)
        except ValueError as e: raise SystemExit(str(e))
        print("==", r["name"]); [print(f"{m}（{q['景數']} 景）", text(q)) for m, q in r["模式"].items()]; [print("  ", q["標題"], text(q)) for q in r["各景"].values()]
        out = Path(f).with_suffix(".score.json"); out.write_text(json.dumps(dict(r, rules=rules), ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__": main()
