"""由截圖與 index.html 產生封面圖、PDF 與檢查頁：python build.py"""
from pathlib import Path
import re, shutil
import cv2, numpy as np
from playwright.sync_api import sync_playwright
H = Path(__file__).resolve().parent; I = H / "img"
def cut(src, dst, y0, y1, x0, x1):
    a = cv2.imdecode(np.fromfile(I / src, "uint8"), 1); cv2.imencode(".jpg", a[y0:y1, x0:x1], [1, 86])[1].tofile(I / dst)
cut("scene.jpg", "scene_crop.jpg", 500, 900, 1290, 2000)
cut("blend_plain.jpg", "cover.jpg", 170, 1330, 112, 1380)
with sync_playwright() as p:
    b = p.chromium.launch(); g = b.new_page(); g.goto((H / "index.html").as_uri()); g.pdf(path=H / "ICEYE影像瀏覽器操作手冊_v0.1.1.pdf", prefer_css_page_size=True, print_background=True, outline=True, tagged=True)
    for w in (1100, 390):
        g.set_viewport_size({"width": w, "height": 900}); print(w, "overflow", g.evaluate("document.documentElement.scrollWidth>innerWidth"), "broken", g.evaluate("[...document.images].filter(i=>!i.naturalWidth).length"))
    b.close()
# 網站上的版本：只複製頁面用到的圖片
W = H.parent / "iceye_web" / "static" / "manual"; shutil.rmtree(W, ignore_errors=True); (W / "img").mkdir(parents=True)
for f in ["index.html", *sorted(set(re.findall(r'img/[\w.]+', (H / "index.html").read_text("utf-8"))))]: shutil.copyfile(H / f, W / f)
