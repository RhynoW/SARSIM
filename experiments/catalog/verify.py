"""逐筆比對內附場景目錄與 ICEYE 線上 STAC：python verify.py（需要網路，約一分鐘；結果寫入 results.json）"""
import hashlib, json, sys, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin
from shapely.geometry import shape
H = Path(__file__).resolve().parent; D = H.parents[1] / "data"
sys.path.insert(0, str(H.parents[1] / "iceye_web"))
from catalog import COLLECTION_URL, fetch, from_stac, load_local  # noqa: E402

local = load_local(D)


def read(url, tries=4):
    for k in range(tries):
        try: v = fetch(url); return v if isinstance(v, dict) else json.loads(v)
        except OSError:
            if k == tries - 1: raise
            time.sleep(2 ** k)



links = [urljoin(COLLECTION_URL, x["href"]) for x in read(COLLECTION_URL)["links"] if x["rel"] == "item"]
urls = {u.rsplit("/", 1)[-1].removesuffix(".json"): u for u in links}; urls = {k: u for k, u in urls.items() if k.startswith("ICEYE_")}


def check(k):
    try: raw = read(urls[k])
    except Exception as e: return k, None, f"{type(e).__name__}: {e}"
    a, b = local[k], from_stac(raw, urls[k]); bad = {}
    for f in ("id", "datetime", "satellite", "mode", "category", "polarization", "stac", "license"):
        if a[f] != b[f]: bad[f] = [a[f], b[f]]
    if a["assets"] != b["assets"]: bad["assets"] = sorted(set(a["assets"].items()) ^ set(b["assets"].items()))[:6]
    d = max(abs(a["lat"] - b["lat"]), abs(a["lon"] - b["lon"]))
    if d > 1e-5: bad["center"] = [a["lat"], a["lon"], b["lat"], b["lon"]]
    p, q = shape(a["footprint"]), shape(b["footprint"])
    if not p.equals_exact(q, 1e-6): bad["footprint"] = round(p.symmetric_difference(q).area / q.area, 6) if p.is_valid and q.is_valid else "無效幾何"
    return k, bad, None


both = sorted(set(local) & set(urls))
with ThreadPoolExecutor(8) as pool: R = list(pool.map(check, both))
out = dict(time=datetime.now(timezone.utc).isoformat(timespec="seconds"), sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(D.glob("iceye_*"))},
           local=len(local), online=len(urls), only_local=sorted(set(local) - set(urls)), only_online=sorted(set(urls) - set(local)),
           compared=sum(e is None for _, _, e in R), errors={k: e for k, _, e in R if e},
           mismatch_counts=dict(Counter(f for _, b, _ in R if b for f in b)), mismatches={k: b for k, b, _ in R if b})
(H / "results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({k: v for k, v in out.items() if k != "mismatches"}, ensure_ascii=False, indent=1)); print(json.dumps(dict(list(out["mismatches"].items())[:3]), ensure_ascii=False)[:1500])
