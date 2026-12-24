"""ICEYE Open Data 查詢網頁服務。執行：python app.py [--port 8000]"""

import argparse
import csv
import io
import os
from datetime import date

from flask import Flask, Response, abort, jsonify, render_template, request
from rasterio.errors import RasterioError

from catalog import EXPORTED, Catalog, public
from imagery import Cancelled, ImageError, Viewer

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("ICEYE_DATA_DIR", os.path.join(HERE, "..", "..", "data"))


def parse_bbox(text):
    bbox = [float(x) for x in text.split(",")]
    if len(bbox) != 4 or not all(-180 <= x <= 180 for x in bbox) or not -90 <= bbox[1] <= bbox[3] <= 90:
        raise ValueError("bbox 必須是 西,南,東,北（經緯度）")
    return bbox


def create_app(catalog=None, viewer=None):
    app = Flask(__name__)
    app.json.ensure_ascii = False
    app.json.sort_keys = False
    catalog = catalog or Catalog(DATA_DIR, os.path.join(HERE, "synced_items.json"),
                                 sync_interval=float(os.environ.get("ICEYE_SYNC_INTERVAL", 0)))
    viewer = viewer or Viewer(os.path.join(DATA_DIR, "iceye"))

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
        return render_template("index.html")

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
            {k: v for k, v in public(s).items() if k != "assets"} for s in found[offset:offset + limit]
        ])

    @app.get("/api/scenes/<scene_id>")
    def scene(scene_id):
        found = catalog.scenes.get(scene_id)
        return jsonify(public(found)) if found else (jsonify(error="找不到此場景"), 404)

    def scene_or_404(scene_id):
        return catalog.scenes.get(scene_id) or abort(404)

    def limits():
        return [float(request.args[k]) if request.args.get(k) else None for k in ("low", "high")]

    def calibrated():
        return {"0": False, "1": True}.get(request.args.get("calibrated"))

    @app.errorhandler(ImageError)
    def image_unavailable(exc):
        return jsonify(error=str(exc)), 422

    @app.errorhandler(RasterioError)
    def image_error(exc):
        app.logger.warning("影像讀取失敗：%s", exc)
        return jsonify(error="無法讀取影像，請確認網路後重試"), 502

    @app.errorhandler(Cancelled)
    def cancelled(_):
        return "", 499

    @app.get("/api/scenes/<scene_id>/image/<product>")
    def image_info(scene_id, product):
        return jsonify(viewer.product(scene_or_404(scene_id), product).info())

    @app.get("/api/scenes/<scene_id>/image/<product>/<int:z>/<int:x>/<int:y>.png")
    def image_tile(scene_id, product, z, x, y):
        data = viewer.tile(scene_or_404(scene_id), product, z, x, y, *limits(),
                           sock=request.environ.get("werkzeug.socket") or request.environ.get("gunicorn.socket"), calibrated=calibrated())
        return Response(data, mimetype="image/png", headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/api/scenes/<scene_id>/image/<product>/point")
    def image_point(scene_id, product):
        lon, lat = float(request.args.get("lon", "nan")), float(request.args.get("lat", "nan"))
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("lon、lat 必須是有效經緯度")
        return jsonify(viewer.point(scene_or_404(scene_id), product, lon, lat))

    @app.get("/api/scenes/<scene_id>/image/<product>/export.<kind>")
    def image_export(scene_id, product, kind):
        if kind not in ("tif", "png"):
            abort(404)
        scene = scene_or_404(scene_id)
        data = viewer.export(scene, product, parse_bbox(request.args.get("bbox", "")), kind, *limits(), calibrated())
        return Response(data, mimetype="image/tiff" if kind == "tif" else "image/png", headers={
            "Content-Disposition": f"attachment; filename={scene['id']}_{product.upper()}_subset.{kind}"})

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
        try:
            return jsonify(catalog.sync())
        except (OSError, KeyError) as exc:
            return jsonify(error=f"無法讀取 ICEYE 線上目錄：{exc}"), 502

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    create_app().run(host=args.host, port=args.port, threaded=True)
