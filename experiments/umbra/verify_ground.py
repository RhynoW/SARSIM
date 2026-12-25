"""轉檔位置檢查：網站讀到的地距影像，與 Umbra 官方地理編碼影像（GEC）比對：python verify_ground.py（需要網路，只讀小範圍）

每景取 5×5 個 512 公尺方塊，兩邊重取樣到同一個 UTM 網格（1 公尺），用相位相關求位移。GEC 的投影高度可能不同，
所以另列「高度差造成的位移」：GEC 若投影在高 dh 公尺的面上，位移方向應與疊掩向量一致。結果寫入 verify_ground.json。"""
import json, math, sys
from pathlib import Path
import cv2, numpy as np, rasterio
from pyproj import Transformer
from rasterio.enums import Resampling
H = Path(__file__).resolve().parent; sys.path.insert(0, str(H.parents[1] / "iceye_web")); import umbra
from imagery import local_epsg, product_properties
N = 512; out = {}; viewer = umbra.LocalViewer()
prep = lambda a: (lambda q: (q - q.mean()) / (q.std() + 1e-9))(cv2.GaussianBlur(np.log(a.astype("float32") + np.median(a[a > 0]) * .3), (0, 0), 1.5))
for i, s in umbra.load().items():
    p = viewer.product(s, "GRD"); props = product_properties(s, p.path); epsg = local_epsg(s["lon"], s["lat"]); G = Transformer.from_crs(epsg, 4326, always_xy=True); rows = []
    with rasterio.open("/vsicurl/" + s["assets"]["sicd"].replace("_SICD.nitf", "_GEC.tif")) as d:
        T = Transformer.from_crs(4326, d.crs, always_xy=True); X = Transformer.from_crs(4326, epsg, always_xy=True); info = {k: v for k, v in d.tags().items() if "HAE" in k.upper() or "HEIGHT" in k.upper() or "ELEV" in k.upper()}; cx, cy = X.transform(s["lon"], s["lat"])
        for u in range(-2, 3):
            for v in range(-2, 3):
                e, n = np.meshgrid(cx + u * 800 - N / 2 + np.arange(N) + .5, cy + v * 800 + N / 2 - np.arange(N) - .5); lon, lat = G.transform(e, n); a, ok = p.sample(*p.locator.to_pixel(lon, lat))
                if ok.mean() < .98: continue
                x, y = T.transform(lon, lat); c, r = ~d.transform * (x, y); c0, r0, c1, r1 = int(c.min()) - 4, int(r.min()) - 4, int(c.max()) + 5, int(r.max()) + 5      # GEC 是旋轉過的 UTM 網格
                if min(c0, r0) < 0 or c1 > d.width or r1 > d.height: continue
                m = max(1, 1 / math.hypot(d.transform.a, d.transform.d)); shape = round((r1 - r0) / m), round((c1 - c0) / m); b = d.read(1, window=rasterio.windows.Window(c0, r0, c1 - c0, r1 - r0), out_shape=shape, resampling=Resampling.average).astype("float32"); b = cv2.remap(b, ((c - c0) * shape[1] / (c1 - c0) - .5).astype("float32"), ((r - r0) * shape[0] / (r1 - r0) - .5).astype("float32"), cv2.INTER_LINEAR)
                if (b > 0).mean() < .98: continue
                (dx, dy), q = cv2.phaseCorrelate(prep(a).astype("float32"), prep(b).astype("float32"), cv2.createHanningWindow((N, N), cv2.CV_32F))
                if q > .15: rows.append((dx, -dy, q))
    if not rows: out[i] = dict(site=s["site"], blocks=0); print(i, s["site"], "沒有可用方塊"); continue
    r = np.array(rows); east, north = np.median(r[:, :2], 0); f = json.loads((Path(s["_folder"]) / "GRD.json").read_text(encoding="utf8"))["properties"]; x0, y0 = p.locator.to_lonlat(np.array([2000., 2100.]), np.array([2000., 2000.])); E, NN = X.transform(x0, y0); away = np.array([E[1] - E[0], NN[1] - NN[0]]); away /= np.hypot(*away); right = np.array([-away[1], away[0]])
    L = right * f["sarsim:skew"] + away * f["sarsim:layover_range"]; dh = float(-(np.array([east, north]) @ L) / (L @ L)); left = np.array([east, north]) + dh * L
    out[i] = dict(site=s["site"], blocks=len(r), east_m=round(float(east), 2), north_m=round(float(north), 2), spread_m=round(float(np.median(np.hypot(r[:, 0] - east, r[:, 1] - north))), 2), quality=round(float(np.median(r[:, 2])), 2), height_used=round(p.locator.gcp_height, 1), implied_gec_height_difference=round(dh, 1), residual_m=round(float(np.hypot(*left)), 2), gec_tags=info); print(i, out[i])
(H / "verify_ground.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf8")
