"""清單縮圖：官方縮圖每張約 730 KB，這裡縮成約 3 KB。重建全部：python thumbs.py"""

import os
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from catalog import fetch

HERE = os.path.dirname(os.path.abspath(__file__))
PACK = os.path.join(HERE, "thumbs.zip")
SIDE = 112


def shrink(data):
    image = cv2.imdecode(np.frombuffer(data, "uint8"), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError("縮圖格式無法辨識")
    scale = SIDE / max(image.shape)
    size = [max(1, round(n * scale)) for n in image.shape[::-1]]
    return cv2.imencode(".jpg", cv2.resize(image, size, interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()


class Thumbs:
    """先用隨附的縮圖；同步取得的新場景才即時產生，並保留在記憶體。"""

    def __init__(self, pack=PACK):
        self._data, self._work = {}, threading.BoundedSemaphore(4)
        if os.path.isfile(pack):
            with zipfile.ZipFile(pack) as z:
                self._data = {name[:-4]: z.read(name) for name in z.namelist()}

    def ready(self, scene_id):
        return self._data.get(scene_id)

    def get(self, scene):
        data = self._data.get(scene["id"])
        if data is None and scene["assets"].get("graphic"):
            with self._work:
                data = self._data.get(scene["id"]) or shrink(fetch(scene["assets"]["graphic"]))
            self._data[scene["id"]] = data
        return data


if __name__ == "__main__":
    from catalog import load_local

    scenes = load_local(os.environ.get("ICEYE_DATA_DIR", os.path.join(HERE, "..", "..", "data")))
    old = Thumbs()._data

    def make(scene):
        for _ in range(3):
            try:
                return scene["id"], old.get(scene["id"]) or shrink(fetch(scene["assets"]["graphic"]))
            except (OSError, ValueError) as error:
                last = error
        print(scene["id"], last)
        return scene["id"], None

    with ThreadPoolExecutor(10) as pool:
        made = [x for x in pool.map(make, scenes.values()) if x[1]]
    with zipfile.ZipFile(PACK + ".tmp", "w") as z:
        for name, data in made:
            z.writestr(zipfile.ZipInfo(name + ".jpg"), data)
    os.replace(PACK + ".tmp", PACK)
    print(len(made), "/", len(scenes), os.path.getsize(PACK) // 1000, "KB")
