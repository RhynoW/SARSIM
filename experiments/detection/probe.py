"""可行性試算：單景 CFAR，量測時間、海陸候選數；不是正式偵測器。python probe.py"""
import csv, json, sys, time
from pathlib import Path
import cv2, numpy as np
H = Path(__file__).resolve().parent; R = H.parents[2]
sys.path.insert(0, str(R / "Claude/iceye_web"))
from imagery import Viewer
from catalog import load_local
S = load_local(str(R / "data")); v = Viewer(str(R / "data/iceye")); out = []
for sid in [k for k in S if "_4770346_" in k or "_6535129_" in k]:
    p = v.product(S[sid], "GRD"); t = time.time(); h, w = p.shape
    import rasterio
    f = next((R / "data/iceye" / sid).glob("*_GRD.tif"))
    with rasterio.open(f) as d: dn = d.read(1)
    t1 = time.time(); I = p.amplitude(dn).astype("float32") ** 2; k = 4
    I = cv2.resize(I, (w // k, h // k), interpolation=cv2.INTER_AREA); valid = cv2.resize((dn > 0).astype("uint8"), I.shape[::-1], interpolation=cv2.INTER_NEAREST) > 0
    px = p.pixel_size * k if hasattr(p, "pixel_size") else 1.0
    def ring(a, g, b): return (cv2.boxFilter(a, cv2.CV_64F, (b, b), normalize=False) - cv2.boxFilter(a, cv2.CV_64F, (g, g), normalize=False))
    g, b = 301, 401  # 保護窗 300 m：需大於最長船身
    mean = ring(I, g, b) / np.maximum(ring(valid.astype("float32"), g, b), 1)
    med = cv2.resize(cv2.medianBlur(np.clip(10 * np.log10(np.maximum(cv2.resize(I, (w // 32, h // 32), interpolation=cv2.INTER_AREA), 1)) * 2, 0, 255).astype("uint8"), 101), I.shape[::-1]) / 2.0
    rows = {}
    for name, ref in (("mean", 10 * np.log10(np.maximum(mean, 1))), ("median", med)):
        m = ((10 * np.log10(np.maximum(I, 1)) - ref > 10) & valid).astype("uint8")
        m = cv2.morphologyEx(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), "uint8")), cv2.MORPH_CLOSE, np.ones((9, 9), "uint8"))
        n, _, st, ce = cv2.connectedComponentsWithStats(m); keep = [i for i in range(1, n) if st[i, 4] >= 40]; rows[name] = (st[keep], ce[keep], m)
    t2 = time.time(); print(sid[:30], "shape", p.shape, "read", round(t1 - t, 1), "detect", round(t2 - t1, 1), {a: len(r[0]) for a, r in rows.items()}, "px", px)
    g8 = np.clip((10 * np.log10(np.maximum(I, 1)) - np.percentile(10 * np.log10(np.maximum(I[valid], 1)), 2)) * 6, 0, 255).astype("uint8")
    view = cv2.cvtColor(g8, cv2.COLOR_GRAY2BGR)
    for x, y, a, c, _ in rows["median"][0]: cv2.rectangle(view, (x - 6, y - 6), (x + a + 6, y + c + 6), (255, 0, 255), 4)
    cv2.imencode(".jpg", cv2.resize(view, None, fx=.24, fy=.24, interpolation=cv2.INTER_AREA))[1].tofile(H / f"probe_{sid.split('_')[3]}.jpg")
    np.savez_compressed(H / f"probe_{sid.split('_')[3]}.npz", box=rows["median"][0])
