"""教材的進階實作：線上讀取一景 ICEYE GRD 的中繼資料和兩小塊影像，驗算第 2、3、5、6 單元的數字。

安裝：pip install -r requirements.txt　　執行：python practice.py（不連網：python practice.py --offline）
只讀取需要的部分，不會下載整個檔案；連不上時改用 practice_data.npz（同一份資料的摘錄）。加 --save 可重建該檔。影像：ICEYE Open Data（CC BY 4.0）。"""
import json, math, sys, urllib.request
from pathlib import Path
import numpy as np

BASE = "https://iceye-open-data-catalog.s3.amazonaws.com/data/spot-fine/ICEYE_W22PB8_20260204T041724Z_8730847_X44_SLF2L/ICEYE_W22PB8_20260204T041724Z_8730847_X44_SLF2L_GRD"
db = lambda x: 10 * math.log10(x)

LOCAL = Path(__file__).with_name("practice_data.npz")
BLOCKS = dict(sea=(8788, 14488, 1024), ship=(6627, 12319, 466))  # 列、行、邊長。圖 8 的海面；圖 9 的船，四周各多 3 個像素供濾波
KEYS = "view:incidence_angle view:off_nadir iceye:pulse_bandwidth iceye:calibration_factor sar:polarizations sat:orbit_state sar:observation_direction sar:pixel_spacing_range sar:resolution_range sar:looks_azimuth".split()


def online():
    import rasterio
    from rasterio.windows import Window
    p = json.load(urllib.request.urlopen(BASE + ".json", timeout=30))["properties"]
    with rasterio.open(BASE + ".tif") as d: return {k: p[k] for k in KEYS} | dict(scale=d.scales[0], offset=d.offsets[0]), {n: d.read(1, window=Window(c, r, s, s)) for n, (r, c, s) in BLOCKS.items()}


def offline():
    with np.load(LOCAL) as z: return json.loads(str(z["meta"])), {n: z[n] for n in BLOCKS}


if "--offline" in sys.argv: p, dn = offline(); print("使用離線資料")
else:
    try: p, dn = online(); print("使用線上資料")
    except (OSError, ImportError, KeyError) as e: print("線上讀取失敗，改用離線資料：", type(e).__name__); p, dn = offline()  # rasterio 的讀取錯誤屬於 OSError
if "--save" in sys.argv: np.savez_compressed(LOCAL, meta=json.dumps(p), **dn)
power = lambda a: (a.astype("float64") * p["scale"] + p["offset"]) ** 2 * p["iceye:calibration_factor"]  # DN 轉成校正後的強度 σ⁰（線性值）
sea, ship = power(dn["sea"]), power(dn["ship"])
angle, bandwidth = p["view:incidence_angle"], p["iceye:pulse_bandwidth"]
print("一、中繼資料")
print("  極化", p["sar:polarizations"], "　軌道", p["sat:orbit_state"], "　觀測方向", p["sar:observation_direction"])
print(f"  入射角 {angle:.2f} 度　視角 {p['view:off_nadir']:.2f} 度")
print(f"  像素 {p['sar:pixel_spacing_range']} 公尺　距離解析度 {p['sar:resolution_range']:.4f} 公尺　方位視數 {p['sar:looks_azimuth']}")
print(f"  自己算距離解析度：{299792458 / (2 * bandwidth * math.sin(math.radians(angle))):.4f} 公尺")

print("二、海面斑點（圖 8）")
print(f"  平均 σ⁰ {db(sea.mean()):.1f} dB")
for n in (1, 2, 4, 8, 16):
    q = sea.reshape(1024 // n, n, 1024 // n, n).mean((1, 3)); print(f"  {n:2}×{n:<2} 平均後的變異係數 {q.std() / q.mean():.3f}")

W = 7  # 濾波視窗邊長，可改為 3 或 5（進階練習 1）
print(f"三、{W}×{W} 濾波後最亮點的變化（圖 9）")
cut = 3 - W // 2; crop = ship[cut:466 - cut, cut:466 - cut]; w = np.lib.stride_tricks.sliding_window_view(crop, (W, W)); peak = ship[3:-3, 3:-3].max()  # 不論視窗多大，都比較同一塊 460×460
mean, var, cv2 = w.mean((2, 3)), w.var((2, 3)), (sea.std() / sea.mean()) ** 2
vx = np.maximum((var + mean ** 2) / (1 + cv2) - mean ** 2, 0); lee = mean + vx / (vx + mean ** 2 * cv2) * (crop[W // 2:-(W // 2), W // 2:-(W // 2)] - mean)  # Lee：越不均勻，越保留原值
for name, k in (("平均", mean), ("中位數", np.median(w, (2, 3))), ("Lee", lee)): print(f"  {name}：{db(k.max() / peak):.1f} dB")
