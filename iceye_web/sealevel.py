"""海面目標的位置修正。

影像以整景平均高度定位；海面較低（或較高）時，顯示位置會垂直於航向偏移（疊掩）。
sealevel.npz 由 build_sealevel.py 產生：0.5 度 EGM96 大地水準面高，以及已知沒有海面的場景。

獨立於 imagery.py：該檔內容決定圖磚版本，改動會使快取與標註工作清單失效。"""
import math
import os
import threading
from collections import OrderedDict

import numpy as np

from imagery import product_properties

_DATA = np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sealevel.npz"))
_GRID = _DATA["geoid_cm"].astype("float32") / 100  # 列：北緯 90 → 南緯 90；行：西經 180 → 東經 180
INLAND = frozenset(_DATA["inland"].tolist())


def geoid(lon, lat):
    """當地平均海面的橢球高（公尺）。內插誤差通常小於 1 公尺，海溝附近可達數公尺。"""
    y, x = (90 - lat) * 2, ((lon + 180) % 360) * 2
    i, j = min(int(y), _GRID.shape[0] - 2), min(int(x), _GRID.shape[1] - 2)
    a, b = y - i, x - j
    g = _GRID[i:i + 2, j:j + 2]
    return float((g[0, 0] * (1 - b) + g[0, 1] * b) * (1 - a) + (g[1, 0] * (1 - b) + g[1, 1] * b) * a)


def ground_shift(height, near, far, fraction):
    """高於海面 height 公尺定位時，海面目標應往雷達方向移動的地面距離（公尺）。fraction 為列的相對位置，0 是近距離。"""
    angle = near + (far - near) * np.clip(fraction, 0, 1)
    return height / np.tan(np.radians(angle))


def rpc_pixel(rpc, lon, lat, height):
    """由影像附的 RPC 算出經緯度與橢球高對應的 GRD 列、行。"""
    n = lambda value, key: (value - float(rpc[key + "_off"])) / float(rpc[key + "_scale"])
    lon = (np.asarray(lon, float) - float(rpc["long_off"]) + 180) % 360 - 180 + float(rpc["long_off"])
    x, y, z = np.broadcast_arrays(n(lon, "long"), n(np.asarray(lat, float), "lat"), n(height, "height"))
    terms = np.stack([np.ones_like(x), x, y, z, x * y, x * z, y * z, x * x, y * y, z * z, x * y * z, x**3, x * y * y,
                      x * z * z, x * x * y, y**3, y * z * z, x * x * z, y * y * z, z**3], -1)
    return tuple(terms @ np.array(rpc[k + "_num_coeff"], float) / (terms @ np.array(rpc[k + "_den_coeff"], float))
                 * float(rpc[k + "_scale"]) + float(rpc[k + "_off"]) for k in ("line", "samp"))


def sea_position(rpc, lon, lat, shown, sea):
    """影像以橢球高 shown 定位在 (lon, lat) 的點，如果實際在橢球高 sea，真正的經緯度是多少。

    斜看的影像，高度造成的偏移不只沿距離方向，所以直接解 RPC，不用 高度差 / tan(入射角)。
    RPC 退化或沒有收斂時丟出 ValueError，不回傳錯誤的位置。"""
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    x, y, e = lon, lat, 1e-5
    with np.errstate(all="ignore"):  # 退化的 RPC 由下面的殘差檢查處理
        row, col = rpc_pixel(rpc, lon, lat, shown)
        for _ in range(3):  # 牛頓法；偏移對經緯度近似線性，通常兩次就收斂
            (r, c), (rx, cx), (ry, cy) = (rpc_pixel(rpc, x + dx, y + dy, sea) for dx, dy in ((0, 0), (e, 0), (0, e)))
            a, b, p, q = (rx - r) / e, (ry - r) / e, (cx - c) / e, (cy - c) / e
            d = a * q - b * p
            x, y = x + (q * (row - r) - b * (col - c)) / d, y + (a * (col - c) - p * (row - r)) / d
        r, c = rpc_pixel(rpc, x, y, sea)
        solved = np.hypot(r - row, c - col) < 0.1  # 像素；nan 與無限大也算沒有收斂
    if not np.all(solved):
        raise ValueError("RPC 求解沒有收斂，無法修正海面位置")
    return x, y


class SeaLevel:
    """查詢海面修正後的經緯度；每景的 RPC 只讀一次。"""

    def __init__(self, keep=500):
        self._rpcs, self._lock, self._keep = OrderedDict(), threading.Lock(), keep

    def rpc(self, scene, product):
        with self._lock:
            if scene["id"] in self._rpcs:
                self._rpcs.move_to_end(scene["id"])
                return self._rpcs[scene["id"]]
        if "grd-json" not in scene["assets"]:
            found = None
        else:
            path = product.path if product.name == "GRD" else scene["assets"].get("grd-cog", "")
            found = product_properties(scene, path).get("iceye:rpc")  # 讀取失敗會拋出例外，不記住，下次再試
        with self._lock:
            self._rpcs[scene["id"]] = found
            while len(self._rpcs) > self._keep:
                self._rpcs.popitem(last=False)
        return found

    def at(self, scene, product, lon, lat):
        """把影像上顯示的位置換成海面目標的位置。內陸場景或缺少 RPC 時回傳 None。"""
        if scene["id"] in INLAND:
            return None
        rpc = self.rpc(scene, product)
        if not rpc:
            return None
        shown, sea = product.locator.gcp_height, geoid(lon, lat)
        x, y = (float(v) for v in sea_position(rpc, lon, lat, shown, sea))
        distance = math.hypot(((x - lon + 180) % 360 - 180) * 111320 * math.cos(math.radians(lat)), (y - lat) * 110574)
        return {"lon": (x + 180) % 360 - 180, "lat": y, "shift_m": round(distance, 1), "height_m": round(shown - sea, 1)}
