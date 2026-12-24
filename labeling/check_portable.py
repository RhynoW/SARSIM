"""線上版與離線版檢查：python check_portable.py <本機工具網址> <線上版 index.html 網址> [離線版 index.html 路徑]"""
import io, json, sys, tempfile
from pathlib import Path
import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright
LOCAL, ONLINE = sys.argv[1:3]; OFF = Path(sys.argv[3]).resolve().as_uri() if len(sys.argv) > 3 else None
bad = []; n = 0; views = {}; tmp = Path(tempfile.mkdtemp())


def ok(name, cond, note=""):
    global n; n += 1; print("通過" if cond else "失敗", name, note, flush=True); cond or bad.append(name)


def views_of(p):  # 取幾格、三種明暗的地圖畫面
    out = {}
    for scene, cell in ((0, 3), (1, 1), (2, 7), (4, 5)):
        p.locator("#tasks button").nth(scene).click(); ready(p); p.evaluate(f"()=>go({cell})"); ready(p)
        for tone in ("auto", "sea", "bright") if scene == 1 else ("auto",):
            p.select_option("#tone", tone); p.wait_for_timeout(250); p.mouse.move(1300, 760)
            out[scene, tone] = np.asarray(Image.open(io.BytesIO(p.locator("#map").screenshot())).convert("L")).astype(int)
        p.click("#back"); p.wait_for_selector("#tasks button")
    return out


ready = lambda p: p.wait_for_function("()=>!document.getElementById('work').hidden && tiles && !tiles.isLoading()", timeout=100000)
login = lambda p, u, who=None: (p.goto(u), who and p.fill("#name", who), p.click("#who button"), p.wait_for_selector("#tasks button"))


def portable(b, name, url):
    c = b.new_context(viewport={"width": 1366, "height": 768}, accept_downloads=True); p = c.new_page(); errors, calls = [], []
    p.on("pageerror", lambda e: errors.append(str(e))); p.on("request", lambda r: calls.append((r.method, r.url)))
    p.goto(url); ok(name + "：代號預設為 B", p.input_value("#name") == "B"); login(p, url)
    ok(name + "：5 景", p.locator("#tasks button").count() == 5); ok(name + "：未標時不能下載", p.is_disabled("#send"))
    p.locator("#tasks button").nth(1).click(); ready(p)
    ok(name + "：影像都有載入", p.evaluate("()=>{const t=[...document.querySelectorAll('.leaflet-tile')];return t.length>0&&t.every(i=>i.complete&&i.naturalWidth>0)&&t.some(i=>i.naturalWidth===512)}"), p.inner_text("#hint"))
    box = p.locator("#map").bounding_box(); x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    for dx, dy in ((-50, 0), (50, 0), (0, 12)): p.mouse.move(x + dx, y + dy); p.mouse.click(x + dx, y + dy)
    p.keyboard.press("n"); p.wait_for_function("()=>document.getElementById('saved').textContent==='已儲存'")
    p.click("#back"); p.wait_for_selector("#tasks button"); ok(name + "：提醒尚未下載", "尚未下載" in p.inner_text("#sent"))
    with p.expect_download() as d: p.click("#send")
    f = tmp / f"{name}.json"; d.value.save_as(f); j = json.loads(f.read_text(encoding="utf-8"))
    ok(name + "：下載內容正確", j["who"] == "B" and len(j["scenes"]) == 1 and len(j["scenes"][0]["boxes"]) == 1 and "已下載" in p.inner_text("#sent"), d.value.suggested_filename)
    login(p, url); ok(name + "：重開後標註還在", "1 / 5" in p.locator("#tasks button").nth(1).inner_text())
    import import_labels, contextlib
    with contextlib.redirect_stdout(io.StringIO()) as o: import_labels.load(f, store=tmp / name)
    ok(name + "：可匯入本機", "已匯入，1/5 格，1 艘" in o.getvalue(), o.getvalue().strip())
    q = b.new_context(); r = q.new_page(); login(r, url); r.set_input_files("#file", f); r.wait_for_function("()=>document.getElementById('home-note').textContent.includes('已載入 1')")
    ok(name + "：另一台電腦可載入備份", "1 / 5" in r.locator("#tasks button").nth(1).inner_text())
    login(r, url, "C"); r.set_input_files("#file", f); r.wait_for_function("()=>document.getElementById('home-note').textContent.includes('無法載入')"); ok(name + "：拒絕別人的備份", True); q.close()
    with c.expect_page() as g: p.click("#rules")
    ok(name + "：規則可開啟", "什麼算一艘船" in g.value.inner_text("body") and "寄回" in g.value.inner_text("body") and "agreement.py" not in g.value.inner_text("body"))
    if name == "離線版":
        p.locator("#tasks button").nth(0).click(); ready(p); ok("離線版：不顯示網站連結", not p.is_visible("#viewer")); ok("離線版：完全不連網", not [u for _, u in calls if not u.startswith(("file:", "data:", "blob:"))]); ok("離線版：解壓縮提示已消失", p.locator("#broken").count() == 0); p.click("#back"); p.wait_for_selector("#tasks button")
    else: ok("線上版：不寫入網站", all(m == "GET" for m, _ in calls))
    login(p, url, "V"); views[name] = views_of(p); ok(name + "：沒有程式錯誤", not errors, str(errors[:2])); c.close()


with sync_playwright() as pw:
    b = pw.chromium.launch(); p = b.new_page(viewport={"width": 1366, "height": 768}); login(p, LOCAL + "/label", "V"); base = views_of(p)
    for k, u in (("線上版", ONLINE), ("離線版", OFF)):
        if u: portable(b, k, u); d = {q: int(np.abs(base[q] - v).max()) for q, v in views[k].items()}; ok(k + "：畫面與本機工具相同", max(d.values()) <= 1, f"最大灰階差 {max(d.values())}")
    a = base[1, "auto"]; ok("三種明暗確實不同", all(np.abs(a - base[1, t]).mean() > 3 for t in ("sea", "bright")))
    b.close()
print(f"{n - len(bad)}/{n} 通過", bad); sys.exit(bool(bad))
