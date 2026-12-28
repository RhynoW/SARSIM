"""比較兩人的掃描標註（只標中心點），並計算位置容許距離。規則見 message/090、092。

1. python scan_agreement.py review A B    產生複核頁 scan_review_A_B.html。兩人一起看圖逐對判定，頁面不顯示距離；完成後按「鎖定並下載」
2. python scan_agreement.py report 判定檔.json    檢查標註沒有被改過，再揭示距離、計算容許距離，寫入 scan_agreement.json

可能配對：10 個名義解析單元內所有跨標註者的點對，不限最近。半徑外的可人工補提，須寫理由。原始標點不得更改。
容許距離的第 95 百分位與 20 對門檻，都只用雙方標為「確定的船」的配對；含「不確定」的配對保留在稽核紀錄，只列數量。"""
import base64, hashlib, json, math, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
H = Path(__file__).resolve().parent
NOMINAL = {"SC": 15.0, "SCW": 27.0}  # 名義地面解析度（公尺），規格書 6.0.8 表 2-20，PDF 第 28 頁
SEARCH, FEW, CAP = 10, 20, 60.0      # 搜尋半徑（解析單元）、最少配對數、容許距離上限（公尺）
SAY = {"same": "同一個", "different": "不同", "unclear": "無法判定"}


def nominal(scene): return NOMINAL[scene.rsplit("_", 1)[1]]


def xy(p, origin): return ((p[0] - origin[0]) * 111320 * math.cos(math.radians(origin[1])), (p[1] - origin[1]) * 110574)


def points(doc, task, both):
    """落在兩人都標完的格子裡的船與「不是船」。編號依標註順序，不受之後的判定影響。"""
    out, origin = [], task["cells"][0]["bounds"][:2]
    for b in doc["boxes"]:
        p = b.get("point"); c = p and next((c["id"] for c in task["cells"] if c["id"] in both and c["bounds"][0] <= p[0] < c["bounds"][2] and c["bounds"][1] <= p[1] < c["bounds"][3]), None)
        if c: out.append(dict(kind=b["kind"], sure=b["sure"], lonlat=p, xy=xy(p, origin), cell=c))
    return out


def candidates(A, B, res):
    """半徑內所有可能配對，以及相連成一組的點（同組放在同一張圖審查）。"""
    pairs = [(i, j) for i, a in enumerate(A) for j, b in enumerate(B) if math.dist(a["xy"], b["xy"]) <= SEARCH * res]; group = {}
    for i, j in pairs:
        g = group.get(("A", i), {("A", i)}) | group.get(("B", j), {("B", j)})
        for k in g: group[k] = g
    return pairs, [sorted(g) for g in {id(g): g for g in group.values()}.values()]


def digest(docs):
    """只取標註內容，用來確認複核前後沒有被改過。"""
    keep = [[d["scene"], sorted([b["kind"], b["sure"], b.get("point"), b["corners"]] for b in d["boxes"]), sorted(k for k, c in d["cells"].items() if c.get("done"))] for d in docs]
    return hashlib.sha256(json.dumps(keep, ensure_ascii=False).encode()).hexdigest()


def gather(tasks, store, who):
    out = []
    for t in tasks:
        f = [Path(store) / w / f"{t['scene']}.json" for w in who]
        if not all(x.exists() for x in f): raise SystemExit(f"{t['title']}：還沒有兩人的標註")
        d = [json.loads(x.read_text(encoding="utf-8")) for x in f]; both = {c["id"] for c in t["cells"] if all(q["cells"].get(c["id"], {}).get("done") for q in d)}; A, B = (points(q, t, both) for q in d)
        pairs, groups = candidates(A, B, nominal(t["scene"])); out.append(dict(task=t, docs=d, both=both, A=A, B=B, pairs=pairs, groups=groups))
    return out


def tolerance(pairs):
    """pairs：{景號: [中心差（公尺）]}。傳回 (方法, 正規化第 95 百分位或 None, {景號: (容許距離, 碰到哪個界限)})。"""
    unit = [d / nominal(s) for s, v in pairs.items() for d in v]; enough = len(unit) >= FEW and all(pairs.values()); p = float(np.percentile(unit, 95)) if enough else None; out = {}
    for s in pairs:
        r = nominal(s); raw = p * r if enough else 2 * r; t = min(CAP, max(r, raw)); out[s] = round(t, 2), "上限" if raw > CAP else "下限" if enough and raw < r else "無"
    return "第 95 百分位" if enough else "配對不足，暫用 2 個解析單元", p, out


def evaluate(S, decisions):
    """decisions：{景號: [{a, b, verdict, reason?}]}。先檢查完整與一對一，再算距離。"""
    rows, dist = [], {}
    for s in S:
        k, A, B, V = s["task"]["scene"], s["A"], s["B"], decisions[s["task"]["scene"]]; got = {(v["a"], v["b"]): v for v in V}; same = [q for q, v in got.items() if v["verdict"] == "same"]; extra = [q for q in got if q not in s["pairs"]]
        if len(got) != len(V): raise ValueError("同一對重複判定")
        if set(s["pairs"]) - set(got): raise ValueError(f"{s['task']['title']}：還有配對沒有判定")
        if any(v["verdict"] not in SAY for v in V) or any(not (0 <= a < len(A) and 0 <= b < len(B)) for a, b in got): raise ValueError("判定內容錯誤")
        if any(not str(got[q].get("reason", "")).strip() for q in extra): raise ValueError("補提的配對要寫理由")
        if len({a for a, _ in same}) != len(same) or len({b for _, b in same}) != len(same): raise ValueError("同一個點只能確認一次（一對一）")
        ship = [q for q in same if A[q[0]]["kind"] == B[q[1]]["kind"] == "ship"]; vague = [q for q, v in got.items() if v["verdict"] == "unclear"]; D = {q: math.dist(A[q[0]]["xy"], B[q[1]]["xy"]) for q in got}; firm = [q for q in ship if A[q[0]]["sure"] and B[q[1]]["sure"]]; dist[k] = [D[q] for q in firm]
        used = [{q[n] for q in same} for n in (0, 1)]; dim = [{q[n] for q in vague} - used[n] for n in (0, 1)]; lone = [sum(p["kind"] == "ship" and i not in used[n] | dim[n] for i, p in enumerate(P)) for n, P in enumerate((A, B))]
        rows.append(dict(scene=k, 標題=s["task"]["title"], 名義解析度=nominal(k), 共同格數=len(s["both"]), 標點數=[len(A), len(B)], 船=[sum(p["kind"] == "ship" for p in P) for P in (A, B)], 確認對數=len(ship), 用於容差的對數=len(firm), 含不確定的對數=len(ship) - len(firm), 類別分歧=len([q for q in same if A[q[0]]["kind"] != B[q[1]]["kind"]]), 未配對的船=lone, 歧義對數=len(vague), 歧義點數=[len(x) for x in dim], 補提=len(extra),
                         中心差=sorted(round(D[q], 1) for q in firm), 含不確定的中心差=sorted(round(D[q], 1) for q in ship if q not in firm), 稽核=[dict(a=a, b=b, 判定=SAY[v["verdict"]], 距離=round(D[a, b], 1), 理由=v.get("reason", "")) for (a, b), v in sorted(got.items())]))
    how, p, tol = tolerance(dist)
    for r in rows: r["容許距離"], r["碰到界限"] = tol[r["scene"]]
    return dict(方法=how, 正規化第95百分位=None if p is None else round(p, 3), 合計用於容差的對數=sum(map(len, dist.values())), 合計確認對數=sum(r["確認對數"] for r in rows), 景=rows)


PAGE = """<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8"><title>掃描標註複核</title><style>body{font:18px/1.6 "Microsoft JhengHei",sans-serif;max-width:1100px;margin:auto;padding:20px;color:#14222a}svg{width:100%;max-width:640px;background:#000;display:block}h2{margin-top:36px}.g{border:1px solid #9fb3ba;border-radius:8px;padding:14px;margin:14px 0}select,input,button{font:inherit;padding:4px 8px}button{background:#0b5f73;color:#fff;border:0;border-radius:6px;padding:10px 18px}.bad{color:#a40000;font-weight:bold}summary{cursor:pointer}</style></head><body>
<h1>掃描標註複核</h1><p>兩人一起看圖。依<b>同一個可辨識回波的位置、形狀，以及和附近回波的關係</b>判定。頁面刻意不顯示距離；不要用尺量。兩種解釋都合理，或兩人意見不同，選「無法判定」。原始標點不能修改。</p><p>實線是「船」，虛線是「不確定」，方形是「不是船」。橘色是 __A__，藍色是 __B__。</p><div id="app"></div>
<p id="msg" class="bad" role="status"></p><button id="lock">鎖定並下載判定檔</button><script>const D=__DATA__,SAY=[["","請選擇"],["same","同一個"],["different","不同"],["unclear","無法判定"]],app=document.getElementById("app"),el=(t,h)=>{const e=document.createElement(t);if(h!=null)e.textContent=h;return e},key="scan-review/"+D.digest;let V=JSON.parse(localStorage.getItem(key)||"{}");
const keep=()=>localStorage.setItem(key,JSON.stringify(V)),id=(s,a,b)=>s.scene+"|"+a+"|"+b;
function view(s,c,box,only){const im=s.images[c],w=box[2],r=w/45,ns="http://www.w3.org/2000/svg",g=document.createElementNS(ns,"svg");g.setAttribute("viewBox",box.join(" "));const p=document.createElementNS(ns,"image");for(const[k,v]of Object.entries({href:im.src,x:im.x,y:im.y,width:im.w,height:im.h,preserveAspectRatio:"none"}))p.setAttribute(k,v);p.style.imageRendering="pixelated";g.append(p);
for(const{n,i,q}of only?only.map(q=>({n:q.n,i:q.i,q})):["A","B"].flatMap(n=>s[n].map((q,i)=>({n,i,q})))){const o=n==="A"?"#ff8a4c":"#4da3ff",m=document.createElementNS(ns,q.kind==="ship"?"circle":"rect");if(q.kind==="ship"){m.setAttribute("cx",q.x);m.setAttribute("cy",q.y);m.setAttribute("r",r)}else for(const[k,v]of Object.entries({x:q.x-r,y:q.y-r,width:2*r,height:2*r}))m.setAttribute(k,v);m.setAttribute("fill","none");m.setAttribute("stroke",o);m.setAttribute("stroke-width",r/5);if(!q.sure)m.setAttribute("stroke-dasharray",r/2+" "+r/3);const t=document.createElementNS(ns,"text");t.textContent=n+(i+1);t.setAttribute("x",q.x+(n==="A"?-r*2.6:r*1.2));t.setAttribute("y",q.y-r*.9);t.setAttribute("font-size",r*1.5);t.setAttribute("fill",o);g.append(m,t)}return g}
function choose(s,a,b){const p=el("p"),q=el("select"),k=id(s,a,b);for(const[v,t]of SAY){const o=el("option",t);o.value=v;q.append(o)}q.value=V[k]?.verdict||"";q.onchange=()=>{V[k]={...V[k],verdict:q.value};keep()};p.append(`A${a+1} 和 B${b+1}：`,q);return p}
function draw(){app.replaceChildren();for(const s of D.scenes){app.append(el("h2",s.title));s.groups.forEach((g,n)=>{const b=el("div");b.className="g";b.append(el("b",`第 ${n+1} 組`),view(s,g.cell,g.box,g.members));for(const[x,y]of g.pairs)b.append(choose(s,x,y));app.append(b)});if(!s.groups.length)app.append(el("p","沒有需要判定的配對。"));
const d=el("details"),h=el("summary","掃過全格，補提漏掉的配對");d.append(h);for(const c of Object.keys(s.images))d.append(view(s,c,s.images[c].cell));const f=el("p"),a=el("select"),b=el("select"),r=el("input"),go=el("button","補提這一對");s.A.forEach((_,i)=>{const o=el("option","A"+(i+1));o.value=i;a.append(o)});s.B.forEach((_,i)=>{const o=el("option","B"+(i+1));o.value=i;b.append(o)});r.placeholder="理由（必填）";r.size=30;go.onclick=()=>{const k=id(s,a.value,b.value);if(a.value===""||b.value===""||!r.value.trim()){h.after(el("p","請選兩個點並填寫理由。"));return}if(s.groups.some(g=>g.pairs.some(p=>p[0]==a.value&&p[1]==b.value))||V[k]){msg.textContent="這一對已經在清單裡。";return}V[k]={verdict:"",reason:r.value.trim(),extra:1};keep();draw()};f.append(a," ",b," ",r," ",go);d.append(f);app.append(d);
for(const k of Object.keys(V))if(V[k].extra&&k.startsWith(s.scene+"|")){const[,x,y]=k.split("|"),p=choose(s,+x,+y),z=el("button","取消補提");z.onclick=()=>{delete V[k];keep();draw()};p.append(` 補提理由：${V[k].reason} `,z);app.append(p)}}}
const msg=document.getElementById("msg");draw();document.getElementById("lock").onclick=()=>{msg.textContent="";const out={};for(const s of D.scenes){const L=[],A=new Set,B=new Set;for(const[a,b]of[...s.groups.flatMap(g=>g.pairs),...Object.keys(V).filter(k=>V[k].extra&&k.startsWith(s.scene+"|")).map(k=>k.split("|").slice(1).map(Number))]){const v=V[id(s,a,b)];if(!v?.verdict){msg.textContent=`${s.title}：A${a+1} 和 B${b+1} 還沒判定。`;return}if(v.verdict==="same"){if(A.has(a)||B.has(b)){msg.textContent=`${s.title}：同一個點只能確認一次。請檢查 A${a+1}、B${b+1}。`;return}A.add(a);B.add(b)}L.push({a,b,verdict:v.verdict,...(v.reason?{reason:v.reason}:{})})}out[s.scene]=L}
const x=document.createElement("a"),u=URL.createObjectURL(new Blob([JSON.stringify({format:"scan-review/1",who:D.who,digest:D.digest,locked:new Date().toISOString(),decisions:out},null,1)],{type:"application/json"}));x.href=u;x.download=`掃描判定_${D.who.join("_")}.json`;x.click();setTimeout(()=>URL.revokeObjectURL(u),10000);msg.textContent="已下載。接著執行 scan_agreement.py report。"}</script></body></html>"""


def load_tile(scene, task, z, x, y, viewer):
    """先用掃描離線版裡的無損圖磚（與標註者看到的相同），沒有才由遠端讀取。"""
    import cv2
    from build_portable import fetch
    f = next(H.glob(f"dist/ICEYE掃描練習_*/tiles/{task['scene']}/{z}/{x}_{y}.webp"), None); return cv2.imdecode(np.fromfile(f, "uint8") if f else np.frombuffer(fetch(viewer, scene, task, z, x, y), "uint8"), cv2.IMREAD_COLOR)


def picture(scene, task, cell, viewer):
    """一格的影像（四周多留 15%），以及經緯度 → 圖上像素的換算。使用和標註時相同的灰階。"""
    import cv2
    from build_portable import PAD, tile
    v = task["image"]["view"]; z = v["zoom"] - 1; w, s, e, n = cell["bounds"]; a, b = (e - w) * PAD, (n - s) * PAD; (x0, y0), (x1, y1) = tile(w - a, n + b, z), tile(e + a, s - b, z); X, Y = range(int(x0), int(x1) + 1), range(int(y0), int(y1) + 1)
    big = np.vstack([np.hstack([load_tile(scene, task, z, x, y, viewer) for x in X]) for y in Y]); at = lambda lon, lat: tuple(512 * (p - q[0]) for p, q in zip(tile(lon, lat, z), (X, Y)))
    l, t, r, d = (round(512 * q) for q in (x0 - X[0], y0 - Y[0], x1 - X[0], y1 - Y[0])); png = cv2.imencode(".png", cv2.cvtColor(big[t:d, l:r], cv2.COLOR_BGR2GRAY))[1].tobytes(); c0, c1 = at(w, n), at(e, s)
    return dict(src="data:image/png;base64," + base64.b64encode(png).decode(), x=0, y=0, w=r - l, h=d - t, cell=[c0[0] - l, c0[1] - t, c1[0] - c0[0], c1[1] - c0[1]]), lambda p: (lambda q: (q[0] - l, q[1] - t))(at(*p))


def review(S, who, out, viewer=None, scenes=None):
    data, pool = [], ThreadPoolExecutor(6)  # 影像由遠端讀取，逐格等待太慢
    for s in S:
        t = s["task"]; cells = {c["id"]: c for c in t["cells"] if c["id"] in s["both"]}; P = dict(zip(cells, pool.map(lambda c: picture(scenes[t["scene"]], t, c, viewer), cells.values()))); print(t["title"], len(P), "格影像完成", flush=True); off = {}; y = 0
        for k, (im, _) in P.items(): off[k] = y; im["y"] = y; im["cell"][1] += y; y += im["h"] + 200  # 各格上下錯開，共用一個座標系
        put = lambda q: dict(kind=q["kind"], sure=q["sure"], **dict(zip("xy", (lambda u: (round(u[0], 2), round(u[1] + off[q["cell"]], 2)))(P[q["cell"]][1](q["lonlat"]))))); A, B = [put(q) for q in s["A"]], [put(q) for q in s["B"]]; groups = []
        for g in s["groups"]:
            Q = [(n, i, (s["A"] if n == "A" else s["B"])[i]) for n, i in g]; k = Q[0][2]["cell"]; m = [dict(kind=q["kind"], sure=q["sure"], n=n, i=i, x=u[0], y=u[1] + off[k]) for n, i, q in Q for u in [P[k][1](q["lonlat"])]]  # 跨格的組也畫在同一張圖上
            x0, x1, y0, y1 = min(q["x"] for q in m), max(q["x"] for q in m), min(q["y"] for q in m), max(q["y"] for q in m); w = max(x1 - x0, y1 - y0) + 60
            groups.append(dict(cell=k, box=[(x0 + x1 - w) / 2, (y0 + y1 - w) / 2, w, w], members=m, pairs=[p for p in s["pairs"] if ("A", p[0]) in g]))
        data.append(dict(scene=t["scene"], title=t["title"], images={k: v[0] for k, v in P.items()}, A=A, B=B, groups=groups))
    js = json.dumps(dict(who=who, digest=digest([d for s in S for d in s["docs"]]), scenes=data), ensure_ascii=False).replace("</", "<\\/"); Path(out).write_text(PAGE.replace("__A__", who[0]).replace("__B__", who[1]).replace("__DATA__", js), encoding="utf-8")


def report(path, tasks, store):
    j = json.loads(Path(path).read_text(encoding="utf-8")); S = gather(tasks, store, j["who"])
    if digest([d for s in S for d in s["docs"]]) != j["digest"]: raise SystemExit("標註在複核之後被改過，判定檔不能用")
    return dict(who=j["who"], locked=j["locked"], digest=j["digest"], **evaluate(S, j["decisions"]))


if __name__ == "__main__":
    tasks, store = json.loads((H / "tasks_scan.json").read_text(encoding="utf-8")), H / "labels_scan"
    if sys.argv[1:2] == ["review"] and len(sys.argv) == 4:
        from make_tasks import DATA, Viewer, load_local
        who = [w.upper() for w in sys.argv[2:4]]; out = H / f"scan_review_{'_'.join(who)}.html"; review(gather(tasks, store, who), who, out, Viewer(DATA + "/iceye"), load_local(DATA)); print("已產生", out)
    elif sys.argv[1:2] == ["report"] and len(sys.argv) == 3:
        try: r = report(sys.argv[2], tasks, store)
        except ValueError as e: raise SystemExit(str(e))
        (H / "scan_agreement.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8"); print(f"{r['方法']}；用於容差 {r['合計用於容差的對數']} 對（雙方都確定），確認為同一艘 {r['合計確認對數']} 對；正規化第 95 百分位 {r['正規化第95百分位']}")
        for q in r["景"]: print(*(f"{k}：{v}" for k, v in q.items() if k not in ("scene", "稽核")), sep="\n  ")
        print("百分位只描述兩人都認出的目標；漏標與分歧看「未配對的船」。")
    else: raise SystemExit(__doc__)
