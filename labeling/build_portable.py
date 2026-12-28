"""產生標註工具的線上版與離線版：python build_portable.py [代號，預設 B] [--online-only | --scan]

線上版：../iceye_web/static/label/（影像由網站提供；標註存在對方瀏覽器）
離線版：dist/ICEYE標註工具_<代號>.zip（含影像，解壓縮後開啟 index.html，不需安裝或連線）
掃描練習：加上 --scan，只產生離線版 dist/ICEYE掃描練習_<代號>.zip（tasks_scan.json），不動線上版
兩版與本機工具使用相同的程式、灰階與放大上限，影像像素相同。"""
import io, json, math, re, shutil, sys, time, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import cv2, markdown, numpy as np
from make_tasks import DATA, Viewer, load_local
H = Path(__file__).resolve().parent; WEB = H.parent / "iceye_web/static"
PAD, LEVELS = .15, 6  # 每格四周多留 15%，讓跨格的船看得完整
START = {
    "online": "直接在網頁上標註。標註**只存在你這台電腦的這個瀏覽器**，不會傳到網站。",
    "offline": "把壓縮檔**全部解壓縮**，再雙擊 `index.html`，用 Chrome 或 Edge 開啟。不需安裝，也不需網路。標註**只存在你這台電腦的這個瀏覽器**；標完之前，不要移動或改名資料夾。"}
END = """## 標完之後

回到場景清單，按「下載全部標註（寄回用）」，把下載的 JSON 檔寄回給邀請你的人。中途休息前也請下載一次當備份。

換電腦或標註不見時，在場景清單輸入同一代號，按「載入備份檔」即可接續。
"""


def rules(kind):
    s = (H / "標註規則.md").read_text(encoding="utf-8")
    if kind != "local":
        s = re.sub(r"## 開啟工具\n.*?(?=## 開始前)", lambda _: f"## 開啟工具\n\n{START[kind]}\n\n", s, flags=re.S)
        s = re.sub(r"## 標完之後\n.*", lambda _: END, s, flags=re.S)
    body = markdown.markdown(s, extensions=["tables", "fenced_code", "sane_lists"])
    return f"""<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex"><title>船舶標註規則</title><style>
body{{max-width:820px;margin:auto;padding:28px 20px 60px;font:19px/1.7 "Segoe UI","Microsoft JhengHei",sans-serif;color:#14222a;background:#fff}}h1{{font-size:32px}}h2{{font-size:24px;margin-top:36px}}
table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #b9c9ce;padding:8px 12px;text-align:left}}th{{background:#eaf2f4}}code{{background:#eaf2f4;padding:1px 6px;border-radius:4px}}pre{{background:#eaf2f4;padding:12px;overflow:auto}}</style></head><body>{body}</body></html>"""


def page(kind):
    s = (H / "templates/label.html").read_text(encoding="utf-8").replace("/label/", "")
    if kind == "offline":
        s = s.replace("/static/vendor/", "").replace('<main id="home">', '<p id="broken" style="font:bold 22px sans-serif;padding:20px;color:#a40000">若一直看到這行字：請先把壓縮檔全部解壓縮，再開啟資料夾裡的 index.html。</p>\n<main id="home">')
    s = s.replace("<head>", '<head>\n<meta name="robots" content="noindex">')
    return s.replace('<script src="label.js">', '<script src="data.js"></script><script src="portable.js"></script><script src="label.js">')


def tile(lon, lat, z):
    n = 2 ** z; return (lon + 180) / 360 * n, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n


def needed(t):
    top, out = t["image"]["view"]["zoom"] - 1, set()  # 512 像素圖磚的編號比 Leaflet 層級少 1
    for w, s, e, n in (c["bounds"] for c in t["cells"]):
        a, b = (e - w) * PAD, (n - s) * PAD
        for z in range(top - LEVELS + 1, top + 1):
            (x0, y0), (x1, y1) = tile(w - a, n + b, z), tile(e + a, s - b, z)
            out |= {(z, x, y) for x in range(int(x0), int(x1) + 1) for y in range(int(y0), int(y1) + 1)}
    return sorted(out)


def write(folder, kind, who, tasks, tiles=None, tag=""):
    folder.mkdir(parents=True, exist_ok=True)
    data = dict(who=who, tasks=tasks, tiles=tiles, set=tag)
    (folder / "data.js").write_text("window.LABEL_DATA = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") + ";\n", encoding="utf-8")
    (folder / "index.html").write_text(page(kind), encoding="utf-8"); (folder / "rules.html").write_text(rules(kind), encoding="utf-8")
    for f in ("label.js", "label.css", "portable.js"): shutil.copyfile(H / "static" / f, folder / f)


def fetch(viewer, scene, t, z, x, y):
    """一張圖磚（PNG）。影像由公開資料庫即時讀取，連線偶爾中斷；重試仍失敗才停止，不留空白圖磚。"""
    v = t["image"]["view"]
    for k in range(4):
        try: return viewer.tile(scene, "GRD", z, x, y, v["low"], v["high"], calibrated=t["image"]["calibrated"], size=512)
        except (OSError, TimeoutError):
            if k == 3: raise
            time.sleep(2 * 2 ** k)


def main():
    who = next((a.upper() for a in sys.argv[1:] if not a.startswith("-")), "B")
    scan = "--scan" in sys.argv; tasks = json.loads((H / ("tasks_scan.json" if scan else "tasks.json")).read_text(encoding="utf-8"))
    (H / "static/rules.html").write_text(rules("local"), encoding="utf-8")
    if not scan: write(WEB / "label", "online", who, tasks); print("線上版完成", flush=True)
    if "--online-only" in sys.argv: return
    name = f"ICEYE{'掃描練習' if scan else '標註工具'}_{who}"; root = H / "dist" / name
    scenes, viewer = load_local(DATA), Viewer(DATA + "/iceye"); index = {}
    jobs = [(t, k) for t in tasks for k in needed(t)]

    def one(job):
        t, (z, x, y) = job; f = root / "tiles" / t["scene"] / str(z) / f"{x}_{y}.webp"
        if not f.exists():
            png = fetch(viewer, scenes[t["scene"]], t, z, x, y)
            a = cv2.imdecode(np.frombuffer(png, "uint8"), cv2.IMREAD_UNCHANGED)
            a[a[..., 3] == 0] = 0
            ok, b = cv2.imencode(".webp", a, [cv2.IMWRITE_WEBP_QUALITY, 101])  # 101：無損
            f.parent.mkdir(parents=True, exist_ok=True); tmp = f.with_suffix(".tmp"); tmp.write_bytes(b.tobytes()); tmp.replace(f)
        return t["scene"], f"{z}/{x}_{y}", f.stat().st_size
    with ThreadPoolExecutor(8) as pool:
        for n, (s, k, size) in enumerate(pool.map(one, jobs), 1):
            index.setdefault(s, []).append(k)
            if n % 400 == 0: print(f"{n}/{len(jobs)}", flush=True)
    write(root, "offline", who, tasks, index, "scan" if scan else "")
    for f in ("leaflet.js", "leaflet.css"): shutil.copyfile(WEB / "vendor" / f, root / f)
    (root / "請先讀我.txt").write_text("1. 把壓縮檔全部解壓縮。\n2. 雙擊 index.html，用 Chrome 或 Edge 開啟。\n3. 先讀 rules.html（標註規則）。\n4. 標完後，在場景清單按「下載全部標註」，把 JSON 檔寄回。\n\n影像：ICEYE Open Data，CC BY 4.0（https://creativecommons.org/licenses/by/4.0/），經灰階與投影處理。\n地圖元件：Leaflet，BSD-2-Clause，© Volodymyr Agafonkin、CloudMade。\n", encoding="utf-8-sig")
    want = {f"{s}/{k}.webp" for s, ks in index.items() for k in ks}
    zpath = H / "dist" / f"{name}.zip"
    with zipfile.ZipFile(zpath.with_suffix(".tmp"), "w", zipfile.ZIP_STORED) as z:  # 影像已壓縮
        for f in sorted(root.rglob("*")):
            r = f.relative_to(root).as_posix()
            if f.is_file() and (not r.startswith("tiles/") or r[6:] in want): z.write(f, f"{name}/{r}")
    zpath.with_suffix(".tmp").replace(zpath); print(f"離線版完成：{zpath}，{len(jobs)} 張圖磚，{zpath.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__": main()
