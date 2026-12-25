"""「查看 Umbra 影像」「查看 Capella 影像」兩節與首頁、查詢的截圖：python capture_umbra.py [網址]。預設拍公開網站，畫面才與讀者看到的一致。標記方式與 capture.py 相同。"""
import re, sys
from pathlib import Path
from playwright.sync_api import sync_playwright
H = Path(__file__).resolve().parent; U = sys.argv[1] if len(sys.argv) > 1 else "https://rhynowu-iceye-open-data-viewer.hf.space"
MARK = re.search(r'MARK = """(.*?)"""', (H / "capture.py").read_text(encoding="utf-8"), re.S).group(1)
with sync_playwright() as p:
    b = p.chromium.launch(); g = b.new_context(viewport={"width": 1280, "height": 760}, device_scale_factor=2, locale="zh-TW").new_page(); g.set_default_timeout(60000)
    def shot(name, marks, clip=None): g.evaluate(MARK, marks); g.screenshot(path=H / f"img/{name}.jpg", type="jpeg", quality=86, clip=clip); g.evaluate(MARK, []); print(name, flush=True)
    def tag(js, name): g.evaluate(f"()=>{{const e={js};if(!e)throw Error('{name}');e.dataset.mk='{name}'}}"); return f"[data-mk={name}]"
    g.goto(U + "/"); g.wait_for_selector("#list img[src]"); g.wait_for_timeout(4000)
    shot("overview", [["#rail", "cb"], ["#filters", "rm"], ["#results", "rm"], ["#map", "cm"]])
    g.fill("[name=q]", "卡亞俄"); g.wait_for_timeout(3000); print(g.inner_text("#count"))
    shot("search", [["[name=q]", "rm"], ["#count", "Rm"], [tag("[...document.querySelectorAll('#list button')].find(b=>b.dataset.id.includes('_4770346_'))", "pick"), "rm"]], dict(x=0, y=0, width=700, height=400))
    g.fill("[name=q]", "umbra"); g.wait_for_function("()=>$('#count').textContent.startsWith('6 ')"); g.wait_for_timeout(3000)
    shot("umbra_list", [["[name=q]", "rm"], ["#list", "rm"]], dict(x=0, y=0, width=700, height=540))
    g.click("#list button >> nth=1"); g.wait_for_selector("#detail button.primary"); g.click("#detail button.primary"); g.wait_for_selector("#detail select"); g.set_viewport_size({"width": 1000, "height": 700})
    for k in ("#filters", "#results"):
        if g.is_visible(k + " .collapse"): g.click(k + " .collapse")
    g.evaluate("map.setView([16.8345,112.3400],15,{animate:false});void 0"); g.wait_for_timeout(2500); g.wait_for_function("()=>!base.isLoading()&&!viewer.qlk.refining()&&!viewer.grd.refining()"); g.wait_for_timeout(2000)
    shot("umbra_open", [["#detail h2", "om"], [tag("[...document.querySelectorAll('#detail p')].find(x=>x.textContent.startsWith('目前顯示'))", "now"), "om"], [".leaflet-control-attribution", "rt"]]); print(g.inner_text("#detail")[:200])
    # Capella：台灣場景清單與臺北 101
    g.set_viewport_size({"width": 1280, "height": 760}); g.goto("about:blank"); g.goto(U + "/"); g.evaluate("localStorage.clear()"); g.reload(); g.wait_for_selector("#list img[src]"); g.fill("[name=q]", "capella 台灣"); g.wait_for_function("()=>$('#count').textContent.startsWith('11 ')"); g.wait_for_timeout(3000)
    shot("capella_list", [["[name=q]", "rm"], ["#list", "rm"]], dict(x=0, y=0, width=700, height=540))
    g.set_viewport_size({"width": 1000, "height": 700}); g.goto("about:blank"); g.goto(U + "/#scene=CAPELLA_C14_SP_GEO_HH_20241129091507_20241129091550&pos=25.0325,121.5662,16&view=1&product=GRD"); g.wait_for_function("()=>typeof viewer!=='undefined'&&viewer?.grd&&!viewer.grd.isLoading()&&!viewer.grd.refining()"); g.wait_for_timeout(2500)
    for k in ("#filters", "#results"):
        if g.is_visible(k + " .collapse"): g.click(k + " .collapse")
    g.evaluate("map.setView([25.0325,121.5662],16,{animate:false});void 0"); g.wait_for_timeout(2500); g.wait_for_function("()=>!base.isLoading()&&!viewer.grd.isLoading()&&!viewer.grd.refining()"); g.wait_for_timeout(1500)
    g.evaluate("()=>[['c1',25.03384,121.5645],['c2',25.0320,121.5666]].forEach(([i,a,o])=>{const d=document.createElement('i'),q=map.latLngToContainerPoint([a,o]),m=$('#map').getBoundingClientRect();d.id=i;d.style.cssText=`position:fixed;width:30px;height:30px;left:${m.left+q.x-15}px;top:${m.top+q.y-15}px`;document.body.append(d)})")
    shot("capella_open", [["#c1", "om"], ["#c2", "Rm"], [".leaflet-control-attribution", "rt"]]); b.close()
