"""建立 Capella Open Data 目錄與縮圖：python build_capella.py <暫存資料夾>（需要網路與 shapely；約下載 1.3 GB 中繼資料與縮圖，不下載影像）

輸出 capella.json.gz（場景、拍攝幾何、校正）與 capella_thumbs.zip。影像由網站直接向 Capella 的公開儲存區串流。
只收 GEO 產品（已用 AW3D30 高程做地形校正的地理編碼影像）；同一次拍攝的其他產品只附下載網址。
暫存資料夾會重複使用，要取得新場景請換一個空資料夾。"""
import gzip
import io
import json
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ElementTree
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urljoin

import cv2
import numpy as np

from thumbs import shrink

HERE = Path(__file__).resolve().parent
BUCKET = "https://capella-open-data.s3.us-west-2.amazonaws.com/"
CATALOG = BUCKET + "stac/capella-open-data-by-datetime/catalog.json"
NATURAL_EARTH = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
NAME = re.compile(r"data/.*/(CAPELLA_(C\d+)_([A-Z]+)_([A-Z]+)_([A-Z]+)_\d{14}_\d{14})/\1(\.\w+|_\w+\.\w+)$")


def fetch(url):
    for attempt in range(5):
        try:
            with urllib.request.urlopen(url, timeout=90) as response:
                return response.read()
        except OSError:
            if attempt == 4:
                raise
            time.sleep(1 + attempt)


def brighten(data):
    """官方縮圖偏暗；以有資料部分的 2–99.5 百分位拉開對比。"""
    a = cv2.imdecode(np.frombuffer(data, "uint8"), cv2.IMREAD_GRAYSCALE).astype("float32")
    inside = a[a > 6]
    if inside.size < 50:
        return data
    low, high = np.percentile(inside, (2, 99.5))
    a = np.where(a > 6, 30 + np.clip((a - low) / max(high - low, 8), 0, 1) ** 0.7 * 225, 0).astype("uint8")
    return cv2.imencode(".jpg", a, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()


def cached(folder, name, make):
    path = folder / (name + ".json.gz")
    if not path.exists():
        path.write_bytes(gzip.compress(json.dumps(make()).encode()))
    return json.loads(gzip.decompress(path.read_bytes()))


def list_keys():
    space, keys, token = "{http://s3.amazonaws.com/doc/2006-03-01/}", [], ""
    while True:
        page = ElementTree.fromstring(fetch(f"{BUCKET}?list-type=2&prefix=data/2{token}"))
        keys += [k.text for k in page.iter(space + "Key")]
        following = page.find(space + "NextContinuationToken")
        if following is None:
            return keys
        token = "&continuation-token=" + quote(following.text, safe="")


def stac_items(pool):
    """由日期目錄逐層讀出所有場景。"""
    seen, front, items = {CATALOG}, [CATALOG], []
    while front:
        following = []
        for base, page in zip(front, pool.map(lambda u: json.loads(fetch(u)), front)):
            for link in page["links"]:
                url = urljoin(base, link["href"])
                if link["rel"] in ("child", "item") and url not in seen:
                    seen.add(url)
                    (following if link["rel"] == "child" else items).append(url)
        front = following
    return {i["id"]: {"properties": i["properties"], "geometry": i["geometry"], "use": [k.get("title", "") for k in i["links"] if k["rel"] == "collection"]}
            for i in pool.map(lambda u: json.loads(fetch(u)), items)}


def extended(url):
    """只保留用得到的欄位；原檔每個約 140 KB。"""
    c = json.loads(fetch(url))["collect"]
    return {"image": c["image"], "states": c["state"]["state_vectors"]}


class Where:
    """中心落點的國家或地區、海域與最近城市（Natural Earth，與 ICEYE 目錄相同的欄位）。"""

    def __init__(self, folder):
        from shapely.geometry import shape
        from shapely.strtree import STRtree

        def read(name):
            path = folder / (name + ".geojson")
            if not path.exists():
                path.write_bytes(fetch(NATURAL_EARTH + path.name))
            return json.loads(path.read_text(encoding="utf8"))["features"]
        self.countries, self.seas, self.places = (read("ne_10m_" + n) for n in ("admin_0_map_units", "geography_marine_polys", "populated_places"))
        self.land, self.water = [shape(f["geometry"]) for f in self.countries], [shape(f["geometry"]).buffer(0) for f in self.seas]
        self.tree = STRtree(self.land)
        self.points = self.unit(*np.array([f["geometry"]["coordinates"][:2] for f in self.places]).T)

    @staticmethod
    def unit(lon, lat):
        a, b = np.radians(lon), np.radians(lat)
        return np.stack([np.cos(b) * np.cos(a), np.cos(b) * np.sin(a), np.sin(b)], -1)

    def __call__(self, lon, lat):
        from shapely.geometry import Point
        p = Point(lon, lat)
        land = [i for i in self.tree.query(p) if self.land[i].contains(p)]
        seas = [] if land else sorted((g.area, i) for i, g in enumerate(self.water) if g.contains(p))
        names = self.seas[seas[0][1]]["properties"] if seas else {}
        cosine = self.points @ self.unit(lon, lat)
        near = int(cosine.argmax())
        place = {k.upper(): v for k, v in self.places[near]["properties"].items()}
        return {"country": self.countries[land[0]]["properties"]["NAME_ZHT"] if land else "",
                "sea": names.get("name_zht") or names.get("name") or "",
                "place": place["NAME_ZHT"] or place["NAME"], "place_original": place["NAME"], "place_country": place["ADM0NAME"],
                "place_km": round(float(np.arccos(min(1, cosine[near])) * 6371.0088), 1)}


def seconds(text):
    whole, _, part = text.rstrip("Z").partition(".")
    return datetime.fromisoformat(whole + "+00:00").timestamp() + float("0." + (part or "0"))


def geometry_of(image, states, start, end, azimuth=None):
    """部分舊產品的 center_time 使用 GPS 時間（比 UTC 快 18 秒），少數偏離拍攝時段中點約 1 秒；取入射角與產品標示最吻合的時刻。

    仍與產品標示的入射角或斜視角矛盾時，改用產品標示值（azimuth 為目標看向雷達的方位角），橫向疊掩記為 0。"""
    stated, centre = image["center_pixel"]["incidence_angle"], seconds(image["center_pixel"]["center_time"])
    found = [look(image, states, moment) for moment in (centre, centre - 18, (seconds(start) + seconds(end)) / 2)]
    best = min(found, key=lambda g: (round(abs(g["incidence"] - stated), 1), found.index(g)))
    broadside = abs(image["center_pixel"]["squint_angle"]) < 1
    if azimuth is not None and (abs(best["incidence"] - stated) > 0.3 or broadside and abs(best["skew"]) > 0.1):
        return {"incidence": round(stated, 2), "away": round((azimuth + 180) % 360, 2), "skew": 0.0, "stated": True}
    return best


def reference(image):
    """入射角所對應的地面點 [經度, 緯度]；與影像中心可相差數公里。"""
    x, y, z = image["center_pixel"]["target_position"]
    p, e2 = np.hypot(x, y), 0.00669437999014
    lat = np.arctan2(z, p * (1 - e2))
    for _ in range(5):
        n = 6378137 / np.sqrt(1 - e2 * np.sin(lat) ** 2)
        lat = np.arctan2(z + e2 * n * np.sin(lat), p)
    return [round(float(np.degrees(np.arctan2(y, x))), 5), round(float(np.degrees(lat)), 5)]


def altitude(image, states):
    """拍攝時衛星與目標的地心距離差（公里），供推算場景內其他位置的入射角。"""
    moment = seconds(image["center_pixel"]["center_time"])
    nearest = min(states, key=lambda s: abs(seconds(s["time"]) - moment))
    return round(float(np.linalg.norm(nearest["position"]) - np.linalg.norm(image["center_pixel"]["target_position"])) / 1000, 1)


def look(image, states, moment):
    """由軌道與場景中心算出拍攝幾何：入射角、遠離雷達的方位角、每公尺高度的橫向疊掩（以該方位逆時針 90 度為正）。

    高出地面 z 的點，會落在與它同斜距、同都卜勒的地面點；對 z 線性化後解出水平位移。"""
    centre = image["center_pixel"]
    target = np.array(centre["target_position"])
    t = np.array([seconds(s["time"]) - moment for s in states])
    near = np.sort(np.argsort(abs(t))[:8])
    orbit = [np.polynomial.Polynomial.fit(t[near], [states[i][k][axis] for i in near], 5)(0) for k in ("position", "velocity") for axis in range(3)]
    position, velocity = np.array(orbit[:3]), np.array(orbit[3:])
    lon, p = np.arctan2(target[1], target[0]), np.hypot(target[0], target[1])
    lat = np.arctan2(target[2], p * (1 - 0.00669437999014))
    for _ in range(5):
        n = 6378137 / np.sqrt(1 - 0.00669437999014 * np.sin(lat) ** 2)
        lat = np.arctan2(target[2] + 0.00669437999014 * n * np.sin(lat), p)
    axes = np.array([[-np.sin(lon), np.cos(lon), 0], [-np.sin(lat) * np.cos(lon), -np.sin(lat) * np.sin(lon), np.cos(lat)],
                     [np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)]])  # 東、北、上
    line = position - target
    distance = np.linalg.norm(line)
    unit = line / distance
    gradient = np.array([-unit, -(velocity - unit * (velocity @ unit)) / distance]) @ axes.T  # 斜距與都卜勒對東、北、上的變化
    shift = np.linalg.solve(gradient[:, :2], gradient[:, 2])
    east, north, up = axes @ unit
    down = -np.array([east, north]) / np.hypot(east, north)
    along = np.array([-down[1], down[0]])
    return {"incidence": round(float(np.degrees(np.arccos(up))), 2), "away": round(float(np.degrees(np.arctan2(down[0], down[1])) % 360), 2),
            "skew": round(float(shift @ along), 4)}


def build(folder):
    with ThreadPoolExecutor(24) as pool:
        files, places = {}, Where(folder)
        for key in cached(folder, "keys", list_keys):
            m = NAME.match(key)
            if m:
                files.setdefault(m[1], {})[m[6]] = key
        items = cached(folder, "stac", lambda: stac_items(pool))
        wanted = sorted(n for n, f in files.items() if "_GEO_" in n and n in items and {".tif", "_preview.tif", "_thumb.png", "_extended.json"} <= set(f))
        details = cached(folder, "extended", lambda: dict(zip(wanted, pool.map(lambda n: extended(BUCKET + files[n]["_extended.json"]), wanted))))
        siblings = {}
        for name, f in files.items():
            main = next((f[k] for k in (".tif", ".ntf", ".cphd") if k in f), None)
            if main and name in items and "_GEO_" not in name:
                p = items[name]["properties"]
                siblings.setdefault((p["capella:collect_id"], name.split("_")[4]), {}).setdefault(name.split("_")[3], main)
        scenes = []
        for name in wanted:
            item, image = items[name], details[name]["image"]
            p = item["properties"]
            if image["radiometry"] != "sigma_nought":  # 網站把亮度標為 σ⁰，其他定義（β⁰、γ⁰）不能沿用
                raise ValueError(f"{name} 的亮度定義是 {image['radiometry']}，不是 sigma_nought")
            geometry = geometry_of(image, details[name]["states"], p["start_datetime"], p["end_datetime"], p.get("view:azimuth"))
            lon, lat = p["proj:centroid"]["lon"], p["proj:centroid"]["lat"]
            others = siblings.get((p["capella:collect_id"], name.split("_")[4]), {})
            scenes.append({
                "id": name, "datetime": p["datetime"][:19] + "Z", **places(lon, lat), "lat": round(lat, 6), "lon": round(lon, 6),
                "satellite": p["platform"].capitalize(), "mode": p["sar:instrument_mode"], "category": "Capella", "polarization": ", ".join(p["sar:polarizations"]),
                "license": "CC-BY-4.0", "provider": "Capella", "use": sorted({u for u in item["use"] if u}), "files": {"GEO": files[name][".tif"], **others},
                "ring": [[round(x, 5), round(y, 5)] for x, y in item["geometry"]["coordinates"][0]],
                "scale": image["scale_factor"], "calibration": image["calibration"], **geometry, "altitude": altitude(image, details[name]["states"]), "reference": reference(image),
                "resolution": [round(image["ground_range_resolution"], 3), round(image["azimuth_resolution"], 3)],
                "looks": round(image.get("range_looks", 1) * image.get("azimuth_looks", 1)),
                "check": round(image["center_pixel"]["incidence_angle"], 2),
            })
        print("改用產品標示幾何的有", sum(s.get("stated", False) for s in scenes), "景")
        gaps = sorted(abs(s["incidence"] - s["check"]) for s in scenes)
        print("入射角差：中位數", round(gaps[len(gaps) // 2], 3), "，超過 0.3 度的有", sum(g > 0.3 for g in gaps), "景")
        worst = max(gaps)
        for s in scenes:
            del s["check"]
        print(len(scenes), "景；自算入射角與產品標示最大相差", round(worst, 2), "度；|橫向疊掩| 最大", max(abs(s["skew"]) for s in scenes))
        data = json.dumps(scenes, ensure_ascii=False, separators=(",", ":")).encode()
        (HERE / "capella.json.gz").write_bytes(gzip.compress(data, 9, mtime=0))
        pack = HERE / "capella_thumbs.zip"
        old = {}
        if pack.exists():
            with zipfile.ZipFile(pack) as z:
                old = {n: z.read(n) for n in z.namelist()}
        made = pool.map(lambda n: (n, old.get(n + ".jpg") or brighten(shrink(fetch(BUCKET + files[n]["_thumb.png"])))), wanted)
        memory = io.BytesIO()
        with zipfile.ZipFile(memory, "w") as z:
            for name, data in made:
                z.writestr(zipfile.ZipInfo(name + ".jpg"), data)
        pack.write_bytes(memory.getvalue())
        print("目錄", (HERE / "capella.json.gz").stat().st_size // 1000, "KB；縮圖", pack.stat().st_size // 1000, "KB")


if __name__ == "__main__":
    target_folder = Path(sys.argv[1])
    target_folder.mkdir(parents=True, exist_ok=True)
    build(target_folder)
