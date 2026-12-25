"""公開版模擬頁的實機檢查：python check_public_simulator.py <網址> [截圖]。確認沒有上傳與修改介面，並實際產生一張影像。"""
import sys, time
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch(args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader"]); g = b.new_page(viewport=dict(width=1440, height=1000)); err = []
    g.on("pageerror", lambda e: err.append(str(e))); g.on("console", lambda m: err.append(m.text) if m.type == "error" else None)
    g.goto(sys.argv[1] + "/simulator", timeout=120000); g.wait_for_function("() => document.querySelectorAll('#fleet .ship').length > 0 && !document.querySelector('#radar').disabled", timeout=120000)
    for q in ("#step1", "#made", "#build-all", "#save", "#by-ratio"): assert not g.locator(q).is_visible(), q
    text = g.inner_text("#fleet"); assert g.locator("#fleet .ship").count() == 11 and "001 型" not in text, text
    g.locator("#fleet .ship", has_text="055").locator("button").click(); g.wait_for_function("() => document.querySelector('#model-info').textContent.includes('055')", timeout=60000)
    if not g.locator("#credits ul").is_visible(): g.click("#credits summary")
    assert "CC BY" in g.inner_text("#credits"); t = time.time(); g.click("#shoot button.main"); g.wait_for_function("() => document.querySelector('#message').textContent !== '計算中…'", timeout=170000)
    assert g.inner_text("#message") == "完成", g.inner_text("#message"); g.wait_for_function("() => document.querySelector('#sar img').naturalWidth > 50"); print("成像", round(time.time() - t, 1), "秒")
    if len(sys.argv) > 2: g.screenshot(path=sys.argv[2])
    assert not err, err; print("通過"); b.close()
