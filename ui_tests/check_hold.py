"""手指長按開啟「加入模型」選單：python check_hold.py [截圖路徑]。以 Chromium 模擬 iPad（觸控、電腦版 Safari 身分）；不能取代實機測試。"""
import sys
from playwright.sync_api import sync_playwright
U = "http://127.0.0.1:8000"; UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
with sync_playwright() as p:
    b = p.chromium.launch(); c = b.new_context(viewport=dict(width=1180, height=820), has_touch=True, user_agent=UA); g = c.new_page(); err = []; g.on("pageerror", lambda e: err.append(str(e)))
    # 停用瀏覽器本身的長按右鍵事件（isTrusted），只留 Leaflet 模擬的，與 Safari 相同
    g.add_init_script("addEventListener('contextmenu', e => { if (e.isTrusted) { e.stopImmediatePropagation(); e.preventDefault(); } }, true)")
    g.goto(f"{U}/#scene=UMBRA_04_20240206T020423Z&pos=21.234188,110.438079,16&view=1&product=GRD"); g.wait_for_selector("#sim-add", timeout=60000); g.wait_for_function("() => !viewer.grd.isLoading()", timeout=60000)
    d = c.new_cdp_session(g); box = g.locator("#map").bounding_box(); x, y = box["x"] + box["width"] * .4, box["y"] + box["height"] * .5
    def touch(ms, dx=0):
        d.send("Input.dispatchTouchEvent", dict(type="touchStart", touchPoints=[dict(x=x, y=y)])); g.wait_for_timeout(100)
        for i in range(1, 6 if dx else 1): d.send("Input.dispatchTouchEvent", dict(type="touchMove", touchPoints=[dict(x=x + dx * i / 5, y=y)]))
        g.wait_for_timeout(ms); d.send("Input.dispatchTouchEvent", dict(type="touchEnd", touchPoints=[])); g.wait_for_timeout(500)
    seen = lambda: g.locator("#sim-menu").is_visible()
    touch(100); assert not seen(), "短按不應出現選單"
    touch(1000, 120); assert not seen(), "拖曳不應出現選單"
    touch(900); assert seen() and g.inner_text("#sim-menu").strip() == "加入模型", "長按後放開，選單應保留"
    g.locator("#sim-menu button").first.tap(); g.wait_for_function("() => document.querySelectorAll('#sim-menu button').length > 3"); g.locator("#sim-menu button", has_text="075").tap()
    g.wait_for_selector("#sim-panel .chips:not([hidden])", timeout=60000); g.wait_for_timeout(500)
    if len(sys.argv) > 1: g.screenshot(path=sys.argv[1])
    assert not err, err; print("通過"); b.close()
