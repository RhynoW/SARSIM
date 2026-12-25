"""真實影像中的艦艇與艦艇庫模擬比較：（cut 需要 sarpy，match 需要模擬環境）

影像：Umbra Open Data 2024-02-06，湛江，CC BY 4.0。入射角 48.12°，斜視，每公尺高度的疊掩為方位 +0.313 m、地距 −0.897 m。
只取三艘輪廓完整且船側沒有並靠船隻的船。艦型由外形與尺寸推定，影像本身沒有標示，也沒有其他來源確認。
1. python ships.py cut <SICD> <資料夾>：投影到地面，存成 ship*.npy（0.5 m／像素，向右為飛行方向、向下遠離雷達）。
2. python ships.py match <資料夾>：12 型都用公開尺寸模擬，與真實影像比相關係數，看推定的艦型是否排第一。"""
import json, math, sys
from pathlib import Path
import cv2, numpy as np
H = Path(__file__).resolve().parent; G = .5
SHIPS = {"A": (90, 145, "071", 172.2), "B": (200, 122, "071", 172.2), "C": (305, 95, "075", 169.7)}      # 縮圖位置、推定艦型、由輪廓量得的船頭方向（順時針，度）
INC, SKEW = 48.12, .313


def cut(path, out):
    from sarpy.geometry.geocoords import enu_to_ecf, geodetic_to_ecf
    from sarpy.geometry.point_projection import ground_to_image
    from sarpy.io.complex.converter import open_complex
    from scipy.ndimage import map_coordinates
    r = open_complex(path); m = r.sicd_meta; c = m.SCPCOA; llh = geodetic_to_ecf(m.GeoData.SCP.LLH.get_array()); az = math.radians(c.AzimAng); s = -np.array([math.sin(az), math.cos(az)]); e = np.array([-s[1], s[0]])
    pix = lambda en, up=0.: ground_to_image(enu_to_ecf(np.c_[en, np.full(len(en), up)], llh), m)[0]; E = np.array([[a, b] for a in (-2000, 0, 2000) for b in (-2000, 0, 2000)], float); J = np.linalg.lstsq(np.c_[E, np.ones(9)], pix(E), rcond=None)[0]; dr, da, g = m.Grid.Row.SS / math.sin(math.radians(c.IncidenceAng)), m.Grid.Col.SS, 3.528
    for k, (x, y, *_) in SHIPS.items():
        en = np.linalg.solve(J[:2].T, np.array([(430 * g + y * 2.5) / dr, (280 * g + x * 2.5) / da]) - J[2]); yy, xx = np.mgrid[-90:90:G, -150:150:G]; rc = pix(en + xx.reshape(-1, 1) * e + yy.reshape(-1, 1) * s); o = np.floor(rc.min(0)).astype(int) - 3; q = np.ceil(rc.max(0)).astype(int) + 4
        a = cv2.blur(np.abs(r[o[0]:q[0], o[1]:q[1]]).astype("float32") ** 2, (2, 2)); np.save(out / f"ship{k}.npy", map_coordinates(a, (rc - o).T, order=1).reshape(xx.shape))


def match(out):
    sys.path.insert(0, str(H.parents[1] / "simulator")); from sar import Shot, simulate
    M = {}; R = {}
    for p in (H.parents[1] / "simulator" / "models").glob("*/meta.json"):
        m = json.loads(p.read_text(encoding="utf8"))
        if m.get("fleet"): z = np.load(p.parent / f"mesh_{m['chosen']:02}.npz"); M[m["fleet"]] = (z["v"] @ np.array(m["turn"], float).T, z["f"], m["dims"])
    # 比較前都做相同處理：3 m 平滑、取對數、截去最暗的海面與最亮的 0.5%
    def prep(p): q = np.log10(cv2.GaussianBlur(p.astype("float32"), (0, 0), 3 / G) + 1e-12); b = np.median(np.sort(q.ravel())[:q.size // 2]); return np.clip(q - b, .15, 2.) - .15
    pics = {}
    for k, (_, _, guess, h) in SHIPS.items():
        a = np.load(out / f"ship{k}.npy"); A = prep(a); rows = []
        for f, (v, t, d) in M.items():
            for name, hd in (("measured", h), ("reversed", h + 180)):
                q = simulate(v, t, d, Shot(incidence=INC, heading=hd, range_res=1., azimuth_res=.975, looks=2, skew=SKEW, surface="sea")); p = cv2.resize(q["power"].astype("float32"), None, fx=q["px"][1] / G, fy=q["px"][0] / G, interpolation=cv2.INTER_AREA); B = prep(p); on = np.argwhere(B > .1); (y0, x0), (y1, x1) = np.maximum(on.min(0) - 20, 0), on.max(0) + 20; B = B[y0:y1, x0:x1]
                big = cv2.copyMakeBorder(A, 200, 200, 200, 200, cv2.BORDER_CONSTANT, value=0.); c = cv2.matchTemplate(big, B.astype("float32"), cv2.TM_CCOEFF_NORMED); _, s, _, (x, y) = cv2.minMaxLoc(c); rows.append((round(float(s), 3), f, name)); pics[k, f, name] = p[y0:y1, x0:x1], x - 200, y - 200
        rows.sort(reverse=True); R[k] = dict(guess=guess, rank=1 + sorted({r[1]: max(q[0] for q in rows if q[1] == r[1]) for r in rows}.items(), key=lambda t: -t[1]).index((guess, max(q[0] for q in rows if q[1] == guess))), order=rows); print(k, guess, "名次", R[k]["rank"], rows[:8])
    see = lambda p: (np.clip((np.log10(p + 1e-12) - np.median(np.log10(p + 1e-12))) / 2.2 + .15, 0, 1) * 255).astype("uint8"); W = []
    for k, (_, _, g, _) in SHIPS.items():
        a = np.load(out / f"ship{k}.npy"); p, x, y = pics[k, g, "measured"]; c = np.full(a.shape, np.median(p), "float32"); ys, xs = max(y, 0), max(x, 0); t = p[ys - y:, xs - x:][:a.shape[0] - ys, :a.shape[1] - xs]; c[ys:ys + t.shape[0], xs:xs + t.shape[1]] = t
        W.append(np.hstack([cv2.putText(see(q), s, (6, 22), 0, .6, 255, 1, cv2.LINE_AA) for q, s in ((a, f"REAL {k}  Umbra 2024-02-06 CC BY 4.0"), (c, f"SIMULATED {g} (class inferred from size)"))]))
    cv2.imwrite(str(H / "ships.jpg"), np.vstack(W), [cv2.IMWRITE_JPEG_QUALITY, 88]); (H / "ships.json").write_text(json.dumps(R, indent=1), encoding="utf8")


if __name__ == "__main__": cut(sys.argv[2], Path(sys.argv[3])) if sys.argv[1] == "cut" else match(Path(sys.argv[2]))
