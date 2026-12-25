"""同一座儲油槽，由疊掩與由陰影各推算一次槽高，兩者應相同：python tank_heights.py <mailiao SICD> <u06（鹿特丹）SICD>（需要 sarpy）

影像先以 SICD 正規投影轉到地面（高度取場景中心），因此斜視影像也適用。槽的三個圓半徑相同：槽底近側弧（二次反射）、槽頂近側弧（沿疊掩方向位移）、陰影遠側弧（沿遠離雷達方向位移 H·tanθ）。
步驟：由前兩條弧求中心、半徑與疊掩槽高；固定中心與半徑後，只用陰影邊界再求一次槽高。假設地面水平。"""
import json, math, sys
from pathlib import Path
import cv2, numpy as np
from scipy.ndimage import map_coordinates
from sarpy.geometry.geocoords import enu_to_ecf, geodetic_to_ecf
from sarpy.geometry.point_projection import ground_to_image
from sarpy.io.complex.converter import open_complex
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "simulator"))
HALF, STEP = 120, .75
MAILIAO = [(c * 5 + 2, r * 5 + 2) for c, r in ((401, 424), (450, 415), (481, 437), (509, 458), (489, 485), (539, 481), (429, 441), (520, 508), (549, 528), (599, 523), (578, 549), (610, 573), (409, 536), (437, 557), (468, 576), (489, 550), (519, 573), (547, 590), (499, 598), (527, 621), (578, 615), (606, 634), (558, 641), (586, 661), (638, 594), (658, 567), (629, 543), (571, 501))]
ROTTERDAM = ((335, 285), (450, 330), (565, 345), (655, 385), (705, 400), (350, 380), (465, 385), (678, 465), (722, 478), (692, 535), (738, 548), (575, 500), (780, 460), (370, 545), (410, 555), (405, 625), (527, 640), (620, 610), (640, 690), (420, 690), (543, 725), (240, 640), (260, 705), (140, 320), (75, 300), (262, 410), (372, 840), (455, 865), (385, 925), (470, 940), (548, 920), (237, 800), (270, 850), (578, 1155), (497, 1110), (458, 1160), (375, 1195), (443, 1218), (218, 1150), (288, 1175))      # u06 縮圖（1.6 m／像素，起點見 main）

CLEAR = {0: [(113, 197, 48)], 2: [(120, 195, 50)], 3: [(147, 170, 33)], 4: [(140, 170, 33)], 6: [(127, 205, 48)], 7: [(142, 155, 33)], 8: [(143, 157, 33)], 9: [(143, 165, 33)], 10: [(142, 165, 33)], 12: [(147, 157, 37), (175, 72, 37)], 13: [(135, 165, 38)], 16: [(118, 200, 48)], 18: [(138, 158, 48)], 23: [(147, 155, 46)], 25: [(132, 165, 47)], 26: [(135, 175, 50)], 29: [(138, 167, 45)], 30: [(135, 160, 52)], 32: [(62, 235, 45)], 33: [(133, 185, 48)], 34: [(145, 178, 50)]}      # 陰影完整的槽：在投影後小圖上人工給的陰影中心與半徑（0.8 m／像素）


def measure(a, x0, y0, r0, T, lay):
    """(1) 整圈槽頂圓環＋槽底近側弧 → 中心、半徑、槽高 H（只用疊掩）。(2) 每個方位各自找陰影由暗轉亮的位置，減去公式值 H·tanθ，取中位數。(2) 的結果不影響 (1)。"""
    from scipy.optimize import differential_evolution
    dim, G = np.minimum(a, 3.), np.radians(np.arange(0, 360, 4)); G = G[np.abs(np.sin(G)) > .12]; near = G[(np.cos(G) < -.35)]
    at = lambda cx, cy, rad, g: map_coordinates(dim, [(cy + rad * np.cos(g) + HALF) / STEP, (cx + rad * np.sin(g) + HALF) / STEP], order=1, mode="nearest")
    ridge = lambda cx, cy, rad, g: np.mean(at(cx, cy, rad, g)) - .5 * np.mean(at(cx, cy, rad - 4, g) + at(cx, cy, rad + 4, g))
    q = differential_evolution(lambda v: -(ridge(v[0] + lay[0] * v[3], v[1] + lay[1] * v[3], v[2], G) + ridge(v[0], v[1], v[2], near)), [(x0 - 9, x0 + 9), (y0 - 14, y0 + 26), (r0 - 5, r0 + 5), (19, 27)], seed=0, popsize=30, maxiter=200, tol=1e-7); cx, cy, rad, H = q.x
    t = np.arange(0, 2.2 * H * T + 6, .5); D = []
    for g in np.radians(np.r_[np.arange(-56, -9, 4), np.arange(10, 57, 4)]):
        z = np.mean([map_coordinates(dim, [(cy + rad * np.cos(h) + t + HALF) / STEP, (cx + rad * np.sin(h) + 0 * t + HALF) / STEP], order=1, mode="nearest") for h in (g - .03, g, g + .03)], 0); w = 8
        k = max(range(w, len(t) - w), key=lambda k: z[k:k + w].mean() - z[k - w:k].mean()); step = z[k:k + w].mean() - z[k - w:k].mean()
        if step > .2 and z[k - w:k].mean() < .75 * z[k:k + w].mean() and 0 < k - w and k + w < len(t) - 1: D.append(float(t[k] - H * T))      # 要由明顯的暗轉為地面亮度
    return dict(center=[round(float(cx), 1), round(float(cy), 1)], radius=round(float(rad), 1), height=round(float(H), 1), score=round(float(-q.fun), 2), shadow_excess=round(float(np.median(D)), 1) if len(D) > 7 else None, spread=round(float(np.subtract(*np.percentile(D, [75, 25]))), 1) if len(D) > 7 else None, angles=len(D))


def run(path, centers, name, start=None):
    r = open_complex(path); m = r.sicd_meta; c = m.SCPCOA; llh = geodetic_to_ecf(m.GeoData.SCP.LLH.get_array()); T = math.tan(math.radians(c.IncidenceAng)); az = math.radians(c.AzimAng); s = -np.array([math.sin(az), math.cos(az)])      # s：遠離雷達（東、北）
    amp = np.sqrt(cv2.blur(np.abs(r[:, :]).astype("float32") ** 2, (3, 3))); pix = lambda en, up=0.: ground_to_image(enu_to_ecf(np.c_[en, np.full(len(en), up)], llh), m)[0]
    J = np.linalg.lstsq(np.c_[(E := np.array([[a, b] for a in (-1500, 0, 1500) for b in (-1500, 0, 1500)], float)), np.ones(9)], pix(E), rcond=None)[0]; L = np.linalg.solve(J[:2].T, (pix(np.zeros((1, 2)), 20.) - pix(np.zeros((1, 2))))[0]) / 20      # 每公尺高度的疊掩位移（東、北）
    e2 = np.array([-s[1], s[0]]); lay = np.array([L @ e2, L @ s]); y, x = np.mgrid[-HALF:HALF + STEP:STEP, -HALF:HALF + STEP:STEP]; R = []; crops = []      # 影像座標：x 沿 e2、y 沿 s（向下遠離雷達）
    print(name, "入射角", round(c.IncidenceAng, 2), "疊掩位移／公尺高", lay.round(3), "正側視應為", round(-1 / T, 3))
    for q, (col, row) in enumerate(centers):
        en = np.linalg.solve(J[:2].T, np.array([row, col]) - J[2]); P = en + x.reshape(-1, 1) * e2 + y.reshape(-1, 1) * s; rc = pix(P); a = map_coordinates(amp, rc.T, order=1, mode="nearest").reshape(x.shape); a = np.minimum(a / np.median(a), 6); crops.append(a)
        for x0, y0, r0, *_ in ([(0., 6., 43.)] if start is None else start.get(q, [])): R.append(dict(tank=q, **measure(a, x0, y0, r0, T, lay)))
    return dict(name=name, incidence=round(c.IncidenceAng, 2), layover_per_metre=lay.round(4).tolist(), tanks=R), crops


def draw(d, crops, path):
    """藍＝槽底、黃＝槽頂、紅＝公式預測的陰影終點、綠＝實際量到的終點。"""
    T, lay, W = math.tan(math.radians(d["incidence"])), d["layover_per_metre"], []
    for t in d["tanks"]:
        v = cv2.cvtColor((np.clip(crops[t["tank"]] / 3, 0, 1) ** .7 * 255).astype("uint8"), cv2.COLOR_GRAY2BGR); (cx, cy), r, H = t["center"], t["radius"], t["height"]; f = lambda x, y: (int((x + HALF) / STEP * 8), int((y + HALF) / STEP * 8)); R = int(r / STEP * 8)
        for (x, y), c, a in (((cx, cy), (255, 120, 0), (180, 360)), ((cx + lay[0] * H, cy + lay[1] * H), (0, 220, 255), (0, 360)), ((cx, cy + H * T), (0, 0, 255), (20, 160))) + ((((cx, cy + H * T + t["shadow_excess"]), (0, 255, 0), (30, 150)),) if t["shadow_excess"] is not None else ()): cv2.ellipse(v, f(x, y), (R, R), 0, *a, c, 1, cv2.LINE_AA, 3)
        W.append(cv2.putText(v, f"{t['tank']} H{H} d{t['shadow_excess']}", (4, 16), 0, .5, (255, 255, 255), 1))
    n = 6; W += [np.zeros_like(W[0])] * (-len(W) % n); cv2.imwrite(str(path), np.vstack([np.hstack(W[i:i + n]) for i in range(0, len(W), n)]))


if __name__ == "__main__":
    import pickle
    out = Path(sys.argv[3]); x0, y0 = 330 * 4.038, 180 * 4.038; res = {}
    ro = open_complex(sys.argv[2]).sicd_meta; dr, da = ro.Grid.Row.SS / math.sin(math.radians(ro.SCPCOA.IncidenceAng)), ro.Grid.Col.SS
    for name, p, C, start in (("mailiao", sys.argv[1], MAILIAO, None), ("rotterdam", sys.argv[2], [((x0 + a * 1.6) / da, (y0 + b * 1.6) / dr) for a, b in ROTTERDAM], {k: [((x - 150) * .8, (y - 157) * .8, w * .8) for x, y, w in v] for k, v in CLEAR.items()})):
        d, crops = run(p, C, name, start); res[name] = d; pickle.dump(crops, open(out / f"{name}.pkl", "wb"))
        draw(d, crops, out / f"{name}.png")
        for t in d["tanks"]: print(t)
        ok = [t for t in d["tanks"] if t["shadow_excess"] is not None and t["spread"] <= 4 and t["score"] > 1.1 and 19.3 < t["height"] < 26.7]; v = np.array([t["shadow_excess"] for t in ok]); big = np.array([t["shadow_excess"] for t in ok if t["radius"] > 35])
        d["summary"] = dict(used=len(ok), median_excess=round(float(np.median(v)), 1), large=len(big), large_median_excess=round(float(np.median(big)), 1), large_range=[float(big.min()), float(big.max())], large_mean_sem=[round(float(big.mean()), 1), round(float(big.std(ddof=1) / len(big) ** .5), 1)], median_radius_large=round(float(np.median([t["radius"] for t in ok if t["radius"] > 35])), 1), median_height=round(float(np.median([t["height"] for t in ok])), 1)); print(d["summary"])
    (out / "tanks.json").write_text(json.dumps(res, indent=1), encoding="utf8")
