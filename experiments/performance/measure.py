"""一輪互動效能量測；每輪使用全新程序（冷快取），結果逐行附加到 JSONL。

冷：新程序。暖：同一服務、全新瀏覽器環境（只有伺服器快取）。重訪：瀏覽器快取。
first/full 是 Leaflet 事件；visible 是第一塊含非透明像素的圖磚完成繪製的時間。
"""
import ctypes, json, logging, os, sys, time
from pathlib import Path
from threading import Thread
os.environ["CPL_VSIL_NETWORK_STATS_ENABLED"] = "YES"
import rasterio
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
from werkzeug.serving import make_server
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "iceye_web"))
from app import create_app
scene, run, out = sys.argv[1], int(sys.argv[2]), Path(sys.argv[3])
gdal = ctypes.CDLL(str(next((Path(rasterio.__file__).resolve().parents[1] / "rasterio.libs").glob("gdal*.dll"))))
gdal.VSINetworkStatsGetAsSerializedJSON.argtypes = [ctypes.c_void_p]
gdal.VSINetworkStatsGetAsSerializedJSON.restype = ctypes.c_void_p
gdal.VSIFree.argtypes = [ctypes.c_void_p]
def downloaded():
    p = gdal.VSINetworkStatsGetAsSerializedJSON(None)
    try: return sum(m.get("downloaded_bytes", 0) for m in json.loads(ctypes.string_at(p)).get("methods", {}).values()) / 1e6
    finally: gdal.VSIFree(p)
logging.getLogger("werkzeug").setLevel(logging.ERROR)
server = make_server("127.0.0.1", 0, create_app(), threaded=True)
Thread(target=server.serve_forever, daemon=True).start()
HOOK = """() => { window.samples = [];
 const canvas = document.createElement('canvas'); canvas.width = canvas.height = 32;
 const g = canvas.getContext('2d', {willReadFrequently: true});
 L.TileLayer.addInitHook(function () { if (this.options.pane !== 'sar') return;
  const product = this._url.includes('/GRD/') ? 'GRD' : 'QLK';
  const add = (event, id) => samples.push({event, product, id, time: performance.now()});
  this.on('tileerror', () => add('error')); this.on('load', () => add('load'));
  this.on('tileload', (e) => { add('tile'); const t = e.tile, b = t.getBoundingClientRect(), m = map.getContainer().getBoundingClientRect();
   if (b.right <= m.left || b.left >= m.right || b.bottom <= m.top || b.top >= m.bottom) return;
   g.clearRect(0,0,32,32); g.drawImage(t,0,0,32,32); const d = g.getImageData(0,0,32,32).data;
   for (let i = 3; i < d.length; i += 4) if (d[i]) { requestAnimationFrame(() => requestAnimationFrame(() => add('visible'))); return; } }); }); }"""
def record(**row):
    row = dict(scene=scene, run=run, utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **row)
    with out.open("a", encoding="utf-8") as f: f.write(json.dumps(row) + "\n")
def session(browser, state):
    context = browser.new_context(viewport={"width": 1400, "height": 900}); page = context.new_page()
    cdp = context.new_cdp_session(page); cdp.send("Network.enable")
    cdp.send("Network.setBlockedURLs", {"urls": ["*tile.openstreetmap.org/*", "*_THM.png"]})
    page.goto(f"http://127.0.0.1:{server.server_port}/"); page.fill("input[name=q]", scene)
    page.click(f'#list button[data-id*="_{scene}_"]'); page.wait_for_selector("#detail button.primary"); page.evaluate(HOOK)
    def phase(name, action, product):
        before = downloaded(); start = page.evaluate("() => { samples.length = 0; return performance.now(); }")
        action(); issued = page.evaluate("performance.now()")
        layer = "viewer?.grd" if product == "GRD" else "viewer?.qlk"
        try:
            page.wait_for_function(f"p => {layer} && !{layer}.isLoading() && samples.some(s => s.product === p && (s.event === 'load'))", arg=product, timeout=75000)
            timeout = False
        except PWTimeout: timeout = True
        page.wait_for_timeout(60)
        ev = [s for s in page.evaluate("samples") if s["product"] == product]
        at = lambda k, f, zero=start: round((f(s["time"] for s in ev if s["event"] == k) - zero) / 1000, 3) if any(s["event"] == k for s in ev) else None
        record(state=state, phase=name, first=at("tile", min), visible=at("visible", min), full=at("load", max),
               settle=at("load", max, issued), tiles=sum(s["event"] == "tile" for s in ev), errors=sum(s["event"] == "error" for s in ev),
               timeout=timeout, MB=round(downloaded() - before, 3))
    phase("open", lambda: page.click("#detail button.primary"), "QLK")
    page.wait_for_function("() => !!viewer?.grd", timeout=75000)
    pan = lambda x: page.evaluate("x => { map.panBy([x, 0], {animate: false}); }", x)
    phase("zoom", lambda: page.evaluate("map.setZoom(viewer.grd.options.minZoom, {animate: false}); void 0"), "GRD")
    phase("pan1", lambda: pan(430), "GRD"); phase("pan2", lambda: pan(430), "GRD")
    def fast():
        for _ in range(6): pan(-260); page.wait_for_timeout(200)
    phase("fast_pan", fast, "GRD")
    phase("revisit", lambda: page.evaluate("() => { map.panBy([1560, 0], {animate: false}); viewer.grd.redraw(); }"), "GRD")
    context.close()
try:
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True); session(b, "cold"); session(b, "warm"); b.close()
except Exception as e:
    record(state="failed", phase="run", error=repr(e)[:300])
os._exit(0)
