"""在真實 SAR 畫面加入模型的實機檢查（需要本機模型與 GPU）：python check_compare.py <截圖資料夾> [場景ID 緯度 經度 縮放 船頭方位]"""
import os, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright
U = os.environ.get("SITE", "http://127.0.0.1:8000")      # 公開版：SITE=https://…


def main(out, scene="ICEYE_6MC5KR_20250526T033241Z_4770346_X31_SLEDF", lat="-12.0480", lon="-77.1500", zoom="17", heading="40"):
    out = Path(out); out.mkdir(parents=True, exist_ok=True); err = []
    with sync_playwright() as p:
        b = p.chromium.launch(); g = b.new_page(viewport=dict(width=1440, height=900)); g.on("console", lambda m: err.append(m.text) if m.type == "error" else None); g.on("pageerror", lambda e: err.append(str(e)))
        for _ in range(30):
            try: g.goto(f"{U}/#scene={scene}&pos={lat},{lon},{zoom}&view=1&product=GRD"); break
            except Exception: time.sleep(1)
        g.wait_for_selector("#sim-add", timeout=120000); g.wait_for_function("() => !viewer.grd.refining() && !viewer.grd.isLoading()", timeout=180000); g.screenshot(path=out / "cmp_0_scene.png")
        idle = "() => document.querySelector('#sim-panel .chips') && !document.querySelector('#sim-panel .chips').hidden && document.querySelector('#sim-panel .chips img').src && !['模擬中…', '載入模型中…'].includes(document.querySelector('#sim-panel [role=status]').textContent)"
        box = g.locator("#map").bounding_box(); x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        g.mouse.click(x, y, button="right"); g.wait_for_selector("#sim-menu button"); assert g.inner_text("#sim-menu").strip() == "加入模型"; g.screenshot(path=out / "cmp_1_menu.png")
        g.click("#sim-menu button"); g.wait_for_function("() => document.querySelectorAll('#sim-menu button').length > 3"); g.screenshot(path=out / "cmp_2_models.png"); t = time.time(); g.locator("#sim-menu button", has_text="903").click(); g.wait_for_function(idle, timeout=60000); print("第一次模擬", round(time.time() - t, 1), "秒")
        g.fill("#sim-panel .row input[type=number]", heading); g.keyboard.press("Tab"); g.wait_for_timeout(500); g.wait_for_function(idle, timeout=60000); g.wait_for_timeout(400); g.screenshot(path=out / "cmp_3_sim.png")
        src = lambda: g.get_attribute(".leaflet-sar-pane img.leaflet-image-layer", "src"); a = src(); grab = lambda k: g.locator(f".sim-grip.{k}").last.bounding_box()
        h = grab("move"); g.mouse.move(h["x"] + 13, h["y"] + 13); g.mouse.down(); g.mouse.move(h["x"] + 53, h["y"] + 43, steps=5); g.mouse.up(); g.wait_for_timeout(300); g.wait_for_function(idle, timeout=60000); assert src() != a, "拖曳後沒有重新模擬"; h2 = grab("move"); assert abs(h2["x"] - h["x"] - 40) < 3
        h = grab("turn"); c = grab("move"); g.mouse.move(h["x"] + 13, h["y"] + 13); g.mouse.down(); g.mouse.move(c["x"] + 113, c["y"] + 13, steps=6); g.mouse.up(); g.wait_for_timeout(300); g.wait_for_function(idle, timeout=60000); v = float(g.input_value("#sim-panel .row input[type=number]")); assert abs(v - 90) < 3, v
        g.screenshot(path=out / "cmp_4_moved.png"); g.click("#sim-panel >> text=真實 >> nth=0"); assert g.evaluate("() => document.querySelector('.leaflet-sar-pane img.leaflet-image-layer').style.opacity") == "0"; g.locator("#sim-panel button", has_text="模擬").click()
        with g.expect_download() as d: g.click("text=下載對照圖")
        d.value.save_as(out / "cmp_5_sheet.png")
        g.mouse.click(x - 250, y - 150, button="right"); assert "移到這裡" in g.inner_text("#sim-menu"); g.locator("#sim-menu button").first.click(); g.wait_for_function("() => document.querySelectorAll('#sim-menu button').length > 3"); g.locator("#sim-menu button", has_text="055").click(); g.wait_for_timeout(500); g.wait_for_function(idle, timeout=60000); assert g.locator("#sim-panel > select option").count() == 2 and g.locator(".leaflet-sar-pane img.leaflet-image-layer").count() == 2; g.wait_for_timeout(300); g.screenshot(path=out / "cmp_6_two.png")
        g.click("text=移除模型"); assert g.locator(".sim-grip").count() == 2; g.click("text=返回場景資料"); g.wait_for_timeout(300); assert g.locator(".sim-grip, #sim-add").count() == 0
        g.set_viewport_size(dict(width=390, height=844)); assert g.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), "手機寬度溢出"
        assert not err, err; print("通過"); b.close()


if __name__ == "__main__": main(*sys.argv[1:])
