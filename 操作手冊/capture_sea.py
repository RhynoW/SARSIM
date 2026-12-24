"""「海上目標的位置」一節的截圖：python capture_sea.py [網址]。標記方式與 capture.py 相同。"""
import re, sys
from pathlib import Path
from playwright.sync_api import sync_playwright
H = Path(__file__).resolve().parent; U = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
MARK = re.search(r'MARK = """(.*?)"""', (H / "capture.py").read_text(encoding="utf-8"), re.S).group(1)
with sync_playwright() as p:
    b = p.chromium.launch(); g = b.new_context(viewport={"width": 1000, "height": 700}, device_scale_factor=2, locale="zh-TW").new_page(); g.set_default_timeout(40000)
    g.goto(U + "/"); g.wait_for_selector("#list img[src]"); g.fill("[name=q]", "10330649"); g.wait_for_function("()=>$('#count').textContent.startsWith('1 ')"); g.click("#list button"); g.wait_for_selector("#detail button.primary"); g.click("#detail button.primary"); g.wait_for_selector("#detail select")
    for k in ("#filters", "#results"):
        if g.is_visible(k + " .collapse"): g.click(k + " .collapse")
    lat, lon = 22.23048, 114.19285
    g.evaluate(f"map.setView([{lat},{lon}-.0009],16.5,{{animate:false}});void 0"); g.wait_for_timeout(1500); g.wait_for_function("()=>!base.isLoading()&&!viewer.qlk.refining()&&!viewer.grd.refining()"); g.wait_for_timeout(1500)
    xy = g.evaluate(f"()=>{{const q=map.latLngToContainerPoint([{lat},{lon}]),m=$('#map').getBoundingClientRect();return [m.left+q.x,m.top+q.y]}}"); g.mouse.click(*xy); g.wait_for_function("()=>/海面目標/.test($('#detail .lines').textContent)"); g.wait_for_timeout(500)
    for i, at in (("s1", "viewer.marker"), ("s2", "viewer.seaMark.getLayers()[1]")):
        g.evaluate(f"()=>{{const d=document.createElement('i'),q=map.latLngToContainerPoint({at}.getLatLng()),m=$('#map').getBoundingClientRect();d.id='{i}';d.style.cssText=`position:fixed;width:30px;height:30px;left:${{m.left+q.x-15}}px;top:${{m.top+q.y-15}}px`;document.body.append(d)}}")
    print(g.inner_text("#detail .lines")); g.evaluate(MARK, [["#s1", "Rm"], ["#detail .lines", "om"], ["#s2", "om"]])
    g.screenshot(path=H / "img/sea.jpg", type="jpeg", quality=86, clip=dict(x=180, y=0, width=820, height=560)); b.close()
