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
# 完成的定義：目前視窗需要的圖磚全部解碼成功（filled），且沒有待載入或待換成精細圖的項目（refined）。
# 不依賴 load 事件：平移後若沿用現有圖磚就不會有新的 load。沿用時 new_tiles=0、reused=true、first=null。
WATCH="""a=>{const l=viewer.grd,T=window.T={asked:0},t0=performance.now(),n=()=>(performance.now()-t0)/1000;
if(window.offWatch)offWatch();const s=()=>T.asked++,f=()=>{T.first??=n()};l.on('tileloadstart',s);l.on('tileload',f);window.offWatch=()=>{l.off('tileloadstart',s);l.off('tileload',f)};
eval(a);
const need=()=>{const r=l._pxBoundsToTileRange(l._getTiledPixelBounds(map.getCenter())),k=[];for(let y=r.min.y;y<=r.max.y;y++)for(let x=r.min.x;x<=r.max.x;x++){const c=L.point(x,y);c.z=l._tileZoom;if(l._isValidTile(c))k.push(l._tileCoordsToKey(c))}return k};
const tick=()=>{const k=need(),ok=k.length&&k.every(i=>l._tiles[i]?.loaded&&l._tiles[i].el.complete&&l._tiles[i].el.naturalWidth);
if(ok){T.filled??=n();if(!l.isLoading()&&!(l.refining?.())&&k.every(i=>!l._tiles[i].el.src.includes('preview=1'))){T.visible=k.length;T.refined=n();return}}requestAnimationFrame(tick)};tick()}"""
try:
    with sync_playwright() as p:
        b=p.chromium.launch(); c=b.new_context(viewport={"width":1400,"height":900}); q=c.new_page(); d=c.new_cdp_session(q); d.send("Network.enable")
        d.send("Network.setBlockedURLs",{"urls":["*tile.openstreetmap.org/*","*_THM.png"]})
        errs=[]; q.on("response",lambda r:errs.append(r.status) if r.status>=400 else None); q.on("pageerror",lambda e:errs.append(str(e)))
        q.goto(f"http://127.0.0.1:{s.server_port}/"); q.fill("input[name=q]",scene); q.click(f'#list button[data-id*="_{scene}_"]'); q.click("#detail button.primary")
        q.wait_for_function("()=>!!viewer?.grd&&!viewer.qlk.isLoading()",timeout=60000)
        for name,act in (("zoom","map.setZoom(viewer.grd.options.minZoom,{animate:false})"),("pan","map.panBy([430,0],{animate:false})")):
            m=mb()
            q.evaluate(WATCH,act); q.wait_for_function("()=>T.refined!==undefined",timeout=60000)
            t=q.evaluate("T"); r=lambda k:None if t.get(k) is None else round(t[k],2)
            row[name]=dict(first=r("first"),filled=r("filled"),refined=r("refined"),MB=round(mb()-m,1),new_tiles=t["asked"],reused=t["asked"]==0,visible=t["visible"])
        if run=="0": q.screenshot(path=str(H/f"shot_{ver}_{scene}.png"))
        row["errors"]=errs; b.close()
except Exception as e: row["failed"]=repr(e)[:200]
open(out,"a").write(json.dumps(row)+"\n"); print(json.dumps(row),flush=True); os._exit(0)
