"""匯入 STL 的實機檢查（本機版，會新增一個模型）：python check_import_stl.py <模型.stl> <艦級代號> [截圖資料夾]"""
import sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    b = p.chromium.launch(args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader"]); g = b.new_page(viewport=dict(width=1440, height=1100)); err = []; out = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    g.on("pageerror", lambda e: err.append(str(e))); g.on("console", lambda m: err.append(m.text) if m.type == "error" else None)
    g.goto("http://127.0.0.1:8000/simulator"); g.wait_for_function("() => document.querySelectorAll('#stl-form [name=class] option').length > 1 && !document.querySelector('#radar').disabled", timeout=60000)
    g.click("#stl > summary"); g.set_input_files("#stl-form [name=model]", sys.argv[1]); g.select_option("#stl-form [name=class]", sys.argv[2]); assert g.input_value("#stl-form [name=length]") and g.is_visible("#stl-class")
    if out: g.locator("#stl").screenshot(path=out / "stl_form.png")
    t = time.time(); g.click("#stl-form button"); g.wait_for_function("() => document.querySelector('#message').textContent.startsWith('開始整理') || document.querySelector('#message').className", timeout=60000); assert not g.get_attribute("#message", "class"), g.inner_text("#message")
    g.wait_for_function("() => document.querySelector('#message').textContent.startsWith('完成') || document.querySelector('#message').className", timeout=300000); print(g.inner_text("#message"), round(time.time() - t, 1), "秒"); assert not g.get_attribute("#message", "class")
    print(g.inner_text("#model-info")); print(g.inner_text("#cut-note")); assert "檔匯入" in g.inner_text("#note") and "STL" in g.locator("#fleet .ship", has_text="採用匯入").first.inner_text(); g.wait_for_function("() => document.querySelector('#sar img').naturalWidth > 50")
    if out: g.wait_for_timeout(800); g.screenshot(path=out / "stl_done.png")
    g.set_viewport_size(dict(width=390, height=844)); assert g.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), "手機寬度溢出"
    assert not err, err; print("通過"); b.close()
