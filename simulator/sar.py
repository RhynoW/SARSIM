"""幾何 SAR 成像模擬：對網格發射平行射線，追蹤最多三次反射，依斜距與方位位置累加成影像。

座標（公尺）：r 為遠離雷達的地面方向、a 為衛星飛行方向、z 向上，地面 z=0。雷達波沿 k=(sinθ, 0, −cosθ) 入射，θ 為入射角。
疊掩、陰影、牆面與地面（或海面）的二次反射都由路徑長度自然產生，不另外繪製。
多次反射的影像位置：斜距取總路徑的一半，方位取進出兩點的中點（與 RaySAR 相同的作法）。

這是「幾何」模擬：散射強度用漫射＋鏡面瓣的經驗模型，不解電磁場，沒有繞射、孔洞共振與材料介電常數。
亮度只可在同一張影像內比較，不是經校準的 σ⁰ 或 RCS。"""
import math, threading
from dataclasses import asdict, dataclass
import numpy as np
import warp as wp
wp.config.quiet = True

MAX_RAYS = 8_000_000
MAX_PIXELS = 40_000_000
BOUNCES = 3
SURFACES = {                 # 後向散射 dB（相對船體漫射）、前向反射振幅、波紋造成的法線起伏（度）
    "sea": dict(label="海面", back=-22., mirror=.75, rough=4.), "land": dict(label="裸地／草地", back=-10., mirror=.25, rough=12.), "paved": dict(label="鋪面（碼頭、跑道）", back=-20., mirror=.55, rough=3.)}
MATERIALS = {"metal": dict(label="金屬", flat=-22., diffuse=1., mirror=.9, gloss=200., lobe=5.), "mixed": dict(label="混合／塗裝", diffuse=1., mirror=.6, gloss=50., lobe=8.), "concrete": dict(label="混凝土、岩石", diffuse=.6, mirror=.35, gloss=8., lobe=14.)}


@dataclass(frozen=True)
class Shot:
    incidence: float = 35.   # 入射角（度，由鉛直線起算）
    heading: float = 0.      # 目標船頭相對衛星飛行方向，由上往下看順時針（度）
    look: str = "right"      # 雷達在飛行方向的右側或左側成像
    range_res: float = 1.    # 地距解析度（公尺）
    azimuth_res: float = 1.
    looks: int = 1           # 多視數：平均幾個獨立斑點樣本
    surface: str = "sea"
    material: str = "metal"
    noise_db: float = -32.   # 雜訊底（相對船體漫射）
    draft: float = 0.        # 吃水：模型底部沉入水面（地面）下的深度（公尺），水下部分不成像
    margin: float = 0.       # 場景外圍（公尺），0 為自動
    seed: int = 1
    skew: float = 0.         # 斜視：每公尺高度的疊掩在方位向（飛行方向為正）的位移；0 為正側視

    def check(self):
        for k, lo, hi in (("incidence", 10, 70), ("heading", -360, 360), ("range_res", .1, 20), ("azimuth_res", .1, 20), ("looks", 1, 16), ("noise_db", -60, 0), ("draft", 0, 500), ("margin", 0, 2000), ("seed", 0, 2**31 - 1), ("skew", -3, 3)):
            v = getattr(self, k)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi: raise ValueError(f"{k} 必須介於 {lo} 與 {hi}")
        if self.looks != int(self.looks) or self.seed != int(self.seed): raise ValueError("looks 與 seed 必須是整數")
        if self.look not in ("right", "left") or self.surface not in SURFACES or self.material not in MATERIALS: raise ValueError("look、surface 或 material 不在選項內")
        return self


SIZE = .5, 1000.         # 每一邊可接受的長度（公尺）；網頁、匯出與模擬共用


def check_dims(x, need=3):
    """長、寬、高（公尺）。所有入口都用這一個規則。"""
    if not isinstance(x, (list, tuple)) or len(x) != need or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and SIZE[0] <= v <= SIZE[1] for v in x): raise ValueError(f"長、寬、高須介於 {SIZE[0]:g} 與 {SIZE[1]:g} 公尺")
    return [round(float(v), 3) for v in x]


DETAIL = 1.2             # 判斷平坦與否的範圍（公尺，高斯標準差）
def detail(P, F, limit=6_000_000):
    """每個位置的「結構複雜度」0–1：附近表面朝向一致（平坦甲板、船側、儲槽壁）為 0，邊緣與細碎結構為 1。
    取附近法線張量 n·nᵀ 的平均，以 1−最大特徵值衡量；薄板兩面法線相反仍算平坦。回傳 (網格, 原點, 格距)。"""
    from scipy.ndimage import gaussian_filter
    a, b, c = (P[F[:, i]].astype(float) for i in range(3)); n = np.cross(b - a, c - a); A = np.linalg.norm(n, axis=1); ok = A > 1e-12; a, b, c, n, A = a[ok], b[ok], c[ok], n[ok] / A[ok, None], A[ok] / 2
    lo = P.min(0) - 3 * DETAIL; size = np.ptp(P, axis=0) + 6 * DETAIL; cell = max(DETAIL / 2, float(size.prod() / limit) ** (1 / 3)); lo = np.floor(lo / cell) * cell; shape = tuple(np.ceil(size / cell).astype(int) + 2)
    N = int(np.clip(A.sum() / cell ** 2 * 6, 20_000, 3_000_000)); rng = np.random.default_rng(0); t = np.searchsorted(np.cumsum(A) / A.sum(), (np.arange(N) + rng.random(N)) / N).clip(0, len(A) - 1); u, v = rng.random((2, N)); m = u + v > 1; u[m], v[m] = 1 - u[m], 1 - v[m]
    q = a[t] + (b - a)[t] * u[:, None] + (c - a)[t] * v[:, None]; up = q[:, 2] > .05; q, t, N = q[up], t[up], int(up.sum())      # 只看水面（地面）以上：貼地的底邊不是外露結構
    idx = np.ravel_multi_index(tuple(np.round((q - lo) / cell).astype(int).T), shape); g = lambda w: gaussian_filter(np.bincount(idx, w, int(np.prod(shape))).reshape(shape).astype("float32"), DETAIL / cell, truncate=3)
    W = g(np.ones(N)); on = W > 1e-4 * W.max(); T = np.empty((int(on.sum()), 3, 3))
    for i in range(3):
        for j in range(i, 3): T[:, i, j] = T[:, j, i] = g(n[t, i] * n[t, j])[on] / W[on]
    x = np.clip((1 - np.linalg.eigvalsh(T)[:, -1] - FLAT[0]) / (FLAT[1] - FLAT[0]), 0, 1); out = np.zeros(shape, "float32"); out[on] = x * x * (3 - 2 * x); return out, lo, cell


FLAT = .03, .30          # 1−最大特徵值：低於前者視為平坦（起伏約 10° 以內），高於後者視為複雜結構


@wp.func
def lookup(g: wp.array3d(dtype=float), w: wp.vec3):
    """三線性內插。"""
    i = wp.clamp(int(w[0]), 0, g.shape[0] - 2); j = wp.clamp(int(w[1]), 0, g.shape[1] - 2); k = wp.clamp(int(w[2]), 0, g.shape[2] - 2)
    x = wp.clamp(w[0] - float(i), 0.0, 1.0); y = wp.clamp(w[1] - float(j), 0.0, 1.0); z = wp.clamp(w[2] - float(k), 0.0, 1.0)
    a = wp.lerp(wp.lerp(g[i, j, k], g[i + 1, j, k], x), wp.lerp(g[i, j + 1, k], g[i + 1, j + 1, k], x), y)
    b = wp.lerp(wp.lerp(g[i, j, k + 1], g[i + 1, j, k + 1], x), wp.lerp(g[i, j + 1, k + 1], g[i + 1, j + 1, k + 1], x), y)
    return wp.lerp(a, b, z)


@wp.func
def jitter(n: wp.vec3, s: float, rng: wp.uint32):
    return wp.normalize(n + wp.vec3(wp.randn(rng), wp.randn(rng), wp.randn(rng)) * s)


@wp.kernel
def trace(mesh: wp.uint64, k: wp.vec3, e: wp.vec3, a0: float, u0: float, step: float, na: int, far: float, seed: int,
          mdiff: float, mgloss: float, mlobe: float, mmir: float, gback: float, gmir: float, grough: float, skew: float, mflat: float, rough: wp.array3d(dtype=float), origin: wp.vec3, cell: float,
          power: wp.array2d(dtype=float), path: wp.array2d(dtype=float), azim: wp.array2d(dtype=float)):
    i = wp.tid(); rng = wp.rand_init(seed, i)
    a = a0 + (float(i % na) + wp.randf(rng)) * step; u = u0 + (float(i // na) + wp.randf(rng)) * step
    o = wp.vec3(0.0, a, 0.0) + e * u - k * far; d = k; trav = -far; gain = 1.0
    for b in range(BOUNCES):
        q = wp.mesh_query_ray(mesh, o, d, 4.0 * far); t = 4.0 * far; n = wp.vec3(0.0, 0.0, 1.0); hit = 0
        if q.result:
            t = q.t; n = q.normal; hit = 1
        if d[2] < -1e-6:
            g = -o[2] / d[2]
            if g > 0.0 and g < t:
                t = g; n = wp.vec3(0.0, 0.0, 1.0); hit = 2
        if hit == 0: return
        p = o + d * t; trav += t
        if wp.dot(n, d) > 0.0: n = -n
        m = n
        if hit == 2: m = jitter(n, grough, rng)
        else: m = jitter(n, 0.02, rng)
        r = d - 2.0 * wp.dot(d, m) * m
        # 回到雷達的路徑必須暢通
        back = p + n * 2e-3 * wp.max(1.0, far * 1e-3); clear = 1
        if b > 0:
            s = wp.mesh_query_ray(mesh, back, -k, 4.0 * far)
            if s.result: clear = 0
        c = wp.dot(n, -k)
        if clear == 1 and c > 0.0:
            x = wp.acos(wp.clamp(wp.dot(r, -k), -1.0, 1.0)); f = 0.0
            if hit == 1:
                z = 1.0
                if mflat < 1.0: z = mflat + (1.0 - mflat) * lookup(rough, (p - origin) / cell)
                f = mdiff * z * c + mgloss * wp.exp(-(x / mlobe) * (x / mlobe))
            else:
                f = gback
                if b > 0: f = gback + 0.5 * mgloss * wp.exp(-(x / mlobe) * (x / mlobe))
            power[i, b] = gain * f
            path[i, b] = 0.5 * (trav + wp.dot(p, k))      # 進、出路徑的平均斜距（以原點為零）
            # 斜視時都卜勒方向含有垂直視線的分量 u。取進出點的平均再扣掉同斜距地面點的 u：單次反射位移 skew·z，牆與地面的二面角位移為 0
            azim[i, b] = 0.5 * (a + p[1]) + skew * k[0] * (0.5 * (u + wp.dot(p, e)) - e[0] * path[i, b] / k[0])
        if hit == 1: gain *= mmir * mmir
        else: gain *= gmir * gmir
        o = back; d = r


def place(v, f, dims, shot):
    """單位網格 → 場景座標（r, a, z）。v 為長 x、寬 y、高 z，船頭朝 +x。左視以鏡射處理。"""
    e = np.ptp(v, axis=0); p = (v - [(v[:, 0].max() + v[:, 0].min()) / 2, (v[:, 1].max() + v[:, 1].min()) / 2, v[:, 2].min()]) * (np.asarray(dims, float) / e)
    t = math.radians(shot.heading); fwd, left = p[:, 0], p[:, 1]     # 順時針轉：右方為 +t
    a = fwd * math.cos(t) + left * math.sin(t); right = fwd * math.sin(t) - left * math.cos(t); r = right if shot.look == "right" else -right
    return np.stack([r, a, p[:, 2] - shot.draft], 1), f


def window(res, px):
    """帶寬受限的脈衝響應：Taylor 近似用 Hamming 加權的 sinc，−3 dB 寬度等於 res。"""
    b = 1.30 / res; n = int(math.ceil(6 * res / px)); x = np.arange(-n, n + 1) * px; h = np.sinc(b * x) * .54 + .23 * (np.sinc(b * x - 1) + np.sinc(b * x + 1)); return h / math.sqrt((h ** 2).sum())


def smooth(img, shot, px):
    from scipy.signal import fftconvolve
    return fftconvolve(fftconvolve(img, window(shot.range_res, px[0])[:, None], "same"), window(shot.azimuth_res, px[1])[None], "same")


_lock = threading.Lock()


def simulate(v, f, dims, shot=Shot(), device=None):
    """回傳 dict：power（線性強度，列為地距、行為方位）、parts（各反射次數的強度）、px（像素大小）、info。"""
    shot.check(); dims = check_dims(dims)
    if shot.draft >= dims[2]: raise ValueError("吃水必須小於總高")
    P, F = place(np.asarray(v, float), f, dims, shot); th = math.radians(shot.incidence); H = P[:, 2].max(); m = shot.margin or max(8 * shot.azimuth_res, .15 * max(dims)); lo, hi = P.min(0), P.max(0)
    r0, r1 = lo[0] - H / math.tan(th) - m, hi[0] + H * math.tan(th) + m; a0, a1 = lo[1] - m + min(0, shot.skew * H), hi[1] + m + max(0, shot.skew * H); px = shot.range_res / 2, shot.azimuth_res / 2
    nr, na = int(math.ceil((r1 - r0) / px[0])), int(math.ceil((a1 - a0) / px[1]))
    if nr * na > MAX_PIXELS: raise ValueError("影像過大，請放寬解析度或縮小場景")
    k = np.array([math.sin(th), 0, -math.cos(th)]); e = np.array([math.cos(th), 0, math.sin(th)]); pad = 2 * max(shot.range_res, shot.azimuth_res)
    u0, u1 = (r0 - pad) * e[0], (r1 + pad) * e[0]; aa, ab = a0 - pad, a1 + pad     # 射線平面：地面投影覆蓋整個場景
    want = min(shot.range_res * math.cos(th), shot.azimuth_res) / 5; step = max(want, math.sqrt((u1 - u0) * (ab - aa) / MAX_RAYS)); A = int(math.ceil((ab - aa) / step)); U = int(math.ceil((u1 - u0) / step)); far = float(np.linalg.norm(P, axis=1).max() + abs(u0) + abs(u1) + 10)
    g, q = SURFACES[shot.surface], MATERIALS[shot.material]
    flat = 10 ** (q.get("flat", 0.) / 10); D, o, cell = detail(P, np.asarray(F)) if flat < 1 else (np.ones((1, 1, 1), "float32"), np.zeros(3), 1.)
    with _lock:
        wp.init(); device = device or ("cuda" if wp.is_cuda_available() else "cpu")
        with wp.ScopedDevice(device):
            M = wp.Mesh(wp.array(P.astype("float32"), dtype=wp.vec3), wp.array(np.asarray(F, "int32").ravel(), dtype=wp.int32)); W, S, Z = (wp.zeros((A * U, BOUNCES), dtype=float) for _ in range(3))
            wp.launch(trace, A * U, inputs=[M.id, wp.vec3(*map(float, k)), wp.vec3(*map(float, e)), aa, u0, step, A, far, int(shot.seed), q["diffuse"], q["gloss"], math.radians(q["lobe"]), q["mirror"], 10 ** (g["back"] / 10), g["mirror"], math.radians(g["rough"]), shot.skew, flat, wp.array(D, dtype=float), wp.vec3(*map(float, o)), float(cell), W, S, Z]); W, S, Z = W.numpy(), S.numpy(), Z.numpy()
    # 單位：每單位波前面積的回波。除以每像素對應的波前面積，得到與射線密度無關的強度
    rng = np.random.default_rng(shot.seed); area = step * step / (px[0] * math.cos(th) * px[1]); parts = np.zeros((BOUNCES, nr, na)); total = np.zeros((nr, na)); L = int(shot.looks); idx, amp, own = [], [], []
    for b in range(BOUNCES):
        w = W[:, b] > 0; row = ((S[w, b] / math.sin(th) - r0) / px[0]).astype("int64"); col = np.floor((Z[w, b] - a0) / px[1]).astype("int64"); ok = (S[w, b] / math.sin(th) >= r0) & (row < nr) & (col >= 0) & (col < na); idx.append((row * na + col)[ok]); amp.append(np.sqrt(W[w, b][ok] * area)); own.append(np.full(ok.sum(), b))
        parts[b] = np.maximum(smooth(np.bincount(idx[b], amp[b] ** 2, nr * na).reshape(nr, na), Shot(range_res=shot.range_res, azimuth_res=shot.azimuth_res), px), 0) if len(idx[b]) else 0
    idx, amp = np.concatenate(idx), np.concatenate(amp); noise = 10 ** (shot.noise_db / 10)
    for _ in range(L):                                   # 表面粗糙度遠大於波長：每條射線相位獨立，自然形成斑點
        ph = rng.uniform(0, 2 * np.pi, len(idx)); re, im = (np.bincount(idx, amp * t, nr * na).reshape(nr, na) + rng.normal(0, math.sqrt(noise / 2), (nr, na)) for t in (np.cos(ph), np.sin(ph))); total += smooth(re, shot, px) ** 2 + smooth(im, shot, px) ** 2
    return dict(power=total / L, parts=parts, px=px, extent=(r0, r1, a0, a1), info=dict(asdict(shot), dims=dims, rays=A * U, ray_spacing=round(step, 4), coarse=step > 1.5 * want, shape=[nr, na], pixel=px, device=device, layover_m=round(H / math.tan(th), 2), shadow_m=round(H * math.tan(th), 2), model="geometric-1"))


def picture(power, low=2., high=99.7):
    """顯示用灰階。與本站影像相同，用振幅而非 dB；少數強反射點飽和。"""
    a = np.sqrt(power); lo, hi = np.percentile(a, (low, high)); return (np.clip((a - lo) / max(hi - lo, 1e-12), 0, 1) ** .7 * 255).astype("uint8")


def composite(parts):
    """紅：一次反射；綠：二次；藍：三次。各自以相同的 dB 範圍顯示。"""
    d = 10 * np.log10(np.maximum(parts, 1e-9)); return (np.clip((np.moveaxis(d, 0, -1) + 25) / 45, 0, 1) * 255).astype("uint8")
