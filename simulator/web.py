"""模型建立與 SAR 成像模擬的網頁介面（Flask Blueprint）。

本機版：照片建模需要 GPU 與 TripoSplat 權重，並會寫入檔案。
公開版（public=True）：只用 export_public.py 匯出的模型做成像模擬與影像比對；不接受上傳、建立、修改或刪除。"""
import io, json, os, queue, re, shutil, subprocess, sys, threading, time, uuid
from dataclasses import fields
from functools import wraps
from pathlib import Path
import cv2, numpy as np
from flask import Blueprint, Response, abort, current_app, jsonify, request, send_file, send_from_directory
from PIL import Image, ImageOps, UnidentifiedImageError
H = Path(__file__).resolve().parent
sys.path.insert(0, str(H))
import sar  # noqa: E402
from build_model import installed  # noqa: E402
from place import outline, overlay  # noqa: E402
from sar import MATERIALS, SIZE, SURFACES, Shot, check_dims, composite, picture, simulate  # noqa: E402

FLEET = H / "fleet.json"
MAX_PHOTOS, MAX_BYTES, MAX_SHOTS, TIMEOUT, MAX_MODEL = 8, 25_000_000, 40, 1800, 100_000_000
BOWS = "left", "right", "near", "far"                                  # 與 agree.BOWS 相同；公開版沒有 torch，不能匯入該檔
KINDS = "stl", "obj", "ply", "glb"                                      # 可匯入的格式，與 import_stl.KINDS 相同
PUBLIC_POSTS = "simulator.shoot", "simulator.place_on_scene"      # 公開版唯二接受的寫入要求：只計算，不改模型
PUBLIC_SHOT_BYTES = 200_000_000                                      # 公開版成像結果只放記憶體，合計上限
PUBLIC_PIXELS, PUBLIC_RAYS, PUBLIC_WAITING = 6_000_000, 2_000_000, 3      # 公開版只有 CPU：限制單次工作量與排隊人數
ID = re.compile(r"[0-9a-f]{12}"); Image.MAX_IMAGE_PIXELS = 100_000_000
IMPORTED = "模擬影像，不是實際觀測。模型由 {} 檔匯入，形狀與尺寸未經測繪資料核對；亮度未校準，平坦金屬面只依少數真實船艦粗略調整。"
NOTE = "模擬影像，不是實際觀測。模型由照片推測，看不到的面是程式猜測；亮度未校準，平坦金屬面只依少數真實船艦粗略調整。"


def references(path=H / "beam.json"):
    """參考船資料（選用）。缺檔或損壞時只停用船型推估，不影響直接填尺寸與網站其他功能。"""
    try: return json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError) as x: print(f"未啟用船型推估：{path.name} 無法讀取（{x}）", file=sys.stderr); return dict(min_length=100, types={})


BEAM = references()
HULLS = {k: dict(label=t["label"], ratio=round(float(np.median(r)), 4), low=round(float(min(r)), 3), high=round(float(max(r)), 3)) for k, t in BEAM["types"].items() for r in [[s["beam"] / s["length"] for s in t["ships"]]]}      # 船型 → 同類船的寬長比


def note_of(m): return IMPORTED.format(m["source"]["kind"].upper()) if m.get("source") else NOTE


class Recent:
    """公開版的成像結果：只放記憶體，不寫入模型資料夾。每個模型最多 MAX_SHOTS 次，全部合計不超過 limit 位元組，先移除最舊的。"""
    def __init__(self, limit): self.limit, self.size, self.items, self.lock = limit, 0, {}, threading.Lock()      # {成像編號: (模型編號, 紀錄, {檔名: 內容})}，依加入順序

    def _drop(self, s): self.size -= sum(map(len, self.items.pop(s)[2].values()))

    def add(self, i, entry, files):
        n = sum(map(len, files.values()))
        if n > self.limit: raise ValueError("成像結果過大，請縮小範圍或降低解析度")
        with self.lock:
            mine = [s for s, x in self.items.items() if x[0] == i]
            for s in mine[:max(0, len(mine) - MAX_SHOTS + 1)]: self._drop(s)
            while self.size + n > self.limit: self._drop(next(iter(self.items)))
            self.items[entry["id"]] = i, entry, files; self.size += n

    def of(self, i):
        with self.lock: return [x[1] for x in reversed(self.items.values()) if x[0] == i]

    def file(self, i, s, name):
        with self.lock: x = self.items.get(s)
        return x[2].get(name) if x and x[0] == i else None


class Store:
    """每個模型一個資料夾：meta.json、photo_in_XX.png、mesh_XX.npz、shots/。一次只建立一個模型，避免用盡記憶體。"""
    def __init__(self, folder, builder=None, recent=None):
        self.recent = recent                                 # 有值時為公開版：模型資料夾只讀不寫
        self.dir, self.lock, self.jobs, self.now = Path(folder), threading.RLock(), queue.Queue(), None; self.builder = builder or [sys.executable, "-X", "utf8", str(H / "build_model.py")]
        for m in [] if recent else self.all():
            if m["state"] in ("waiting", "running"): self.update(m["id"], state="failed", text="服務曾重新啟動，請重新建立")
        threading.Thread(target=self._work, daemon=True).start()

    def path(self, i):
        if not ID.fullmatch(i) or not (self.dir / i / "meta.json").exists(): abort(404)
        return self.dir / i

    def meta(self, i):
        with self.lock: m = json.loads((self.path(i) / "meta.json").read_text(encoding="utf8"))
        return {**m, "shots": self.recent.of(i)} if self.recent else m

    def write(self, i, m):
        if self.recent: raise RuntimeError("公開版的模型資料夾只讀不寫")
        with self.lock: t = self.dir / i / "meta.tmp"; t.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf8"); os.replace(t, self.dir / i / "meta.json")

    def update(self, i, **k):
        with self.lock: m = {**self.meta(i), **k}; self.write(i, m); return m

    def all(self): return sorted((self.meta(p.parent.name) for p in self.dir.glob("*/meta.json") if ID.fullmatch(p.parent.name)), key=lambda m: -m["created"]) if self.dir.exists() else []

    def add(self, name, images, known=(None, None, None), model=None, **extra):
        i = uuid.uuid4().hex[:12]; d = self.dir / i; d.mkdir(parents=True)
        for k, im in enumerate(images): im.save(d / f"photo_in_{k:02}.png")
        if model: model.save(d / f"source.{extra['source']['kind']}")
        self.write(i, dict(id=i, name=name, created=time.time(), photos=len(images), state="waiting", text="等待中", done=0, turn=np.eye(3, dtype=int).tolist(), dims=None, known=list(known), candidates=[], chosen=0, shots=[], **extra)); self.jobs.put(i); return self.meta(i)

    def _work(self):
        while True:
            i = self.jobs.get()
            try: self._build(i)
            except Exception as e:  # noqa: BLE001  工作執行緒不可因單一模型失敗而停止
                if (self.dir / i / "meta.json").exists(): self.update(i, state="failed", text=f"建立失敗：{str(e)[:200]}")

    def _build(self, i):
        d = self.dir / i
        if not (d / "meta.json").exists(): return
        m = self.update(i, state="running", text="啟動中"); bow, size = m.get("bow"), m["known"]; last = {}
        with open(d / "build.log", "w", encoding="utf8") as err:
            src = m.get("source"); p = subprocess.Popen([sys.executable, "-X", "utf8", str(H / "import_stl.py"), str(d), *([f"--length={size[0]}"] if size[0] else []), f"--up={src['up']}", *(["--keep-all=1"] if src["keep_all"] else [])] if src else [*self.builder, str(d), *(["--bow=" + ",".join(bow)] if bow else []), *([f"--wide={size[1] / size[0]:.4f}"] if size[0] and size[1] else [f"--wide={m['hull']['ratio']}"] if m.get("hull") else []), *(["--symmetric=1"] if m.get("symmetric") else []), *([f"--seed={m['seed']}"] if m.get("seed") else []), *([f"--prefer={m['prefer']}"] if m.get("prefer") is not None else []), *map(str, sorted(d.glob("photo_in_*.png")))], stdout=subprocess.PIPE, stderr=err, text=True, encoding="utf8"); timer = threading.Timer(TIMEOUT, p.kill); timer.start()
            try:
                for line in p.stdout:
                    try: last = json.loads(line); self.update(i, text=last["text"], done=min(last["done"], .99))
                    except (ValueError, KeyError): pass
                code = p.wait()
            finally: timer.cancel()
        if code or not last.get("candidates"):
            tail = [x for x in (d / "build.log").read_text(encoding="utf8", errors="replace").splitlines() if x.strip()][-1:]; return self.update(i, state="failed", text="建立失敗：" + ("GPU 記憶體不足，請先關閉其他 GPU 程式" if tail and "out of memory" in tail[0] else tail[0][:200] if tail else "程式中斷"))
        m = self.update(i, state="running", text="產生 SAR 影像", done=.99, candidates=last["candidates"], chosen=last["chosen"], seconds=last.get("seconds"))
        if src: m = self.update(i, source={**src, **{k: last[k] for k in ("removed", "faces", "cell", "paired", "thin")}}, known=[m["known"][0] or last["length"], *m["known"][1:]], given=[k is not None for k in m["known"]]); (self.dir / i / f"source.{src['kind']}").unlink(missing_ok=True)      # 上傳檔的副本，已轉成網格
        note = "完成"
        if m["known"][0]:                                    # 已知長度：缺少的寬、高依照片比例，並直接產生第一張影像
            d, note = estimate(m["known"], last["candidates"][last["chosen"]]["extent"], bool(src))
            if d:
                self.update(i, dims=d, given=m["given"] if src else [k is not None for k in m["known"]])
                try: self.shoot(i, Shot(range_res=1., azimuth_res=1., looks=4))
                except ValueError as x: note = f"模型完成，但未能自動成像：{x}"
        self.update(i, state="ready", text=note, done=1)

    def mesh(self, i, turned=True):
        m = self.meta(i)
        if not m["candidates"]: raise ValueError("模型尚未完成")
        z = np.load(self.path(i) / f"mesh_{m['chosen']:02}.npz"); v = z["v"]; return (v @ np.array(m["turn"], float).T if turned else v), z["f"], z["c"], m


    def shoot(self, i, shot):
        v, f, _, m = self.mesh(i)
        if not m["dims"]: raise ValueError("請先設定長、寬、高")
        R = simulate(v, f, m["dims"], shot); s = uuid.uuid4().hex[:12]; info = dict(R["info"], model_id=i, target=m["name"], turn=m["turn"], from_photo=m["chosen"] + 1, dims_given=given_of(m), note=note_of(m), **({"source": m["source"]} if m.get("source") else {}), **({"photo_credits": m["credits"]} if m.get("credits") else {}))
        files = {f"{s}_{name}.png": cv2.imencode(".png", a)[1].tobytes() for name, a in (("image", picture(R["power"])), ("parts", composite(R["parts"])[..., ::-1]))}
        files |= {f"{s}.tif": tiff(R["power"], info), f"{s}.json": json.dumps(info, ensure_ascii=False, indent=1).encode("utf8")}; entry = dict(id=s, info=R["info"], created=time.time())
        if self.recent: self.recent.add(i, entry, files); return entry
        d = self.path(i) / "shots"; d.mkdir(exist_ok=True)
        try:
            for name, b in files.items(): (d / name).write_bytes(b)
        except OSError:                                      # 例如磁碟已滿：不留下沒有登錄的檔案
            for name in files: (d / name).unlink(missing_ok=True)
            raise
        with self.lock:
            new = [entry, *self.meta(i)["shots"]]
            for x in new[MAX_SHOTS:]:
                for p in d.glob(x["id"] + "*"): p.unlink()
            self.update(i, shots=new[:MAX_SHOTS])
        return new[0]


def turn_of(x):
    """只接受 90 度的倍數旋轉。"""
    a = np.array(x) if isinstance(x, list) else np.zeros(0)
    if a.shape != (3, 3) or a.dtype.kind not in "if" or not np.isin(a, (-1, 0, 1)).all() or (np.abs(a).sum(0) != 1).any() or (np.abs(a).sum(1) != 1).any() or round(np.linalg.det(a)) != 1: raise ValueError("旋轉設定不正確")
    return a.astype(int).tolist()


def estimate(known, extent, stl=False):
    """已知長度時，依照片比例補上留白的寬、高。回傳 (尺寸, 說明)；補出的值超出可用範圍時尺寸為 None，由使用者補填，不套用無法使用的數字。"""
    d = [k or (lambda v: round(v, 1 if v >= 10 else 2))(known[0] * x / extent[0]) for k, x in zip(known, extent)]
    bad = [f"{n} {v:g} m" for n, k, v in zip("長寬高", known, d) if not k and not SIZE[0] <= v <= SIZE[1]]
    return (None, f"模型完成，但{"由模型" if stl else "由照片"}推估的{'、'.join(bad)} 超出可用範圍（{SIZE[0]:g}–{SIZE[1]:g} m），請自行填入寬、高後按「套用尺寸」") if bad else (check_dims(d), "完成")


SOURCE = {True: ("輸入", "given"), False: ("推估", "estimated"), None: ("來源未記錄", "source not recorded")}


def given_of(m):
    """各邊尺寸的來源：True 使用者提供、False 照片推估、None 未記錄。
    舊紀錄沒有這項資料：只有與上傳時輸入值相同的邊能標為輸入，其餘一律未記錄。
    即使數值與推估公式的結果相同也不標推估，否則換模型時會改掉可能是手填的尺寸。"""
    if m.get("given"): return m["given"]
    known, dims = m.get("known") or [None] * 3, m.get("dims")
    return [True if k is not None and (not dims or d in (k, round(k, 1))) else None if dims else False for k, d in zip(known, dims or known)]


def flags_of(x):
    """套用尺寸時附上的來源。未附時視為全部由使用者提供。"""
    if x is None: return [True] * 3
    if not isinstance(x, list) or len(x) != 3 or not all(v is None or isinstance(v, bool) for v in x): raise ValueError("given 須為三個布林值或 null")
    return x


def known_of(form):
    """選填的長、寬、高；留白為 None。"""
    try: v = [float(form[k]) if form.get(k, "").strip() else None for k in ("length", "width", "height")]
    except ValueError: raise ValueError("長、寬、高須為數字") from None
    check_dims([x for x in v if x is not None], sum(x is not None for x in v)); return v


def photos_of(files):
    if not 1 <= len(files) <= MAX_PHOTOS: raise ValueError(f"請選 1 到 {MAX_PHOTOS} 張照片")
    out = []
    for f in files:
        b = f.read(MAX_BYTES + 1)
        if len(b) > MAX_BYTES: raise ValueError("每張照片不可超過 25 MB")
        try: im = Image.open(io.BytesIO(b), formats=("JPEG", "PNG", "WEBP")); im.load()
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError): raise ValueError("只接受可讀取的 JPG、PNG 或 WebP 照片") from None
        im = ImageOps.exif_transpose(im); im = im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB"); im.thumbnail((2048, 2048)); im.info = {}; out.append(im)      # 重新編碼並去除 EXIF（含拍攝位置）
        if min(im.size) < 64: raise ValueError("照片太小，短邊至少 64 像素")
    return out


def hull_of(form, known):
    """選填的船型：沒填寬度時，用同類船的寬長比。實際採用的比例記在模型內，日後更新參考資料也不影響舊模型。"""
    k = form.get("hull")
    if not k: return {}
    if k not in HULLS: raise ValueError("沒有這種船型")
    if known[1]: return {}                                   # 已知寬度優先
    if not known[0] or known[0] < BEAM["min_length"]: raise ValueError(f"依船型推估寬度，須填長度且至少 {BEAM['min_length']} m；較小的船比例不同，請直接填寬度")
    return {"hull": dict(type=k, **HULLS[k])}


def bows_of(form, n):
    """每張照片的船頭方向（選填）與是否左右對稱。"""
    b = form.getlist("bow"); even = bool(form.get("symmetric"))
    if b and (len(b) != n or set(b) - {*BOWS, ""}): raise ValueError("船頭方向須與照片一一對應")
    if even and not {"left", "right"} & set(b): raise ValueError("勾選「左右對稱」時，至少一張照片要標明船頭在左或在右")
    return {**({"bow": b} if any(b) else {}), **({"symmetric": True} if even else {})}


def model_of(f):
    """先擋掉明顯不符的檔案；內容由背景程式檢查。回傳 (檔案, 格式)。"""
    if not f or not f.filename: raise ValueError("請選擇 3D 模型檔")
    kind = f.filename.rsplit(".", 1)[-1].lower()
    if kind not in KINDS: raise ValueError("只接受 STL、OBJ、PLY、GLB 檔" + ("；請把 glTF 存成單一的 GLB 檔" if kind == "gltf" else ""))
    s = f.stream; n = s.seek(0, 2); s.seek(0); head = s.read(84); s.seek(0)
    if n > MAX_MODEL: raise ValueError(f"模型檔不可超過 {MAX_MODEL // 1_000_000} MB")
    if kind == "stl" and not (n > 84 and n == 84 + 50 * int.from_bytes(head[80:84], "little")) and not head.lstrip().lower().startswith(b"solid"): raise ValueError("這不是有效的 STL 檔")
    if n < 12 or kind == "glb" and head[:4] != b"glTF" or kind == "ply" and head[:3] != b"ply" or kind == "obj" and b"\0" in head: raise ValueError(f"這不是有效的 {kind.upper()} 檔")
    return f, kind


LICENCES = {"CC BY 4.0": "https://creativecommons.org/licenses/by/4.0/", "CC BY-SA 4.0": "https://creativecommons.org/licenses/by-sa/4.0/"}


def credit_lines(m):
    """OBJ 檔頭的出處：照片作者、來源頁與授權、改作說明，以及模型本身的授權。沒有照片授權紀錄的模型只說明這一點。"""
    C = m.get("credits") or []; one = lambda x: " ".join(str(x or "").split())
    if m.get("source"): return [f"Source file: {one(m['source']['file'])}", f"Origin and licence as entered by the user, not verified: {one(m['source'].get('origin')) or 'not recorded'}. Check your rights before sharing this file."]
    if not C: return ["No licence is recorded for the source photos; check your rights before sharing this file."]
    kinds = {x["license"] for x in C}; used = next((k for k in ("CC BY-SA 4.0", "CC BY 4.0") if k in kinds), None)
    if kinds - {*LICENCES, "Public domain"}: own = "Licence of this model: subject to the licences of all source photos listed below."
    elif used: own = f"Licence of this model: {used} {LICENCES[used]}"
    else: own = "Licence of this model: all source photos are marked public domain; no further restriction is added."
    return [f"Model: {one(m['name'])}", own, "Changes: backgrounds removed, photos cropped, 3D shape and unseen sides inferred by software (TripoSplat, SARSIM), then scaled.",
            *(f"Source photo {k}: {one(x.get('file'))} | {one(x['author'])} | {' '.join(filter(None, (one(x['license']), one(x.get('license_url')))))} | {one(x['page'])}" for k, x in enumerate(C, 1))]


def tiff(power, info):
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin
    import warnings
    with warnings.catch_warnings(), MemoryFile() as m:
        warnings.simplefilter("ignore")
        with m.open(driver="GTiff", height=power.shape[0], width=power.shape[1], count=1, dtype="float32", compress="deflate", transform=from_origin(0, 0, info["pixel"][1], info["pixel"][0])) as d: d.write(power.astype("float32"), 1); d.update_tags(NOTE=info.get("note", NOTE), SIMULATION=json.dumps(info, ensure_ascii=False)); d.set_band_description(1, "simulated relative intensity (linear)")
        return m.read()


def blueprint(folder=H / "models", builder=None, samples=H / "examples", fleet=FLEET, public=False):
    b, S = Blueprint("simulator", __name__), Store(folder, builder, Recent(PUBLIC_SHOT_BYTES) if public else None); b.store = S; turn_in, places = threading.Lock(), threading.BoundedSemaphore(PUBLIC_WAITING + 1)
    if public: samples = Path(folder) / "none"      # 範例含未授權公開的自備照片，公開版一律不提供
    if public: sar.MAX_PIXELS, sar.MAX_RAYS = PUBLIC_PIXELS, PUBLIC_RAYS

    def limited(work):
        """公開版一次只算一個，另外最多幾人排隊；其餘請稍後再試，避免佔滿網站的執行緒。"""
        @wraps(work)
        def run(*a, **k):
            if not public: return work(*a, **k)
            if not places.acquire(blocking=False): return jsonify(error="目前使用模擬的人較多，請稍後再試"), 429
            try:
                with turn_in: return work(*a, **k)
            finally: places.release()
        return run

    @b.before_request
    def same_site():
        if public and request.method not in ("GET", "HEAD", "OPTIONS") and request.endpoint not in PUBLIC_POSTS: return jsonify(error="公開網站只提供已建好的模型，不能上傳、修改或刪除"), 403
        if request.method != "GET" and request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"): return jsonify(error="不接受其他網站發出的要求"), 403
        if request.content_length and request.content_length > MAX_PHOTOS * MAX_BYTES: return jsonify(error="照片總量過大"), 413

    @b.errorhandler(ValueError)
    def invalid(e): return jsonify(error=str(e)), 400

    @b.get("/simulator")
    def page(): return send_from_directory(H / "static", "index.html")

    @b.get("/simulator/<path:name>")
    def asset(name): return send_from_directory(H / "static", name)

    @b.get("/api/sim/options")
    def options(): return jsonify(public=public, note=NOTE, hulls=HULLS, surfaces={k: v["label"] for k, v in SURFACES.items()}, materials={k: v["label"] for k, v in MATERIALS.items()}, max_photos=MAX_PHOTOS, defaults={f.name: f.default for f in fields(Shot)})

    @b.get("/api/sim/models")
    def listing(): return jsonify([{k: m.get(k) for k in ("id", "name", "state", "text", "done", "created", "photos", "fleet", "source")} for m in S.all()])

    @b.post("/api/sim/models")
    def create():
        im = photos_of(request.files.getlist("photos")); name = " ".join(request.form.get("name", "").split())[:60] or "未命名目標"; known = known_of(request.form); return jsonify(S.add(name, im, known, **bows_of(request.form, len(im)), **hull_of(request.form, known))), 202

    @b.post("/api/sim/models/<i>/retry")
    def retry(i):
        """同一組照片換亂數再建一次，成為新的模型；原模型不變。不列入艦艇庫，避免較差的結果取代原有模型。"""
        m = S.meta(i); p = sorted(S.path(i).glob("photo_in_*.png"))
        if m.get("source") or not p: raise ValueError("這個模型不是由照片建立，不能重試")
        if m["state"] in ("waiting", "running"): raise ValueError("模型還在建立中")
        known = [d if g else k for d, g, k in zip(m["dims"] or m["known"], given_of(m), m["known"])]; seed = max(x.get("seed", 42) for x in S.all()) + 100
        return jsonify(S.add(m["name"].split("｜重試")[0] + "｜重試", [Image.open(x).copy() for x in p], known, seed=seed, **{k: m[k] for k in ("bow", "symmetric", "credits", "hull") if m.get(k)})), 202

    @b.post("/api/sim/import")
    def import_model():
        """匯入 3D 模型檔。選了艦級時，它會成為艦艇庫中該艦級採用的模型。"""
        q = request.form; f, kind = model_of(request.files.get("model")); known = known_of(q); up = q.get("up") or "auto"; c = None
        if up == "auto": up = "y" if kind == "glb" else "z"      # glTF 規定 Y 軸向上
        if not known[0] and kind != "glb": raise ValueError(f"請填長度：{kind.upper()} 檔沒有記錄單位")
        if up not in ("z", "y"): raise ValueError("模型上方只能是 Z 或 Y")
        if q.get("class"): c = next((c for c in classes()["classes"] if c["id"] == q["class"]), None) or abort(404)
        file = Path(f.filename.replace("\\", "/")).name[:80]; name = " ".join(q.get("name", "").split())[:60] or (c["name"] if c else file.rsplit(".", 1)[0][:60])
        return jsonify(S.add(f"{name}｜{kind.upper()}", [], known, model=f, credits=[], source=dict(kind=kind, file=file, up=up, keep_all=bool(q.get("keep_all")), origin=" ".join(q.get("origin", "").split())[:200]), **({"fleet": c["id"]} if c else {}))), 202

    @b.get("/api/sim/examples")
    def examples(): return jsonify([dict(json.loads(p.read_text(encoding="utf8")), id=p.parent.name, photos=len(list(p.parent.glob("*.png")))) for p in sorted(Path(samples).glob("*/example.json"))])

    @b.get("/api/sim/examples/<name>/<int:k>.png")
    def example_photo(name, k): return send_from_directory(Path(samples), f"{name}/{k}.png")

    @b.post("/api/sim/examples/<name>")
    def use_example(name):
        d = {p.parent.name: p.parent for p in Path(samples).glob("*/example.json")}.get(name) or abort(404); e = json.loads((d / "example.json").read_text(encoding="utf8")); return jsonify(S.add(e["name"], [Image.open(p).convert("RGB") for p in sorted(d.glob("*.png"))], e["known"])), 202

    def classes(): return json.loads(Path(fleet).read_text(encoding="utf8")) if Path(fleet).exists() else dict(classes=[])
    def pictures(c): return sorted((Path(samples) / c.get("folder", c["id"])).glob("[1-9].png"))

    @b.get("/api/sim/fleet")
    def fleet_list():
        F, M = classes(), {}
        for m in reversed(S.all()):                            # 新的蓋過舊的；失敗的不算
            if m.get("fleet") and m["state"] != "failed": M[m["fleet"]] = dict(id=m["id"], state=m["state"], **({"source": m["source"]} if m.get("source") else {}))
        for c in F["classes"]: p = pictures(c); c.update(ready=len(p) > 0 and len(p) == len(c["photos"] or c.get("local_photos", [])), model=M.get(c["id"]), thumb=f"/api/sim/examples/{c.get('folder', c['id'])}/1.png" if p else None)
        if public:
            F["classes"] = [c for c in F["classes"] if c["model"]]
            for c in F["classes"]: k = c["model"]["id"]; c["thumb"] = f"/api/sim/models/{k}/photo/{S.meta(k)['chosen']}"
        return jsonify(F)

    @b.post("/api/sim/fleet/<name>")
    def build_class(name):
        c = next((c for c in classes()["classes"] if c["id"] == name), None) or abort(404); p = pictures(c); bow = [x["bow"] for x in c["photos"]] or c.get("local_photos", [])
        if not bow: raise ValueError("這個艦級沒有授權明確的照片，請自行上傳")
        if len(p) != len(bow): raise ValueError("照片尚未下載齊全，請先執行 python simulator/get_fleet.py")
        with S.lock:
            old = next((m for m in S.all() if m.get("fleet") == name and m["state"] in ("waiting", "running")), None)      # 連按兩次不重複建立
            return jsonify(old or S.add(c["name"], [Image.open(x).convert("RGB") for x in p], c["dims"], fleet=name, bow=bow, symmetric=bool(c.get("symmetric")), prefer=c.get("prefer"), credits=[{k: x[k] for k in ("file", "author", "license", "license_url", "page")} for x in c["photos"]])), 202

    @b.post("/api/sim/models/<i>/choose")
    def choose(i):
        k, m = request.get_json().get("photo"), S.meta(i)
        if k not in [c["photo"] for c in m["candidates"]] or isinstance(k, bool): raise ValueError("沒有這個模型")
        known = [None if g is False else d for d, g in zip(m["dims"] or m["known"], given_of(m))]; new = {}
        if known[0]: d, text = estimate(known, next(c for c in m["candidates"] if c["photo"] == k)["extent"]); new = dict(dims=d, text=text)      # 推估的邊屬於原來的模型，換模型要重算
        return jsonify(S.update(i, chosen=k, turn=np.eye(3, dtype=int).tolist(), given=given_of(m), known=known if m["dims"] else m["known"], **new))

    @b.get("/api/sim/models/<i>")
    def one(i): m = S.meta(i); return jsonify({**m, "given": given_of(m), "note": note_of(m)})

    @b.delete("/api/sim/models/<i>")
    def remove(i):
        with S.lock:
            if S.meta(i)["state"] == "running": raise ValueError("建立中的模型無法刪除，請等它結束")
            shutil.rmtree(S.path(i))
        return jsonify(ok=True)

    @b.post("/api/sim/models/<i>/pose")
    def pose(i): j = request.get_json(); return jsonify(S.update(i, turn=turn_of(j.get("turn")), dims=check_dims(j.get("dims")), given=flags_of(j.get("given")), text="完成"))

    @b.get("/api/sim/models/<i>/mesh.bin")
    def mesh_bin(i):
        v, f, c, _ = S.mesh(i, False); return Response(np.array([len(v), len(f)], "<u4").tobytes() + v.astype("<f4").tobytes() + f.astype("<u4").tobytes() + c.astype("u1").tobytes(), mimetype="application/octet-stream")

    @b.get("/api/sim/models/<i>/model.obj")
    def obj(i):
        import trimesh
        v, f, c, m = S.mesh(i)
        if not m["dims"]: raise ValueError("請先設定長、寬、高")
        e = np.ptp(v, axis=0); v = (v - [(v[:, 0].max() + v[:, 0].min()) / 2, (v[:, 1].max() + v[:, 1].min()) / 2, v[:, 2].min()]) * np.array(m["dims"]) / e
        t = trimesh.Trimesh(v, f, vertex_colors=c, process=False).export(file_type="obj", header="x bow, y port, z up; metres; " + (f"imported from {m['source']['kind'].upper()}" if m.get("source") else "generated from photos") + ", not a survey; " + ", ".join(f"{n} {d:g} {SOURCE[g][1]}" for n, d, g in zip(("length", "width", "height"), m["dims"], given_of(m)))); t = "".join(f"# {x}\n" for x in credit_lines(m)) + t; return Response(t, mimetype="text/plain", headers={"Content-Disposition": f"attachment; filename=model_{i}.obj"})

    @b.get("/api/sim/models/<i>/photo/<int:k>")
    def photo(i, k): return send_from_directory(S.path(i), f"photo_{k:02}.png")

    @b.post("/api/sim/models/<i>/shots")
    @limited
    def shoot(i):
        j = request.get_json(); known = {x.name for x in fields(Shot)}
        if not isinstance(j, dict) or set(j) - known: raise ValueError("含有不認得的參數")
        return jsonify(S.shoot(i, Shot(**j)))

    # ---- 放到真實影像上比對 ----
    def sized(i):
        v, f, _, m = S.mesh(i)
        if not m["dims"]: raise ValueError("請先在「模擬」頁設定這個模型的長、寬、高")
        return v, f, m

    @b.get("/api/sim/models/<i>/outline")
    def top_view(i): v, f, m = sized(i); return jsonify(id=i, name=m["name"], dims=m["dims"], given=given_of(m), outline=outline(v, f, m["dims"]))

    props = {}

    @b.post("/api/sim/models/<i>/overlay")
    @limited
    def place_on_scene(i):
        """在一景 GRD 的指定位置模擬。body：scene, lon, lat, heading（真方位），可選 low, high, surface, material, draft。"""
        j = request.get_json(); known = {"scene", "lon", "lat", "heading", "low", "high", "surface", "material", "draft"}
        if not isinstance(j, dict) or set(j) - known or not {"scene", "lon", "lat", "heading"} <= set(j): raise ValueError("參數不完整或含有不認得的參數")
        if not isinstance(j["scene"], str): raise ValueError("scene 須為場景編號（文字）")
        site = current_app.extensions.get("iceye") or abort(404); scene = site["catalog"].scenes.get(j.pop("scene")) or abort(404); v, f, m = sized(i)
        if "grd-json" not in scene["assets"] and "_entry" not in scene: raise ValueError("這一景沒有 GRD 拍攝資料，無法模擬")
        product = site["viewer"].product(scene, "GRD")
        if scene["id"] not in props:
            if len(props) > 200: props.clear()
            props[scene["id"]] = site["properties"](scene, product.path)
        return jsonify(overlay(product, props[scene["id"]], v, f, m["dims"], **j))

    @b.get("/api/sim/models/<i>/shots/<s>/<kind>")
    def shot_file(i, s, kind):
        names = dict(image=f"{s}_image.png", parts=f"{s}_parts.png", tif=f"{s}.tif", json=f"{s}.json")
        if not ID.fullmatch(s) or kind not in names: abort(404)
        if S.recent:
            S.path(i); b = S.recent.file(i, s, names[kind]) or abort(404); return send_file(io.BytesIO(b), as_attachment="download" in request.args, download_name="simulated_" + names[kind])
        return send_from_directory(S.path(i) / "shots", names[kind], as_attachment="download" in request.args, download_name="simulated_" + names[kind])

    return b
