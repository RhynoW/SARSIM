"""操作手冊截圖：python capture.py [網址]。編號由程式標在實際按鈕上，介面改版後可重拍。"""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright
U = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"; H = Path(__file__).parent / "img"
MARK = """list=>{document.querySelectorAll('.mk').forEach(x=>x.remove());list.forEach(([q,pos],i)=>{const e=typeof q==='string'?document.querySelector(q):null;if(!e)throw Error('找不到 '+q);const r=e.getBoundingClientRect(),
 b=document.createElement('div');b.className='mk';b.style.cssText=`position:fixed;z-index:99998;pointer-events:none;border:3px solid #d6006c;border-radius:6px;left:${r.left-1}px;top:${r.top-1}px;width:${r.width+2}px;height:${r.height+2}px;box-sizing:border-box`;document.body.append(b);
 const n=document.createElement('div');n.className='mk';n.textContent=i+1;const S=34,x={l:r.left-S/2,r:r.right-S/2,c:r.left+r.width/2-S/2,o:r.left-S-4,R:r.right+4}[pos[0]],y={t:r.top-S/2,b:r.bottom-S/2,m:r.top+r.height/2-S/2,i:r.top+10,B:r.bottom+5}[pos[1]];
 n.style.cssText=`position:fixed;z-index:99999;pointer-events:none;width:${S}px;height:${S}px;border-radius:50%;background:#d6006c;color:#fff;font:700 21px/${S}px Arial;text-align:center;box-shadow:0 0 0 3px #fff;left:${Math.min(innerWidth-S-4,Math.max(4,x))}px;top:${Math.min(innerHeight-S-4,Math.max(4,y))}px`;document.body.append(n)})}"""
with sync_playwright() as p:
    CR = dict(x=180, y=0, width=820, height=560)
    b = p.chromium.launch(); g = b.new_context(viewport={"width": 1280, "height": 760}, device_scale_factor=2, locale="zh-TW").new_page(); g.set_default_timeout(40000)
    def shot(name, marks=(), clip=None):
        g.evaluate(MARK, [list(m) for m in marks]); g.screenshot(path=H / f"{name}.jpg", type="jpeg", quality=86, clip=clip); g.evaluate(MARK, []); print(name, flush=True)
    ready = "()=>!base.isLoading()&&!viewer.qlk.refining()&&!viewer.grd.refining()"
    def settle(): g.wait_for_timeout(500); g.wait_for_function(ready); g.wait_for_timeout(1800)
    def tag(js, name): g.evaluate(f"()=>{{const e={js};if(!e)throw Error('{name}');e.dataset.mk='{name}'}}"); return f"[data-mk={name}]"
    def btn(t): return tag(f"[...document.querySelectorAll('button')].find(x=>x.textContent==='{t}')", {"卷簾": "swipe", "雙視窗": "dual", "疊加": "over", "複製連結": "copy", "框選匯出": "draw"}[t])
    g.goto(U + "/"); g.wait_for_selector("#list img[src]"); g.wait_for_timeout(2500)
    shot("overview", [("#rail", "cb"), ("#filters", "rm"), ("#results", "rm"), ("#map", "cm")])
    g.fill("[name=q]", "卡亞俄"); g.wait_for_timeout(1200); print(g.inner_text("#count"), g.evaluate("[...document.querySelectorAll('#list button')].map(b=>b.dataset.id)"))
    g.fill("[name=q]", "4770346"); g.wait_for_function("()=>$('#count').textContent.startsWith('1 ')"); g.fill("[name=q]", "卡亞俄"); g.wait_for_timeout(1500)
    pick = tag("[...document.querySelectorAll('#list button')].find(b=>b.dataset.id.includes('_4770346_'))", "pick")
    shot("search", [("[name=q]", "rm"), ("#count", "Rm"), (pick, "rm")], dict(x=0, y=0, width=700, height=400))
    g.click(pick); g.wait_for_selector("#detail button.primary"); g.click("#filters .collapse"); g.set_viewport_size({"width": 1000, "height": 700}); g.wait_for_timeout(2500)
    shot("scene", [("#detail button.primary", "om")])
    g.click("#detail button.primary"); g.wait_for_selector("#detail select"); g.click("#results .collapse"); g.wait_for_timeout(400); g.evaluate("map.fitBounds(viewer.qlk.options.bounds,{animate:false});void 0"); settle(); g.evaluate("picked.remove();void 0")
    shot("opened", [("#compare", "rB"), ("#detail", "om"), (".leaflet-control-zoom", "Rm")])
    g.evaluate("map.setView([-12.0515,-77.1455],18,{animate:false});void 0"); settle()
    m = g.evaluate("()=>{const r=$('#map').getBoundingClientRect();return {x:r.left,y:r.top,width:r.width,height:r.height}}"); half = dict(x=m["x"] + m["width"] / 2 - 200, y=m["y"] + 110, width=440, height=400)
    preset = tag("[...document.querySelectorAll('#detail label')].find(x=>x.textContent.startsWith('GRD 對比')).querySelector('select')", "preset")
    lo = tag("[...document.querySelectorAll('#detail input[type=range]')][0]", "lo"); hi = tag("[...document.querySelectorAll('#detail input[type=range]')][1]", "hi")
    shot("contrast_panel", [(preset, "om"), (lo, "om"), (hi, "om")], dict(x=1000 - 370, y=0, width=370, height=370))
    for k in ("auto", "sea", "city"): g.select_option(preset, k); settle(); shot("contrast_" + k, clip=half)
    g.select_option(preset, "auto"); settle()
    g.click("#rail [data-panel=layers]"); g.check("[name=base][value=wayback]"); g.wait_for_function("()=>baseId==='wayback'"); settle(); g.wait_for_timeout(2500)
    near = tag("$('#nearest')", "near")
    shot("layers", [("#rail [data-panel=layers]", "rm"), ("#bases", "rt"), ("#nearest", "Rm")], dict(x=0, y=0, width=700, height=480))
    g.click("#layers .collapse"); g.evaluate("map.setView([-12.0505,-77.1460],16,{animate:false});void 0"); settle(); g.wait_for_timeout(1500)
    bs, bd, bo = btn("卷簾"), btn("雙視窗"), btn("疊加"); g.click(bs); settle()
    shot("swipe", [(bs, "cB"), (".swipe i", "Rm"), (tag("dates", "dates"), "rB")])
    g.click(bd); settle(); g.wait_for_timeout(3000); shot("dual", [(bd, "cB"), ("#left-name", "Rm"), ("#right-name", "Rm")])
    g.click(bo); settle(); g.select_option("#compare select", "screen"); g.wait_for_timeout(600); shot("blend_plain"); shot("blend", [("#compare select", "Rm"), (tag("$('#compare input[type=range]')", "op"), "cB")]); g.select_option("#compare select", "normal")
    g.evaluate("map.setView([-12.0515,-77.1455],18,{animate:false});void 0"); settle()
    r = g.evaluate("()=>{const r=$('#map').getBoundingClientRect();return [r.left+r.width*.42,r.top+r.height*.45]}"); g.mouse.click(*r); g.wait_for_function("()=>/DN \\d/.test($('#detail').innerText)"); g.wait_for_timeout(400)
    rd = tag("[...document.querySelectorAll('#detail p')].find(x=>/DN \\d/.test(x.textContent))", "read"); mk = tag("viewer.marker.getElement()", "dot") if False else None
    g.evaluate("()=>{const d=document.createElement('i');const q=map.latLngToContainerPoint(viewer.marker.getLatLng()),m=$('#map').getBoundingClientRect();d.id='spot';d.style.cssText=`position:fixed;width:30px;height:30px;left:${m.left+q.x-15}px;top:${m.top+q.y-15}px`;document.body.append(d)}")
    print(g.inner_text(rd)); shot("pixel", [("#spot", "Rm"), (rd, "om")], CR); g.evaluate("$('#spot').remove()")
    dr = btn("框選匯出"); g.click(dr); g.mouse.move(r[0] - 130, r[1] - 100); g.mouse.down(); g.mouse.move(r[0] + 110, r[1] + 90, steps=6); g.mouse.up(); g.wait_for_selector("text=GeoTIFF（原始 DN）"); g.wait_for_timeout(500)
    ex = tag("[...document.querySelectorAll('#detail .assets')].pop()", "ex"); g.evaluate("()=>{const d=document.createElement('i');const m=$('#map').getBoundingClientRect(),a=map.latLngToContainerPoint(viewer.box.getBounds().getNorthWest()),b=map.latLngToContainerPoint(viewer.box.getBounds().getSouthEast());d.id='spot';d.style.cssText=`position:fixed;left:${m.left+a.x}px;top:${m.top+a.y}px;width:${b.x-a.x}px;height:${b.y-a.y}px`;document.body.append(d)}")
    shot("export", [(dr, "om"), ("#spot", "rt"), (ex, "om")], dict(CR, height=CR["height"] + 70)); g.evaluate("$('#spot').remove()")
    shot("copy", [(btn("複製連結"), "Rm")], dict(x=0, y=0, width=760, height=230))
    b.close()
