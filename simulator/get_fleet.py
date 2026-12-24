"""艦艇庫照片：
  python get_fleet.py              下載 fleet.json 選定的照片到 examples/<艦級>/
  python get_fleet.py search 055 [關鍵字]   在 Wikimedia Commons 搜尋更多授權照片，去背後依可用程度排序，輸出總覽圖供人工挑選
只使用授權明確的照片，並保留作者、授權與來源頁。查詢之間會停頓，遇到限流會依對方指示等候。"""
import hashlib, io, json, re, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path
from PIL import Image, ImageDraw
H = Path(__file__).resolve().parent; API = "https://commons.wikimedia.org/w/api.php?"
FREE = re.compile(r"^(CC0|CC BY(-SA)? [\d.]+|Public domain|PDM|OGL|Attribution)", re.I)


def fleet(): return json.loads((H / "fleet.json").read_text(encoding="utf8"))


def get(url, tries=5):
    for k in range(tries):
        time.sleep(2)
        try: return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ship-photo-research/0.1 (python-urllib)"}), timeout=60).read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or k == tries - 1: raise
            time.sleep(min(int(e.headers.get("Retry-After") or 20), 90))


def info(**k):
    """Commons 檔案的網址、尺寸、作者與授權。"""
    q = dict(action="query", prop="imageinfo", iiprop="url|size|extmetadata", iiurlwidth=1280, iiextmetadatafilter="LicenseShortName|LicenseUrl|Artist|DateTimeOriginal", format="json", formatversion=2, **k); out = []
    for n in range(8):                                        # 忙碌時會回傳 200 加錯誤內容，不可當成「沒有結果」
        r = json.loads(get(API + urllib.parse.urlencode(q)))
        if "error" not in r: break
        time.sleep(15)
    else: raise RuntimeError("Wikimedia Commons 查詢失敗：" + r["error"].get("code", ""))
    for p in r.get("query", {}).get("pages", []):
        if "imageinfo" not in p: continue
        i = p["imageinfo"][0]; g = lambda n: re.sub("<[^>]+>", "", i["extmetadata"].get(n, {}).get("value") or "").strip(); out.append(dict(file=p["title"].split(":", 1)[1], size=(i["width"], i["height"]), url=i["thumburl"] if i["width"] > 1280 else i["url"], page=i["descriptionurl"], license=g("LicenseShortName"), license_url=g("LicenseUrl"), author=g("Artist")[:80], date=g("DateTimeOriginal")[:20]))
    return out


def erase(im, polygons):
    """塗除與目標相連、去背分不開的物體（例如船廠吊車）。座標為 0–1 的相對位置。"""
    if not polygons: return im
    import cv2, numpy as np
    a = np.asarray(im)[..., ::-1].copy(); h, w = a.shape[:2]; m = np.zeros((h, w), "uint8")
    for q in polygons: cv2.fillPoly(m, [np.round(np.array(q) * [w, h]).astype("int32")], 255)
    return Image.fromarray(cv2.inpaint(a, m, 5, cv2.INPAINT_TELEA)[..., ::-1])


def fetch():
    for c in fleet()["classes"]:
        d = H / "examples" / c["id"]
        if not c["photos"]: continue
        d.mkdir(parents=True, exist_ok=True); log = d / "photos.json"; had = json.loads(log.read_text(encoding="utf8")) if log.exists() else []; want = [[p["file"], p.get("erase")] for p in c["photos"]]
        need = [p for k, p in enumerate(c["photos"]) if not (d / f"{k + 1}.png").exists() or had[k:k + 1] != [want[k]]]
        if need:
            found = {f["file"]: f for f in info(titles="|".join("File:" + p["file"] for p in need))}
            for k, p in enumerate(c["photos"], 1):
                if p not in need: continue
                f = found.get(p["file"])
                if not f or not FREE.match(f["license"]): print("略過（找不到或授權已變更）", p["file"]); (d / f"{k}.png").unlink(missing_ok=True); continue
                im = Image.open(io.BytesIO(get(f["url"]))).convert("RGB"); im.info = {}; erase(im, p.get("erase")).save(d / f"{k}.png")
        for q in d.glob("[1-9].png"):
            if int(q.stem) > len(want): q.unlink()
        log.write_text(json.dumps(want, ensure_ascii=False), encoding="utf8"); print(c["id"], len(list(d.glob("[1-9].png"))), "張", flush=True)


def search(ident, words):
    """依去背結果排序：目標完整（不碰到畫面邊緣）、單一、佔的像素多。角度與真偽仍須人工確認：曾找到電腦繪圖與比例模型。"""
    import numpy as np
    sys.path.insert(0, str(H / "external/triposplat")); import triposplat as T
    from build_model import WEIGHTS, cutout
    from torch import cuda
    c = next(c for c in fleet()["classes"] if c["id"] == ident); words = words or c["name"].split("（")[0]; have = {p["file"] for p in c["photos"]}
    L = [f for f in info(generator="search", gsrsearch=words + " filetype:bitmap", gsrnamespace=6, gsrlimit=30) if FREE.match(f["license"]) and min(f["size"]) >= 160]; print(len(L), "張授權照片")
    if not L: return
    net = T.load_rmbg(str(WEIGHTS["rmbg_path"]), device="cuda" if cuda.is_available() else "cpu"); R = []
    for f in L:
        im = Image.open(io.BytesIO(get(f["url"]))).convert("RGB"); f["im"] = im; f["score"] = 0.
        if True:
            a = np.asarray(net.remove_background(im).getchannel(3)) > 127
            if a.any(): y, x = np.nonzero(a); cut = (x.min() < 3) + (x.max() > a.shape[1] - 4) + (y.min() < 3) + (y.max() > a.shape[0] - 4); f["score"] = min(1, np.ptp(x) / 900) * .4 ** int(cut) * (1 - cutout(im, net, 256)[1])
        R.append(f)
    R.sort(key=lambda f: -f["score"]); W = Image.new("RGB", (4 * 400, (len(R) + 3) // 4 * 300), "white"); D = ImageDraw.Draw(W)
    for n, f in enumerate(R): im = f.pop("im"); im.thumbnail((395, 270)); W.paste(im, (n % 4 * 400, n // 4 * 300 + 18)); D.text((n % 4 * 400, n // 4 * 300 + 3), f"{n} score {f['score']:.2f}", fill="red"); print(n, round(f["score"], 2), f["license"], f["file"], "（已選用）" if f["file"] in have else "")
    p = H / "examples" / f"search_{ident}"; W.save(f"{p}.png"); Path(f"{p}.json").write_text(json.dumps(R, ensure_ascii=False, indent=1), encoding="utf8"); print("總覽圖", f"{p}.png")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "search": search(sys.argv[2], " ".join(sys.argv[3:]))
    elif len(sys.argv) == 1: fetch()
    else: sys.exit(__doc__)
