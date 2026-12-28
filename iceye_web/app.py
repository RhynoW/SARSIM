"""ICEYE Open Data 查詢網頁服務。執行：python app.py [--port 8000]"""

import argparse
import gzip
import base64
import csv
import io
import os
import sys
from datetime import date

from flask import Flask, Response, abort, jsonify, render_template, request, send_from_directory
from rasterio.errors import RasterioError
from werkzeug.exceptions import HTTPException

import capella
import umbra
from catalog import EXPORTED, Catalog, find_data_dir, public
from imagery import VERSION, Busy, Cancelled, ImageError
from sealevel import SeaLevel
from thumbs import Thumbs
from tilecache import TileCache

HERE = os.path.dirname(os.path.abspath(__file__))
# 瀏覽器只能連到下列影像供應者；frame-ancestors 允許 Hugging Face 內嵌
CSP = "; ".join([
    "default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'", "object-src 'none'", "base-uri 'none'",
    "img-src 'self' data: https://iceye-open-data-catalog.s3.amazonaws.com https://tile.openstreetmap.org"
    " https://server.arcgisonline.com https://wayback.maptiles.arcgis.com https://tiles.maps.eox.at"
    " https://*.tiles.virtualearth.net https://atlas.microsoft.com",
    "connect-src 'self' https://server.arcgisonline.com https://s3-us-west-2.amazonaws.com/config.maptiles.arcgis.com/ https://metadata.maptiles.arcgis.com"
    " https://dev.virtualearth.net https://atlas.microsoft.com",
    "frame-ancestors 'self' https://huggingface.co",
])
DATA_DIR = find_data_dir()


def simulator():
    """模型建立與 SAR 模擬。本機版需裝有 TripoSplat；ICEYE_SIMULATOR=public 時只用已匯出的模型模擬，不能建立或修改。"""
    folder, setting = os.path.join(HERE, "..", "simulator"), os.environ.get("ICEYE_SIMULATOR", "1")
    if setting == "0" or not os.path.exists(os.path.join(folder, "web.py")):
        return None
    sys.path.insert(0, folder)
    try:
        import web
        if setting == "public":
            return web.blueprint(os.path.join(folder, "public_models"), public=True)
        return web.blueprint() if web.installed() else None
    except ImportError as exc:
        print(f"未啟用 SAR 模擬：{exc}", file=sys.stderr)
        return None


def parse_bbox(text):
    bbox = [float(x) for x in text.split(",")]
    if len(bbox) != 4 or not all(-180 <= x <= 180 for x in bbox) or not -90 <= bbox[1] <= bbox[3] <= 90:
        raise ValueError("bbox 必須是 西,南,東,北（經緯度）")
    return bbox


def create_app(catalog=None, viewer=None):
    app = Flask(__name__)
    app.json.ensure_ascii = False
    app.json.sort_keys = False
    extra = {}
    if catalog is None:
        catalog = Catalog(DATA_DIR, os.path.join(HERE, "synced_items.json"), sync_interval=float(os.environ.get("ICEYE_SYNC_INTERVAL", 0)))
        extra = umbra.load()  # 已轉檔的 Umbra 場景；沒有檔案時為空
        extra |= capella.load()
        catalog.scenes.update(extra)
    if viewer is None:
        folder = os.environ.get("ICEYE_TILE_CACHE_DIR")  # 未設定時不使用磁碟快取
        disk = TileCache(folder, VERSION, float(os.environ.get("ICEYE_TILE_CACHE_MB", 2000)) * 1e6) if folder else None
        viewer = capella.OpenViewer(os.path.join(DATA_DIR, "iceye"), disk=disk)

    app.extensions["iceye"] = {"catalog": catalog, "viewer": viewer, "properties": capella.properties}  # 供模擬功能讀取真實影像
    thumbs = Thumbs()
    thumbs._data.update(umbra.thumbs(extra) | {k: v for k, v in capella.thumbs().items() if k in extra})
    sea = SeaLevel()

    def search():
        a = request.args
        for name in ("start", "end"):
            if a.get(name):
                # 只接受 YYYY-MM-DD，與場景日期做字串比較
                if len(a[name]) != 10:
                    raise ValueError(f"{name} 必須是 YYYY-MM-DD")
                date.fromisoformat(a[name])
        bbox = None
        if a.get("bbox"):
            bbox = parse_bbox(a["bbox"])
        if a.get("sort", "newest") not in ("newest", "oldest"):
            raise ValueError("sort 必須是 newest 或 oldest")
        return catalog.query(
            a.get("q", ""), a.get("start", ""), a.get("end", ""),
            a.getlist("mode"), a.getlist("category"), a.getlist("satellite"),
            a.getlist("product"), bbox, a.get("sort", "newest"),
        )

    @app.errorhandler(ValueError)
    def bad_request(exc):
        return jsonify(error=f"查詢條件有誤：{exc}"), 400

    @app.get("/")
    def index():
        return render_template("index.html", simulator="simulator" in app.blueprints, providers="・".join(["ICEYE", *sorted({s["provider"] for s in extra.values()}, reverse=True)]) if extra else "ICEYE Open Data")

    @app.get("/google0c97d983b6e0d700.html")  # Google Search Console 擁有權驗證，通過後也不能移除
    def google_verification():
        return app.send_static_file("google0c97d983b6e0d700.html")

    @app.get("/report")
    def report():
        return render_template("report.html")

    @app.get("/api/facets")
    def facets():
        return jsonify(catalog.facets())

    @app.get("/api/scenes")
    def scenes():
        found = search()
        offset = int(request.args.get("offset", 0))
        limit = int(request.args.get("limit", len(found)))
        if offset < 0 or limit < 0:
            raise ValueError("offset 與 limit 不可為負數")
        return jsonify(total=len(found), scenes=[
            {k: v for k, v in public(s).items() if k not in ("assets", "position_note")} for s in found[offset:offset + limit]
        ])

    @app.get("/api/scenes/<scene_id>")
    def scene(scene_id):
        found = catalog.scenes.get(scene_id)
        return jsonify(public(found)) if found else (jsonify(error="找不到此場景"), 404)

    def scene_or_404(scene_id):
        return catalog.scenes.get(scene_id) or abort(404)

    @app.get("/api/thumbs")
    def thumb_batch():
        """一次取回多張已備妥的縮圖（base64）；缺少的由瀏覽器改用單張網址。"""
        found = {i: thumbs.ready(i) for i in request.args.getlist("id")[:60]}
        response = jsonify({i: base64.b64encode(data).decode() for i, data in found.items() if data})
        response.headers["Cache-Control"] = "public, max-age=86400"
        return response

    @app.get("/api/scenes/<scene_id>/thumb.jpg")
    def thumb(scene_id):
        try:
            data = thumbs.get(scene_or_404(scene_id)) or abort(404)
        except (OSError, ValueError):
            return jsonify(error="縮圖暫時無法讀取"), 502
        return Response(data, mimetype="image/jpeg", headers={"Cache-Control": "public, max-age=604800"})

    def limits():
        return [float(request.args[k]) if request.args.get(k) else None for k in ("low", "high")]

    def client_socket():
        return request.environ.get("werkzeug.socket") or request.environ.get("gunicorn.socket")

    def calibrated():
        return {"0": False, "1": True}.get(request.args.get("calibrated"))

    @app.errorhandler(ImageError)
    def image_unavailable(exc):
        return jsonify(error=str(exc)), 422

    @app.errorhandler(RasterioError)
    def image_error(exc):
        app.logger.warning("影像讀取失敗：%s", exc)
        return jsonify(error="無法讀取影像，請確認網路後重試"), 502

    @app.errorhandler(TimeoutError)
    def timed_out(_):
        return jsonify(error="讀取影像逾時，請稍後重試"), 504

    @app.errorhandler(Busy)
    def busy(exc):
        return jsonify(error=str(exc)), 503, {"Retry-After": "10"}

    @app.errorhandler(HTTPException)
    def http_error(exc):
        if not request.path.startswith("/api/"):
            return exc
        return jsonify(error={404: "找不到此資料"}.get(exc.code, exc.name)), exc.code

    @app.after_request
    def security_headers(response):
        if response.mimetype == "application/json" and "gzip" in request.headers.get("Accept-Encoding", "") and (response.content_length or 0) > 10_000:
            response.set_data(gzip.compress(response.get_data(), 5))  # 場景清單壓縮後約為十分之一
            response.headers["Content-Encoding"] = "gzip"
            response.headers["Vary"] = "Accept-Encoding"
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"  # OpenStreetMap 要求提供來源網站
        return response

    @app.errorhandler(Cancelled)
    def cancelled(_):
        return "", 499

    @app.get("/api/scenes/<scene_id>/image/<product>")
    def image_info(scene_id, product):
        return jsonify(viewer.product(scene_or_404(scene_id), product).info())

    @app.get("/api/scenes/<scene_id>/image/<product>/<int:z>/<int:x>/<int:y>.png")
    def image_tile(scene_id, product, z, x, y):
        data = viewer.tile(scene_or_404(scene_id), product, z, x, y, *limits(), sock=client_socket(), calibrated=calibrated(),
                           preview=request.args.get("preview") == "1", size=request.args.get("size", 256, int))
        # 網址帶有目前版本時內容不會再變，瀏覽器可保留一週；改版後網址不同，不會看到舊圖磚
        lasting = request.args.get("v") == VERSION
        return Response(data, mimetype="image/png", headers={
            "Cache-Control": "public, max-age=604800, immutable" if lasting else "private, max-age=3600"})

    @app.get("/api/scenes/<scene_id>/image/<product>/point")
    def image_point(scene_id, product):
        lon, lat = float(request.args.get("lon", "nan")), float(request.args.get("lat", "nan"))
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("lon、lat 必須是有效經緯度")
        scene = scene_or_404(scene_id)
        found = viewer.point(scene, product, lon, lat)
        if found["inside"]:
            try:
                found["sea"] = sea.at(scene, viewer.product(scene, product), lon, lat)
            except (OSError, KeyError, ValueError, TypeError):  # 修正參數讀不到時，像素值仍照常回傳
                found.update(sea=None, sea_error=True)
        return jsonify(found)

    @app.get("/api/scenes/<scene_id>/image/<product>/export.<kind>")
    def image_export(scene_id, product, kind):
        if kind not in ("tif", "png"):
            abort(404)
        scene = scene_or_404(scene_id)
        data = viewer.export(scene, product, parse_bbox(request.args.get("bbox", "")), kind, *limits(), calibrated(), client_socket())
        return Response(data, mimetype="image/tiff" if kind == "tif" else "image/png", headers={
            "Content-Disposition": f"attachment; filename={scene['id']}_{product.upper()}_subset.{kind}"})

    @app.get("/api/umbra/<scene_id>/<name>")
    def umbra_file(scene_id, name):
        scene = scene_or_404(scene_id)
        if "_folder" not in scene or name not in umbra.FILES.values():
            abort(404)
        return send_from_directory(scene["_folder"], name, as_attachment=True, download_name=f"{scene_id}_{name}")

    @app.get("/api/cache")
    def cache_info():
        return jsonify(viewer.cache_info())

    @app.get("/api/export.csv")
    def export_csv():
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(EXPORTED)
        for s in search():
            writer.writerow([" ".join(s[k]) if k == "products" else s[k] for k in EXPORTED])
        return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=iceye_scenes.csv"})

    @app.get("/api/export.geojson")
    def export_geojson():
        response = jsonify(type="FeatureCollection", features=[
            {"type": "Feature", "id": s["id"], "geometry": s["footprint"],
             "properties": {k: s[k] for k in EXPORTED}} for s in search()
        ])
        response.mimetype = "application/geo+json"
        response.headers["Content-Disposition"] = "attachment; filename=iceye_scenes.geojson"
        return response

    @app.post("/api/sync")
    def sync():
        if request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            return jsonify(error="不接受其他網站發出的同步要求"), 403
        try:
            return jsonify(catalog.sync())
        except (OSError, KeyError, ValueError, TypeError) as exc:
            app.logger.warning("同步失敗：%r", exc)
            return jsonify(error="無法讀取 ICEYE 線上目錄，請稍後重試"), 502

    if os.environ.get("ICEYE_SIMULATOR") == "public" and (pages := simulator()):
        app.register_blueprint(pages)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.host not in ("127.0.0.1", "localhost") and os.environ.get("ICEYE_SIMULATOR") != "public":
        os.environ["ICEYE_SIMULATOR"] = "0"  # 會寫檔並占用 GPU，不對外開放
    os.environ.setdefault("ICEYE_TILE_CACHE_DIR", os.path.join(HERE, "tile_cache"))
    app = create_app()
    if "simulator" not in app.blueprints and (extra := simulator()):
        app.register_blueprint(extra)
    app.run(host=args.host, port=args.port, threaded=True)
