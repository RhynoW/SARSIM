"""整理兩人的分歧，產生計分用的定稿。原始標註完全不改，定稿另外存放。

1. python finalize.py review A B [--scan | --a9] [--partial]   產生複核頁 final_review_….html。兩人一起看圖，逐項決定；完成後按「鎖定並下載」
2. python finalize.py build 判定檔.json                         檢查標註和規則沒有變過，寫入 labels_final/（掃描 labels_final_scan/，A9 labels_final_a9/）
再執行 python score.py tasks.json labels_final 偵測結果.json

兩人意見相同就自動採用：框取平均（中心、方向、長、寬），掃描的點取中點。以下才需要看圖決定：
  只有一人標到、類別不同、一人不確定、框差很多、一個目標可能配到兩個、只有一人畫的不評分區。
談不攏時選「船，不確定」，計分時不算對也不算錯。複核時不得新增兩人都沒標的目標，也不得參考任何偵測結果。
兩人都標完的格子才算完成；有缺格時會停止，加上 --partial 才會略過缺格。A9 測試景要等計分規則凍結後才能整理。"""
import base64, hashlib, json, math, sys, time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
import numpy as np
from score import fits, item, match, planar
H = Path(__file__).resolve().parent
SETS = {"": ("tasks.json", "labels", "labels_final"), "scan": ("tasks_scan.json", "labels_scan", "labels_final_scan"), "a9": ("tasks_a9.json", "labels_a9", "labels_final_a9")}
TARGET = {"ship": ("ship", True), "unsure": ("ship", False), "other": ("other", True)}  # 判定 → (類別, 確定)
SAY = {"ship": "船，確定", "unsure": "船，不確定", "other": "不是船", "drop": "不標", "split": "兩個不同目標", "keep": "保留不評分區"}
TURN = 45  # 兩個框的方向差超過這個角度就不取平均


def rule_of(task, rules):
    return dict(iou=rules["iou"], centre_m=rules["centre_m"], tol=rules["scan_tolerance_m"][task["scene"].rsplit("_", 1)[1]] if task["mode"] == "scan" else None)


def digest(tasks, docs, rules):
    """標註（含順序）、格子和配對規則的指紋；複核後任何一項變過，判定檔就不能用。"""
    keep = [[t["scene"], t["cells"], rule_of(t, rules), [[[b["kind"], b["sure"], b.get("point"), b["corners"], b.get("length_m")] for b in d["boxes"]] + [sorted(k for k, c in d["cells"].items() if c.get("done"))] for d in D]] for t, D in zip(tasks, docs)]
    return hashlib.sha256(json.dumps(keep, ensure_ascii=False).encode()).hexdigest()


def axis(b, f):
    """框的中心、長軸方向（0–180 度）、長、寬（公尺）。以較長的一邊為長軸，不受畫框順序影響。"""
    P = np.array([f(*q) for q in b["corners"]], float); u, v = P[1] - P[0], P[2] - P[1]; L, W = np.hypot(*u), np.hypot(*v)
    if W > L: u, L, W = v, W, L
    return P.mean(0), math.degrees(math.atan2(u[1], u[0])) % 180, L, W


def alike(a, b, f, rule):
    """兩個框夠像，可以取平均。"""
    if a.get("point"): return True
    p, q = item(a, f)["poly"], item(b, f)["poly"]; turn = abs(axis(a, f)[1] - axis(b, f)[1]); return p.intersection(q).area >= rule["iou"] * p.union(q).area and min(turn, 180 - turn) <= TURN


def merge(a, b, f, origin):
    back = lambda x, y: [round(origin[0] + x / (111320 * math.cos(math.radians(origin[1]))), 8), round(origin[1] + y / 110574, 8)]
    if a.get("point"):
        m = [(p + q) / 2 for p, q in zip(a["point"], b["point"])]; return dict(point=[round(v, 8) for v in m], corners=[[round(x + m[0] - a["point"][0], 8), round(y + m[1] - a["point"][1], 8)] for x, y in a["corners"]], length_m=None, width_m=None)
    (c, s, L, W), (d, t, M, V) = axis(a, f), axis(b, f); z = sum(complex(math.cos(2 * math.radians(k)), math.sin(2 * math.radians(k))) for k in (s, t)); r = math.atan2(z.imag, z.real) / 2  # 方向以 180 度為一圈
    m, L, W = (c + d) / 2, (L + M) / 2, (W + V) / 2; u, n = np.array([math.cos(r), math.sin(r)]) * L / 2, np.array([-math.sin(r), math.cos(r)]) * W / 2
    return dict(corners=[back(*(m + p)) for p in (-u + n, u + n, u - n, -u - n)], length_m=round(float(L), 1), width_m=round(float(W), 1))


def shape(b): return {k: b.get(k) for k in ("corners", "length_m", "width_m", *(["point"] if b.get("point") else []))}


def analyse(task, docs, rules):
    """把兩人的標註分成項目。auto 有值的項目自動採用；其餘要看圖決定。編號 A3 是第一位標註者的第 3 個框。"""
    origin = task["cells"][0]["bounds"][:2]; f = planar(origin); rule = rule_of(task, rules); scan = task["mode"] == "scan"
    both = {c["id"] for c in task["cells"] if all(d["cells"].get(c["id"], {}).get("done") for d in docs)}
    T = [[dict(b, key=f"{n}{i}", **{"at": item(b, f)}) for i, b in enumerate(d["boxes"], 1)] for n, d in zip("AB", docs)]
    lonlat = lambda b: b.get("point") or [float(np.mean([p[i] for p in b["corners"]])) for i in (0, 1)]
    inside = lambda b: any(c["id"] in both and c["bounds"][0] <= p[0] <= c["bounds"][2] and c["bounds"][1] <= p[1] <= c["bounds"][3] for p in [lonlat(b)] for c in task["cells"])
    out, I = [], [[b for b in L if b["kind"] == "ignore"] for L in T]; add = lambda m, auto, why, **kw: out.append(dict(key="+".join(b["key"] for b in m), members=m, auto=auto, why=why, cover=[], **kw))
    # 不評分區：兩人都畫（重疊達門檻）就兩個都留，否則要決定。格外的不必看，兩人都沒看完那裡
    for a, L in ((0, I[0]), (1, I[1])):
        for b in L:
            p = b["at"]["poly"]; twin = any(p.intersection(q["at"]["poly"]).area >= rules["iou"] * p.union(q["at"]["poly"]).area > 0 for q in I[1 - a]); touch = any(c["id"] in both and p.intersects(item(dict(corners=[[c["bounds"][i], c["bounds"][j]] for i, j in ((0, 1), (2, 1), (2, 3), (0, 3))]), f)["poly"]) for c in task["cells"])
            add([b], "keep" if twin or not touch else None, "兩人都畫了這個不評分區" if twin else "在共同完成的格子外" if not touch else "只有一人畫了不評分區", area=True)
    A, B = ([b for b in L if b["kind"] != "ignore"] for L in T); near = [[fits(a["at"], b["at"], rule, scan) is not None for b in B] for a in A]; pairs = match([a["at"] for a in A], [b["at"] for b in B], rule, scan)
    for i, j in pairs:
        a, b = A[i], B[j]; same = alike(a, b, f, rule); ship = [q["kind"] == "ship" for q in (a, b)]; many = sum(near[i]) > 1 or sum(r[j] for r in near) > 1; why = []
        if ship[0] != ship[1]: why.append("一人標「船」，一人標「不是船」")
        elif ship[0] and a["sure"] != b["sure"]: why.append("一人確定，一人不確定")
        if many: why.append("附近不只一個可能的配對，請確認是不是同一個目標")
        if not same: why.append("兩個框的形狀或方向差很多，請選一個")
        verdict = "other" if not any(ship) else "ship" if a["sure"] and b["sure"] else "unsure"
        if not (inside(a) or inside(b)): add([a, b], "unsure" if ship[0] != ship[1] else verdict, "在共同完成的格子外", same=same)
        else: add([a, b], None if why else verdict, "；".join(why) or "兩人一致", same=same)
    for n, (L, M) in enumerate(((A, B), (B, A))):
        used = {p[n] for p in pairs}
        for i, b in enumerate(L):
            if i in used: continue
            close = [q["key"] for j, q in enumerate(M) if (near[j][i] if n else near[i][j])]
            if inside(b): add([b], None, "只有一人標到" + (f"；和 {'、'.join(close)} 很接近，若是同一個目標，這裡選「不標」" if close else ""), same=True)
            else: add([b], "other" if b["kind"] == "other" else "unsure", "在共同完成的格子外，只有一人標到", same=True)
    # 中心都在保留的不評分區裡的項目，不必決定
    for q in out:
        if not q.get("area"): q["cover"] = [z["key"] for z in out if z.get("area") and all(z["members"][0]["at"]["poly"].covers(b["at"]["centre"]) for b in q["members"])]
    return dict(task=task, both=both, items=out, f=f, origin=origin, rule=rule)


def settle(S, V):
    """V：{項目編號: {verdict, shape?}}。傳回 (定稿的框, 稽核紀錄, 可能重複的船)；漏掉或不合理的判定會報錯。"""
    title = S["task"]["title"]; boxes, audit, seen = [], [], set(); known = {q["key"]: q for q in S["items"]}
    def verdict(key, allowed):
        v = V.get(key); seen.add(key)
        if not v or not v.get("verdict"): raise ValueError(f"{title}：{key} 還沒決定")
        if v["verdict"] not in allowed: raise ValueError(f"{title}：{key} 的判定內容錯誤")
        return v
    def put(q, v, how, geometry, sources):
        audit.append(dict(來源=sources, 原因=q["why"], 判定=SAY[v], 方式=how))
        if v == "drop": return
        kind, sure = ("ignore", True) if v == "keep" else TARGET[v]; boxes.append(dict(id="+".join(sources), kind=kind, sure=sure, **geometry, source=sources, how=how))
    kept = set()
    for q in (q for q in S["items"] if q.get("area")):
        v = q["auto"] or verdict(q["key"], ("keep", "drop"))["verdict"]; put(q, v, "自動" if q["auto"] else "複核", shape(q["members"][0]), [q["key"]])
        if v == "keep": kept.add(q["key"])
    for q in (q for q in S["items"] if not q.get("area")):
        m = q["members"]; names = [b["key"] for b in m]; single = ("ship", "unsure", "other", "drop"); avg = lambda: merge(*m, S["f"], S["origin"]) if len(m) == 2 else shape(m[0])
        if kept & set(q["cover"]): audit.append(dict(來源=names, 原因=q["why"], 判定="在不評分區內，不列入", 方式="自動")); seen |= {q["key"], *names}; continue
        if q["auto"]: put(q, q["auto"], "自動", avg() if q["same"] else shape(m[0]), names); continue
        v = verdict(q["key"], single + (("split",) if len(m) == 2 else ()))
        if v["verdict"] == "split":
            for b in m: put(q, verdict(b["key"], single)["verdict"], "複核", shape(b), [b["key"]])
        elif q["same"] or v["verdict"] == "drop": put(q, v["verdict"], "複核", avg(), names)
        else:
            if v.get("shape") not in names: raise ValueError(f"{title}：{q['key']} 還沒選要用哪一個框")
            put(q, v["verdict"], "複核", shape(next(b for b in m if b["key"] == v["shape"])), names)
    if odd := set(V) - seen - {b["key"] for q in known.values() for b in q["members"]}: raise ValueError(f"{title}：判定檔有不存在的項目 {sorted(odd)[0]}")
    ships = [b for b in boxes if b["kind"] == "ship"]; at = [item(b, S["f"]) for b in ships]; scan = S["task"]["mode"] == "scan"
    return boxes, audit, [(ships[i]["id"], ships[j]["id"]) for i in range(len(at)) for j in range(i) if fits(at[i], at[j], S["rule"], scan) is not None]


def load(name, who, rules, partial=False, folder=H):
    tasks = json.loads((folder / SETS[name][0]).read_text(encoding="utf-8")); docs = []
    if any(t.get("use") == "test" for t in tasks) and (rules["status"] != "frozen" or not rules.get("frozen_at")): raise ValueError("計分規則還沒凍結，不能整理 A9 測試景")
    if len(who) != 2 or who[0] == who[1]: raise ValueError("需要兩個不同的標註代號")
    for t in tasks:
        f = [folder / SETS[name][1] / w / f"{t['scene']}.json" for w in who]
        for w, x in zip(who, f):
            if not x.exists(): raise ValueError(f"{t['title']}：還沒有 {w} 的標註")
        D = [json.loads(x.read_text(encoding="utf-8")) for x in f]; docs.append(D)
        for w, d in zip(who, D):
            left = sum(not d["cells"].get(c["id"], {}).get("done") for c in t["cells"])
            if left and not partial: raise ValueError(f"{t['title']}：{w} 還有 {left} 格沒標完。確定不補標時，加上 --partial")
    return tasks, docs


# ---- 複核頁 ----
@lru_cache(1)
def remote():
    from make_tasks import DATA, Viewer, load_local
    return Viewer(DATA + "/iceye"), load_local(DATA)


def read_tile(task, z, x, y):
    """先用離線版裡的無損圖磚（與標註者看到的相同），沒有才由遠端讀取。"""
    import cv2
    f = next(H.glob(f"dist/*/tiles/{task['scene']}/{z}/{x}_{y}.webp"), None)
    if f: raw = np.fromfile(f, "uint8")
    else:
        from build_portable import fetch
        viewer, scenes = remote(); raw = np.frombuffer(fetch(viewer, scenes[task["scene"]], task, z, x, y), "uint8")
    a = cv2.imdecode(raw, cv2.IMREAD_UNCHANGED)
    if a.ndim == 3 and a.shape[2] == 4: a[a[..., 3] == 0] = 0
    return a if a.ndim == 2 else a[..., 0]


def picture(S, q, everyone, read=read_tile):
    """一個項目的影像。預設顯示目標附近，圖本身涵蓋兩倍範圍，可切換看周圍。"""
    import cv2
    from build_portable import LEVELS, tile
    t = S["task"]; P = np.array([S["f"](*c) for b in q["members"] for c in ([b["point"]] if b.get("point") else b["corners"])]); lo, hi = P.min(0), P.max(0); c = (lo + hi) / 2; w = max(1000 if t["mode"] == "scan" else 120, 2.5 * float((hi - lo).max()))
    kx = 111320 * math.cos(math.radians(S["origin"][1])); ll = lambda x, y: (S["origin"][0] + x / kx, S["origin"][1] + y / 110574); top = t["image"]["view"]["zoom"] - 1; size = 40075016 * math.cos(math.radians(S["origin"][1])) / 512
    z = max(top - LEVELS + 1, min(top, math.floor(math.log2(1000 * size / (2 * w))))); (x0, y0), (x1, y1) = tile(*ll(c[0] - w, c[1] + w), z), tile(*ll(c[0] + w, c[1] - w), z); X, Y = range(int(x0), int(x1) + 1), range(int(y0), int(y1) + 1)
    big = np.vstack([np.hstack([read(t, z, x, y) for x in X]) for y in Y]); l, u, r, d = (round(512 * v) for v in (x0 - X[0], y0 - Y[0], x1 - X[0], y1 - Y[0])); img = cv2.imencode(".webp", big[u:d, l:r], [cv2.IMWRITE_WEBP_QUALITY, 90])[1].tobytes()
    at = lambda p: [round(512 * (v - o[0]) - k, 1) for v, o, k in zip(tile(*p, z), (X, Y), (l, u))]; W, Q = r - l, d - u; marks = []
    for b in everyone:
        m = dict(key=b["key"], kind=b["kind"], sure=b["sure"], mine=b in q["members"], pts=[at(p) for p in ([b["point"]] if b.get("point") else b["corners"])])
        if all(min(p[i] for p in m["pts"]) < s and max(p[i] for p in m["pts"]) > 0 for i, s in ((0, W), (1, Q))): marks.append(m)
    return dict(src="data:image/webp;base64," + base64.b64encode(img).decode(), w=W, h=Q, marks=marks, metre=round(W / (2 * w), 4), coarse=t["mode"] == "scan")


def review(name, who, tasks, docs, rules, out, read=read_tile):
    data = []
    with ThreadPoolExecutor(6) as pool:
        for t, D in zip(tasks, docs):
            S = analyse(t, D, rules); auto = {q["key"] for q in S["items"] if q.get("area") and q["auto"] == "keep"}; todo = [q for q in S["items"] if not q["auto"] and not auto & set(q["cover"])]; everyone = [b for q in S["items"] for b in q["members"]]
            pics = list(pool.map(lambda q: picture(S, q, everyone, read), todo)); v, i = t["image"]["view"], t["image"]; span = i["high"] - i["low"]
            tone = {k: [(i["low"] + s * span - v["low"]) / (v["high"] - v["low"]) for s in p] for k, p in dict(auto=(0, 1), sea=(-.05, .5), bright=(.4, 1.25)).items()}  # 與標註工具相同
            data.append(dict(scene=t["scene"], title=t["title"], tone=tone, auto=sum(bool(q["auto"]) for q in S["items"]), items=[dict(key=q["key"], names=[b["key"] for b in q["members"]], why=q["why"], area=bool(q.get("area")), same=q.get("same", True), cover=q["cover"], pic=p) for q, p in zip(todo, pics)])); print(f"{t['title']}：自動採用 {data[-1]['auto']} 項，待決定 {len(todo)} 項", flush=True)
    js = json.dumps(dict(set=name, who=who, digest=digest(tasks, docs, rules), scenes=data), ensure_ascii=False).replace("</", "<\\/")
    Path(out).write_text((H / "templates/final_review.html").read_text(encoding="utf-8").replace("__DATA__", js), encoding="utf-8"); return data


def build(j, rules, folder=H):
    """檢查全部場景後才寫檔；已有定稿時拒絕覆蓋。"""
    if j.get("format") != "final-review/1" or j.get("set") not in SETS: raise ValueError("這不是整理分歧的判定檔")
    name = j["set"]; tasks, docs = load(name, j["who"], rules, True, folder); out = folder / SETS[name][2]
    if digest(tasks, docs, rules) != j["digest"]: raise ValueError("標註、格子或配對規則在複核之後變過，判定檔不能用。請重新產生複核頁")
    if out.exists() and any(out.iterdir()): raise ValueError(f"{out.name} 已有定稿，不覆蓋。要重做時，請先把舊資料夾改名保留")
    plan = []
    for t, D in zip(tasks, docs):
        S = analyse(t, D, rules); boxes, audit, close = settle(S, j["decisions"].get(t["scene"], {})); plan.append((t, close, audit, dict(scene=t["scene"], final=True, who=j["who"], digest=j["digest"], locked=j["locked"], built=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), image_version=t["image"]["version"], rule=S["rule"], boxes=boxes, cells={c["id"]: dict(done=c["id"] in S["both"]) for c in t["cells"]}, audit=audit)))
    out.mkdir(exist_ok=True)
    for t, _, _, d in plan: (out / f"{t['scene']}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return out, plan


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]; flags = {x[2:] for x in sys.argv[1:] if x.startswith("--")}; rules = json.loads((H / "score_rules.json").read_text(encoding="utf-8"))
    if flags - {"scan", "a9", "partial"} or {"scan", "a9"} <= flags: raise SystemExit(__doc__)
    if a[:1] == ["review"] and len(a) == 3:
        name = "scan" if "scan" in flags else "a9" if "a9" in flags else ""; who = [w.upper() for w in a[1:]]; tasks, docs = load(name, who, rules, "partial" in flags); out = H / f"final_review_{name + '_' if name else ''}{'_'.join(who)}.html"
        n = sum(len(s["items"]) for s in review(name, who, tasks, docs, rules, out)); print(f"共 {n} 項要決定。已產生 {out}")
    elif a[:1] == ["build"] and len(a) == 2:
        try: j = json.loads(Path(a[1]).read_text(encoding="utf-8"))
        except (OSError, ValueError): raise SystemExit("判定檔無法讀取或不完整，請重新下載")
        out, plan = build(j, rules)
        for t, close, audit, d in plan:
            n = lambda k, s=None: sum(b["kind"] == k and (s is None or b["sure"] == s) for b in d["boxes"]); done = sum(c["done"] for c in d["cells"].values())
            print(f"{t['title']}：{done}/{len(t['cells'])} 格；確定的船 {n('ship', True)}，不確定 {n('ship', False)}，不是船 {n('other')}，不評分區 {n('ignore')}；自動 {sum(x['方式'] == '自動' for x in audit)} 項，複核 {sum(x['方式'] == '複核' for x in audit)} 項")
            for p in close: print(f"  提醒：{p[0]} 和 {p[1]} 很接近，請確認不是同一艘")
        print("定稿已寫入", out)
    else: raise SystemExit(__doc__)


if __name__ == "__main__":
    try: main()
    except ValueError as e: raise SystemExit(str(e))
