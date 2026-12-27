"""教材的圖：python figures.py [圖名 …]。示意圖與模擬圖都由這支程式產生；真實影像取自 ICEYE Open Data（CC BY 4.0），第一次執行時線上讀取並存到 cache/。

圖為自行繪製，沒有取用參考書的圖。數字的來源寫在各函式的說明。"""
import math, pickle, sys
from pathlib import Path
import cv2, numpy as np, matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import patches as mp
H = Path(__file__).resolve().parent; I = H / "img"; C = H / "cache"; sys.path[:0] = [str(H.parent / "simulator"), str(H.parent / "detection")]
BLUE, ORANGE, AQUA, INK, SOFT, LINE = "#257de0", "#f47230", "#00b894", "#191919", "#666666", "#d5dade"
plt.rcParams.update({"font.family": "Microsoft JhengHei", "font.size": 13, "axes.edgecolor": LINE, "axes.labelcolor": INK, "text.color": INK, "xtick.color": SOFT, "ytick.color": SOFT, "axes.spines.top": False, "axes.spines.right": False, "axes.unicode_minus": False, "svg.fonttype": "path", "grid.color": "#e8ebed", "axes.axisbelow": True})
LAM, R0, V = .0311, 700e3, 7600.   # X 波段波長、斜距、衛星速度（約值，教材例題共用）


def save(f, name): f.savefig(I / f"{name}.svg", bbox_inches="tight", facecolor="white"); plt.close(f); print(name, flush=True)
def jpg(a, name): cv2.imencode(".jpg", a, [1, 88])[1].tofile(I / f"{name}.jpg"); print(name, flush=True)
def arrow(ax, a, b, color=INK, style="-|>", lw=1.8, **k): ax.annotate("", b, a, arrowprops=dict(arrowstyle=style, color=color, lw=lw, shrinkA=0, shrinkB=0, **k))
def blank(w, h, x, y): f, ax = plt.subplots(figsize=(w, h)); ax.set(xlim=x, ylim=y, aspect="equal"); ax.axis("off"); return f, ax


def chip(scene, row, col, half):
    """ICEYE GRD 全解析度的一塊線性強度（DN²，同一景內可比較）。"""
    C.mkdir(exist_ok=True); p = C / f"{scene}_{row}_{col}_{half}.npy"
    if not p.exists():
        from detect import resources
        from rasterio.windows import Window
        S, v, _ = resources(); q = v.product(next(r for k, r in S.items() if f"_{scene}_" in k), "GRD")
        with q.dataset(0) as d: np.save(p, np.square(q.amplitude(d.read(1, window=Window(col - half, row - half, 2 * half, 2 * half))).astype("float32")))
    return np.load(p)


def db(P, lo, hi): return np.clip((10 * np.log10(np.maximum(P, 1e-9)) - lo) / (hi - lo) * 255, 0, 255).astype("uint8")


def bands():
    """波段界線取參考資料 1 表 1（L、S、C、X）。"""
    B = [("X", 2.4, 3.8, "ICEYE、Capella、Umbra"), ("C", 3.8, 7.5, "Sentinel-1、RADARSAT、高分三號"), ("S", 7.5, 15, "Almaz-1"), ("L", 15, 30, "JERS-1、ALOS")]
    f, ax = plt.subplots(figsize=(9, 2.9))
    for i, (n, a, b, t) in enumerate(B): ax.barh(-i, b - a, left=a, height=.5, color=BLUE); ax.text(b * 1.04, -i, t, va="center")
    ax.set_xscale("log"); ax.set_xlim(2, 95); ax.set_xticks([2.4, 3.8, 7.5, 15, 30], ["2.4", "3.8", "7.5", "15", "30"]); ax.minorticks_off(); ax.set_yticks([0, -1, -2, -3], [f"{b[0]} 波段" for b in B], color=INK); ax.set_xlabel("波長（公分，對數刻度）"); ax.spines["left"].set_visible(False); ax.tick_params(length=0); ax.grid(axis="x"); save(f, "bands")


def geometry():
    f, ax = blank(9, 5.2, (-1.2, 11), (-1.1, 6.2)); s = np.array([0, 5.5]); ax.plot([-.6, 10.8], [0, 0], color=INK, lw=2); ax.plot([0, 0], [0, 5.5], "--", color=SOFT, lw=1.2)
    ax.add_patch(mp.Polygon([s, (4, 0), (9, 0)], color=BLUE, alpha=.12, lw=0)); t = np.array([6.3, 0]); ax.plot(*zip(s, (4, 0)), color=BLUE, lw=1.4); ax.plot(*zip(s, (9, 0)), color=BLUE, lw=1.4); ax.plot(*zip(s, t), color=ORANGE, lw=2.6)
    ax.plot(*s, "s", ms=15, color=INK); ax.text(-.2, 5.85, "衛星（飛行方向：穿出紙面）"); a = math.degrees(math.atan2(6.3, 5.5)); ax.plot([6.3, 6.3], [0, 2.7], "--", color=SOFT, lw=1.2)
    ax.add_patch(mp.Arc(t, 3, 3, theta1=90, theta2=90 + a, color=ORANGE, lw=2)); ax.text(5.75, 1.65, "入射角 θ", ha="right", color=INK); ax.text(2.55, 2.55, "斜距", ha="center"); ax.text(4, -.42, "近距", ha="center"); ax.text(9, -.42, "遠距", ha="center"); arrow(ax, (0, -.75), (6.3, -.75), style="<|-|>"); ax.text(3.0, -1.08, "地距", ha="center"); ax.text(6.3, -.42, "目標", ha="center"); ax.text(-.12, 2.4, "高度", ha="right"); ax.text(7.55, .22, "成像刈幅", ha="center", color=INK); save(f, "geometry")


def angles():
    """四種角度。左：視角、俯角、入射角（地面畫成平的，所以視角等於入射角）；右：傾斜坡面的局部入射角。"""
    f, (a, b) = plt.subplots(1, 2, figsize=(11, 4.6), gridspec_kw=dict(width_ratios=[1.15, 1])); s, t = np.array([0, 5.]), np.array([4.6, 0]); th = math.degrees(math.atan2(4.6, 5)); arc = lambda ax, c, r, x, y, col: ax.add_patch(mp.Arc(c, 2 * r, 2 * r, theta1=x, theta2=y, color=col, lw=2.4))
    a.plot([-.8, 7], [0, 0], color=INK, lw=2); a.plot([0, 0], [0, 5], "--", color=SOFT, lw=1.2); a.plot([0, 3.4], [5, 5], "--", color=SOFT, lw=1.2); a.plot([4.6, 4.6], [0, 3.2], "--", color=SOFT, lw=1.2); a.plot(*zip(s, t), color=INK, lw=2); a.plot(*s, "s", ms=14, color=INK)
    arc(a, s, 1.5, 270, 270 + th, BLUE); a.text(.12, 3.0, "視角"); arc(a, s, 1.9, 270 + th, 360, AQUA); a.text(1.95, 4.15, "俯角"); arc(a, t, 1.5, 90, 90 + th, ORANGE); a.text(3.55, 1.75, "入射角", ha="center"); a.text(-.25, 5.4, "衛星"); a.text(4.6, -.5, "目標", ha="center"); a.text(-.12, 1.6, "鉛直線", ha="right", color=SOFT); a.text(4.72, 2.7, "鉛直線", color=SOFT); a.set_title("平坦地面")
    g = 18; d = np.array([-math.sin(math.radians(th)), math.cos(math.radians(th))]); u = np.array([math.cos(math.radians(g)), math.sin(math.radians(g))]); n = np.array([-u[1], u[0]]); o = np.zeros(2); p = -3 * u; e = 2.6 * u
    b.add_patch(mp.Polygon([p, e, (e[0], p[1])], color="#c9d0d6", lw=0)); b.plot(*zip(p, e), color=INK, lw=2); b.plot(*zip(o, 4.6 * d), color=INK, lw=2); b.plot([0, 0], [0, 3.6], "--", color=SOFT, lw=1.2); b.plot(*zip(o, 3.6 * n), color=ORANGE, lw=1.6, ls="--")
    arc(b, o, 2.9, 90, 90 + th, ORANGE); arc(b, o, 1.6, 90 + g, 90 + th, BLUE); b.text(.12, 3.2, "鉛直線", color=SOFT); b.text(*(3.75 * n + (0, .1)), "坡面垂直線", ha="center", color=SOFT); b.text(-3.5, 2.0, "入射角", ha="right"); arrow(b, (-3.4, 2.1), 2.95 * np.array([math.cos(math.radians(90 + th - 4)), math.sin(math.radians(90 + th - 4))]), color=SOFT, lw=1); b.text(-3.0, .75, "局部入射角", ha="right"); arrow(b, (-2.9, .85), 1.6 * np.array([math.cos(math.radians(90 + th - 6)), math.sin(math.radians(90 + th - 6))]), color=SOFT, lw=1); b.text(*(4.75 * d), "往雷達", ha="center"); b.set_title("面向雷達的坡面")
    a.set(xlim=(-1.8, 7), ylim=(-.8, 5.9), aspect="equal"); b.set(xlim=(-5.4, 2.8), ylim=(-1.2, 4.4), aspect="equal"); a.axis("off"); b.axis("off"); save(f, "angles")


def resolution():
    """地距解析度 = c / (2B sinθ)。點為教材例題兩景的檔案標示值。"""
    f, ax = plt.subplots(figsize=(8.6, 4.3)); x = np.linspace(10, 60, 200)
    for B, c in ((300, AQUA), (600, BLUE), (1200, ORANGE)): y = 299.792458 / 2 / B / np.sin(np.radians(x)); ax.plot(x, y, color=c, lw=2); ax.text(60.7, y[-1], f"頻寬 {B:,} MHz", va="center")
    for a, r, n, o in ((35.567, .4295, "巴生外海 0.43 m", (6, 8)), (22.995, .3198, "伊斯坦堡外海 0.32 m", (-12, -24))): ax.plot(a, r, "o", ms=9, color=INK, mec="white", mew=2, zorder=5); ax.annotate(n, (a, r), xytext=o, textcoords="offset points")
    ax.set(xlabel="入射角（度）", ylabel="地距解析度（公尺）", xlim=(10, 60), ylim=(0, 2.2)); ax.grid(axis="y"); ax.tick_params(length=0); save(f, "resolution")


def distortion():
    """同一座山在三種坡度下：前坡 < 入射角為前縮，前坡 > 入射角為疊掩，背坡 > 90°−入射角為陰影。"""
    th = 35; k = np.array([math.sin(math.radians(th)), -math.cos(math.radians(th))]); f, A = plt.subplots(1, 3, figsize=(11, 4.6))
    for ax, (n, up, down) in zip(A, (("前縮", 24, 24), ("疊掩", 62, 45), ("陰影", 28, 72))):
        h = 1.5; a = 1.3; b = a + h / math.tan(math.radians(up)); c = b + h / math.tan(math.radians(down)); ax.set(xlim=(-.4, 8.2), ylim=(-2.75, 4.1), aspect="equal"); ax.axis("off"); ax.set_title(n, fontsize=17, fontweight="bold")
        ax.add_patch(mp.Polygon([(-.3, 0), (a, 0), (b, h), (c, 0), (8.1, 0), (8.1, -.18), (-.3, -.18)], color="#c9d1d6", lw=0)); P = [("A", a, 0), ("B", b, h), ("C", c, 0)]
        sh = b + h * math.tan(math.radians(th))
        if sh > c: ax.add_patch(mp.Polygon([(b, h), (c, 0), (sh, 0)], color=INK, alpha=.75, lw=0))
        for m, x, y in P if sh <= c else P[:2]: s0 = np.array([x, y]) - k * 2.2; arrow(ax, s0, (x, y), BLUE, lw=1.5); ax.text(x + (.12 if m != "A" else -.12), y + .12, m, fontweight="bold", ha="left" if m != "A" else "right")
        base = -1.15; ax.plot([-.3, 8.1], [base, base], color=LINE, lw=8, solid_capstyle="butt"); im = {m: x - y / math.tan(math.radians(th)) for m, x, y in P}      # 依斜距投影回平地的位置
        for m in "ABC" if sh <= c else "AB": ax.plot(im[m], base, "o", color=ORANGE, ms=11, mec="white", mew=1.5, zorder=5)
        ax.text(im["A"], base - .62, "A", ha="center", fontweight="bold"); ax.text(im["B"], base + .28, "B", ha="center", fontweight="bold"); ax.text(im["C"], base - .62, "C" if sh <= c else "", ha="center", fontweight="bold"); ax.text(3.9, -2.6, {"前縮": "A 到 B 被壓短", "疊掩": "山頂 B 比山腳 A 更靠近雷達", "陰影": "背坡照不到，沒有直接回波"}[n], ha="center")
        if sh > c: ax.plot([im["B"] + 0, sh], [base, base], color=INK, lw=8, solid_capstyle="butt", zorder=3)
    A[0].text(-.55, -1.15, "影像位置", ha="right", va="center", color=SOFT, fontsize=12); f.subplots_adjust(wspace=.04); save(f, "distortion")


def tower():
    """本專案的模擬程式：30 × 30 × 100 m 方塔，三種入射角。"""
    import trimesh
    from sar import Shot, picture, simulate
    m = trimesh.creation.box((1, 1, 1)); out = []
    for a in (25, 40, 60):
        s = Shot(incidence=float(a), heading=20., looks=4, surface="land", material="concrete", margin=235.); r = simulate(m.vertices.astype("float32"), m.faces.astype("int32"), [30., 30., 100.], s); p = picture(r["power"]); p = p if p.ndim == 2 else p[..., 0]; out.append((a, p, r["info"]))
    n = min(min(p.shape) for _, p, _ in out); f, A = plt.subplots(1, 3, figsize=(11, 4.2))
    for ax, (a, p, info) in zip(A, out):
        y, x = ((v - n) // 2 for v in p.shape); ax.imshow(p[y:y + n, x:x + n], cmap="gray", vmin=0, vmax=255); ax.set_title(f"入射角 {a}°"); ax.set_xticks([]); ax.set_yticks([]); [s.set_visible(False) for s in ax.spines.values()]
        t = math.radians(a); ax.set_xlabel(f"向雷達倒 {100 / math.tan(t):.0f} m，陰影 {100 * math.tan(t):.0f} m", color=INK)
    A[0].set_ylabel("↓ 遠離雷達", color=INK); f.subplots_adjust(wspace=.05); save_png(f, "tower")


def save_png(f, name): f.savefig(I / f"{name}.jpg", bbox_inches="tight", facecolor="white", dpi=170, pil_kwargs=dict(quality=88)); plt.close(f); print(name, flush=True)


def scattering():
    f, A = plt.subplots(1, 4, figsize=(12, 3.6)); rng = np.random.default_rng(3)
    for ax, (n, t) in zip(A, (("平滑面", "幾乎全彈走：暗"), ("粗糙面", "部分彈回：中等"), ("直角", "兩次反彈後返回：很亮"), ("樹叢", "在內部多次散射：中等"))):
        ax.set(xlim=(0, 6), ylim=(-1.1, 4.6), aspect="equal"); ax.axis("off"); ax.set_title(n, fontsize=16, fontweight="bold"); ax.text(3, -.95, t, ha="center"); g = dict(color="#c9d1d6", lw=0)
        if n == "平滑面": ax.add_patch(mp.Rectangle((0, -.3), 6, .3, **g)); arrow(ax, (.4, 3.7), (3, 0), BLUE); arrow(ax, (3, 0), (5.6, 3.7), ORANGE)
        elif n == "粗糙面":
            x = np.linspace(0, 6, 45); y = rng.uniform(-.05, .32, 45); ax.fill_between(x, -.3, y, **g); arrow(ax, (.4, 3.7), (3, .25), BLUE)
            for a, l in ((125, 1.6), (150, 1.3), (95, 1.7), (65, 1.9), (35, 1.5)): arrow(ax, (3, .25), (3 + l * math.cos(math.radians(a)), .25 + l * math.sin(math.radians(a))), ORANGE, lw=1.4)
        elif n == "直角": ax.add_patch(mp.Rectangle((0, -.3), 6, .3, **g)); ax.add_patch(mp.Rectangle((4.4, 0), .9, 3.6, **g)); arrow(ax, (.35, 3.9), (3.0, 0), BLUE); arrow(ax, (3.0, 0), (4.4, 2.06), SOFT); arrow(ax, (4.4, 2.06), (3.15, 3.9), ORANGE)
        else:
            ax.add_patch(mp.Rectangle((0, -.3), 6, .3, **g)); [ax.add_patch(mp.Circle(c, r, color="#d9e4dc", lw=0)) for c, r in (((3.2, 1.5), 1.25), ((4.4, 1.2), .95), ((2.2, 1.0), .85))]; arrow(ax, (.3, 4.1), (2.7, 1.7), BLUE); arrow(ax, (2.7, 1.7), (3.7, 1.1), SOFT); arrow(ax, (3.7, 1.1), (3.3, 2.3), SOFT); arrow(ax, (3.3, 2.3), (1.4, 4.2), ORANGE)
    f.legend(handles=[mp.Patch(color=BLUE, label="射入"), mp.Patch(color=ORANGE, label="反射")], loc="lower center", ncol=2, frameon=False, bbox_to_anchor=(.5, -.09)); f.subplots_adjust(wspace=.08); save(f, "scattering")


SEA = ("W22PB8", 9300, 15000, 512); SHIP = ("W22PB8", 6940, 12542, 640)
def looks():
    """巴生外海同一塊海面，強度以 n×n 像素平均後的變異係數；理論為互相獨立的樣本。原始檔為方位 2 視。"""
    P = chip(*SEA); N = (1, 2, 4, 8, 16); m = []
    for n in N: k = P.shape[0] // n * n; q = P[:k, :k].reshape(k // n, n, k // n, n).mean((1, 3)); m.append(float(q.std() / q.mean()))
    f, ax = plt.subplots(figsize=(8.6, 4.2)); x = [n * n for n in N]; t = [m[0] / n for n in N]; ax.plot(x, t, color=SOFT, lw=2, ls="--"); ax.plot(x, m, "-o", color=BLUE, lw=2, ms=9, mec="white", mew=2)
    for a, b in zip(x, m): ax.annotate(f"{b:.2f}", (a, b), xytext=(4, 9), textcoords="offset points")
    ax.set_xscale("log", base=2); ax.set_xticks(x, [f"{n}×{n}" for n in N]); ax.set(xlabel="一起平均的像素", ylabel="變異係數（標準差 ÷ 平均）", ylim=(0, 1), xlim=(.9, 420)); ax.text(7, .47, "實測"); ax.text(1, .06, "虛線：由 0.72 起算，\n假設各像素互相獨立", ha="left"); ax.grid(axis="y"); ax.tick_params(length=0); save(f, "looks"); print("CoV", dict(zip(N, np.round(m, 3))))


def filters():
    """7×7 視窗。Lee：輸出 = 平均 + K(原值 − 平均)，K 由區域變異與斑點變異係數決定。中位數濾波會使海面平均偏低。最亮點取自顯示的裁圖；海面變異係數取自裁圖外左上角 200×200 像素。"""
    P = chip(*SHIP); w = 7; mean = cv2.blur(P, (w, w)); sea = P[:200, :200]; cv2_ = float(sea.std() / sea.mean()) ** 2; var = np.maximum(cv2.blur(P * P, (w, w)) - mean ** 2, 0); vx = np.maximum((var + mean ** 2) / (cv2_ + 1) - mean ** 2, 0); K = vx / np.maximum(vx + mean ** 2 * cv2_, 1e-12); lee = mean + K * (P - mean)
    from scipy.ndimage import median_filter
    med = median_filter(P, w); s = np.median(sea); lo = 10 * np.log10(s) - 8; f, A = plt.subplots(1, 4, figsize=(13, 4.1)); T = {}; y, x = 330, 420; cut = lambda q: q[y:y + 460, x:x + 460]
    for ax, (n, q) in zip(A, (("原始", P), ("平均", mean), ("中位數", med), ("Lee", lee))):
        c = q[:200, :200]; T[n] = [round(float(c.std() / c.mean()), 2), round(float(c.mean() / sea.mean()), 2), round(float(10 * np.log10(cut(q).max() / cut(P).max())), 1)]; ax.imshow(db(cut(q), lo, lo + 42), cmap="gray", vmin=0, vmax=255); ax.set_title(n); ax.set_xticks([]); ax.set_yticks([]); [k.set_visible(False) for k in ax.spines.values()]; ax.set_xlabel(f"海面變異係數 {T[n][0]:.2f}\n最亮點 {T[n][2]:+.1f} dB", color=INK)
    f.subplots_adjust(wspace=.04); save_png(f, "filters"); print("CoV、海面平均比、最亮點 dB", T)


def taipei101():
    """操作手冊的截圖，只留影像部分。"""
    a = cv2.imdecode(np.fromfile(H.parent / "操作手冊/img/capella_open.jpg", "uint8"), 1); h, w = a.shape[:2]; jpg(a[int(.2 * h):int(.93 * h), int(.13 * w):int(.66 * w)], "taipei101")


def scale():
    P = chip(*SHIP); s = np.sort(P.ravel()); a = np.sqrt(P); f, A = plt.subplots(1, 2, figsize=(10, 5.1)); m = 10 * np.log10(np.median(P[:200, :200]))
    for ax, q, n in ((A[0], np.clip(a / a.max() * 255, 0, 255), "線性振幅，依最亮點拉伸"), (A[1], db(P, m - 6, m + 36), "分貝，海面中位數 -6 到 +36 dB")): ax.imshow(q, cmap="gray", vmin=0, vmax=255); ax.set_title(n); ax.set_xticks([]); ax.set_yticks([]); [k.set_visible(False) for k in ax.spines.values()]
    f.subplots_adjust(wspace=.04); save_png(f, "scale"); print("最亮點高出海面 dB", round(float(10 * np.log10(P.max()) - m), 1))


def lookalikes():
    """開發集（非測試集）的影像塊：船與常見的假目標。判讀為看圖判斷，沒有現地資料。"""
    from dev import CACHE
    L = [("W22PB8", (0, 0), None, "大型貨船"), ("SXK972", (0, 0), None, "錨泊船"), ("E9WNPV", None, "pier", "碼頭與裝卸設施"), ("B39UN2", None, "wave", "長浪"), ("ETH0SK", None, "surf", "碎浪亮點"), ("WST0V2", None, "farm", "疑似養殖設施")]
    D = pickle.loads(Path(sys.argv[2] if len(sys.argv) > 2 and sys.argv[2].endswith(".pkl") else C / "dev_net.pkl").read_bytes()); pick = {"大型貨船": lambda c: c["by"] == "cfar" and 260 < c["length"] < 290, "錨泊船": lambda c: c["by"] == "cfar" and 75 < c["length"] < 78, "碼頭與裝卸設施": lambda c: c["by"] == "linear" and 42 < c["length"] < 44, "長浪": lambda c: c["by"] == "linear" and c["score"] > .7, "碎浪亮點": lambda c: c["by"] == "cfar" and c["length"] < 25 and not c["flag"], "疑似養殖設施": lambda c: c["by"] == "cfar" and not c["flag"] and 32 < c["length"] < 35 and not c["score"]["linear"]}
    f, A = plt.subplots(2, 3, figsize=(10, 7.2))
    for ax, (s, _, _, n) in zip(A.ravel(), L):
        c = next(c for c in D if f"_{s}_" in c["scene"] and pick[n](c)); im = c["image"]; g = np.where((im[..., 0] == 255) & (im[..., 1] == 0), im[..., 1], im[..., 1]); ax.imshow(cv2.cvtColor(im, cv2.COLOR_BGR2RGB)); ax.set_title(n); ax.set_xticks([]); ax.set_yticks([]); [k.set_visible(False) for k in ax.spines.values()]
    f.subplots_adjust(wspace=.04, hspace=.15); save_png(f, "lookalikes")


def insar():
    """模擬：高斯山丘 120 m。一圈相位的高度 = λ R sinθ / (2 B⊥)，θ=35°、B⊥=200 m。已扣除平地相位，另加相位雜訊。"""
    ha = LAM * R0 * math.sin(math.radians(35)) / 2 / 200; y, x = np.mgrid[-1:1:320j, -1:1:320j]; h = 120 * np.exp(-((x + .15) ** 2 + (y * 1.2) ** 2) / .16) + 45 * np.exp(-((x - .55) ** 2 + (y - .45) ** 2) / .05); rng = np.random.default_rng(1); p = 2 * np.pi * h / ha + rng.normal(0, .35, h.shape); w = np.angle(np.exp(1j * p))
    f, A = plt.subplots(1, 3, figsize=(12.2, 3.9)); u = np.unwrap(np.unwrap(w, axis=1), axis=0) / 2 / np.pi * ha
    from skimage.restoration import unwrap_phase
    u = unwrap_phase(w) / 2 / np.pi * ha; u -= np.median(u[:20, :20])
    for ax, q, n, cm, l in ((A[0], h, "地形高度", "Blues", "公尺"), (A[1], w, "量到的相位（只剩一圈）", "twilight", "弧度"), (A[2], u, "相位展開後換算的高度", "Blues", "公尺")): i = ax.imshow(q, cmap=cm, **(dict(vmin=0, vmax=125) if l == "公尺" else {})); ax.set_title(n, fontsize=13); ax.set_xticks([]); ax.set_yticks([]); [k.set_visible(False) for k in ax.spines.values()]; b = f.colorbar(i, ax=ax, fraction=.046, pad=.03); b.set_label(l); b.outline.set_visible(False)
    f.subplots_adjust(wspace=.3); save_png(f, "insar"); print("模糊高度", round(ha, 1), "m；展開後誤差標準差", round(float((u - h).std()), 1), "m")


ALL = dict(bands=bands, geometry=geometry, angles=angles, resolution=resolution, distortion=distortion, tower=tower, scattering=scattering, looks=looks, filters=filters, scale=scale, taipei101=taipei101, lookalikes=lookalikes, insar=insar)
if __name__ == "__main__":
    I.mkdir(exist_ok=True)
    for n in [a for a in sys.argv[1:] if a in ALL] or ALL: ALL[n]()
