"""「用自己的照片建立模型」「匯入模型檔」各節的截圖：python capture_own.py <網址> <照片> <模型檔>

公開網站沒有這些功能，須用本機版。模型清單中最新的一個須已由照片建成。只填表單，不送出，不會新增模型。"""
import re, sys
from pathlib import Path
from playwright.sync_api import sync_playwright
H = Path(__file__).resolve().parent; U, PHOTO, MODEL = sys.argv[1:4]
MARK = re.search(r'MARK = """(.*?)"""', (H / "capture.py").read_text(encoding="utf-8"), re.S).group(1)
with sync_playwright() as p:
    b = p.chromium.launch(args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader"]); g = b.new_context(viewport={"width": 1280, "height": 1250}, device_scale_factor=2, locale="zh-TW").new_page(); g.set_default_timeout(60000)
    def shot(name, marks, box=None):
        clip = None
        if box: r = g.locator(box).bounding_box(); clip = dict(x=0, y=max(0, r["y"] - 8), width=r["x"] + r["width"] + 21, height=r["height"] + 12)
        g.evaluate(MARK, marks); g.screenshot(path=H / f"img/{name}.jpg", type="jpeg", quality=86, clip=clip); g.evaluate(MARK, []); print(name, flush=True)
    def only(*k): g.evaluate("k=>{document.querySelectorAll('#steps>details').forEach(d=>d.open=k.includes(d.id));document.querySelector('#steps').scrollTop=0}", list(k)); g.wait_for_timeout(400); g.evaluate("i=>document.getElementById(i).scrollIntoView()", k[0]); g.wait_for_timeout(300)
    def label(form, name, mk): g.evaluate("([f,n,k])=>{document.querySelector(`${f} [name=${n}]`).closest('label').dataset.mk=k}", [form, name, mk]); return f"[data-mk={mk}]"
    g.goto(U + "/simulator"); g.wait_for_function("()=>!document.querySelector('#radar').disabled"); g.wait_for_timeout(1500)
    only("step1"); g.set_input_files("#upload [name=photos]", PHOTO); g.fill("#upload [name=name]", "補給艦"); g.locator("#thumbs select").first.select_option("right"); g.check("#upload [name=symmetric]"); g.fill("#upload [name=length]", "178.9"); g.select_option("#upload [name=hull]", "surface"); g.locator("#upload [name=name]").focus(); g.wait_for_timeout(500)
    shot("own_photo", [["#drop", "rm"], ["#thumbs select", "Rm"], [label("#upload", "symmetric", "even"), "rm"], ["#upload .three", "rm"], [label("#upload", "hull", "hull"), "rm"], ["#upload button.main", "rm"]], "#step1")
    only("stl"); g.set_input_files("#stl-form [name=model]", MODEL); g.fill("#stl-form [name=origin]", "作者、網址、CC BY 4.0"); g.wait_for_timeout(300)
    shot("own_import", [[label("#stl-form", "model", "file"), "rm"], ["#stl-form .three", "rm"], [label("#stl-form", "up", "up"), "rm"], [label("#stl-form", "origin", "origin"), "rm"], ["#stl-form button.main", "rm"]], "#stl")
    only("step2"); g.set_viewport_size({"width": 1280, "height": 900}); g.wait_for_timeout(1200); g.evaluate("()=>document.querySelector('#step2').scrollIntoView()"); g.wait_for_timeout(500)
    shot("own_check", [["#cuts", "rm"], ["#retry", "rm"], ["#pose .row", "rm"], ["#pose .three", "rm"], ["#save", "rm"], ["#stage", "cm"]]); b.close()
