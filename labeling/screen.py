"""篩選含海面的場景，並切出標註格：python screen.py

海陸來源：ESA WorldCover 2021 v200（10 m，CC BY 4.0）的水體，加上 Natural Earth 1:10m 海洋（公有領域）區分海與湖。
WorldCover 在外海與部分小島沒有資料（404 或值為 0），改用 Natural Earth 判斷，該處海岸線較粗。只讀需要的範圍，不下載整檔。
需先下載 https://naciscdn.org/naturalearth/10m/physical/ne_10m_ocean.zip 存成 ne/o.zip。"""
import csv, json, math, pickle, sys, time, warnings, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np, rasterio
from scipy import ndimage
from rasterio.errors import RasterioIOError
from rasterio.features import rasterize
from rasterio.transform import from_bounds as grid
from rasterio.windows import from_bounds as window
from shapely import STRtree, box
from shapely.geometry import mapping, shape
warnings.filterwarnings("ignore", category=rasterio.errors.NotGeoreferencedWarning)
H = Path(__file__).resolve().parent; sys.path.insert(0, str(H.parent / "iceye_web"))
from catalog import find_data_dir  # noqa: E402
DATA = Path(find_data_dir())
WC = "/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{}{:02d}{}{:03d}_Map.tif"
ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif", GDAL_HTTP_TIMEOUT="30", GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="1")
CELL = {"spotlight": 1.0, "stripmap": 3.0, "scan": 6.0}  # 標註格邊長（公里）：約為一個螢幕能看清楚 50 m 船的範圍
COAST = 0.3  # 外海格與陸地的最小距離（公里）
KM = 111.32


def ocean_index():
    import shapefile
    saved = H / "ne/ocean.pkl"
    if saved.exists(): return STRtree(pickle.loads(saved.read_bytes()))
    z = zipfile.ZipFile(H / "ne/o.zip"); f = {k: z.open(f"ne_10m_ocean.{k}") for k in ("shp", "shx", "dbf")}
    parts = []
    for s in shapefile.Reader(**f).shapes():
        g = shape(s.__geo_interface__); g = g if g.is_valid else g.buffer(0)
        for x in range(-180, 180, 5):  # 切塊，之後查詢才快
            strip = g.intersection(box(x, -90, x + 5, 90))
            parts += [q for y in range(-90, 90, 5) if not (q := strip.intersection(box(x, y, x + 5, y + 5))).is_empty]
    saved.write_bytes(pickle.dumps(parts))
    return STRtree(parts)


def landcover(w, s, e, n, width, height):
    out = np.zeros((height, width), 'uint8'); xs, ys = (e - w) / width, (n - s) / height
    for lat in range(math.floor(s / 3) * 3, math.ceil(n / 3) * 3, 3):
        for lon in range(math.floor(w / 3) * 3, math.ceil(e / 3) * 3, 3):
            a, b, c, d = max(w, lon), max(s, lat), min(e, lon + 3), min(n, lat + 3)
            x0, x1, y0, y1 = round((a - w) / xs), round((c - w) / xs), round((n - d) / ys), round((n - b) / ys)
            if x1 <= x0 or y1 <= y0: continue
            url = WC.format("S" if lat < 0 else "N", abs(lat), "W" if lon < 0 else "E", abs(lon))
            try:
                with rasterio.open(url) as f: a = f.read(1, window=window(a, b, c, d, f.transform), out_shape=(y1 - y0, x1 - x0), boundless=False)
            except RasterioIOError as error:
                if "404" not in str(error): raise
                if lat < -60: raise ValueError("WorldCover 不含南極")
                continue
            out[y0:y1, x0:x1] = a
    return out


def surface(g, ocean):
    """場景範圍 g 的海面。回傳 sea、inside（影像內）、離陸地距離（公里）、座標轉換、每格公里數、無資料與海洋來源。偵測器也使用這份遮罩。"""
    w, s, e, n = g.bounds
    kx = KM * math.cos(math.radians(g.centroid.y)); W, S = (e - w) * kx, (n - s) * KM
    r = max(0.01, max(W, S) / 2500)  # 每格公里數
    pad = COAST + 2 * r; w, e, s, n = w - pad / kx, e + pad / kx, s - pad / KM, n + pad / KM
    cols, rows = round((e - w) * kx / r), round((n - s) * KM / r); T = grid(w, s, e, n, cols, rows)
    cover = landcover(w, s, e, n, cols, rows)
    near = [ocean.geometries[i] for i in ocean.query(box(w, s, e, n))]
    sea_seed = rasterize([(mapping(x), 1) for x in near], (rows, cols), transform=T, all_touched=False).astype(bool) if near else np.zeros((rows, cols), bool)
    wet = (cover == 80) | ((cover == 0) & sea_seed)  # 無資料處改用 Natural Earth
    # 與海洋重疊的水體才是海；港池、河口因相連而保留，內陸湖排除
    lab, _ = ndimage.label(wet); keep = np.unique(lab[sea_seed & wet]); sea = np.isin(lab, keep[keep > 0])
    inside = rasterize([(mapping(g), 1)], (rows, cols), transform=T).astype(bool)
    dist = np.full(sea.shape, np.inf) if sea.all() else ndimage.distance_transform_edt(sea) * r
    return sea, inside, dist, T, r, (cover == 0, sea_seed)


def screen(f, ocean):
    p = f["properties"]; g = shape(f["geometry"]); mode = p["成像模式"]; w, s, e, n = g.bounds
    row = dict(scene=p["場景ID"], time=p["拍攝時間UTC"], mode=mode, category=p["S3資料分類"], lat=round(g.centroid.y, 4), lon=round(g.centroid.x, 4), place=p["最近參考聚落"], country=p["國家或地區（中心落點）"], sea_name=p["海域（中心落點）"])
    if e - w > 180: return dict(row, error="跨越換日線"), []
    try: sea, inside, dist, T, r, (blank, sea_seed) = surface(g, ocean)
    except ValueError as error: return dict(row, error=str(error)), []
    rows, cols = sea.shape; far = dist >= COAST
    area = r * r; size = CELL[mode]; step = max(1, round(size / r)); cells = []
    y0, x0 = ((rows % step) // 2, (cols % step) // 2)
    for i, y in enumerate(range(y0, rows - step + 1, step)):
        for j, x in enumerate(range(x0, cols - step + 1, step)):
            q = (slice(y, y + step), slice(x, x + step))
            if inside[q].mean() < .5 or not (sea & inside)[q].any(): continue
            a, b = T * (x, y + step), T * (x + step, y)
            cells.append(dict(id=f"r{i}c{j}", bounds=[round(v, 6) for v in (*a, *b)], zone="外海" if far[q][inside[q]].all() else "近岸", sea=round(float(sea[q][inside[q]].mean()), 3)))
    row.update(area_km2=round(float(inside.sum()) * area, 1), no_wc=round(float(blank[inside].mean()), 3), sea_km2=round(float((sea & inside).sum()) * area, 1), sea_share=round(float((sea & inside).sum() / max(1, inside.sum())), 3), offshore_km2=round(float((far & inside).sum()) * area, 1),
               offshore_cells=sum(c["zone"] == "外海" for c in cells), coastal_cells=sum(c["zone"] == "近岸" for c in cells), ne_sea_share=round(float((sea_seed & inside).sum() / max(1, inside.sum())), 3), ice_risk=abs(g.centroid.y) > 60)
    return row, cells


def main():
    F = [f for f in json.loads((DATA / "iceye_footprints.geojson").read_text(encoding="utf-8"))["features"] if f["properties"]["record_type"] == "scene"]
    if len(sys.argv) > 1: F = [f for f in F if any(a in f["properties"]["場景ID"] for a in sys.argv[1:])]
    t = time.time(); ocean = ocean_index(); print("海洋索引", round(time.time() - t, 1), "s", len(F), "景", flush=True)
    def one(f):
        with rasterio.Env(**ENV): return screen(f, ocean)
    with ThreadPoolExecutor(32) as pool: out = list(pool.map(one, F))
    # 地點分組：範圍重疊或中心相距 50 km 以內者同組，訓練與測試不得拆開
    G = [shape(f["geometry"]) for f in F]; parent = list(range(len(F)))
    def root(i):
        while parent[i] != i: parent[i] = parent[parent[i]]; i = parent[i]
        return i
    for i in range(len(F)):
        for j in range(i):
            a, b = G[i].centroid, G[j].centroid; dx = min(abs(a.x - b.x), 360 - abs(a.x - b.x))
            if G[i].intersects(G[j]) or math.hypot(dx * math.cos(math.radians((a.y + b.y) / 2)), a.y - b.y) * KM < 50: parent[root(i)] = root(j)
    names = {}
    for i, (row, _) in enumerate(out): row["group"] = names.setdefault(root(i), f"G{len(names) + 1:03d}")
    keys = ["scene", "group", "time", "mode", "category", "lat", "lon", "country", "sea_name", "place", "area_km2", "sea_km2", "sea_share", "ne_sea_share", "no_wc", "offshore_km2", "offshore_cells", "coastal_cells", "ice_risk", "error"]
    if len(sys.argv) == 1:
        with (H / "screening.csv").open("w", newline="", encoding="utf-8-sig") as f:
            c = csv.DictWriter(f, keys); c.writeheader(); c.writerows(row for row, _ in out)
        (H / "cells.json").write_text(json.dumps({r["scene"]: c for r, c in out if c}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    else:
        for row, c in out: print(row, len(c))
    sea = [r for r, _ in out if r.get("sea_km2", 0) >= 1]
    print(round(time.time() - t), "s；含海 ≥1 km²", len(sea), "；有外海格", sum(r.get("offshore_cells", 0) > 0 for r, _ in out), "；無法判定", [(r["scene"][-25:], r["error"]) for r, _ in out if "error" in r])


if __name__ == "__main__": main()
