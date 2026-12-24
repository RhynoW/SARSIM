import json

import pytest

from app import DATA_DIR, create_app
from catalog import BUCKET, COLLECTION_URL, Catalog, overlaps

NEW = BUCKET + "stac-items/2026/12/ICEYE_NEW.json"
BROKEN = BUCKET + "stac-items/2026/12/ICEYE_BROKEN.json"
ITEM = {
    "id": "ICEYE_NEW",
    "geometry": {"type": "Polygon", "coordinates": [[[1, 1], [2, 1], [2, 2], [1, 1]]]},
    "properties": {"datetime": "2026-12-20T00:00:00Z", "platform": "ICEYE-X99", "sar:instrument_mode": "scan"},
    "assets": {"grd-cog": {"href": BUCKET + "data/scan/ICEYE_NEW/a.tif"},
               "bad": {"href": "javascript:alert(1)"}},
}


def fake_fetch(url):
    if url == COLLECTION_URL:
        return {"links": [{"rel": "item", "href": NEW}, {"rel": "item", "href": BROKEN}, {"rel": "self", "href": "x"},
                          {"rel": "item", "href": BUCKET + "stac-items/summary/000-footprints.json"}]}
    if url == NEW:
        return ITEM
    raise OSError("boom")


@pytest.fixture
def catalog(tmp_path):
    return Catalog(DATA_DIR, str(tmp_path / "cache.json"), fake_fetch)


@pytest.fixture
def client(catalog):
    return create_app(catalog).test_client()


def get(client, query=""):
    return client.get("/api/scenes?" + query).json


def test_no_filter_returns_everything(client, catalog):
    assert get(client)["total"] == len(catalog.scenes) > 0


def test_filters(client):
    for s in get(client, "mode=scan&product=SLC&start=2025-01-01&end=2025-12-31")["scenes"]:
        assert s["mode"] == "scan" and "SLC" in s["products"] and s["datetime"].startswith("2025")
    assert get(client, "mode=scan&mode=stripmap")["total"] == \
        get(client, "mode=scan")["total"] + get(client, "mode=stripmap")["total"]


def test_search_ignores_traditional_simplified(client):
    totals = {get(client, "q=" + q)["total"] for q in ("臺東", "台東", "台东")}
    assert len(totals) == 1 and totals.pop() >= 2


def test_search_taiwan_includes_places_listed_under_roc(client):
    ids = {s["id"] for s in get(client, "q=台灣")["scenes"]}
    assert ids >= {s["id"] for s in get(client, "q=臺東")["scenes"]}


def test_bbox(client):
    assert get(client, "bbox=119,21,123,26")["total"] >= 3
    assert overlaps((179, 0, 179.5, 1), (170, -5, -170, 5))
    assert not overlaps((0, 0, 1, 1), (170, -5, -170, 5))


@pytest.mark.parametrize("q", ["bbox=1,2,3", "bbox=nan,0,1,1", "start=2025", "end=2025-13-01", "limit=-1", "limit=x", "sort=z"])
def test_bad_input_is_400(client, q):
    assert client.get("/api/scenes?" + q).status_code == 400


def test_detail_and_404(client):
    s = get(client, "limit=1")["scenes"][0]
    assert client.get("/api/scenes/" + s["id"]).json["assets"]["grd-cog"].startswith(BUCKET)
    assert client.get("/api/scenes/nope").status_code == 404


def test_exports_match_query(client):
    n = get(client, "mode=scan")["total"]
    assert len(client.get("/api/export.csv?mode=scan").text.strip().splitlines()) == n + 1
    assert len(json.loads(client.get("/api/export.geojson?mode=scan").data)["features"]) == n


def test_sync_adds_caches_and_reports_errors(client, catalog):
    result = client.post("/api/sync").json
    assert result["added"] == ["ICEYE_NEW"] and len(result["errors"]) == 1
    s = client.get("/api/scenes/ICEYE_NEW").json
    assert s["category"] == "scan" and list(s["assets"]) == ["grd-cog"]
    assert client.post("/api/sync").json["added"] == []
    assert "ICEYE_NEW" in Catalog(DATA_DIR, catalog.cache_path, fake_fetch).scenes


def test_sync_offline_is_502(catalog):
    def offline(url):
        raise OSError("offline")
    catalog.fetch = offline
    assert create_app(catalog).test_client().post("/api/sync").status_code == 502


def test_sync_interval_reuses_recent_result(tmp_path):
    calls = []

    def fetch(url):
        calls.append(url)
        return fake_fetch(url)
    c = Catalog(DATA_DIR, str(tmp_path / "c.json"), fetch, sync_interval=60)
    first = c.sync()
    count = len(calls)
    assert c.sync() == first and len(calls) == count


def test_report_page(client):
    assert client.get("/report").status_code == 200
