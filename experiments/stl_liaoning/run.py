"""以現成的 STL 模型測試 SAR 模擬，並與照片建立的模型比較。用法：python -X utf8 run.py <模型.stl>"""
import json, sys, time
from pathlib import Path
import cv2, numpy as np, trimesh
H = Path(__file__).parent; sys.path.insert(0, str(H.parents[1] / "simulator"))
from import_stl import clean
from sar import Shot, composite, picture, simulate

LENGTH, WIDTH = 304.5, 75.
m = trimesh.load(sys.argv[1], file_type="stl"); parts = m.split(only_watertight=False)
hull = max(parts, key=lambda p: p.extents[0]); aside = [p for p in parts if p.bounds[0][1] > 60]          # 船外的展示用戰機
ship = trimesh.util.concatenate([p for p in parts if p.bounds[0][1] <= 60]); e = ship.extents
dims = [LENGTH, WIDTH, round(float(e[2] * LENGTH / e[0]), 1)]
print("面數", len(m.faces), "→", len(ship.faces), "移除零件", len(aside), "原始長寬高", e.round(1), "採用", dims, "等比例寬", round(e[1] * LENGTH / e[0], 1))
raw = ship.vertices.copy(), ship.faces
t, _, _ = clean(sys.argv[1], LENGTH, 60, (20, 20.1)); v, f = t.reshape(-1, 3), np.arange(3 * len(t)).reshape(-1, 3)
dims[2] = round(float(np.ptp(v[:, 2])), 1)
photo = H.parents[1] / "simulator/models/768248278b0e"; meta = json.loads((photo / "meta.json").read_text(encoding="utf8")); z = np.load(photo / f"mesh_{meta['chosen']:02}.npz")
CASES = {f"h{h:03}_i{i}": dict(heading=h, incidence=i) for h, i in [(0, 35), (45, 35), (90, 35), (180, 35), (45, 20), (45, 55)]}
out, log = {}, {}
for who, (V, F, D) in dict(stl=(v, f, dims), raw=(*raw, dims), photo=(z["v"] @ np.array(meta["turn"], float).T, z["f"], meta["dims"])).items():
    for name, c in CASES.items():
        if who != "stl" and c["incidence"] != 35: continue
        t = time.time(); R = simulate(V, F, D, Shot(looks=4, **c)); k = f"{who}_{name}"; P = R["parts"].sum((1, 2))
        log[k] = dict(seconds=round(time.time() - t, 2), shape=R["info"]["shape"], device=R["info"]["device"], coarse=bool(R["info"]["coarse"]), bounce_share=(P / P.sum()).round(3).tolist(), finite=bool(np.isfinite(R["power"]).all())); print(k, log[k])
        out[k] = picture(R["power"]); cv2.imencode(".png", out[k])[1].tofile(H / f"{k}.png"); cv2.imencode(".png", composite(R["parts"])[..., ::-1])[1].tofile(H / f"{k}_parts.png")
R = simulate(v, f, dims, Shot(looks=4, heading=45, range_res=.5, azimuth_res=.5)); cv2.imencode(".png", picture(R["power"]))[1].tofile(H / "stl_h045_i35_50cm.png"); print("0.5 m", R["info"]["shape"], R["info"]["coarse"])
(H / "result.json").write_text(json.dumps(dict(dims=dims, faces=len(f), runs=log), ensure_ascii=False, indent=1), encoding="utf8")

def sheet(keys, cols, path, w=620, h=620):
    T = []
    for k in keys:
        a = cv2.imread(str(H / f"{k}.png")); s = min(w / a.shape[1], (h - 30) / a.shape[0]); a = cv2.resize(a, None, fx=s, fy=s, interpolation=cv2.INTER_AREA); t = np.full((h, w, 3), 25, "uint8"); y, x = 30 + (h - 30 - a.shape[0]) // 2, (w - a.shape[1]) // 2; t[y:y + a.shape[0], x:x + a.shape[1]] = a; cv2.putText(t, k, (8, 22), 0, .65, (0, 220, 255), 2); T.append(t)
    cv2.imencode(".png", np.vstack([np.hstack(T[i:i + cols]) for i in range(0, len(T), cols)]))[1].tofile(H / path)
sheet([f"stl_{k}" for k in CASES], 3, "sheet_stl.png")
q = ["h000_i35", "h045_i35", "h090_i35"]; sheet([f"stl_{k}" for k in q] + [f"raw_{k}" for k in q] + [f"photo_{k}" for k in q], 3, "sheet_compare.png")
sheet(["stl_h045_i35", "stl_h045_i35_parts"], 2, "sheet_parts.png", 900, 900)
