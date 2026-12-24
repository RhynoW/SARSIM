"""遠端 COG 影像：定位、圖磚、像素查詢與框選匯出。

顯示、取值與匯出都經過同一個 Locator，座標慣例為「像素中心 = 整數列/行」，
與產品 GCP（0 .. N-1）一致。
"""

import hashlib
import json
import math
import os
import select
import socket
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import cv2
import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.crs import CRS
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from rasterio.warp import transform as reproject_points
from rasterio.windows import Window

from catalog import fetch_json

PRODUCTS = {"QLK": "qlk-cog", "GRD": "grd-cog"}
TILE = 256
TILE_SIZES = (256, 512)  # 512 的請求數約為四分之一，公開主機對單一 IP 有流量限制
EARTH = 20037508.342789244
EXPORT_BLOCK = 512
BLOCK = 512  # 與 COG 內部分塊相同
MAX_EXPORT = 4096  # 匯出邊長上限（像素）
WAIT = 60  # 等待他人下載或運算的上限（秒）；GDAL 自身的重試會更早結束
MAX_READ = 6000  # 單次來源讀取的邊長上限（像素）
GDAL_OPTIONS = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "GDAL_HTTP_TIMEOUT": 30,
    "GDAL_HTTP_CONNECTTIMEOUT": 5,
    # 連線停滯 4 秒就放棄重試，不等到 30 秒逾時
    "GDAL_HTTP_LOW_SPEED_TIME": 4,
    "GDAL_HTTP_LOW_SPEED_LIMIT": 1000,
    "GDAL_HTTP_MAX_RETRY": 3,
    "GDAL_HTTP_RETRY_DELAY": 1,
    "GDAL_HTTP_MULTIRANGE": "YES",
    "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
    "CPL_VSIL_CURL_CACHE_SIZE": 32_000_000,  # 影像區塊已由 BlockCache 保存，這裡只需放檔頭
    "GDAL_CACHEMAX": 64 * 1024**2,  # rasterio 以位元組設定；主要快取是 BlockCache
}


# 圖磚版本：算圖程式或影像套件改變時自動更新，舊快取隨之失效
with open(os.path.abspath(__file__), "rb") as _f:
    VERSION = hashlib.sha256(_f.read() + f"{cv2.__version__} {rasterio.__version__}".encode()).hexdigest()[:10]

_FITTING = threading.Lock()  # 擬合會用到 BLAS，一次只做一個（見 _Surface.__call__）


class ImageError(ValueError):
    """使用者可修正的影像要求錯誤。"""


class Busy(Exception):
    """伺服器忙碌，稍後再試。"""


class Cancelled(Exception):
    """瀏覽器已放棄此要求。"""


def _design(u, v, order):
    return np.stack([u**i * v**j for i in range(order + 1) for j in range(order + 1 - i)], -1)


class _Surface:
    """二元多項式；以留一交叉驗證選階數（Scan 需要較高階）。"""

    def __init__(self, u, v, targets):
        self.center = u.mean(), v.mean()
        self.scale = np.ptp(u) / 2, np.ptp(v) / 2
        un, vn = self._normal(u, v)
        best = None
        for order in range(1, 8):
            a = _design(un, vn, order)
            if len(u) < 2 * a.shape[1]:
                break
            inverse = np.linalg.pinv(a)
            leverage = np.einsum("ij,ji->i", a, inverse)
            coefficients = inverse @ targets
            error = np.abs((targets - a @ coefficients) / (1 - leverage)[:, None]).max()
            # 高一階須明顯改善才採用
            if best is None or error < best[0] * 0.8:
                best = error, order, coefficients
        if best is None:
            raise ImageError("控制點不足，無法定位")
        self.error, self.order, self.coefficients = best

    def _normal(self, u, v):
        return (u - self.center[0]) / self.scale[0], (v - self.center[1]) / self.scale[1]

    def __call__(self, u, v):
        # 用 Horner 法逐項計算，不經 BLAS：Windows ARM64 的 OpenBLAS 被多個執行緒
        # 同時呼叫時會當掉整個程式；同時也免去龐大的設計矩陣。
        u, v = self._normal(np.asarray(u, float), np.asarray(v, float))
        results = []
        for column in self.coefficients.T:
            terms, end, total = column.tolist(), len(column), 0.0
            for i in range(self.order, -1, -1):
                start = end - (self.order + 1 - i)
                inner = 0.0
                for coefficient in reversed(terms[start:end]):
                    inner = inner * v + coefficient
                total = total * u + inner
                end = start
            results.append(total)
        return tuple(results)


def good_gcps(row, col, lon, lat):
    """找出可信的控制點。部分 Scan-wide 產品含有偏離數十公里的錯誤控制點。"""
    row, col = ((a - a.mean()) / (np.ptp(a) / 2) for a in (row, col))
    order = 5 if len(row) >= 100 else 2
    a, target = _design(row, col, order), np.stack([lon, lat], 1)
    metres = np.array([111320 * math.cos(math.radians(np.median(lat))), 110574])
    keep = np.ones(len(row), bool)
    for _ in range(50):
        coefficients = np.linalg.lstsq(a[keep], target[keep], rcond=None)[0]
        error = np.hypot(*((target - a @ coefficients) * metres).T)
        # 每輪重新評估所有點，先前誤刪的點可以恢復
        updated = error <= max(50.0, 6 * np.median(error[keep]))
        if (updated == keep).all():
            break
        keep = updated
    if keep.mean() < 0.95:
        raise ImageError("過多控制點互相矛盾，無法可靠定位")
    return keep


class Locator:
    """經緯度與影像列/行互換。高度固定為產品 GCP 的高度，未做地形校正。"""

    def __init__(self, gcps, shape, crs="EPSG:4326"):
        if len(gcps) < 6:
            raise ImageError("此影像沒有足夠的控制點，無法放到地圖上")
        if not crs:
            raise ImageError("此影像的控制點沒有註明坐標系，無法放到地圖上")
        row, col, lon, lat, z = (
            np.array([getattr(g, name) for g in gcps], float) for name in ("row", "col", "x", "y", "z")
        )
        if CRS.from_user_input(crs) != CRS.from_epsg(4326):
            lon, lat = (np.array(v) for v in reproject_points(crs, "EPSG:4326", lon, lat))
        spread = np.ptp(row) >= shape[0] / 2 and np.ptp(col) >= shape[1] / 2
        if not spread or not np.isfinite([row, col, lon, lat, z]).all() or \
                np.linalg.matrix_rank(np.stack([row - row.mean(), col - col.mean()])) < 2:
            raise ImageError("此影像的控制點分布不足或數值無效，無法可靠定位")
        lon = (lon - lon[0] + 180) % 360 - 180 + lon[0]  # 接續跨越 180 度經線的場景
        keep = good_gcps(row, col, lon, lat)
        self.rejected_gcps = int((~keep).sum())
        row, col, lon, lat, z = (a[keep] for a in (row, col, lon, lat, z))
        self.height, self.width = shape
        self.lon0 = lon.mean()
        self.gcp_height = float(z.mean())
        self._inverse = _Surface(lon, lat, np.stack([row, col], 1))
        self._forward = _Surface(row, col, np.stack([lon, lat], 1))
        self.pixel_error = float(self._inverse.error)
        # 影像外框（像素中心慣例，外緣為 -0.5）
        n = np.linspace(0, 1, 33)
        r = np.concatenate([n * 0, n, n * 0 + 1, n]) * self.height - 0.5
        c = np.concatenate([n, n * 0 + 1, n, n * 0]) * self.width - 0.5
        lon, lat = self._forward(r, c)
        self.bounds = [float(x) for x in (lon.min(), lat.min(), lon.max(), lat.max())]
        r, c = (self.height - 1) / 2, (self.width - 1) / 2
        x, y = self._forward(np.array([r, r, r + 1]), np.array([c, c + 1, c]))
        east, north = 111320 * math.cos(math.radians(y[0])), 110574
        self.pixel_size = min(
            math.hypot((x[i] - x[0]) * east, (y[i] - y[0]) * north) for i in (1, 2)
        )
        self.center = float(x[0]), float(y[0])

    def to_pixel(self, lon, lat):
        lon = (np.asarray(lon, float) - self.lon0 + 180) % 360 - 180 + self.lon0
        return self._inverse(lon, lat)

    def to_lonlat(self, row, col):
        return self._forward(row, col)


class BlockCache:
    """跨圖磚共用的影像區塊快取：同一區塊同時間只下載一次，總量有上限。"""

    def __init__(self, max_bytes=400_000_000, workers=12):
        self.max_bytes, self._size = max_bytes, 0
        self._data, self._pending = OrderedDict(), {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(workers, thread_name_prefix="block")

    def get(self, keys, load):
        results = {}
        with self._lock:
            for key in keys:
                if key in self._data:
                    self._data.move_to_end(key)
                    results[key] = self._data[key]
                else:
                    if key not in self._pending:
                        self._pending[key] = self._pool.submit(self._fetch, key, load)
                    results[key] = self._pending[key]
        deadline = time.monotonic() + WAIT
        return [r if isinstance(r, np.ndarray) else r.result(max(0, deadline - time.monotonic()))
                for r in (results[k] for k in keys)]

    def _fetch(self, key, load):
        try:
            data = load(key)
        except BaseException:
            with self._lock:
                self._pending.pop(key, None)  # 失敗不快取，之後可重試
            raise
        with self._lock:
            self._pending.pop(key, None)
            self._data[key] = data
            self._size += data.nbytes
            while self._size > self.max_bytes:
                self._size -= self._data.popitem(last=False)[1].nbytes
        return data


class Product:
    """一個已讀取檔頭的產品；資料集握把以小型集區重複使用。"""

    HANDLES = 12  # 同時使用與閒置保留的握把各自的上限

    def __init__(self, path, scene, name, blocks=None):
        self.path, self.name = path, name
        self.blocks = blocks or BlockCache()
        self._free, self._slots = [], threading.BoundedSemaphore(self.HANDLES)
        self._lock = threading.Lock()
        self._stats = None
        self._closed = False
        self._calibrating = threading.Lock()
        self.levels = [1]
        with self.dataset() as d:
            gcps, crs = d.gcps
            self.shape = d.shape
            self.levels = [1, *d.overviews(1)]
            self.dtype = d.dtypes[0]
            self.scale, self.offset, self.nodata = d.scales[0], d.offsets[0], d.nodata
            with _FITTING:
                self.locator = Locator(gcps, d.shape, crs)
        self.level_shapes = [self.shape]
        for index in range(1, len(self.levels)):
            with self.dataset(index) as d:
                self.level_shapes.append(d.shape)
        self._scene = scene
        self.calibration = None
        self.calibration_note = "快視影像，僅供瀏覽"
        self.calibration_pending = name == "GRD"
        self.load_calibration()

    @contextmanager
    def dataset(self, index=0):
        """借出某一縮圖層的握把（0 為全解析度）。"""
        with self._slots, rasterio.Env(**GDAL_OPTIONS):
            with self._lock:
                at = next((n for n, (i, _) in enumerate(self._free) if i == index), None)
                handle = None if at is None else self._free.pop(at)[1]
            handle = handle or rasterio.open(self.path, **({"OVERVIEW_LEVEL": index - 1} if index else {}))
            try:
                yield handle
            except BaseException:
                handle.close()
                raise
            surplus = None
            with self._lock:
                if self._closed:  # 使用期間已被移出快取
                    surplus = handle
                else:
                    self._free.append((index, handle))
                    if len(self._free) > self.HANDLES:  # 各縮圖層共用上限，淘汰最久未用者
                        surplus = self._free.pop(0)[1]
            if surplus:
                surplus.close()

    def load_calibration(self):
        """讀取校正資料；只有暫時性讀取失敗才會在下次開啟影像時重試。"""
        with self._calibrating:
            if self.calibration_pending:
                self.calibration, self.calibration_note, self.calibration_pending = calibration(self._scene, self.path)

    def close(self):
        with self._lock:
            self._closed = True
            handles, self._free = self._free, []
        for _, handle in handles:
            handle.close()

    def amplitude(self, dn):
        """還原檔頭的線性編碼：振幅 = DN × scale + offset。"""
        return np.asarray(dn, "float64") * self.scale + self.offset

    # 校正可能在處理途中恢復，因此以下函式都由呼叫端傳入同一份 calibration
    def display(self, dn, calibration):
        """DN 轉成顯示數值：QLK 為原值，GRD 為 dB（非正振幅以極小值代替）。"""
        if self.name == "QLK":
            return np.asarray(dn, "float32")
        return 20 * np.log10(np.maximum(self.amplitude(dn), 1e-6)) + decibels(calibration)

    def stretch(self, calibration):
        """整景共用的預設對比（最小縮圖的 1–99 百分位），避免圖磚間亮度跳動。"""
        shift = decibels(calibration)  # 快取的是振幅 dB，校正恢復後仍然正確
        if self._stats is None:
            if self.name == "QLK":
                self._stats = 0.0, 255.0
            else:
                with self.dataset(len(self.levels) - 1) as d:
                    a = d.read(1)
                a = a[(a != self.nodata) & (self.amplitude(a) > 0)]
                lo, hi = np.percentile(20 * np.log10(self.amplitude(a)), [1, 99]) if a.size else (0, 1)
                # 縮圖已平均斑點；上下各留 3 dB 給全解析度影像
                self._stats = float(lo) - 3, float(hi) + 3
        return self._stats[0] + shift, self._stats[1] + shift

    def level_for(self, step, preview=False):
        """選擇縮圖層。preview 改用再粗一層，資料量約為全解析度的 1/16。"""
        index = max(i for i, f in enumerate(self.levels) if f <= max(1.0, step))
        return min(index + 1, len(self.levels) - 1) if preview else index

    def read(self, index, r0, r1, c0, c1):
        """由共用區塊組出某一縮圖層的範圍；相鄰圖磚不會重複下載同一塊。"""
        h, w = self.level_shapes[index]
        keys = [(i, j) for i in range(r0 // BLOCK, (r1 - 1) // BLOCK + 1)
                for j in range(c0 // BLOCK, (c1 - 1) // BLOCK + 1)]

        def load(key):
            y, x = key[0] * BLOCK, key[1] * BLOCK
            with self.dataset(index) as d:
                return d.read(1, window=Window(x, y, min(BLOCK, w - x), min(BLOCK, h - y)))

        out = np.empty((r1 - r0, c1 - c0), self.dtype)
        found = self.blocks.get([(self.path, index, *k) for k in keys], lambda key: load(key[2:]))
        for (i, j), data in zip(keys, found):
            y, x = i * BLOCK, j * BLOCK
            top, left = max(r0, y), max(c0, x)
            bottom, right = min(r1, y + data.shape[0]), min(c1, x + data.shape[1])
            out[top - r0:bottom - r0, left - c0:right - c0] = data[top - y:bottom - y, left - x:right - x]
        return out

    def sample(self, row, col, exact=False, preview=False):
        """在影像列/行座標取樣，回傳 (DN, 有效遮罩)。exact 時取最近的原始像素。"""
        h, w = self.shape
        inside = (row >= -0.5) & (row < h - 0.5) & (col >= -0.5) & (col < w - 0.5)
        if not inside.any():
            return np.zeros(row.shape, self.dtype), inside
        step, index = 1.0, 0
        if not exact:
            step = max(1.0, min(
                np.hypot(np.diff(row, axis=axis), np.diff(col, axis=axis)).mean() for axis in (0, 1)
            ))
            index = self.level_for(step, preview)
        lh, lw = self.level_shapes[index]
        # 換算到該縮圖層的像素座標（像素中心 = 整數）
        mr, mc = (row + 0.5) * lh / h - 0.5, (col + 0.5) * lw / w - 0.5
        # 與縮圖層之間仍差兩倍以上時先做區域平均，避免混疊；對齊格線使相鄰圖磚一致
        extra = max(1, int(step * lh / h))
        spans = []
        for m, size in ((mr, lh), (mc, lw)):
            a = max(0, int(m[inside].min()) - 2 * extra) // extra * extra
            b = min(size, int(m[inside].max()) + 2 * extra + 2)
            spans += [a, a + max(extra, (b - a) // extra * extra) if b - a >= extra else b]
        r0, r1, c0, c1 = spans
        if max(r1 - r0, c1 - c0) > MAX_READ:
            raise ImageError("要求的影像範圍過大，請縮小範圍")
        data = self.read(index, r0, r1, c0, c1)
        if exact:
            # 直接索引，保證輸出是未經內插的原始 DN
            ri = np.clip(np.floor(mr + 0.5).astype(int) - r0, 0, data.shape[0] - 1)
            ci = np.clip(np.floor(mc + 0.5).astype(int) - c0, 0, data.shape[1] - 1)
            out = data[ri, ci]
        else:
            fr = fc = 1.0
            if extra > 1:
                size = max(1, data.shape[1] // extra), max(1, data.shape[0] // extra)
                fr, fc = data.shape[0] / size[1], data.shape[1] / size[0]
                data = cv2.resize(data, size, interpolation=cv2.INTER_AREA)
            out = cv2.remap(data, ((mc + 0.5 - c0) / fc - 0.5).astype("float32"),
                            ((mr + 0.5 - r0) / fr - 0.5).astype("float32"),
                            cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        if self.nodata is not None:
            inside = inside & (out != self.nodata)
        return np.where(inside, out, 0).astype(self.dtype), inside

    def info(self):
        self.load_calibration()
        west, south, east, north = self.locator.bounds
        lat = self.locator.center[1]
        zoom = math.ceil(math.log2(2 * EARTH / TILE * math.cos(math.radians(lat)) / self.locator.pixel_size))
        cal = self.calibration
        lo, hi = self.stretch(cal)
        return {
            "product": self.name, "version": VERSION,
            "width": self.shape[1], "height": self.shape[0],
            "pixel_size": self.locator.pixel_size,
            "bounds": [west, south, east, north],
            "max_zoom": max(0, min(22, zoom)),
            "unit": "快視灰階" if self.name == "QLK" else "σ⁰ dB" if cal else "振幅 dB", "low": lo, "high": hi,
            "calibrated": cal is not None,
            "calibration_note": self.calibration_note,
            "calibration_pending": self.calibration_pending,
            "reference_height": self.locator.gcp_height,
            "fit_error_pixels": self.locator.pixel_error,
            "rejected_gcps": self.locator.rejected_gcps,
        }


def decibels(calibration):
    return 10 * math.log10(calibration) if calibration else 0.0


def product_properties(scene, path):
    """本機影像優先使用旁邊的產品 JSON，否則讀線上資料。"""
    local = os.path.splitext(path)[0] + ".json"
    if not path.startswith("/vsicurl/") and os.path.isfile(local):
        try:
            with open(local, encoding="utf-8") as f:
                return json.load(f)["properties"]
        except (OSError, KeyError, ValueError):
            pass  # 本機檔案不完整時改用線上資料
    return fetch_json(scene["assets"]["grd-json"])["properties"]


def calibration(scene, path):
    """回傳（GRD 校正係數或 None, 說明, 是否可重試）；σ⁰ = CF × 振幅²。"""
    try:
        return *_calibration(scene, path), False
    except (OSError, KeyError, ValueError, TypeError):
        return None, "暫時無法讀取校正資料，只顯示 DN 與振幅", True


def _calibration(scene, path):
    if scene["mode"] == "scan":
        return None, "Scan 產品未經輻射校正，只顯示 DN 與振幅"
    if "grd-json" not in scene["assets"]:
        return None, "此場景沒有校正資料，只顯示 DN 與振幅"
    p = product_properties(scene, path)
    factor, mapping = p.get("iceye:calibration_factor"), p.get("iceye:amplitude_mapping") or {}
    parameters = mapping.get("parameters") or {}
    if not factor or factor <= 0:
        return None, "產品沒有校正係數，只顯示 DN 與振幅"
    # clip、minmax 依官方規格不需反轉；其他映射（如 power）不適用
    if mapping.get("function") not in ("clip", "minmax") or parameters.get("scale", 1) != 1 or parameters.get("exponent", 1) != 1:
        return None, "產品未註明振幅映射，只顯示 DN 與振幅"
    return float(factor), f"σ⁰ = {factor:.4e} × 振幅²"


def tile_lonlat(z, x, y, size=TILE):
    """圖磚各像素中心的經緯度。"""
    n = 2**z * size
    px = (x * size + np.arange(size) + 0.5) / n
    py = (y * size + np.arange(size) + 0.5) / n
    lon = px * 360 - 180
    lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * py))))
    return np.meshgrid(lon, lat)


def render(product, dn, valid, low, high, calibration):
    grey = np.clip((product.display(dn, calibration) - low) / (high - low) * 255, 0, 255).astype("uint8")
    return np.dstack([grey, grey, grey, valid.astype("uint8") * 255])


def encode(image):
    ok, data = cv2.imencode(".png", image, [cv2.IMWRITE_PNG_COMPRESSION, 3])
    if not ok:
        raise RuntimeError("PNG 編碼失敗")
    return data.tobytes()


def disconnected(sock):
    """瀏覽器平移後會關閉過時圖磚的連線。"""
    if sock is None:
        return False
    try:
        if sock.fileno() < 0:
            return True
        if hasattr(select, "poll"):  # Linux 的 select 不支援 1024 以上的檔案編號
            poller = select.poll()
            poller.register(sock, select.POLLIN)
            readable = poller.poll(0)
        else:
            readable = select.select([sock], [], [], 0)[0]
        return bool(readable) and sock.recv(1, socket.MSG_PEEK) == b""
    except BlockingIOError:
        return False
    except OSError:  # 連線已重設
        return True
    except ValueError:  # 無法判斷時視為仍連線
        return False


class Viewer:
    RETRY_AFTER = 2.0  # 失敗後多久可重試（秒）
    EXPORT_WAIT = 10  # 匯出排隊上限（秒），避免長時間佔用伺服器執行緒

    def __init__(self, local_dir=None, max_products=12, cache_bytes=256_000_000, disk=None):
        self.disk = disk  # TileCache 或 None
        self.counts = {"requests": 0, "disk": 0, "rendered": 0}
        self.local_dir, self.max_products, self.cache_bytes = local_dir, max_products, cache_bytes
        self._products, self._tiles = OrderedDict(), OrderedDict()
        self._size, self._pending = 0, {}
        self._lock = threading.Lock()
        self._work = threading.BoundedSemaphore(16)  # 實際下載數由 BlockCache 限制
        self._exports = threading.BoundedSemaphore(2)
        self._opening = threading.BoundedSemaphore(6)  # 同時讀取檔頭與擬合定位
        self._failed = {}
        self._blocks = BlockCache()

    def _once(self, key, make):
        """相同要求只做一次；其他要求等待同一結果，失敗也共用並短暫退避。"""
        while True:
            with self._lock:
                now = time.monotonic()
                self._failed = {k: v for k, v in self._failed.items() if v[0] > now}
                if key in self._failed:
                    raise self._failed[key][1].with_traceback(None)
                for store in (self._products, self._tiles):
                    if key in store:
                        store.move_to_end(key)
                        return store[key]
                waiting = self._pending.get(key)
                if waiting is None:
                    done = self._pending[key] = threading.Event()
                    break
            if not waiting.wait(WAIT):  # 前者若被取消，回到迴圈自行重做
                raise TimeoutError
        try:
            value = make()
            with self._lock:
                self._store(key, value)
            return value
        except Cancelled:
            raise
        except Exception as error:
            with self._lock:
                self._failed[key] = time.monotonic() + self.RETRY_AFTER, error
            raise
        finally:
            with self._lock:
                del self._pending[key]
            done.set()

    def _store(self, key, value):
        if isinstance(value, Product):
            self._products[key] = value
            while len(self._products) > self.max_products:
                self._products.popitem(last=False)[1].close()
        else:
            self._tiles[key] = value
            self._size += len(value)
            while self._size > self.cache_bytes:
                self._size -= len(self._tiles.popitem(last=False)[1])

    def product(self, scene, name):
        name = name.upper()
        if name not in PRODUCTS or PRODUCTS[name] not in scene["assets"]:
            raise ImageError("此場景沒有這項可瀏覽產品")
        url = scene["assets"][PRODUCTS[name]]
        path = "/vsicurl/" + url
        if self.local_dir:  # 已下載完成的檔案直接用本機
            local = os.path.join(self.local_dir, scene["id"], url.rsplit("/", 1)[-1])
            if os.path.isfile(local):
                path = local

        def make():
            with self._opening:
                return Product(path, scene, name, self._blocks)

        return self._once((scene["id"], name), make)

    def tile(self, scene, name, z, x, y, low, high, sock=None, calibrated=None, preview=False, size=TILE):
        if size not in TILE_SIZES or not 0 <= z <= 24 or not 0 <= x < 2**z or not 0 <= y < 2**z:
            raise ImageError("圖磚編號超出範圍")
        product = self.product(scene, name)
        cal = product.calibration
        low, high = style(product, low, high, calibrated, cal)

        key = (scene["id"], product.name, z, x, y, low, high, cal, preview, size)
        with self._lock:
            self.counts["requests"] += 1

        def make():
            data = self.disk.get(key) if self.disk else None
            if data:
                self._count("disk")
                return data
            data = draw()
            self._count("rendered")
            if self.disk:
                self.disk.put(key, data)
            return data

        def draw():
            with self._work:
                if disconnected(sock):
                    raise Cancelled
                row, col = product.locator.to_pixel(*tile_lonlat(z, x, y, size))
                dn, valid = product.sample(row, col, preview=preview)
                return encode(render(product, dn, valid, low, high, cal))

        return self._once(key, make)

    def _count(self, name):
        with self._lock:
            self.counts[name] += 1

    def cache_info(self):
        """圖磚來源統計；requests 扣除 disk 與 rendered 後，是由記憶體或同時的相同要求供應。"""
        with self._lock:
            return {**self.counts, "memory_MB": round(self._size / 1e6, 1),
                    "disk_MB": round(self.disk.size / 1e6, 1) if self.disk else None, "version": VERSION}

    def point(self, scene, name, lon, lat):
        product = self.product(scene, name)
        row, col = (float(v) for v in product.locator.to_pixel(lon, lat))
        r, c = math.floor(row + 0.5), math.floor(col + 0.5)
        if not (0 <= r < product.shape[0] and 0 <= c < product.shape[1]):
            return {"inside": False}
        dn = int(product.read(0, r, r + 1, c, c + 1)[0, 0])
        if dn == product.nodata:
            return {"inside": False}
        amplitude = float(product.amplitude(dn)) if product.name == "GRD" else None
        sigma0 = None
        cal = product.calibration
        if cal and amplitude > 0:
            sigma0 = float(product.display(dn, cal))
        return {"inside": True, "row": r, "col": c, "dn": dn, "amplitude": amplitude, "sigma0_db": sigma0,
                "at_limit": product.name == "GRD" and dn == 65535}

    def export(self, scene, name, bbox, kind, low=None, high=None, calibrated=None, sock=None):
        """匯出北向 UTM（高緯度用極區投影）網格；GeoTIFF 為最近像素的原始 DN。"""
        product = self.product(scene, name)
        cal, note = product.calibration, product.calibration_note
        low, high = style(product, low, high, calibrated, cal)
        west, south, east, north = bbox
        if west > east:
            east += 360
        if west == east or south == north:
            raise ImageError("框選範圍太小")
        epsg = local_epsg((west + east) / 2, (south + north) / 2)
        to_map = Transformer.from_crs(4326, epsg, always_xy=True)
        to_geo = Transformer.from_crs(epsg, 4326, always_xy=True)
        n = np.linspace(0, 1, 9)
        edge_lon = np.concatenate([west + n * (east - west)] * 2 + [n * 0 + west, n * 0 + east])
        edge_lat = np.concatenate([n * 0 + south, n * 0 + north] + [south + n * (north - south)] * 2)
        xs, ys = to_map.transform(edge_lon, edge_lat)
        # 取四位有效數字：網格不受浮點末位誤差影響，重複匯出結果一致
        size = float(f"{product.locator.pixel_size:.4g}")
        left, top = math.floor(xs.min() / size) * size, math.ceil(ys.max() / size) * size
        width, height = math.ceil((xs.max() - left) / size), math.ceil((top - ys.min()) / size)
        if max(width, height) > MAX_EXPORT:
            raise ImageError(f"框選範圍為 {width}×{height} 像素，上限為 {MAX_EXPORT}×{MAX_EXPORT}，請縮小範圍")

        def blocks():
            """逐塊取樣，記憶體用量不隨匯出範圍放大。"""
            for r in range(0, height, EXPORT_BLOCK):
                for c in range(0, width, EXPORT_BLOCK):
                    if disconnected(sock):
                        raise Cancelled
                    h, w = min(EXPORT_BLOCK, height - r), min(EXPORT_BLOCK, width - c)
                    x, y = np.meshgrid(left + (c + np.arange(w) + 0.5) * size, top - (r + np.arange(h) + 0.5) * size)
                    row, col = product.locator.to_pixel(*to_geo.transform(x, y))
                    with self._work:  # 每塊分別排隊，圖磚要求不會被大型匯出卡住
                        dn, valid = product.sample(row, col, exact=True)
                    yield Window(c, r, w, h), dn, valid

        found = False
        if not self._exports.acquire(timeout=self.EXPORT_WAIT):
            raise Busy("目前匯出人數較多，請稍後再試")
        try:
            if kind == "png":
                image = np.zeros((height, width, 4), "uint8")
                for window, dn, valid in blocks():
                    found |= bool(valid.any())
                    image[window.toslices()] = render(product, dn, valid, low, high, cal)
                data = encode(image) if found else None
            else:
                tags = {
                    "SCENE_ID": scene["id"], "PRODUCT": product.name, "ACQUIRED_UTC": scene["datetime"],
                    "VALUE_UNIT": "DN", "AMPLITUDE": f"DN * {product.scale!r} + {product.offset!r}",
                    "CALIBRATION": note, "RESAMPLING": "nearest",
                    "GEOLOCATION": f"product GCP, fixed height {product.locator.gcp_height:.2f} m, no terrain correction",
                    "SOURCE": f"ICEYE Open Data, {scene['license']}",
                }
                if cal:
                    tags["SIGMA0_CALIBRATION_FACTOR"] = repr(cal)
                with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True), MemoryFile() as memory:
                    with memory.open(driver="GTiff", width=width, height=height, count=1, dtype=product.dtype,
                                     crs=CRS.from_epsg(epsg), transform=from_origin(left, top, size, size),
                                     compress="deflate", tiled=True) as out:
                        out.scales, out.offsets = (product.scale,), (product.offset,)
                        out.update_tags(**tags)
                        out.set_band_description(1, f"{product.name} DN")
                        for window, dn, valid in blocks():
                            found |= bool(valid.any())
                            out.write(dn, 1, window=window)
                            out.write_mask(valid, window=window)  # 遮罩表示範圍外，不把 DN=0 當成無資料
                    data = memory.read()
        finally:
            self._exports.release()
        if not found:
            raise ImageError("框選範圍不在影像內")
        return data


def style(product, low, high, calibrated, calibration):
    """決定對比範圍。calibrated 說明呼叫端的 low/high 是依 σ⁰ 還是振幅設定。"""
    if calibrated is not None and calibrated != (calibration is not None):
        if calibrated:
            raise ImageError("校正資料暫時無法讀取，請重新開啟影像")
        # 畫面開啟後校正才恢復：把振幅 dB 範圍換算成 σ⁰ dB，畫面不變
        low, high = (v if v is None else v + decibels(calibration) for v in (low, high))
    default = product.stretch(calibration)
    low = default[0] if low is None else low
    high = default[1] if high is None else high
    if math.isfinite(low) and math.isfinite(high):
        low, high = round(low, 1), round(high, 1)  # 與介面顯示的位數一致，也避免快取鍵過多
    if not (math.isfinite(low) and math.isfinite(high) and low < high):
        raise ImageError("對比下限必須小於上限")
    return low, high


def local_epsg(lon, lat):
    if lat >= 84:
        return 3413
    if lat <= -80:
        return 3031
    zone = int(((lon + 180) % 360) // 6) + 1
    return (32600 if lat >= 0 else 32700) + zone
