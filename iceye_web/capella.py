"""Capella Open Data：由 Capella 的公開儲存區直接串流，不在本機存影像。目錄由 build_capella.py 產生。

使用 GEO 產品：已做地形校正、北方朝上的 UTM 影像，沒有控制點。這裡由坐標轉換補出控制點，定位、圖磚、取值與匯出就能沿用 imagery.py。
imagery.py 的內容決定圖磚版本，因此差異都放在這裡。"""
import gzip
import json
import os
import zipfile
from contextlib import contextmanager

import numpy as np
from rasterio.control import GroundControlPoint
from rasterio.io import MemoryFile
from rasterio.warp import transform as reproject_points

import umbra
from catalog import finish, fold
from imagery import Product, product_properties

HERE = os.path.dirname(os.path.abspath(__file__))
BUCKET = "https://capella-open-data.s3.us-west-2.amazonaws.com/"
SHORT = {"GEC": "gec-cog", "SLC": "slc-tif", "SICD": "sicd", "SIDD": "sidd", "CPHD": "cphd"}
NOTE = "影像已由產品做地形校正（AW3D30 高程），沒有套用海面位置修正。"


def load(listing=os.path.join(HERE, "capella.json.gz")):
    if not os.path.isfile(listing):
        return {}
    with gzip.open(listing, "rt", encoding="utf-8") as f:
        entries = json.load(f)
    scenes = {}
    for entry in entries:
        scene = {k: v for k, v in entry.items() if k not in ("files", "ring", "scale", "calibration", "incidence", "away", "skew", "altitude", "reference", "resolution", "looks", "use")}
        geo = BUCKET + entry["files"]["GEO"]
        stem = geo.removesuffix(".tif")
        scene["assets"] = {"qlk-cog": stem + "_preview.tif", "grd-cog": geo} | {SHORT[k]: BUCKET + v for k, v in entry["files"].items() if k in SHORT}
        scene["stac"] = stem + "_extended.json"
        scene["footprint"] = {"type": "Polygon", "coordinates": [entry["ring"]]}
        scene["position_note"] = NOTE
        scene["_entry"] = entry
        finish(scene)
        scene["_text"] += " " + fold(" ".join(["Capella", *entry["use"]]))
        scenes[scene["id"]] = scene
    return scenes


def thumbs(pack=os.path.join(HERE, "capella_thumbs.zip")):
    if not os.path.isfile(pack):
        return {}
    with zipfile.ZipFile(pack) as z:
        return {name[:-4]: z.read(name) for name in z.namelist()}


def properties(scene, path):
    """供模型比對使用的拍攝幾何，欄位名稱與 ICEYE 產品相同。"""
    if "_entry" not in scene:
        return product_properties(scene, path)
    e = scene["_entry"]
    # 斜視又沿航向移動的條帶、滑動聚束，不能由單一衛星位置推算各點入射角，沿用中心值
    fixed = e["mode"] == "spotlight" or abs(e["skew"]) < 0.3
    return {"iceye:orientation": "shadows-down", "view:incidence_angle": e["incidence"], "sar:resolution_range": e["resolution"][0],
            "sar:resolution_azimuth": e["resolution"][1], "sar:looks_range": 1, "sar:looks_azimuth": e["looks"], "sarsim:away": e["away"], "sarsim:skew": e["skew"],
            "sarsim:altitude_km": e["altitude"] if fixed else None, "sarsim:centre": e["reference"]}


class _WithPoints:
    """替沒有控制點的資料集補上控制點，其餘都轉交原物件。"""

    def __init__(self, dataset):
        self._dataset = dataset

    def __getattr__(self, name):
        return getattr(self._dataset, name)

    @property
    def gcps(self):
        d = self._dataset
        r, c = (a.ravel() for a in np.meshgrid(np.linspace(0, d.height - 1, 12), np.linspace(0, d.width - 1, 12), indexing="ij"))
        x, y = d.transform * (c + 0.5, r + 0.5)  # 控制點以像素中心為整數
        lon, lat = reproject_points(d.crs, "EPSG:4326", x, y)
        return [GroundControlPoint(*p, 0) for p in zip(r, c, lon, lat)], "EPSG:4326"


class GeocodedProduct(Product):
    @contextmanager
    def dataset(self, index=0):
        with super().dataset(index) as d:
            yield _WithPoints(d)

    def load_calibration(self):
        entry = self._scene["_entry"]
        self.calibration_pending = False
        if self.name != "GRD":
            return
        self.scale = entry["scale"]  # 振幅 = DN × scale_factor，σ⁰ = 振幅²
        if entry["calibration"] == "full":
            self.calibration, self.calibration_note = 1.0, f"σ⁰ =（{entry['scale']:.4e} × DN）²，以橢球面入射角計算"
        else:
            self.calibration, self.calibration_note = None, f"產品標示校正狀態為 {entry['calibration']}（未完整校正），只顯示 DN 與振幅"


class OpenViewer(umbra.LocalViewer):
    """Capella 場景用 GeocodedProduct 開啟，其餘與 LocalViewer 相同。"""

    def product(self, scene, name):
        name = name.upper()
        url = scene["assets"].get(name.lower() + "-cog")
        if "_entry" not in scene or name not in ("QLK", "GRD") or not url:
            return super().product(scene, name)

        def make():
            with self._opening:
                return GeocodedProduct("/vsicurl/" + url, scene, name, self._blocks)

        return self._once((scene["id"], name), make)

    def export(self, scene, name, bbox, kind, *args, **kwargs):
        data = super().export(scene, name, bbox, kind, *args, **kwargs)
        if kind != "tif" or "_entry" not in scene:
            return data
        with MemoryFile(data) as old, old.open() as d, MemoryFile() as memory:  # 改寫來源與定位說明
            tags = d.tags() | {"SOURCE": f"Capella Space Open Data, {scene['license']}", "GEOLOCATION": "GEO product, terrain corrected with AW3D30"}
            tags.pop("AREA_OR_POINT", None)
            with memory.open(**d.profile) as out:
                out.scales, out.offsets = d.scales, d.offsets
                out.update_tags(**tags)
                out.set_band_description(1, d.descriptions[0])
                out.write(d.read(1), 1)
                out.write_mask(d.read_masks(1))
            return memory.read()
