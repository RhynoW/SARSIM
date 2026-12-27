"""由 index.html 產生 PDF 並檢查連結與圖：python build.py"""
from pathlib import Path
from playwright.sync_api import sync_playwright
H = Path(__file__).resolve().parent
with sync_playwright() as p:
    b = p.chromium.launch(); g = b.new_page(); g.goto((H / "index.html").as_uri()); g.pdf(path=H / "SAR影像判讀訓練教材_v0.11.pdf", prefer_css_page_size=True, print_background=True, outline=True, tagged=True)
    for w in (1100, 390):
        g.set_viewport_size({"width": w, "height": 900}); print(w, "overflow", g.evaluate("document.documentElement.scrollWidth>innerWidth"), "broken", g.evaluate("[...document.images].filter(i=>!i.naturalWidth).length"), "dead", g.evaluate("[...document.querySelectorAll('a[href^=\"#\"]')].filter(a=>!document.getElementById(a.hash.slice(1))).length"))
    b.close()
