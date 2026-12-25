"""以兩種獨立資料檢查目錄的雷達方向：python verify_azimuth.py <build_capella 的快取資料夾>

orbit：由衛星位置向量與場景中心直接計算（檢查組的目錄值取自產品標示的 view:azimuth，兩者來源不同）。
side：只用產品標示的升降軌、左右視與軌道傾角，推算正側視時的方向；沒有考慮地球自轉與殘餘斜視，因此只能分辨有沒有弄反。"""
import gzip, json, sys
from pathlib import Path
import numpy as np
H = Path(__file__).resolve().parent; sys.path.insert(0, str(H.parents[1] / "iceye_web"))
from build_capella import look, seconds
C = Path(sys.argv[1]); read = lambda n: json.loads(gzip.decompress((C / f"{n}.json.gz").read_bytes())); details, items = read("extended"), read("stac"); gap = lambda a, b: abs((a - b + 180) % 360 - 180)
out = {g: dict(orbit=[], side=[]) for g in ("control", "stated")}
for s in json.loads(gzip.decompress((H.parents[1] / "iceye_web/capella.json.gz").read_bytes())):
    if not s.get("stated") and abs(s["skew"]) >= .1: continue      # 明顯斜視者不適用 side
    p, d = items[s["id"]]["properties"], details[s["id"]]; q = d["states"][len(d["states"]) // 2]; r = np.array(q["position"]); h = np.cross(r, np.array(q["velocity"]) + np.cross([0, 0, 7.2921159e-5], r))
    track = np.degrees(np.arcsin(np.clip(h[2] / np.linalg.norm(h) / np.cos(np.radians(s["lat"])), -1, 1))); track = track if p["sat:orbit_state"] == "ascending" else 180 - track
    g = out["stated" if s.get("stated") else "control"]; g["side"].append(gap(track + (90 if p["sar:observation_direction"] == "right" else -90), s["away"])); g["orbit"].append(gap(look(d["image"], d["states"], seconds(d["image"]["center_pixel"]["center_time"]))["away"], s["away"]))
summary = {g: {k: dict(scenes=len(v), median=round(float(np.median(v)), 2), max=round(float(max(v)), 2), over_90=int(sum(x > 90 for x in v))) for k, v in m.items()} for g, m in out.items()}
(H / "verify_azimuth.json").write_text(json.dumps(summary, indent=1), encoding="utf8"); print(json.dumps(summary, indent=1))
