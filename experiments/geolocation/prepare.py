"""下載卡亞俄港 Sentinel-2 影像窗，並用瀏覽器的定位模型產生同網格 ICEYE GRD。"""
import json, sys
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from concurrent.futures import ThreadPoolExecutor
import cv2, numpy as np, rasterio
from pyproj import Transformer
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "Claude/iceye_web"))
from imagery import Product, GDAL_OPTIONS
W, S, E, N = 263600, 8664900, 268400, 8669300   # UTM 18S
FINE = 2.5
q = dict(collections="sentinel-2-l2a", bbox="-77.16,-12.06,-77.13,-12.03",
         datetime="2024-06-01T00:00:00Z/2026-03-31T23:59:59Z", limit=250)
with urlopen("https://earth-search.aws.element84.com/v1/search?" + urlencode(q), timeout=30) as r:
    items = [f for f in json.load(r)["features"] if "18LTM" in f["id"]]
def clear(f):
    with rasterio.Env(**GDAL_OPTIONS), rasterio.open("/vsicurl/" + f["assets"]["scl"]["href"]) as d:
        a = d.read(1, window=d.window(W, S, E, N).round_offsets().round_lengths())
    return float(np.isin(a, [4, 5, 6, 7, 11]).mean() - 2 * np.isin(a, [3, 8, 9, 10]).mean())
items = [f for f in items if f["properties"]["eo:cloud_cover"] < 70]
with ThreadPoolExecutor(12) as t: score = list(t.map(clear, items))
rank = sorted(zip(score, items), key=lambda x: -x[0])
must = [x for x in rank if x[1]["id"] == "S2A_18LTM_20250414_1_L2A"]
chosen = must + [x for x in rank if x not in must][:5]
def chip(f):
    with rasterio.Env(**GDAL_OPTIONS), rasterio.open("/vsicurl/" + f["assets"]["nir"]["href"]) as d:
        w = d.window(W, S, E, N).round_offsets().round_lengths(); a = d.read(1, window=w); t = d.window_transform(w)
    assert (t.c, t.f, t.a) == (W, N, 10), t
    return a
with ThreadPoolExecutor(6) as t: chips = list(t.map(chip, [f for _, f in chosen]))
meta = [dict(id=f["id"], date=f["properties"]["datetime"][:10], clear=round(s, 3), cloud=f["properties"]["eo:cloud_cover"],
             baseline=f["properties"].get("s2:processing_baseline"), orbit=f["properties"].get("s2:product_uri")) for s, f in chosen]
tif = next((ROOT / "data/iceye").glob("*4770346*/*_GRD.tif"))
p = Product(str(tif), {"mode": "scan", "assets": {}}, "GRD")
nx, ny = int((E - W) / FINE), int((N - S) / FINE)
x, y = np.meshgrid(W + (np.arange(nx) + .5) * FINE, N - (np.arange(ny) + .5) * FINE)
r, c = p.locator.to_pixel(*Transformer.from_crs(32718, 4326, always_xy=True).transform(x, y))
sar = np.zeros((ny, nx), "float32"); ok = np.zeros((ny, nx), bool)
for i in range(0, ny, 256):
    for j in range(0, nx, 256):
        s_ = np.s_[i:i + 256, j:j + 256]; a, v = p.sample(r[s_], c[s_]); sar[s_] = np.where(v, p.amplitude(a), 0); ok[s_] = v
np.savez_compressed("data.npz", s2=np.stack(chips), sar=sar, ok=ok, extent=[W, S, E, N], fine=FINE)
json.dump(meta, open("reference_images.json", "w"), indent=1)
m = json.load(open(tif.with_suffix(".json"), encoding="utf-8"))["properties"]
print(json.dumps(meta, indent=0)); print({k: m.get(k) for k in m if any(w in k for w in ("orbit_state", "direction", "incidence", "off_nadir", "heading", "azimuth", "height"))} if len(m) else "")
print("valid", ok.mean())
