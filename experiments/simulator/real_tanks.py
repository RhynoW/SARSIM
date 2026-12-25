"""以真實 SAR 影像檢驗模擬幾何：python real_tanks.py <mailiao_umbra04_SICD.nitf>（需要 sarpy 讀 SICD；約 1 分鐘）

目標：雲林麥寮的 28 座大型浮頂儲油槽。影像：Umbra 公開資料 2023-01-24，CC BY 4.0。入射角 45.66°，斜距與方位解析度約 0.7、1.0 m。
1. 尺寸只由三項量測決定：方位向寬度（直徑）、軸線上槽頂與槽底的位移（槽高）、浮頂與內壁夾角的位置（浮頂高）。
2. 以 simulator/sar.py 模擬同樣的槽，28 座各自成像後取中位數，處理方式與真實影像相同。
3. 比較沒有用來定尺寸的特徵：離軸處的槽底弧線與陰影終點。
結論範圍：只能報告這一景內「底弧位置差」與「陰影終點差」。疊掩位移已用來定槽高，不能再當成疊掩精度的證據；位置相近也不能證明該亮弧就是二次反射。篩選槽高的 19.5 m 門檻是看過資料後訂的。
座標：r 為地距（遠離雷達為正，近側槽底為 0），a 為方位，單位公尺。影像以地距顯示，假設地面水平。"""
import json, math, sys
from pathlib import Path
import cv2, numpy as np
from scipy.ndimage import gaussian_filter, gaussian_filter1d, map_coordinates, shift
H0 = Path(__file__).resolve().parent; sys.path.insert(0, str(H0.parents[1] / "simulator"))
from sar import Shot, simulate  # noqa: E402
CENTERS = [(401, 424), (450, 415), (481, 437), (509, 458), (489, 485), (539, 481), (429, 441), (520, 508), (549, 528), (599, 523), (578, 549), (610, 573), (409, 536), (437, 557), (468, 576), (489, 550), (519, 573), (547, 590), (499, 598), (527, 621), (578, 615), (606, 634), (558, 641), (586, 661), (638, 594), (658, 567), (629, 543), (571, 501)]      # 在 1/5 縮圖上人工點選的概略中心
N = 100


def load(path):
    from sarpy.io.complex.converter import open_complex
    r = open_complex(path); m = r.sicd_meta; th = m.SCPCOA.IncidenceAng; p = cv2.blur(np.abs(r[:, :]).astype("float32") ** 2, (3, 3)); dr, da = m.Grid.Row.SS / math.sin(math.radians(th)), m.Grid.Col.SS; y, x = np.mgrid[-N:N + 1, -N:N + 1].astype("float32")
    return th, [cv2.remap(p, (c * 5 + 2 + x / da).astype("float32"), (q * 5 + 2 + y / dr).astype("float32"), cv2.INTER_LINEAR) for c, q in CENTERS]


def bright_points(a):
    """軸線位置，以及槽頂、槽底、浮頂夾角三個亮點的地距。"""
    m = np.sqrt(gaussian_filter(a, .7)); s = m[40:165, 60:141]; col = 60 + int(np.argmax([np.sort(s[:, j])[-12:].mean() for j in range(s.shape[1])])); z = m[:, col - 1:col + 2].max(1); far = 95 + int(np.argmax(z[95:165]))
    k = sorted((y for y in range(25, 95) if z[y] == z[max(0, y - 4):y + 5].max()), key=lambda y: -z[y])[:5]; _, u, v = max((z[u] + z[v], u, v) for u in k for v in k if 12 <= v - u <= 28)
    fine = lambda y: (lambda w: float((np.arange(y - 2, y + 3) * w).sum() / w.sum()))(z[y - 2:y + 3] ** 2); return col, fine(u), fine(v), fine(far)


def tank(R, H, h, n=256):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False); c = np.stack([np.cos(t), np.sin(t)], 1); V, F = [], []
    def ring(r, z): V.append(np.c_[c * r, np.full(n, z)]); return (len(V) - 1) * n
    def band(a, b):
        for i in range(n): j = (i + 1) % n; F.extend([[a + i, a + j, b + j], [a + i, b + j, b + i]])
    a, b, d, e = ring(R, 0), ring(R, H), ring(R - .05, H), ring(R - .05, h); band(a, b); band(b, d); band(d, e); band(e, ring(.01, h)); return np.concatenate(V), np.array(F)


def both(m, a, w): return np.r_[m[:, N - a - w:N - a + w + 1].T, m[:, N + a - w:N + a + w + 1].T].mean(0)
def arc(m, a, near): y = np.arange(int(near) - 6, int(near) + 7); return int(y[np.argmax(both(m, a, 1)[y + 60])])
def shadow_end(m, a, lo=90, hi=130):
    """由暗轉亮的最佳階梯位置。"""
    y = np.arange(lo, hi); q = gaussian_filter1d(both(m, a, 3), 1.)[y + 60]; return int(y[int(np.argmin([((q[:k] - q[:k].mean()) ** 2).sum() + ((q[k:] - q[k:].mean()) ** 2).sum() for k in range(4, len(q) - 4)])) + 4])


def main(path):
    th, A = load(path); T = math.tan(math.radians(th)); P = np.array([bright_points(a) for a in A]); real = np.median([shift(np.sqrt(a), (60 - p[2], N - p[0]), order=1, mode="nearest") for a, p in zip(A, P)], 0)
    lay = P[:, 2] - P[:, 1]; use = lay > 19.5; L = float(np.median(lay[use]))      # 其餘各座量到的是槽頂下方的加勁環（約 16.5 m），不是槽頂
    s = np.sort(real[78:100], 0)[-6:].mean(0); R = float(np.argmax(s[130:155]) + 130 - np.argmax(s[45:70]) - 45) / 2; H = L * T; hs = np.clip((2 * R - (P[:, 3] - P[:, 2])) * T, 1, H - 1); sims = []
    y, x = np.mgrid[0:2 * N + 1, 0:2 * N + 1].astype(float)
    for h in hs:
        q = simulate(*tank(R, H, h), [2 * R, 2 * R, H], Shot(incidence=th, surface="land", margin=70.)); r0, _, a0, _ = q["extent"]; sims.append(np.sqrt(np.maximum(map_coordinates(gaussian_filter(q["power"], 1), [((y - 60) - R - r0) / q["px"][0], ((x - N) - a0) / q["px"][1]], order=1, mode="nearest"), 0)))
    sim = np.median(sims, 0); rows = []
    for a in (8, 12, 16, 20, 24, 28):
        c = math.sqrt(R * R - a * a); rows.append(dict(azimuth=a, base=dict(formula=round(R - c, 1), real=arc(real, a, R - c), simulated=arc(sim, a, R - c)), shadow_end=dict(formula=round(R + c + H * T, 1), real=shadow_end(real, a), simulated=shadow_end(sim, a)))); print(rows[-1])
    d = {k: [r[k]["real"] - r[k]["simulated"] for r in rows] for k in ("base", "shadow_end")}
    out = dict(image="Umbra Open Data 2023-01-24 Mailiao (CC BY 4.0)", tanks=len(A), tanks_used_for_height=int(use.sum()), incidence=round(th, 3), diameter=2 * R, wall_height=round(H, 1), layover_shift=round(L, 1), roof_height_median=round(float(np.median(hs)), 1), rows=rows, real_minus_simulated={k: dict(mean=round(float(np.mean(v)), 1), max_abs=max(map(abs, v))) for k, v in d.items()})
    (H0 / "real_tanks.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"); print({k: v for k, v in out.items() if k != "rows"})
    see = lambda m, t: cv2.putText(cv2.cvtColor(cv2.resize((np.clip(m / np.percentile(m, 99.3), 0, 1) ** .7 * 255).astype("uint8"), (700, 700)), cv2.COLOR_GRAY2BGR), t, (12, 28), 0, .7, (0, 220, 255), 2)
    cv2.imwrite(str(H0 / "real_tanks.jpg"), np.hstack([see(real, "REAL  Umbra 2023-01-24 CC BY 4.0, median of 28 tanks"), see(sim, "SIMULATED  sar.py")]), [cv2.IMWRITE_JPEG_QUALITY, 88])


if __name__ == "__main__": main(sys.argv[1])
