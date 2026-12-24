"""幾位審查者先後開啟同一個分享連結：python measure.py <輪數> [場景] [伺服器日誌]。每輪使用全新的磁碟快取；每位使用者是全新的瀏覽器設定檔。"""
import atexit, json, os, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from statistics import median
from playwright.sync_api import TimeoutError as Slow, sync_playwright
H = Path(__file__).resolve().parent; PORT = 8021; U = f"http://127.0.0.1:{PORT}"
LINKS = {"stripmap": "ICEYE_MJG4B5_20260923T070620Z_10552272_X31_SM&pos=-12.1548,49.2204,16", "scan": "ICEYE_KXSZ6T_20260925T090330Z_10574230_X80_SC&pos=-1.5081,29.2777,14"}
LOG = open(sys.argv[3], "a", encoding="utf-8") if len(sys.argv) > 3 else subprocess.DEVNULL
def server(folder):
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", PORT)) == 0: sys.exit(f"連接埠 {PORT} 已被占用，量測會打到別的伺服器")
    p = subprocess.Popen([sys.executable, "-X", "utf8", str(H.parents[1] / "iceye_web/app.py"), "--port", str(PORT)], env={**os.environ, "ICEYE_TILE_CACHE_DIR": folder}, stdout=LOG, stderr=LOG)
    atexit.register(p.kill)
    for _ in range(100):
        try: urllib.request.urlopen(U + "/api/cache", timeout=1); return p
        except OSError: time.sleep(.1)
    sys.exit("伺服器沒有啟動")
def rendered(): return json.load(urllib.request.urlopen(U + "/api/cache"))["rendered"]
def visit(b, link):
    c = b.new_context(viewport={"width": 1400, "height": 900}); g = c.new_page(); g.set_default_timeout(60000)
    d = c.new_cdp_session(g); d.send("Network.enable"); d.send("Network.setBlockedURLs", {"urls": ["*arcgis*", "*openstreetmap*", "*eox*"]})
    t = time.time(); g.goto(f"{U}/#scene={link}&view=1"); g.wait_for_function("()=>viewer?.state&&Object.values(viewer.grd._tiles).filter(t=>t.current&&t.loaded).length>3"); a = time.time() - t
    try: g.wait_for_function("()=>!viewer.grd.refining()&&Object.values(viewer.grd._tiles).every(t=>t.loaded&&!t.el.src.includes('preview=1'))")
    except Slow:
        print('逾時', time.strftime('%X'), g.evaluate("()=>{const v=viewer.grd,t=Object.values(v._tiles);return {previews:v._previews.size,queue:v._queue.length,active:[...v._active.values()].map(i=>i.src),retries:v._retries.size,coarse:t.filter(x=>x.el.src.includes('preview=1')).length,notLoaded:t.filter(x=>!x.loaded).length,total:t.length,status:document.querySelector('#detail').innerText.slice(0,300)}}"), flush=True); c.close(); return None
    r = [round(a, 2), round(time.time() - t, 2)]
    c.close(); return r
rows = []
with sync_playwright() as p:
    b = p.chromium.launch()
    for run in range(int(sys.argv[1])):
        for name, link in [x for x in LINKS.items() if len(sys.argv) < 3 or sys.argv[2] in ("all", x[0])]:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                s = server(folder); first = visit(b, link); one = rendered(); second = visit(b, link); two = rendered(); s.terminate(); s.wait()
                s = server(folder); restart = visit(b, link); three = rendered(); s.terminate(); s.wait()
            rows.append(dict(run=run, scene=name, first=first, second=second, after_restart=restart, rendered=[one, two - one, three])); print(rows[-1], flush=True)
            assert one > 0, "第一位沒有觸發算圖，快取不是空的"
    b.close()
(H / "results.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
for name in LINKS:
    for k in ("first", "second", "after_restart"): print(name, k, "filled/full median", *[median(v) if v else None for i in (0, 1) for v in [[r[k][i] for r in rows if r["scene"] == name and r[k]]]], "逾時", sum(r["scene"] == name and not r[k] for r in rows))
