"""Umbra 影像：只收中國與台灣的港口與海島，由 build_umbra.py 轉成地距影像後放在本機。

沒有轉好的檔案時（例如公開網站），這些場景不會出現。imagery.py 的內容決定圖磚版本，因此 Umbra 的差異都放在這裡。"""
import json
import os
from contextlib import contextmanager

from rasterio.control import GroundControlPoint

from catalog import finish, fold
from imagery import Product, Viewer

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = os.environ.get("UMBRA_DIR") or os.path.join(HERE, "..", "data", "umbra")
FILES = {"qlk-cog": "QLK.tif", "grd-cog": "GRD.tif", "grd-json": "GRD.json"}


def load(folder=FOLDER, listing=os.path.join(HERE, "umbra.json")):
    """檔案齊全的場景；底線開頭的欄位不對外輸出。"""
    with open(listing, encoding="utf-8") as f:
        entries = json.load(f)
    scenes = {}
    for entry in entries:
        place = os.path.abspath(os.path.join(folder, entry["id"]))
        if not all(os.path.isfile(os.path.join(place, name)) for name in FILES.values()):
            continue
        scene = {k: v for k, v in entry.items() if k != "sicd"}
        scene["assets"] = {k: f"/api/umbra/{entry['id']}/{name}" for k, name in FILES.items()} | {"sicd": entry["sicd"]}
        scene["_folder"] = place
        scene["position_note"] = "定位使用場景中心的固定高度，未做地形校正，也沒有海面位置修正；地面高度每差 100 公尺，位置可能偏移 100 公尺以上。"
        finish(scene)
        scene["_text"] += " " + fold(f"{scene['site']} Umbra")
        scenes[scene["id"]] = scene
    return scenes


def thumbs(scenes):
    found = {}
    for scene in scenes.values():
        if "_folder" not in scene:
            continue
        path = os.path.join(scene["_folder"], "thumb.jpg")
        if os.path.isfile(path):
            with open(path, "rb") as f:
                found[scene["id"]] = f.read()
    return found


class _CentredPoints:
    """把 GDAL 慣例的控制點（左上像素中心為 0.5, 0.5）換成網站慣例（0, 0），其餘都轉交原物件。

    只換有 GCP_PIXEL_CENTRE 標籤的檔案；沒有標籤的是舊版轉檔，控制點本來就以整數為中心。"""

    def __init__(self, dataset):
        self._dataset = dataset

    def __getattr__(self, name):
        return getattr(self._dataset, name)

    @property
    def gcps(self):
        points, crs = self._dataset.gcps
        centre = float(self._dataset.tags().get("GCP_PIXEL_CENTRE", 0))
        return [GroundControlPoint(p.row - centre, p.col - centre, p.x, p.y, p.z) for p in points], crs


class UmbraProduct(Product):
    @contextmanager
    def dataset(self, index=0):
        with super().dataset(index) as d:
            yield _CentredPoints(d)


class LocalViewer(Viewer):
    """Umbra 場景讀本機檔案，其餘與 Viewer 相同。"""

    def product(self, scene, name):
        name = name.upper()
        file = FILES.get(name.lower() + "-cog")
        if "_folder" not in scene or not file:
            return super().product(scene, name)

        def make():
            with self._opening:
                return UmbraProduct(os.path.join(scene["_folder"], file), scene, name, self._blocks)

        return self._once((scene["id"], name), make)

    def export(self, scene, name, bbox, kind, *args, **kwargs):
        data = super().export(scene, name, bbox, kind, *args, **kwargs)
        if kind != "tif" or "_folder" not in scene:
            return data
        old, new = b"ICEYE Open Data, ", b"Umbra Open Data, "  # imagery.py 固定標示 ICEYE；兩者等長，替換後檔案結構不變
        if data.count(old) != 1:
            raise RuntimeError("匯出檔的來源標示格式已改變")
        return data.replace(old, new)
