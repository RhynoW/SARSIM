"""產生 sealevel.npz。需要網路（PROJ 的 EGM96 網格，公有領域）與 ../labeling/screening.csv。python build_sealevel.py"""
import csv
from pathlib import Path

import numpy as np
import pyproj

H = Path(__file__).resolve().parent
pyproj.network.set_network_enabled(True)
convert = pyproj.Transformer.from_crs("EPSG:4979", "EPSG:4326+5773", always_xy=True)
lon, lat = np.meshgrid(np.linspace(-180, 180, 721), np.linspace(90, -90, 361))
height = -convert.transform(lon, lat, np.zeros(lon.shape))[2]
assert np.isfinite(height).all() and abs(height[180, 360] - 17.2) < 1, "大地水準面網格不可用"
rows = list(csv.DictReader((H.parent / "labeling/screening.csv").open(encoding="utf-8-sig")))
inland = sorted(r["scene"] for r in rows if not r["error"] and float(r["sea_km2"]) == 0)
np.savez_compressed(H / "sealevel.npz", geoid_cm=np.round(height * 100).astype("int16"), inland=np.array(inland))
print(height.min().round(1), height.max().round(1), "內陸", len(inland), "/", len(rows))
