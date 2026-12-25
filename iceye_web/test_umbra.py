"""Umbra 場景：只有檔案齊全才出現；有轉好的檔案時，檢查網站各功能。"""
import json
import math

import numpy as np
import pytest
from rasterio.io import MemoryFile

import umbra
from app import create_app

SCENES = umbra.load()
converted = pytest.mark.skipif(not SCENES, reason="本機沒有轉好的 Umbra 影像")


@pytest.fixture(scope="module")
def client():
    return create_app().test_client()


def test_scenes_without_files_are_hidden(tmp_path):
    assert umbra.load(tmp_path) == {}


def test_only_chinese_and_taiwanese_ports_and_islands():
    with open(umbra.HERE + "/umbra.json", encoding="utf-8") as f:
        entries = json.load(f)
    assert {s["site"] for s in entries} == {"三亞榆林港", "湛江港", "陽江河口漁業碼頭", "永興島", "葫蘆島港", "麥寮港"}
    assert all(s["license"] == "CC-BY-4.0" and s["provider"] == "Umbra" for s in entries)


@converted
def test_search_by_site_and_country(client):
    find = lambda q: {s["site"] for s in client.get("/api/scenes", query_string={"q": q}).json["scenes"] if s.get("provider") == "Umbra"}
    assert find("湛江") == {"湛江港"} and find("永兴岛") == {"永興島"} and find("台灣") == {"麥寮港"} and len(find("umbra")) == len(SCENES)
    text = client.get("/api/scenes").get_data(as_text=True)
    assert "_folder" not in text


@converted
@pytest.mark.parametrize("scene", SCENES)
def test_image_point_and_export(client, scene):
    s = SCENES[scene]
    info = client.get(f"/api/scenes/{scene}/image/GRD").json
    assert info["calibrated"] == ("三亞" in s["site"] or s["site"] in ("湛江港", "永興島", "陽江河口漁業碼頭")) and info["fit_error_pixels"] < 0.2
    assert client.get(f"/api/scenes/{scene}/image/QLK").status_code == 200
    n = 2 ** 14
    x, y = int((s["lon"] + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(s["lat"]))) / math.pi) / 2 * n)
    tile = client.get(f"/api/scenes/{scene}/image/GRD/14/{x}/{y}.png")
    assert tile.status_code == 200 and len(tile.data) > 5000
    point = client.get(f"/api/scenes/{scene}/image/GRD/point?lon={s['lon']}&lat={s['lat']}").json
    assert point["inside"] and point["dn"] > 0 and point["sea"] is None and (point["sigma0_db"] is not None) == info["calibrated"]
    box = f"{s['lon'] - .002},{s['lat'] - .002},{s['lon'] + .002},{s['lat'] + .002}"
    data = client.get(f"/api/scenes/{scene}/image/GRD/export.tif?bbox={box}").data
    with MemoryFile(data) as memory, memory.open() as d:
        assert d.tags()["SOURCE"].startswith("Umbra") and np.count_nonzero(d.read(1)) > 0.9 * d.width * d.height


@converted
def test_files_and_thumbnails(client):
    scene = next(iter(SCENES))
    assert client.get(f"/api/umbra/{scene}/GRD.json").json["properties"]["platform"].startswith("Umbra")
    assert client.get(f"/api/umbra/{scene}/thumb.jpg").status_code == 404
    assert client.get("/api/umbra/none/GRD.tif").status_code == 404
    assert client.get(f"/api/scenes/{scene}/thumb.jpg").mimetype == "image/jpeg"
