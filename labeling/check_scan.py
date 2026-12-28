"""掃描練習離線版檢查：python check_scan.py <解壓縮後的 index.html>"""
import json, sys, tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright
import import_labels
H = Path(__file__).resolve().parent; url = Path(sys.argv[1]).resolve().as_uri(); bad = []; tmp = Path(tempfile.mkdtemp())


def ok(name, cond, note=""): print("通過" if cond else "失敗", name, note, flush=True); cond or bad.append(name)


with sync_playwright() as pw:
    b = pw.chromium.launch(); c = b.new_context(viewport={"width": 1366, "height": 768}, accept_downloads=True); p = c.new_page(); errors, calls = [], []
    p.on("pageerror", lambda e: errors.append(str(e))); p.on("request", lambda r: calls.append(r.url)); p.goto(url); p.click("#who button"); p.wait_for_selector("#tasks button"); ok("2 景", p.locator("#tasks button").count() == 2)
    ready = lambda: p.wait_for_function("()=>!document.getElementById('work').hidden && tiles && !tiles.isLoading()", timeout=60000)
    for k in (0, 1):
        p.locator("#tasks button").nth(k).click(); ready(); ok(f"第 {k + 1} 景提示只點中心", "中心" in p.inner_text("#hint"))
        for cell in range(10):  # 每格都要有影像，不能是空白圖磚
            p.evaluate(f"()=>go({cell})"); ready(); n = p.evaluate("()=>{const t=[...document.querySelectorAll('.leaflet-tile')];return t.filter(i=>i.complete&&i.naturalWidth===512).length}"); n or ok(f"第 {k + 1} 景第 {cell + 1} 格有影像", False)
        m = p.locator("#map").bounding_box(); p.mouse.click(m["x"] + 400, m["y"] + 300); p.keyboard.press("n"); p.wait_for_function("()=>document.getElementById('saved').textContent==='已儲存'"); p.click("#back"); p.wait_for_selector("#tasks button")
    with p.expect_download() as d: p.click("#send")
    f = tmp / "a.json"; d.value.save_as(f); j = json.loads(f.read_text(encoding="utf-8")); ok("下載內容為中心點", all(len(s["boxes"]) == 1 and s["boxes"][0]["point"] and s["boxes"][0]["length_m"] is None for s in j["scenes"]) and len(j["scenes"]) == 2, d.value.suggested_filename)
    import_labels.load(f, tasks=H / "tasks_scan.json", store=tmp / "s"); ok("可匯入", len(list((tmp / "s").rglob("*.json"))) == 2)
    with c.expect_page() as g: p.click("#rules")
    ok("規則含掃描說明", "只標中心" in g.value.inner_text("body")); ok("完全不連網", not [u for u in calls if not u.startswith(("file:", "data:", "blob:"))]); ok("沒有程式錯誤", not errors, str(errors[:2])); b.close()
print("全部通過" if not bad else bad); sys.exit(bool(bad))
