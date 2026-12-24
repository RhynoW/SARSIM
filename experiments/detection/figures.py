"""把 probe.py 的結果分區計數並截圖。區域以人工在影像上框定，只用來說明，不是正式評估。"""
import cv2, numpy as np, rasterio
from pathlib import Path
H = Path(__file__).resolve().parent; f = next((H.parents[2] / "data/iceye").glob("*4770346*/*_GRD.tif"))
box = np.load(H / "probe_4770346.npz")["box"]; k = 5000 / 1200
def inside(x0, y0, x1, y1): return [b for b in box if x0*k <= b[0]+b[2]/2 < x1*k and y0*k <= b[1]+b[3]/2 < y1*k]
with rasterio.open(f) as d:
    for name, r in {"anchorage": (0, 860, 520, 1180), "smallboats": (890, 950, 1080, 1180)}.items():
        x0, y0, x1, y1 = [int(v * k * 4) for v in r]; a = d.read(1, window=((y0, y1), (x0, x1)), out_shape=((y1-y0)//4, (x1-x0)//4), resampling=rasterio.enums.Resampling.average).astype(float)
        lo, hi = np.percentile(a, [5, 99.7]); im = cv2.cvtColor(np.clip((a-lo)/(hi-lo)*255, 0, 255).astype("uint8"), cv2.COLOR_GRAY2BGR); found = inside(*r)
        for b in found: cv2.rectangle(im, (int(b[0]-x0/4)-5, int(b[1]-y0/4)-5), (int(b[0]-x0/4+b[2])+5, int(b[1]-y0/4+b[3])+5), (255, 0, 255), 3)
        s = 1100 / im.shape[1]; cv2.imencode(".jpg", cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA))[1].tofile(H / f"fig_{name}.jpg")
        big = [b for b in found if max(b[2], b[3]) >= 50]; print(name, "候選", len(found), "長邊>=50 m", len(big), "面積 km2", round((x1-x0)*(y1-y0)*.25**2/1e6, 1))
