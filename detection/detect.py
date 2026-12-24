"""離岸船舶偵測（改良 CFAR）：python detect.py <場景編號> [--out 檔案.geojson]

流程：1–2.5 公尺像素 → 海面高度修正 → 海陸遮罩 → 區域背景與起伏 → 亮度門檻 → 裁掉旁瓣 → 合併 → 尺寸與鬼影檢查 → GeoJSON。
輸出是「候選目標」，未經現地驗證；length_m 是亮區長度，不是船長。"""
import argparse, json, math, sys, time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
import cv2, numpy as np, pyproj, rasterio
from rasterio.windows import Window
from scipy import ndimage
from shapely.geometry import shape
H = Path(__file__).resolve().parent
sys.path[:0] = [str(H.parent / "iceye_web"), str(H.parent / "labeling")]
import screen  # noqa: E402
from catalog import load_local  # noqa: E402
from imagery import GDAL_OPTIONS, Viewer  # noqa: E402

VERSION = "cfar-4"


def geoid(lon, lat):
    """大地水準面高（EGM96，公尺），即當地海面的橢球高。第一次使用時下載網格。"""
    pyproj.network.set_network_enabled(True)
    f = lambda x, y: -pyproj.Transformer.from_crs("EPSG:4979", "EPSG:4326+5773", always_xy=True).transform(x, y, 0)[2]
    if not abs(f(0, 0) - 17.2) < 1: raise RuntimeError("無法取得大地水準面網格，海面位置會有數十至數百公尺的誤差")
    return f(lon, lat)


@dataclass(frozen=True)
class Params:
    pixel: float = 2.5        # 使用不超過此大小（公尺）的最粗影像層
    smooth: float = 6.0       # 偵測前的平均範圍（公尺），壓低斑點
    window: float = 700.0     # 估計海面背景的範圍（公尺），須遠大於船身
    seed_db: float = 7.0      # 中心須比背景亮這麼多（dB）
    seed_k: float = 6.0       # 且至少是海面起伏的這麼多倍
    grow_db: float = 4.0      # 船身範圍的門檻
    grow_k: float = 3.0
    drop_db: float = 17.0     # 與最亮處相差此值以內者一定算船身
    deep_db: float = 40.0     # 較暗但夠寬的部分也算船身，最多暗到此值
    lobe: float = 8.0         # 旁瓣是細線：平均後仍窄於 smooth + lobe 的暗部裁掉（公尺）
    join: float = 20.0        # 同一亮區內相距此範圍的亮塊視為同一目標（公尺）
    min_length: float = 15.0
    max_length: float = 480.0 # 最長的船約 400 m
    faint_db: float = 10.0    # 亮部對比低於此值：可能是海流、尾跡或養殖設施
    land_width: float = 150.0 # 比背景亮且最窄處超過此寬度者，視為海陸資料未收錄的陸地（公尺）
    coast: float = 0.3        # 只收離陸地此距離以外的目標（公里）


def background(db, use, px, p):
    """以中位數與第 84 百分位估計海面亮度和起伏；少數亮船不會拉高估計值。"""
    h, w = db.shape; step = max(8, round(p.window / 4 / px)); half = round(p.window / 2 / px); thin = max(1, round(p.window / 90 / px))
    ys, xs = range(step // 2, h + step // 2, step), range(step // 2, w + step // 2, step)
    d = np.where(use, db, np.nan)[::thin, ::thin].astype("float32")
    mid, dev = np.full((len(ys), len(xs)), np.nan, "float32"), np.full((len(ys), len(xs)), np.nan, "float32")
    for i, y in enumerate(ys):
        for j, x in enumerate(xs):
            v = d[max(0, y - half) // thin:(y + half) // thin + 1, max(0, x - half) // thin:(x + half) // thin + 1]; v = v[np.isfinite(v)]
            if v.size >= 200: a, b = np.percentile(v, (50, 84)); mid[i, j], dev[i, j] = a, b - a
    if not np.isfinite(mid).any(): return None
    if np.isnan(mid).any():  # 海面太少的格子沿用最近的估計
        k = ndimage.distance_transform_edt(np.isnan(mid), return_distances=False, return_indices=True); mid, dev = mid[tuple(k)], dev[tuple(k)]
    gy, gx = (np.arange(h, dtype="float32") - step // 2) / step, (np.arange(w, dtype="float32") - step // 2) / step
    m = np.meshgrid(gx, gy); big = lambda a: cv2.remap(a, m[0], m[1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return big(mid), np.maximum(big(dev), .3)


def find(power, valid, dist, px, p=Params()):
    """在一塊影像中找目標。power 為線性強度，dist 為離陸地距離（公里）。座標單位為像素。"""
    sea = valid & (dist >= .06)
    if sea.mean() < .002: return []
    k = max(1, round(p.smooth / px)) | 1; f = sea.astype("float32")
    low = lambda n: cv2.boxFilter(power * f, -1, (n, n)) / np.maximum(cv2.boxFilter(f, -1, (n, n)), 1e-3)
    db = 10 * np.log10(np.maximum(low(k), 1e-9)); bg = background(db, sea, px, p)
    if bg is None: return []
    mid, dev = bg; over = np.where(sea, db - mid, -99)
    seed, grow = over > np.maximum(p.seed_db, p.seed_k * dev), over > np.maximum(p.grow_db, p.grow_k * dev)
    # 未收錄的新生地：大片都比海面亮。船最寬約 60 m，不會被這個條件排除
    c = max(1, round(8 / px)); q = p.land_width / px / c; small = cv2.resize(((over > p.grow_db) & sea).astype("float32"), None, fx=1 / c, fy=1 / c, interpolation=cv2.INTER_AREA)
    core = ndimage.distance_transform_edt(np.pad(small > .5, 1))[1:-1, 1:-1] > q / 2
    if core.any(): grow &= cv2.resize((ndimage.distance_transform_edt(~core) > q / 2 + 100 / px / c).astype("uint8"), over.shape[::-1], interpolation=cv2.INTER_NEAREST) > 0
    lab, n = ndimage.label(grow, np.ones((3, 3)))
    if not n: return []
    hot = np.zeros(n + 1, bool); hot[np.unique(lab[seed])] = True; hot[0] = False
    peak = np.full(n + 1, -99.); idx = np.flatnonzero(hot)
    if not idx.size: return []
    peak[idx] = ndimage.maximum(over, lab, idx)
    top = peak[lab]; body = hot[lab] & (over > top - p.deep_db)
    disk = lambda m: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(1, round(m / px)) | 1,) * 2)
    body &= (over > top - p.drop_db) | (cv2.morphologyEx(body.astype("uint8"), cv2.MORPH_OPEN, disk(k * px + p.lobe)) > 0)
    lab, n = ndimage.label(cv2.morphologyEx(body.astype("uint8"), cv2.MORPH_CLOSE, disk(p.join)), np.ones((3, 3)))
    out = []
    for i, s in enumerate(ndimage.find_objects(lab), 1):
        m = (lab[s] == i) & body[s]
        if not (m & seed[s]).any(): continue
        y, x = np.nonzero(m); pts = np.stack([x + s[1].start, y + s[0].start], 1).astype("float32")
        c, (a, b), t = cv2.minAreaRect(pts); a, b = a + 1, b + 1
        # 平均濾波使亮區向外擴張約 k-1 個像素的一半
        shrink = (k - 1) / 2; a, b = max(1, a - shrink), max(1, b - shrink); length, width = max(a, b) * px, min(a, b) * px
        cy, cx = int(np.clip(c[1], 0, dist.shape[0] - 1)), int(np.clip(c[0], 0, dist.shape[1] - 1))
        if not p.min_length <= length <= p.max_length or dist[cy, cx] < p.coast: continue
        v = over[s][m]; r = dev[s][m]; box = cv2.boxPoints((c, (a, b), t)); e = max((box[1] - box[0], box[2] - box[1]), key=lambda d: d @ d)
        contrast = float(np.percentile(v, 90)); tilt = math.degrees(math.atan2(abs(e[1]), abs(e[0])))  # 與方位向（行）的夾角
        flag = "faint" if contrast < p.faint_db else "streak" if length > 5 * width and tilt < 12 and contrast < 15 else None  # 碎浪在方位向拖成細條
        out.append(dict(x=c[0], y=c[1], corners=box, length_m=length, width_m=width, contrast_db=contrast, flag=flag,
                        z=float((v / r).max()), fill=float(m.sum() / max(1, a * b)), energy=float((10 ** (v / 10)).sum() * px * px)))
    return out


class Scene:
    def __init__(self, record, viewer, ocean, p=Params()):
        self.id, self.p = record["id"], p; self.product = q = viewer.product(record, "GRD"); L = q.locator
        r, c = q.shape[0] / 2, q.shape[1] / 2; lon, lat = L.to_lonlat(np.array([r, r, r + 1]), np.array([c, c + 1, c])); e, n = 111320 * math.cos(math.radians(lat[0])), 110574
        self.col_m, self.row_m = (math.hypot((lon[i] - lon[0]) * e, (lat[i] - lat[0]) * n) for i in (1, 2))
        self.level = max(i for i, f in enumerate(q.levels) if i == 0 or f * max(self.col_m, self.row_m) <= p.pixel)
        self.shape = q.level_shapes[self.level]; self.factor = q.shape[0] / self.shape[0], q.shape[1] / self.shape[1]
        self.px = math.sqrt(self.col_m * self.row_m * self.factor[0] * self.factor[1])
        with rasterio.Env(**screen.ENV): self.sea, self.inside, self.dist, self.T, _, _ = screen.surface(shape(record["footprint"]), ocean)
        with rasterio.Env(**GDAL_OPTIONS), rasterio.open(q.path) as d: self.meta = json.loads(d.tags().get("ICEYE_PROPERTIES", "{}"))
        # 影像以整景平均高度定位；海面較低，實際位置較靠近雷達（列較小）。位移 = 高度差 / tan(入射角)
        if self.meta.get("iceye:orientation") != "shadows-down": raise ValueError("影像方向不是 shadows-down，無法修正海面位置")
        self.height, self.stripmap = L.gcp_height - geoid(*L.center), record["mode"] == "stripmap"

    def lift(self, row):
        """海面目標應減去的全解析度列數。第一列為近距離。"""
        a, b = (self.meta[f"iceye:incidence_angle_{k}"] for k in ("near", "far")); return self.height / np.tan(np.radians(a + (b - a) * np.clip(np.asarray(row, float) / self.product.shape[0], 0, 1))) / self.row_m

    def sea_lonlat(self, y, x):  # 此層像素 → 海面上的實際經緯度
        r, c = self.full(y, x); return self.product.locator.to_lonlat(r - self.lift(r), c)

    def full(self, y, x):  # 此層像素 → 全解析度像素
        return (np.asarray(y) + .5) * self.factor[0] - .5, (np.asarray(x) + .5) * self.factor[1] - .5

    def distance(self, y0, x0, h, w):
        """離陸地距離，每約 32 像素計算一次再內插。"""
        ny, nx = max(2, h // 32), max(2, w // 32); yy, xx = np.meshgrid(np.linspace(0, h - 1, ny), np.linspace(0, w - 1, nx), indexing="ij")
        lon, lat = self.sea_lonlat((yy + y0).ravel(), (xx + x0).ravel())
        c, r = ~self.T * (lon, lat); r, c = (np.clip(np.floor(v).astype(int), 0, m - 1) for v, m in zip((r, c), self.dist.shape))
        d = np.minimum(self.dist, 9)[r, c].reshape(ny, nx).astype("float32"); m = np.meshgrid(np.linspace(0, nx - 1, w, dtype="float32"), np.linspace(0, ny - 1, h, dtype="float32")); return cv2.remap(d, *m, cv2.INTER_LINEAR)

    def tiles(self, core=2048):
        """有離岸海面的分塊：(列起點, 行起點)。"""
        H_, W_ = self.shape; out = []
        for y in range(0, H_, core):
            for x in range(0, W_, core):
                if (self.distance(y, x, min(core, H_ - y), min(core, W_ - x)) >= self.p.coast).any(): out.append((y, x))
        return out

    def load(self, y, x, core=2048):
        """回傳含外圍的一塊影像，外圍寬度足夠容納整艘船與背景估計。"""
        m = round((self.p.window / 2 + 100) / self.px); y0, x0 = max(0, y - m), max(0, x - m); y1, x1 = min(self.shape[0], y + core + m), min(self.shape[1], x + core + m)
        for wait in (2, 6, 15, None):  # 大量讀取時偶有連線中斷
            try:
                with self.product.dataset(self.level) as d: return d.read(1, window=Window(x0, y0, x1 - x0, y1 - y0)), y0, x0
            except rasterio.errors.RasterioIOError:
                if wait is None: raise
                time.sleep(wait)

    def tile(self, y, x, core=2048, p=None, dn=None):
        dn, y0, x0 = dn or self.load(y, x, core); q = self.product; valid = dn != (q.nodata if q.nodata is not None else 0)
        power = np.square(q.amplitude(dn).astype("float32")); got = find(power, valid, self.distance(y0, x0, *dn.shape), self.px, p or self.p); out = []
        for t in got:
            t["y"] += y0; t["x"] += x0; t["corners"] = t["corners"] + (x0, y0)
            if y <= t["y"] < y + core and x <= t["x"] < x + core: out.append(t)  # 中心落在本塊者才收，避免重複
        return out

    def ghosts(self, found):
        """方位模糊：強目標的假影出現在同距離、方位相隔 λR·PRF/2Vs 處（Vs 為衛星速度）。只標記，不刪除；僅適用條帶模式。"""
        try: m = self.meta; speed = math.hypot(*m["iceye:orbit_states"][0]["velocity"]); R = m["iceye:range"]; shift = 299792458 / m["sar:center_frequency"] * R * m["iceye:acquisition_prf"] / 2 / speed
        except (KeyError, TypeError, IndexError): return None
        ay, ax = self.row_m * self.factor[0], self.col_m * self.factor[1]  # 列為距離向、行為方位向
        for t in found:
            t["ghost_of"] = next((i for i, s in enumerate(found) if s["energy"] > 30 * t["energy"] and abs(s["y"] - t["y"]) * ay < 150 and any(abs(abs(s["x"] - t["x"]) * ax - n * shift) < .04 * n * shift for n in (1, 2))), None)
        return shift

    def run(self, limit=None, workers=6):
        t = self.tiles(); t = t[:limit] if limit else t
        with ThreadPoolExecutor(workers) as pool: found = [d for r in pool.map(lambda k: self.tile(*k), t) for d in r]
        found.sort(key=lambda d: -d["z"]); shift = self.ghosts(found) if self.stripmap else None
        return found, dict(scene=self.id, version=VERSION, params=asdict(self.p), pixel_m=round(self.px, 3), tiles=len(t), sea_shift_m=round(float(self.lift(self.product.shape[0] / 2) * self.row_m)), ghost_shift_m=shift and round(shift), image_version=self.product.info()["version"])

    def geojson(self, found, info):
        F = []
        for i, t in enumerate(found):
            lon, lat = self.product.locator.to_lonlat(*self.full(t["corners"][:, 1], t["corners"][:, 0])); ring = [[round(float(a), 7), round(float(b), 7)] for a, b in zip(lon, lat)]
            a, b = self.sea_lonlat(np.array([t["y"]]), np.array([t["x"]]))
            F.append(dict(type="Feature", geometry=dict(type="Polygon", coordinates=[ring + ring[:1]]), properties=dict(id=i, **{k: round(t[k], 2) for k in ("length_m", "width_m", "contrast_db", "z", "fill")}, flag=t["flag"], sea_lonlat=[round(float(a[0]), 6), round(float(b[0]), 6)], ghost_of=t.get("ghost_of"))))
        return dict(type="FeatureCollection", properties=dict(info, note="程式候選目標，未經現地驗證；尺寸為亮區大小。框與瀏覽器影像對齊；sea_lonlat 為修正到海面高度後的位置"), features=F)


def resources():
    d = str(screen.DATA); return load_local(d), Viewer(d + "/iceye"), screen.ocean_index()


def main():
    a = argparse.ArgumentParser(description=__doc__); a.add_argument("scene"); a.add_argument("--out"); a = a.parse_args(); S, v, o = resources(); t = time.time()
    s = Scene(next(r for k, r in S.items() if f"_{a.scene}_" in k or k == a.scene), v, o); found, info = s.run(); g = s.geojson(found, info)
    print(f"{s.id}：{len(found)} 個候選，其中 {sum(not d['flag'] and d.get('ghost_of') is None for d in found)} 個未被標記為可疑（≥50 m {sum(d['length_m'] >= 50 and not d['flag'] and d.get('ghost_of') is None for d in found)}）；海面位移 {info['sea_shift_m']} m，像素 {s.px:.2f} m，{info['tiles']} 塊，{time.time() - t:.0f} 秒")
    if a.out: Path(a.out).write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__": main()
