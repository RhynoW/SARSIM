"""檢查場景四角的入射角推算：python verify_incidence.py <build_capella 的快取資料夾>

以軌道位置向量直接計算四角視線與橢球法線的夾角，與 place.incidence_at 及「全景共用中心值」比較。
聚束以拍攝中點的衛星位置計算；條帶與滑動聚束取與中心相同都卜勒角的時刻（滑動聚束實際介於兩者之間）。
結果依 place.py 實際使用的作法分列：by_position 依模型位置計算，centre_value（明顯斜視的條帶與滑動聚束）沿用中心值；largest 為誤差最大的角點。"""
import gzip, json, sys
from pathlib import Path
import numpy as np
from pyproj import Transformer
H = Path(__file__).resolve().parent; sys.path[:0] = [str(H.parents[1] / "simulator"), str(H.parents[1] / "iceye_web")]
from build_capella import look, seconds
import capella
from place import incidence_at, metres
E = Transformer.from_crs(4979, 4978, always_xy=True); D = Transformer.from_crs(4978, 4979, always_xy=True)
details = json.loads(gzip.decompress((Path(sys.argv[1]) / "extended.json.gz").read_bytes())); out = {}; who = []
times = {i: q["properties"] for i, q in json.loads(gzip.decompress((Path(sys.argv[1]) / "stac.json.gz").read_bytes())).items()}
for s in json.loads(gzip.decompress((H.parents[1] / "iceye_web/capella.json.gz").read_bytes())):
    if s.get("stated") or s["incidence"] < 10: continue
    d = details[s["id"]]; image, states = d["image"], d["states"]; c = image["center_pixel"]; t = np.array([seconds(q["time"]) for q in states]); P = np.array([q["position"] for q in states]); V = np.array([q["velocity"] for q in states])
    moment = min((seconds(c["center_time"]), seconds(c["center_time"]) - 18, (seconds(times[s["id"]]["start_datetime"]) + seconds(times[s["id"]]["end_datetime"])) / 2), key=lambda m: abs(look(image, states, m)["incidence"] - s["incidence"])); T = np.array(c["target_position"]); height = D.transform(*T)[2]
    if not t[0] <= moment <= t[-1]: continue
    fine = np.linspace(t[0], t[-1], 4001); Q = np.stack([np.interp(fine, t, P[:, k]) for k in range(3)], 1); U = np.stack([np.interp(fine, t, V[:, k]) for k in range(3)], 1); at = np.abs(fine - moment).argmin()
    cosine = lambda X, k=slice(None): np.sum((Q[k] - X) * U[k], -1) / np.linalg.norm(Q[k] - X, axis=-1) / np.linalg.norm(U[k], axis=-1); base = cosine(T)[at]
    for x, y in s["ring"][:-1]:
        X = np.array(E.transform(x, y, height)); k = at if s["mode"] == "spotlight" else np.abs(cosine(X) - base).argmin()
        if s["mode"] != "spotlight" and k in (0, 4000): continue
        up = np.array([np.cos(np.radians(y)) * np.cos(np.radians(x)), np.cos(np.radians(y)) * np.sin(np.radians(x)), np.sin(np.radians(y))]); L = Q[k] - X; true = np.degrees(np.arccos(L @ up / np.linalg.norm(L)))
        ex, ny = metres(y); a = np.radians(s["away"]); offset = ((x - s["reference"][0] + 180) % 360 - 180) * ex * np.sin(a) + (y - s["reference"][1]) * ny * np.cos(a)
        lay = lambda v: 40 / np.tan(np.radians(v)); p = capella.properties({"_entry": s}, None); new = incidence_at(s["incidence"], s["altitude"], offset) if p["sarsim:altitude_km"] else s["incidence"]; R = out.setdefault(s["mode"], {}).setdefault("by_position" if p["sarsim:altitude_km"] else "centre_value", []); who.append((abs(lay(new) - lay(true)), s["id"], s["mode"], "by_position" if p["sarsim:altitude_km"] else "centre_value", s["skew"], s["incidence"])); R.append((abs(new - true), abs(s["incidence"] - true), abs(lay(new) - lay(true)), abs(lay(s["incidence"]) - lay(true))))
table = lambda v: dict(corners=len(v), **{n: dict(p95=round(float(np.percentile(q, 95)), 3), max=round(float(q.max()), 3)) for n, q in zip(("angle_new_deg", "angle_centre_only_deg", "layover_40m_new_m", "layover_40m_centre_only_m"), np.array(v).T)})
summary = {m: dict(table([r for v in b.values() for r in v]), branches={k: table(v) for k, v in b.items()}) for m, b in out.items()}
summary["largest"] = [dict(zip(("layover_40m_error_m", "scene", "mode", "branch", "skew", "incidence"), (round(float(w[0]), 3), *w[1:]))) for w in sorted(who, reverse=True)[:10]]
(H / "verify_incidence.json").write_text(json.dumps(summary, indent=1), encoding="utf8"); print(json.dumps(summary, indent=1))
