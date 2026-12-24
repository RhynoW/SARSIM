"""多人負載：python load.py <人數> <秒數> <埠> <伺服器程序編號>。每位使用者開啟隨機場景、放大並平移；另有 3 人持續匯出。"""
import sys, os, time, math, random, threading, json, statistics as st
from http.client import HTTPConnection
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import psutil
H = Path(__file__).resolve().parent
sys.path.insert(0, str(H.parents[1] / "iceye_web"))
from catalog import find_data_dir, load_local
users, seconds = int(sys.argv[1]), float(sys.argv[2])
port, pid = int(sys.argv[3]), int(sys.argv[4])
S = list(load_local(find_data_dir()).values()); random.Random(7).shuffle(S)
log, lock, stop = [], threading.Lock(), time.time() + seconds
def get(kind, path):
    t = time.time()
    try:
        c = HTTPConnection("127.0.0.1", port, timeout=90); c.request("GET", path); r = c.getresponse(); body = r.read(); code = r.status; c.close()
    except Exception as e: body, code = b"", type(e).__name__
    with lock: log.append((kind, code, time.time() - t))
    return code, body
def browse(u):
    with ThreadPoolExecutor(6) as pool:
        k = u
        while time.time() < stop:
            s = S[k % len(S)]; k += users; base = f"/api/scenes/{s['id']}/image/"
            code, body = get("open", base + "GRD")
            if code != 200: continue
            i = json.loads(body); z = i["max_zoom"]; n = 2**z; lon, lat = s["lon"], s["lat"]
            x = int((lon + 180) / 360 * n); y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
            for step in range(3):
                if time.time() > stop: return
                tiles = [(x + step * 3 + a, y + b) for a in range(-2, 3) for b in range(-2, 2)]
                for q in ("?preview=1", ""):
                    list(pool.map(lambda t: get("coarse" if q else "full", f"{base}GRD/{z}/{t[0]}/{t[1]}.png{q}"), tiles))
def export(u):
    s = S[u]; d = .01
    while time.time() < stop:
        code, _ = get("export", f"/api/scenes/{s['id']}/image/GRD/export.png?bbox={s['lon']-d},{s['lat']-d},{s['lon']+d},{s['lat']+d}")
        if code != 200: time.sleep(1)
P = psutil.Process(pid); base_rss = P.memory_info().rss / 1e6; peak = [0, 0]
def watch():
    while time.time() < stop: peak[0] = max(peak[0], P.memory_info().rss / 1e6); peak[1] = max(peak[1], P.num_threads()); time.sleep(.3)
T = [threading.Thread(target=browse, args=(u,)) for u in range(users)] + [threading.Thread(target=export, args=(u,)) for u in range(3)] + [threading.Thread(target=watch)]
net = psutil.net_io_counters().bytes_recv; [t.start() for t in T]; [t.join() for t in T]
out = {"users": users, "seconds": seconds, "rss_start_MB": round(base_rss), "rss_peak_MB": round(peak[0]), "threads_peak": peak[1], "recv_Mbps": round((psutil.net_io_counters().bytes_recv - net) * 8e-6 / seconds, 1)}
for k in ("open", "coarse", "full", "export"):
    v = [x for x in log if x[0] == k]; d = sorted(x[2] for x in v if x[1] == 200); c = {}
    for x in v: c[str(x[1])] = c.get(str(x[1]), 0) + 1
    out[k] = {"codes": c} | ({"p50": round(st.median(d), 2), "p95": round(d[int(.95 * (len(d) - 1))], 2), "max": round(d[-1], 2)} if d else {})
print(json.dumps(out, ensure_ascii=False)); open(H / "results.jsonl", "a", encoding="utf-8").write(json.dumps(out) + "\n")
