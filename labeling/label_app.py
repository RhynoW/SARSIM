"""船舶標註工具：python label_app.py [--port 8010]，再開啟 http://127.0.0.1:8010/label

沿用瀏覽器的影像服務。標註存在 labels/<代號>/<場景>.json；各標註者互相看不到對方的結果。"""
import argparse
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

H = Path(__file__).resolve().parent
sys.path.insert(0, str(H.parent / "iceye_web"))
from flask import abort, jsonify, request, send_from_directory  # noqa: E402

from app import create_app  # noqa: E402

WHO = re.compile(r"[A-Za-z0-9_-]{1,20}")
KINDS = {"ship", "other", "ignore"}
MAX_BYTES = 5_000_000


def check(doc, task):
    """只接受格式正確、屬於這項工作的標註。"""
    cells = {c["id"] for c in task["cells"]}
    if doc.get("scene") != task["scene"] or not isinstance(doc.get("boxes"), list) or not isinstance(doc.get("cells"), dict):
        raise ValueError("標註檔與場景不符")
    if set(doc["cells"]) - cells:
        raise ValueError("標註檔含有不屬於此場景的格子")
    for b in doc["boxes"]:
        ring = b.get("corners")
        if b.get("kind") not in KINDS or not isinstance(b.get("sure"), bool) or not isinstance(ring, list) or len(ring) != 4:
            raise ValueError("標註框格式錯誤")
        for p in ring:
            if len(p) != 2 or not all(isinstance(v, (int, float)) for v in p) or abs(p[0]) > 180 or abs(p[1]) > 90:
                raise ValueError("標註框座標錯誤")
        c = b.get("point")
        if c is not None and (not task.get("point") or b["kind"] == "ignore" or not isinstance(c, list) or len(c) != 2 or not all(isinstance(v, (int, float)) for v in c) or abs(c[0]) > 180 or abs(c[1]) > 90):
            raise ValueError("中心點格式錯誤")
        if task.get("point") and b["kind"] != "ignore" and c is None:
            raise ValueError("這個場景只標中心點")


def make(tasks=H / "tasks.json", store=H / "labels", **kw):
    app = create_app(**kw)
    tasks = {t["scene"]: t for t in json.loads(Path(tasks).read_text(encoding="utf-8"))}
    store, lock = Path(store), threading.Lock()

    def place(who, scene):
        if not WHO.fullmatch(who) or scene not in tasks:
            abort(404)
        return store / who.upper() / f"{scene}.json"  # Windows 檔名不分大小寫，統一為大寫

    @app.get("/label")
    def page():
        return send_from_directory(H / "templates", "label.html")

    @app.get("/label/<name>")
    def asset(name):
        return send_from_directory(H / "static", name)

    @app.get("/api/label/<who>/tasks")
    def listing(who):
        out = []
        for scene, t in tasks.items():
            f = place(who, scene)
            d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
            out.append({**{k: v for k, v in t.items() if k != "cells"}, "total": len(t["cells"]),
                        "done": sum(bool(c.get("done")) for c in d.get("cells", {}).values()), "ships": sum(b["kind"] == "ship" for b in d.get("boxes", []))})
        return jsonify(out)

    @app.get("/api/label/<who>/<scene>")
    def load(who, scene):
        f = place(who, scene)
        return jsonify(task=tasks[scene], saved=json.loads(f.read_text(encoding="utf-8")) if f.exists() else None)

    @app.put("/api/label/<who>/<scene>")
    def save(who, scene):
        f = place(who, scene)
        if request.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            return jsonify(error="不接受其他網站的寫入"), 403
        if (request.content_length or 0) > MAX_BYTES:
            return jsonify(error="標註檔過大"), 413
        doc = request.get_json()
        check(doc, tasks[scene])
        with lock:
            old = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
            if old.get("rev", 0) != doc.get("rev", 0):  # 另一個分頁已存過較新的版本
                return jsonify(error="另一個視窗已更新這個場景，請重新整理後再繼續。"), 409
            doc.update(rev=old.get("rev", 0) + 1, who=who.upper(), saved=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            f.parent.mkdir(parents=True, exist_ok=True)
            if f.exists():  # 保留前一版，誤刪時可救回
                os.replace(f, f.with_suffix(".bak"))
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, f)
        return jsonify(rev=doc["rev"], saved=doc["saved"])

    return app


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--port", type=int, default=8010)
    a.add_argument("--a9", action="store_true", help="標註 A9 測試景（tasks_a9.json），結果另存 labels_a9")
    a.add_argument("--scan", action="store_true", help="掃描模式試行（tasks_scan.json），結果另存 labels_scan")
    a = a.parse_args()
    os.environ.setdefault("ICEYE_TILE_CACHE_DIR", str(H / "tile_cache"))
    make(**(dict(tasks=H / "tasks_a9.json", store=H / "labels_a9") if a.a9 else dict(tasks=H / "tasks_scan.json", store=H / "labels_scan") if a.scan else {})).run(port=a.port, threaded=True)
