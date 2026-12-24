"""標註工具的瀏覽器檢查：python check_ui.py http://127.0.0.1:8011 [截圖資料夾]。請用專供測試的標註資料夾，不要對正式標註執行。"""
import sys, time
from playwright.sync_api import sync_playwright
U = sys.argv[1]; OUT = sys.argv[2] if len(sys.argv) > 2 else None; bad = []; n = 0
WHO = f"T{int(time.time())}"


def ok(name, cond, note=""):
    global n; n += 1; print("通過" if cond else "失敗", name, note, flush=True); cond or bad.append(name)


with sync_playwright() as pw:
    b = pw.chromium.launch(); c = b.new_context(viewport={"width": 1366, "height": 768}); p = c.new_page(); errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    ready = lambda q=p: q.wait_for_function("()=>!document.getElementById('work').hidden && tiles && !tiles.isLoading()", timeout=90000)
    saved = lambda q=p: q.wait_for_function("()=>document.getElementById('saved').textContent==='已儲存'", timeout=15000)
    shot = lambda k, q=p: OUT and q.screenshot(path=f"{OUT}/label_{k}.png")
    def login(q=p, who=WHO): q.goto(U + "/label"); q.fill("#name", who); q.click("#who button"); q.wait_for_selector("#tasks button")
    def at(dx, dy, q=p):  # 以公尺指定離格子中心的位置，換成畫面座標
        x, y = q.evaluate("([dx,dy])=>{const o=area(task.cells[at]).getCenter(),q=map.latLngToContainerPoint(plane(o).from([dx,dy])),r=map.getContainer().getBoundingClientRect();return [q.x+r.x,q.y+r.y]}", [dx, dy]); return x, y
    def draw(a, e, w, q=p):
        for i, z in enumerate((a, e, w)): q.mouse.move(*at(*z, q)); q.mouse.click(*at(*z, q))

    login(); shot("home"); ok("清單有 5 景", p.locator("#tasks button").count() == 5)
    p.locator("#tasks button").nth(0).click(); ready(); time.sleep(.5); shot("cell")
    ok("整格在畫面內", p.evaluate("()=>map.getBounds().contains(area(task.cells[at]))"))
    ok("影像有內容", p.evaluate("()=>{const t=[...document.querySelectorAll('.leaflet-tile-loaded')];return t.length>0&&t.every(i=>i.naturalWidth===512)}"))

    draw((-100, 0), (100, 0), (0, 20)); saved(); d = p.evaluate("()=>doc.boxes[0]")
    ok("框長寬正確", abs(d["length_m"] - 200) < 4 and abs(d["width_m"] - 40) < 4, f"{d['length_m']}×{d['width_m']}")
    e = p.evaluate("()=>{const o=area(task.cells[at]).getCenter(),P=plane(o);return doc.boxes[0].corners.map(q=>P.to(L.latLng(q[1],q[0])))}")
    want = [(-100, 20), (100, 20), (100, -20), (-100, -20)]; ok("框角位置正確", all(abs(x - u) < 3 and abs(y - v) < 3 for (x, y), (u, v) in zip(e, want)), str([[round(v) for v in q] for q in e]))
    shot("box")
    p.keyboard.press("u"); ok("改為不確定", not p.evaluate("()=>doc.boxes[0].sure"))
    p.keyboard.press("Control+z"); ok("復原不確定", p.evaluate("()=>doc.boxes[0].sure"))
    p.mouse.click(*at(0, 20)); ok("點框邊可選取", p.is_visible("#picked"))
    p.keyboard.press("Delete"); ok("刪除", p.evaluate("()=>doc.boxes.length") == 0)
    p.keyboard.press("Control+z"); ok("刪除可復原", p.evaluate("()=>doc.boxes.length") == 1)
    p.keyboard.press("3"); draw((-300, -300), (-100, -300), (-200, -200)); ok("不評分區", p.evaluate("()=>doc.boxes[1].kind") == "ignore")
    p.keyboard.press("1"); p.mouse.click(*at(200, 200)); p.mouse.click(*at(200, 200)); p.keyboard.press("n")
    ok("畫到一半不能標完", not p.evaluate("()=>doc.cells[task.cells[0].id]?.done"), p.inner_text("#hint"))
    p.keyboard.press("Escape"); ok("取消後不留框", p.evaluate("()=>doc.boxes.length===2&&drawing.length===0"))
    p.keyboard.press("n"); saved(); ok("標完並換到下一格", p.evaluate("()=>doc.cells[task.cells[0].id].done && at===1"))
    ready(); held = []; p.route("**/image/GRD/*/*/*.png*", lambda r: held.append(r))  # 扣住影像回應
    p.evaluate("()=>tiles.redraw()"); p.keyboard.press("n"); ok("影像未載入時不能標完", p.evaluate("()=>at===1&&!doc.cells[task.cells[1].id]?.done"), p.inner_text("#hint"))
    p.wait_for_timeout(300); [r.continue_() for r in held[:]]; p.unroute("**/image/GRD/*/*/*.png*"); ready(); p.evaluate("()=>dispatchEvent(new KeyboardEvent('keydown',{key:'n',repeat:true}))"); ok("按住 N 不會連跳", p.evaluate("()=>at") == 1)
    p.select_option("#tone", "sea"); time.sleep(.3); ready(); shot("sea"); ok("明暗切換有送出參數", "low=" in p.evaluate("()=>document.querySelector('.leaflet-tile').src"))

    p.reload(); login(); ok("清單顯示進度", "1 / 20" in p.locator("#tasks button").nth(0).inner_text())
    p.locator("#tasks button").nth(0).click(); ready(); ok("重開後接續", p.evaluate("()=>at===1&&doc.boxes.length===2"))
    q = c.new_page(); login(q); q.locator("#tasks button").nth(0).click(); ready(q)  # 同一人開兩個分頁
    draw((200, 200), (300, 200), (250, 215)); saved(); draw((-200, 200), (-100, 200), (-150, 215), q)
    q.wait_for_function("()=>document.getElementById('saved').className==='bad'"); ok("舊分頁不會蓋掉新標註", "另一個視窗" in q.inner_text("#saved")); q.close(run_before_unload=False)

    c.set_offline(True); draw((0, -200), (100, -200), (50, -185)); p.wait_for_function("()=>document.getElementById('saved').textContent.startsWith('尚未儲存')"); shot("offline")
    with p.expect_download() as dl: p.click("#export")
    ok("斷線仍可下載備份", dl.value.suggested_filename.startswith(WHO)); c.set_offline(False); saved(); ok("恢復後自動儲存", True)
    count = p.evaluate("()=>doc.boxes.length")
    p.evaluate("()=>go(19)"); ready(); p.click("#back"); p.wait_for_selector("#tasks button"); p.locator("#tasks button").nth(1).click(); ready(); time.sleep(.5); shot("small")
    ok("換到格數較少的場景", p.evaluate("()=>task.cells.length===5&&at===0&&Object.keys(doc.cells).every(k=>task.cells.some(c=>c.id===k))"))
    secs = p.evaluate("async(s)=>{const d=(await(await fetch('/api/label/'+who+'/'+(await(await fetch('/api/label/'+who+'/tasks')).json())[0].scene)).json()).saved;return [d.boxes.length,Object.values(d.cells).reduce((a,c)=>a+c.seconds,0)]}")
    ok("前一場景完整保存", secs[0] == count, f"{secs[0]} 框，計時 {secs[1]:.0f} 秒")
    p.click("#back"); p.wait_for_selector("#tasks button"); p.locator("#tasks button").nth(2).click(); ready(); time.sleep(.5); shot("stripmap")
    p.set_viewport_size({"width": 900, "height": 620}); p.evaluate("()=>{map.invalidateSize();fit()}"); ready(); shot("narrow")
    ok("小視窗按鈕可用", p.evaluate("()=>{const r=document.getElementById('done').getBoundingClientRect();return r.bottom<=innerHeight&&r.right<=innerWidth}") and p.evaluate("()=>document.documentElement.scrollWidth<=innerWidth"))
    with c.expect_page() as v: p.click("#viewer")
    v.value.wait_for_selector(".leaflet-container"); ok("可在瀏覽器中比對", True)
    login(p, "OTHER" + WHO[-6:]); ok("另一人看不到這些標註", "0 / 20" in p.locator("#tasks button").nth(0).inner_text())
    ok("沒有程式錯誤", not errors, str(errors[:2])); b.close()
print(f"{n - len(bad)}/{n} 通過", bad); sys.exit(bool(bad))
