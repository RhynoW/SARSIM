"""「加入模型」「SAR 成像模擬」兩節的截圖：python capture_sim.py [網址]。預設拍公開網站。標記方式與 capture.py 相同。"""
import re, sys
from pathlib import Path
from playwright.sync_api import sync_playwright
H = Path(__file__).resolve().parent; U = sys.argv[1] if len(sys.argv) > 1 else "https://rhynowu-iceye-open-data-viewer.hf.space"
MARK = re.search(r'MARK = """(.*?)"""', (H / "capture.py").read_text(encoding="utf-8"), re.S).group(1)
with sync_playwright() as p:
    b = p.chromium.launch(args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader"]); g = b.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=2, locale="zh-TW").new_page(); g.set_default_timeout(120000)
    def shot(name, marks, clip=None): g.evaluate(MARK, marks); g.screenshot(path=H / f"img/{name}.jpg", type="jpeg", quality=86, clip=clip); g.evaluate(MARK, []); print(name, flush=True)
    def tag(js, name): g.evaluate(f"()=>{{const e={js};if(!e)throw Error('{name}');e.dataset.mk='{name}'}}"); return f"[data-mk={name}]"
    idle = "()=>{const c=document.querySelector('#sim-panel .chips');return c&&!c.hidden&&c.querySelector('img').src&&!document.querySelector('#sim-panel').innerText.includes('中…')}"
    # 加入模型：卡亞俄港外的海面
    LAT, LON, Z = -12.0462, -77.1555, 17
    g.goto(U + f"/#scene=ICEYE_6MC5KR_20250526T033241Z_4770346_X31_SLEDF&pos={LAT},{LON},{Z}&view=1&product=GRD"); g.wait_for_selector("#sim-add"); g.wait_for_function("()=>viewer?.grd&&!viewer.grd.isLoading()&&!viewer.grd.refining()"); g.wait_for_timeout(2000)
    for k in ("#filters", "#results"):
        if g.is_visible(k + " .collapse"): g.click(k + " .collapse")
    g.evaluate(f"map.setView([{LAT},{LON}],{Z},{{animate:false}});void 0"); g.wait_for_timeout(2500); g.wait_for_function("()=>!viewer.grd.isLoading()&&!viewer.grd.refining()"); g.wait_for_timeout(1500)
    m = g.locator("#map").bounding_box(); x, y = m["x"] + m["width"] * .32, m["y"] + m["height"] * .28
    g.mouse.click(x, y, button="right"); g.wait_for_selector("#sim-menu button"); g.click("#sim-menu button"); g.wait_for_function("()=>document.querySelectorAll('#sim-menu button').length>3"); g.wait_for_timeout(500)
    shot("place_menu", [["#sim-add", "Rm"], ["#sim-menu", "rm"]], dict(x=0, y=0, width=1280, height=760))
    g.locator("#sim-menu button", has_text="903").click(); g.wait_for_function(idle); g.fill("#sim-panel .row input[type=number]", "60"); g.keyboard.press("Tab"); g.wait_for_timeout(800); g.wait_for_function(idle); g.wait_for_timeout(1500)
    shot("place_model", [[".sim-grip.move", "cB"], [".sim-grip.turn", "Rm"], [tag("[...document.querySelectorAll('#sim-panel button')].find(b=>b.textContent==='真實').parentElement", "view"), "om"], ["#sim-panel .chips", "om"]])
    # 模擬頁
    g.set_viewport_size({"width": 1280, "height": 1130}); g.goto(U + "/simulator"); g.wait_for_function("()=>document.querySelectorAll('#fleet .ship').length>0&&!document.querySelector('#radar').disabled")
    g.locator("#fleet .ship", has_text="920").locator("button").click(); g.wait_for_function("()=>document.querySelector('#model-info').textContent.includes('920')"); g.wait_for_timeout(1500)
    if g.evaluate("()=>document.querySelector('#step2').open"): g.click("#step2 > summary")
    g.click("#shoot button.main"); g.wait_for_function("()=>document.querySelector('#message').textContent==='完成'"); g.wait_for_timeout(1500)
    g.evaluate("()=>{document.querySelector('#fleet').style.maxHeight='210px';document.querySelector('#steps').scrollTop=0}"); g.wait_for_timeout(500)
    g.evaluate("()=>document.querySelector('#shoot button.main').scrollIntoView({block:'end'})"); g.wait_for_timeout(500)
    shot("sim_page", [["#fleet", "rm"], ["#radar", "rm"], ["#shoot button.main", "rm"], ["#sar", "cm"], ["#files", "Rm"]]); b.close()
