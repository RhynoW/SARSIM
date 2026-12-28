import json
import os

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


def test_api_errors_headers_and_sync_guard():
    from imagery import Busy

    class Fake:
        def product(self, scene, name):
            raise {"qlk": TimeoutError(), "grd": Busy("忙碌")}[name.lower()]

    class Sync:
        scenes = {"S": {"id": "S"}}

        def sync(self):
            raise ValueError("not json")
    client = create_app(Sync(), viewer=Fake()).test_client()
    missing = client.get("/api/scenes/none/image/GRD")
    assert missing.status_code == 404 and missing.is_json
    assert client.get("/api/scenes/S/image/QLK").status_code == 504
    busy = client.get("/api/scenes/S/image/GRD")
    assert busy.status_code == 503 and busy.headers["Retry-After"]
    assert client.post("/api/sync").status_code == 502
    assert client.post("/api/sync", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    page = client.get("/")
    assert "script-src 'self'" in page.headers["Content-Security-Policy"] and page.headers["X-Content-Type-Options"] == "nosniff"


def test_only_iceye_bucket_is_fetched_without_redirects():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.error import HTTPError

    import pytest

    import catalog
    for url in ("https://iceye-open-data-catalog.s3.amazonaws.com.evil.com/a", "https://iceye-open-data-catalog.s3.amazonaws.com@evil.com/a"):
        with pytest.raises(ValueError):
            catalog.fetch_json(url)

    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/")
            self.end_headers()

        def log_message(self, *_):
            pass
    server = HTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with pytest.raises(HTTPError) as error:
        catalog._open(f"http://127.0.0.1:{server.server_port}/", timeout=5)
    assert error.value.code == 302
    server.shutdown()


def test_catalog_folder_order(monkeypatch, tmp_path):
    """環境變數 > 儲存庫旁有目錄檔的 data > 儲存庫內附的 data。"""
    import catalog
    monkeypatch.delenv("ICEYE_DATA_DIR", raising=False)
    monkeypatch.setattr(catalog, "__file__", str(tmp_path / "repo/iceye_web/catalog.py"))
    beside = tmp_path / "data"
    beside.mkdir()
    assert catalog.find_data_dir() == str(tmp_path / "repo" / "data")  # 旁邊的 data 沒有目錄檔
    (beside / "iceye_scene_locations.csv").touch()
    assert catalog.find_data_dir() == str(tmp_path / "repo" / "data")  # 缺邊界檔也不採用
    (beside / "iceye_footprints.geojson").touch()
    assert catalog.find_data_dir() == str(beside)
    monkeypatch.setenv("ICEYE_DATA_DIR", "elsewhere")
    assert catalog.find_data_dir() == "elsewhere"


def test_bbox_uses_the_footprint_not_its_bounding_box(client):
    """Codex 017 的反例：框落在外接矩形內、但在斜向足跡之外。清單與兩種匯出都不應列出。"""
    scene = "ICEYE_C2E2U0_20260904T101544Z_10444152_X47_SLEDF"
    ring = client.get(f"/api/scenes/{scene}").json["footprint"]["coordinates"][0][:4]
    x, y = (sum(p[i] for p in ring) / 4 for i in (0, 1))
    for box, listed in (("-119.03178,47.92359,-119.02964,47.92502", False), (f"{x - 1e-4},{y - 1e-4},{x + 1e-4},{y + 1e-4}", True)):
        for url in ("/api/scenes", "/api/export.csv", "/api/export.geojson"):
            assert (scene in client.get(f"{url}?bbox={box}").get_data(as_text=True)) == listed, (url, box)


def test_covers():
    from catalog import covers
    diamond = [[0, -2], [2, 0], [0, 2], [-2, 0], [0, -2]]
    hole = [[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, 0.5], [-0.5, -0.5]]
    one = {"type": "Polygon", "coordinates": [diamond]}
    ring = {"type": "Polygon", "coordinates": [diamond, hole]}
    for shape, box, hit in (
        (one, (-0.1, -0.1, 0.1, 0.1), True), (one, (-9, -9, 9, 9), True), (one, (1.5, 1.5, 1.9, 1.9), False),
        (one, (-9, 0, 9, 0.01), True), (ring, (-0.1, -0.1, 0.1, 0.1), False), (ring, (0.6, -0.1, 0.7, 0.1), True),
        ({"type": "MultiPolygon", "coordinates": [[diamond], [[[178, 0], [179.5, 0], [179.5, 1], [178, 1], [178, 0]]]]}, (179, 0.2, -179, 0.4), True),
        (one, (179, 0.2, -179, 0.4), False),
    ):
        assert covers(shape, box) == hit, box


def test_public_simulator_mode(monkeypatch):
    """公開版：首頁正常、可讀模型清單、不能寫入，也不提供自備的範例照片。"""
    import sys
    if not os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "simulator")):
        pytest.skip("沒有模擬程式")
    pytest.importorskip("warp")
    sys.modules.pop("web", None)
    monkeypatch.setenv("ICEYE_SIMULATOR", "public")
    c = create_app().test_client()
    page = c.get("/")
    assert page.status_code == 200 and b"compare.js" in page.data and c.get("/api/sim/options").json["public"]
    assert c.get("/api/sim/examples").json == [] and c.get("/api/sim/examples/liaoning/1.png").status_code == 404
    assert c.post("/api/sim/models").status_code == 403


def test_google_verification_file_stays_at_root(client):
    name = "google0c97d983b6e0d700.html"
    r = client.get("/" + name)
    assert r.status_code == 200 and r.mimetype == "text/html"
    assert r.get_data(as_text=True).strip() == "google-site-verification: " + name
