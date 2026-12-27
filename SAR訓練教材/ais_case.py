"""第 7 單元的 AIS 對照案例：python ais_case.py（需要專案的 detection 與 iceye_web，並會線上讀取影像）。

影像：ICEYE Open Data（CC BY 4.0），DJ0X82，2025-08-13 10:31 UTC，密西西比河三角洲。
AIS：NOAA、BOEM 與美國海岸防衛隊的 MarineCadastre 2025 年逐日檔，ais_case.csv 是其中四艘船的摘錄。
作法：把 AIS 位置內插到該船的成像時刻，換算成影像的列（距離向）與行（方位向），再和影像中的亮區比較。
方位位移的預測只用 AIS 的航速航向與檔案的軌道參數，沒有用影像調整過。"""
import csv, math
from datetime import datetime
import cv2, numpy as np
from scipy import ndimage
from figures import H, chip, db, plt, save_png, INK, SOFT
from detect import resources, Scene
SCENE, HALF = "DJ0X82", 260
sec = lambda x: datetime.fromisoformat(x.replace("Z", "")).timestamp()


def east_north(a, b): return np.array([(b[0] - a[0]) * 111320 * math.cos(math.radians(a[1])), (b[1] - a[1]) * 110574])


def run():
    S, v, o = resources(); s = Scene(next(r for k, r in S.items() if f"_{SCENE}_20250813" in k), v, o); L, m, (nr, nc) = s.product.locator, s.meta, s.product.shape
    t0, t1 = sec(m["iceye:zero_doppler_start_datetime"]), sec(m["iceye:zero_doppler_end_datetime"]); orbit = m["iceye:orbit_states"]; speed = math.hypot(*orbit[len(orbit) // 2]["velocity"])
    at = lambda r, c: [float(a[0]) for a in L.to_lonlat(np.array([r]), np.array([c]))]
    look = east_north(at(nr / 2, nc / 2), at(nr / 2 + 1000, nc / 2)); look /= np.hypot(*look)  # 列增加 = 遠離雷達
    for row, k in ((0, "near"), (nr, "far")): assert abs(np.polyval(m["iceye:incidence_angle_coeffs"][::-1], row) - m[f"iceye:incidence_angle_{k}"]) < .01
    ships = {}
    for r in csv.DictReader(open(H / "ais_case.csv", encoding="utf8")): ships.setdefault(r["name"], []).append((sec(r["time_utc"]), float(r["lon"]), float(r["lat"]), r))
    out = []
    for name, P in ships.items():
        P.sort(key=lambda a: a[0]); T = [a[0] for a in P]; t = (t0 + t1) / 2
        for _ in range(5):  # 行的位置決定成像時刻
            r, c = (float(a[0]) for a in np.asarray(L.to_pixel(*(np.array([np.interp(t, T, [a[i] for a in P])]) for i in (1, 2)))).reshape(2, -1)); r += float(s.lift(r)); t = t0 + (t1 - t0) * c / nc
        j = int(np.searchsorted(T, t)); a, b = P[j - 1], P[j]; ve = east_north(a[1:3], b[1:3]) / (b[0] - a[0])
        # 入射角係數的自變數是列數，不是公尺（代入 0 與總列數，正好得到檔案的近端與遠端入射角）
        inc = math.radians(np.polyval(m["iceye:incidence_angle_coeffs"][::-1], r)); R = float(np.interp(r, [0, nr], [m["iceye:range_near"], m["iceye:range_far"]])); away = float(ve @ look) * math.sin(inc)
        I = chip(SCENE, round(r), round(c), HALF); sea = np.median(I[I > 0]); d = 10 * np.log10(np.maximum(cv2.GaussianBlur(I, (0, 0), 1) / sea, 1e-3)); yy, xx = np.mgrid[:2 * HALF, :2 * HALF]; X, Y = (xx - HALF) * s.col_m, (yy - HALF) * s.row_m; near = np.hypot(X, Y) < 300; size = {}
        for th in (12, 15, 18):
            lab, n = ndimage.label(cv2.morphologyEx(((d > th) & near).astype("uint8"), cv2.MORPH_CLOSE, np.ones((7, 7), "uint8")), np.ones((3, 3)))
            if n: k = lab == 1 + np.argmax(np.bincount(lab.ravel())[1:]); wh = cv2.minAreaRect(np.stack([X[k], Y[k]], 1).astype("float32"))[1]; size[th] = round(max(wh)), round(min(wh))
        k = np.unravel_index(np.argmax(np.where(near, d, -99)), d.shape); row = dict(name=name, type=a[3]["type"], ais=(a[3]["length_m"], a[3]["width_m"]), knots=round(float(np.hypot(*ve)) * 1.944, 1), gap_s=(round(t - a[0]), round(b[0] - t)), incidence=round(math.degrees(inc), 1), range_km=round(R / 1e3), away=round(away, 2), shift=round(-R * away / speed), peak=(round(float(X[k])), round(float(Y[k]))), size=size)
        print(row); out.append((row, I / sea, s.col_m, s.row_m))
    print("衛星速度", round(speed), "m/s"); return out


def figure(out):
    out = sorted(out, key=lambda q: ["TOP FORTUNE", "DOVER", "MARY ANN MORAN", "漁船"].index(q[0]["name"])); f, A = plt.subplots(1, 4, figsize=(13, 4.0))
    for ax, (r, I, cm, rm), n in zip(A, out, "甲乙丙丁"):
        e = [-HALF * cm, HALF * cm, HALF * rm, -HALF * rm]; ax.imshow(db(cv2.GaussianBlur(I, (0, 0), .7), -6, 26), cmap="gray", vmin=0, vmax=255, extent=e); ax.plot(0, 0, "+", ms=15, mew=2, color="#ffd400"); ax.plot(r["shift"], 0, "o", ms=13, mew=2, mfc="none", color="#35c3ff")
        z = 260 if n != "丁" else 130; ax.set(xlim=(-z * .75, z * 1.25) if n != "丁" else (-z * 1.2, z * .8), ylim=(z * .75, -z * 1.25) if n != "丁" else (z, -z), xticks=[], yticks=[]); ax.set_title(n); [k.set_visible(False) for k in ax.spines.values()]; ax.set_xlabel(f"寬 {2 * z} 公尺", color=INK)
    f.subplots_adjust(wspace=.04); save_png(f, "ais_case")


if __name__ == "__main__": figure(run())
