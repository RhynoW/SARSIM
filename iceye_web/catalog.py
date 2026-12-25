"""ICEYE Open Data 場景目錄：載入本機 CSV／GeoJSON、查詢、與線上 STAC 同步。"""

import csv
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urljoin
from urllib.request import HTTPRedirectHandler, build_opener

BUCKET = "https://iceye-open-data-catalog.s3.amazonaws.com/"
CATALOG_FILES = ("iceye_scene_locations.csv", "iceye_footprints.geojson")
COLLECTION_URL = BUCKET + "collections/iceye-sar.json"

# CSV 欄名 -> API 欄名
FIELDS = {
    "場景ID": "id",
    "拍攝時間UTC": "datetime",
    "國家或地區（中心落點）": "country",
    "海域（中心落點）": "sea",
    "最近參考聚落": "place",
    "聚落原名": "place_original",
    "聚落所在國或地區": "place_country",
    "距參考聚落公里": "place_km",
    "中心緯度": "lat",
    "中心經度": "lon",
    "衛星": "satellite",
    "成像模式": "mode",
    "S3資料分類": "category",
    "極化": "polarization",
    "STAC": "stac",
    "授權": "license",
}
OTHER_COLUMNS = {"地圖", "來源"}
SEARCHED = ("id", "country", "sea", "place", "place_original", "place_country", "satellite")
EXPORTED = [*FIELDS.values(), "products"]


with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "simplified.json"), encoding="utf-8") as _f:
    _map = json.load(_f)
_SIMPLIFIED = str.maketrans(_map["from"], _map["to"])


def fold(text):
    """忽略大小寫與繁簡差異（逐字對照表，各平台結果一致）。"""
    return text.casefold().translate(_SIMPLIFIED)


def bounds(geometry):
    rings = geometry["coordinates"]
    if geometry["type"] == "MultiPolygon":
        rings = [ring for polygon in rings for ring in polygon]
    points = [p for ring in rings for p in ring]
    lons, lats = [p[0] for p in points], [p[1] for p in points]
    return min(lons), min(lats), max(lons), max(lats)


def segment_hits(p, q, box):
    """線段是否碰到矩形（Liang–Barsky 裁切）。"""
    west, south, east, north = box
    dx, dy, start, end = q[0] - p[0], q[1] - p[1], 0.0, 1.0
    for step, room in ((-dx, p[0] - west), (dx, east - p[0]), (-dy, p[1] - south), (dy, north - p[1])):
        if step == 0:
            if room < 0:
                return False
        elif step < 0:
            start = max(start, room / step)
        else:
            end = min(end, room / step)
    return start <= end


def covers(geometry, box):
    """足跡多邊形是否與矩形（西、南、東、北）相交。框的西界大於東界時，表示跨越 180 度經線。"""
    west, south, east, north = box
    if west > east:
        return covers(geometry, (west, south, 180, north)) or covers(geometry, (-180, south, east, north))
    polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    for rings in polygons:
        inside = False  # 矩形完全落在足跡內（扣除內環）時，沒有邊相交，改看一個角點
        for ring in rings:
            for p, q in zip(ring, ring[1:]):
                if segment_hits(p, q, box):
                    return True
                if (p[1] > south) != (q[1] > south) and west < p[0] + (south - p[1]) * (q[0] - p[0]) / (q[1] - p[1]):
                    inside = not inside
        if inside:
            return True
    return False


def finish(scene):
    """補上由其他欄位推導的資料；底線開頭者不對外輸出。"""
    scene["products"] = sorted({key.split("-")[0].upper() for key in scene["assets"]} - {"GRAPHIC"})
    scene["_bounds"] = bounds(scene["footprint"])
    text = " ".join(scene[k] or "" for k in SEARCHED)
    if "中華民國" in text:
        text += " 台灣 Taiwan"  # 來源資料的國名不含「台灣」
    scene["_text"] = fold(text)
    return scene


def public(scene):
    return {k: v for k, v in scene.items() if not k.startswith("_")}


def find_data_dir():
    """目錄資料夾：環境變數 > 儲存庫旁的 data（可另放完整影像）> 儲存庫內附的 data。"""
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    beside = os.path.join(os.path.dirname(repo), "data")
    has_catalog = all(os.path.exists(os.path.join(beside, f)) for f in CATALOG_FILES)
    return os.environ.get("ICEYE_DATA_DIR") or (beside if has_catalog else os.path.join(repo, "data"))


def load_local(data_dir):
    with open(os.path.join(data_dir, "iceye_footprints.geojson"), encoding="utf-8") as f:
        footprints = {x.get("id"): x["geometry"] for x in json.load(f)["features"]}
    scenes = {}
    with open(os.path.join(data_dir, "iceye_scene_locations.csv"), encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            scene = {name: row[column] for column, name in FIELDS.items()}
            for name in ("lat", "lon", "place_km"):
                scene[name] = float(scene[name]) if scene[name] else None
            scene["assets"] = {
                k: v for k, v in row.items() if v and k not in FIELDS and k not in OTHER_COLUMNS
            }
            scene["footprint"] = footprints[scene["id"]]
            scenes[scene["id"]] = finish(scene)
    return scenes


def from_stac(item, url):
    if not re.fullmatch(r"\w[\w.-]*", item["id"], re.ASCII):  # 場景編號會用於本機路徑與檔名
        raise ValueError("場景編號格式不符")
    p = item["properties"]
    assets = {k: urljoin(url, a["href"]) for k, a in item["assets"].items()}
    assets = {k: v for k, v in assets.items() if v.startswith(BUCKET)}
    west, south, east, north = bounds(item["geometry"])
    center = p.get("proj:centroid") or {"lat": (south + north) / 2, "lon": (west + east) / 2}
    first = next(iter(assets.values()), "")
    parts = first.removeprefix(BUCKET).split("/")
    return finish({
        "id": item["id"],
        "datetime": p["datetime"],
        "country": "", "sea": "", "place": "", "place_original": "", "place_country": "",
        "place_km": None,
        "lat": center["lat"], "lon": center["lon"],
        "satellite": p.get("platform") or "",
        "mode": p.get("sar:instrument_mode") or p.get("iceye:mode") or "",
        "category": parts[1] if len(parts) > 2 and parts[0] == "data" else "",
        "polarization": ", ".join(p.get("sar:polarizations", [])),
        "stac": url,
        "license": p.get("license") or "CC-BY-4.0",
        "assets": assets,
        "footprint": item["geometry"],
    })


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # 不跟隨重新導向，確保只連到 ICEYE 儲存區


_open = build_opener(_NoRedirect).open


def fetch(url):
    if not url.startswith(BUCKET):
        raise ValueError(f"非 ICEYE Open Data 網址：{url}")
    with _open(url, timeout=30) as response:
        return response.read()


def fetch_json(url):
    return json.loads(fetch(url))


class Catalog:
    def __init__(self, data_dir, cache_path, fetch=fetch_json, sync_interval=0):
        self.cache_path, self.fetch, self.sync_interval = cache_path, fetch, sync_interval
        self._recent = None  # (時間, 結果)
        self.scenes = load_local(data_dir)
        self.lock = threading.Lock()
        self.last_sync = None
        if os.path.exists(cache_path):
            with open(cache_path, encoding="utf-8") as f:
                for entry in json.load(f):
                    scene = from_stac(entry["item"], entry["url"])
                    self.scenes.setdefault(scene["id"], scene)

    def query(self, q="", start="", end="", modes=(), categories=(), satellites=(),
              products=(), bbox=None, sort="newest"):
        terms = fold(q).split()
        wanted = {p.upper() for p in products}

        def match(s):
            day = s["datetime"][:10]
            return (
                all(t in s["_text"] for t in terms)
                and (not start or day >= start)
                and (not end or day <= end)
                and (not modes or s["mode"] in modes)
                and (not categories or s["category"] in categories)
                and (not satellites or s["satellite"] in satellites)
                and wanted <= set(s["products"])
                and (bbox is None or overlaps(s["_bounds"], bbox) and covers(s["footprint"], bbox))
            )

        found = [s for s in self.scenes.values() if match(s)]
        return sorted(found, key=lambda s: s["datetime"], reverse=sort != "oldest")

    def facets(self):
        def count(values):
            tally = {}
            for v in values:
                tally[v] = tally.get(v, 0) + 1
            return [{"value": v, "count": n} for v, n in sorted(tally.items(), key=lambda x: (-x[1], x[0]))]

        scenes = list(self.scenes.values())
        days = [s["datetime"][:10] for s in scenes]
        return {
            "total": len(scenes),
            "first_day": min(days), "last_day": max(days),
            "modes": count(s["mode"] for s in scenes),
            "categories": count(s["category"] for s in scenes),
            "satellites": count(s["satellite"] for s in scenes),
            "products": count(p for s in scenes for p in s["products"]),
            "last_sync": self.last_sync,
        }

    def sync(self):
        """比對線上目錄，只抓本機沒有的場景。"""
        with self.lock:
            # 公開部署時限制頻率，避免重複要求官方目錄
            if self._recent and time.monotonic() - self._recent[0] < self.sync_interval:
                return self._recent[1]
            links = [x for x in self.fetch(COLLECTION_URL)["links"] if x["rel"] == "item"]
            online = {}
            for link in links:
                url = urljoin(COLLECTION_URL, link["href"])
                name = url.rsplit("/", 1)[-1].removesuffix(".json")
                if name.startswith("ICEYE_"):  # 略過目錄足跡彙總等非場景項目
                    online[name] = url
            missing = [u for name, u in online.items() if name not in self.scenes]

            def get(url):
                try:
                    item = self.fetch(url)
                    return {"url": url, "item": item}, from_stac(item, url), None
                except Exception as exc:  # 單筆失敗不影響其他場景
                    return None, None, f"{url}: {exc}"

            with ThreadPoolExecutor(8) as pool:
                results = list(pool.map(get, missing))
            added = [(e, s) for e, s, error in results if s and s["id"] not in self.scenes]
            if added:
                entries = []
                if os.path.exists(self.cache_path):
                    with open(self.cache_path, encoding="utf-8") as f:
                        entries = json.load(f)
                entries += [e for e, _ in added]
                temporary = self.cache_path + ".tmp"
                with open(temporary, "w", encoding="utf-8") as f:
                    json.dump(entries, f, ensure_ascii=False)
                os.replace(temporary, self.cache_path)
                self.scenes = {**self.scenes, **{s["id"]: s for _, s in added}}
            self.last_sync = datetime.now(timezone.utc).isoformat(timespec="seconds")
            result = {
                "online": len(online),
                "added": [s["id"] for _, s in added],
                "errors": [error for _, _, error in results if error],
                "last_sync": self.last_sync,
            }
            self._recent = time.monotonic(), result
            return result


def overlaps(a, b):
    """外接矩形是否相交，用來快速排除。b 的西界大於東界時，表示跨越 180 度經線。"""
    west, south, east, north = b
    if a[3] < south or a[1] > north:
        return False
    if west <= east:
        return a[2] >= west and a[0] <= east
    return a[2] >= west or a[0] <= east
