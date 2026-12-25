"""尺寸規則與選模說明的畫面檢查：python check_sizes.py <截圖資料夾>。使用方盒替身，不需要 GPU，也不影響執行中的服務。"""
import json, sys, tempfile, threading
from pathlib import Path
from flask import Flask
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
R = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(R / "simulator"))
import test_web, web  # noqa: E402
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True); t = Path(tempfile.mkdtemp()); (t / "fake.py").write_text(test_web.FAKE.replace("{fail}", "no").replace("dict(photo=k,", "dict(photo=k,fit=.9-.05*k,stretch=[2,1.1][k%2],rank=[.8168,.8386][k%2],"), encoding="utf8")
a = Flask("t"); a.register_blueprint(web.blueprint(t / "models", [sys.executable, str(t / "fake.py")], t / "ex", t / "fleet.json")); s = make_server("127.0.0.1", 8036, a, threaded=True); threading.Thread(target=s.serve_forever, daemon=True).start(); err = []
for k in (1, 2): (t / f"{k}.png").write_bytes(test_web.photo((300, 200)).read())
with sync_playwright() as p:
    b = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]); g = b.new_page(viewport=dict(width=1440, height=900)); g.on("pageerror", lambda e: err.append(str(e))); g.goto("http://127.0.0.1:8036/simulator"); msg = lambda: g.inner_text("#message")
    def build(length):
        if not g.locator("#step1").get_attribute("open") == "": g.click("#step1 summary")
        g.set_input_files("[name=photos]", [str(t / "1.png"), str(t / "2.png")]); g.fill("[name=length]", length); g.click("#upload button.main")
    build("0.5"); g.wait_for_function("() => document.querySelector('#message').textContent.includes('請自行填入')", timeout=60000); print("太小：", msg()); assert [g.input_value(x) for x in ("#L", "#W", "#H")] == ["0.5", "", ""] and g.locator("#obj").is_hidden() and g.locator("#shoot button.main").is_disabled(); g.screenshot(path=out / "sizes_1_needs_input.png")
    g.click("#by-ratio"); assert "超出" in msg(); g.fill("#W", "0.5"); g.fill("#H", "0.5"); g.click("#save"); g.wait_for_function("() => document.querySelector('#message').textContent === '尺寸已套用'"); assert g.locator("#obj").is_visible() and "寬 0.5 m（輸入）" in g.inner_text("#model-info"); print("補填後：", g.inner_text("#model-info"))
    g.reload(); g.wait_for_function("() => document.querySelector('#L').value === '0.5'"); assert "請自行填入" not in msg()
    build("100"); g.wait_for_function("() => document.querySelector('#model-info').textContent.includes('長 100 m（輸入）、寬 20 m（推估）')", timeout=90000); g.click("#why summary"); w = g.inner_text("#why"); assert "照片 1 的平均吻合度最高" in w and "照片 2 的選擇分數較高" in w; print(w); g.locator("#why").scroll_into_view_if_needed(); g.screenshot(path=out / "sizes_2_why.png")
    assert g.evaluate("() => document.documentElement.scrollHeight <= innerHeight"), "桌面版超出視窗"; assert not err, err; print("通過"); b.close()
s.shutdown()
