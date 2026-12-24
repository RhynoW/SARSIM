"""首次放大：python measure_zoom.py <old|new> <場景編號> <輪次> <輸出>。每輪為全新程序。"""
import ctypes,json,logging,os,sys,time
from pathlib import Path
from threading import Thread
os.environ["CPL_VSIL_NETWORK_STATS_ENABLED"]="YES"
H=Path(__file__).resolve().parent; ver,scene,run,out=sys.argv[1:5]
os.environ["ICEYE_DATA_DIR"]=str(H.parents[2]/"data")
sys.path.insert(0,str(H/"before" if ver=="old" else H.parents[1]/"iceye_web"))
import rasterio
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from app import create_app
g=ctypes.CDLL(str(next((Path(rasterio.__file__).resolve().parents[1]/"rasterio.libs").glob("gdal*.dll"))))
g.VSINetworkStatsGetAsSerializedJSON.argtypes=[ctypes.c_void_p]; g.VSINetworkStatsGetAsSerializedJSON.restype=ctypes.c_void_p
mb=lambda:sum(m.get("downloaded_bytes",0) for m in json.loads(ctypes.string_at(g.VSINetworkStatsGetAsSerializedJSON(None))).get("methods",{}).values())/1e6
logging.getLogger("werkzeug").setLevel(logging.ERROR)
s=make_server("127.0.0.1",0,create_app(),threaded=True); Thread(target=s.serve_forever,daemon=True).start()
row=dict(version=ver,scene=scene,run=int(run),utc=time.strftime("%H:%M:%S",time.gmtime()))
try:
    with sync_playwright() as p:
        b=p.chromium.launch(); c=b.new_context(viewport={"width":1400,"height":900}); q=c.new_page(); d=c.new_cdp_session(q); d.send("Network.enable")
        d.send("Network.setBlockedURLs",{"urls":["*tile.openstreetmap.org/*","*_THM.png"]})
        errs=[]; q.on("response",lambda r:errs.append(r.status) if r.status>=400 else None); q.on("pageerror",lambda e:errs.append(str(e)))
        q.goto(f"http://127.0.0.1:{s.server_port}/"); q.fill("input[name=q]",scene); q.click(f'#list button[data-id*="_{scene}_"]'); q.click("#detail button.primary")
        q.wait_for_function("()=>!!viewer?.grd&&!viewer.qlk.isLoading()",timeout=60000)
        for name,act in (("zoom","map.setZoom(viewer.grd.options.minZoom,{animate:false})"),("pan","map.panBy([430,0],{animate:false})")):
            m=mb()
            q.evaluate("a=>{window.T={};const l=viewer.grd,t0=performance.now(),n=()=>(performance.now()-t0)/1000;l.off('tileload.t');l.on('tileload',()=>{T.first??=n()});l.on('load',()=>{T.filled=n()});l.on('refined',()=>{T.refined=n()});eval(a)}",act)
            q.wait_for_function("()=>T.filled&&!viewer.grd.isLoading()&&!(viewer.grd.refining?.())",timeout=60000)
            t=q.evaluate("T"); row[name]=dict(first=round(t["first"],2),filled=round(t["filled"],2),refined=round(max(t.get("refined",0),t["filled"]),2),MB=round(mb()-m,1))
        if run=="0": q.screenshot(path=str(H/f"shot_{ver}_{scene}.png"))
        row["errors"]=errs; b.close()
except Exception as e: row["failed"]=repr(e)[:200]
open(out,"a").write(json.dumps(row)+"\n"); print(json.dumps(row),flush=True); os._exit(0)
