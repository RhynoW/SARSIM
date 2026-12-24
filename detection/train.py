"""船舶偵測模型預訓練（D-FINE，COCO 權重起始）：
python train.py run <名稱> [--size small|medium] [--epochs N] [--batch N]   訓練；中斷後以相同指令接續
python train.py speed [--size …]                                             量測每步時間
python train.py eval <名稱>                                                  以最後的 EMA 權重評估，分來源列出

訓練資料只用 clean_sardet.py 的輸出（CC BY-NC 4.0），因此權重也限非商業使用。
每輪先存檔（last.pt 供接續，ema_XX.pt 供評估），再以獨立程序評估。正式結果固定採用最後一輪，不挑最高分的一輪。
一輪 = 抽 DRAWS 張（約等於不重複海面數），依 manifest.csv 的 weight 抽樣。"""
import argparse, csv, ctypes, json, math, os, subprocess, sys, time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import cv2, numpy as np, torch
from audit_sardet import D
H = Path(__file__).resolve().parent; C = H / "external/sardet/clean"; RUNS = H / "runs"
BASE = {"small": ("ustc-community/dfine-small-coco", "f79e65b5fbb33ceb9d3ebba042955d7410c608f8"), "medium": ("ustc-community/dfine-medium-coco", "4ab9f5e466432f4fcf9a9a023da6aa5ecc9c9829")}
SIDE = 512        # 訓練畫布（像素）
DRAWS = 32000
SEED = 20261224
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1"); cv2.setNumThreads(1)


# ---------- 資料 ----------
def load_split(split):
    j = json.load(open(C / f"{split}.json", encoding="utf8")); b = defaultdict(list); m = {r["file"]: r for r in csv.DictReader(open(C / "manifest.csv", encoding="utf-8-sig"))}
    for a in j["annotations"]: b[a["image_id"]].append(a["bbox"])
    return [dict(id=i["id"], file=i["file_name"], w=i["width"], h=i["height"], box=np.array(b[i["id"]], "float32").reshape(-1, 4), source=m[i["file_name"]]["source"], weight=float(m[i["file_name"]]["weight"])) for i in j["images"]]


def read(r): return cv2.imdecode(np.fromfile(D / "JPEGImages" / r["file"], np.uint8), cv2.IMREAD_GRAYSCALE)


def base_scale(w, h): return 2. if max(w, h) <= 256 else 1.   # 256 像素小圖放大兩倍，船寬才跨得過 8 像素的特徵格


def place(a, box, s, rng, side=SIDE):
    """縮放 s 倍後隨機裁切或補零成 side×side。九成的機會讓視窗含有某一艘船。回傳影像與可見的框（左上右下）。"""
    h, w = a.shape; W, Hh = max(1, round(w * s)), max(1, round(h * s)); a = cv2.resize(a, (W, Hh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
    b = box * np.array([W / w, Hh / h] * 2, "float32"); b[:, 2:] += b[:, :2]; o = []
    k = b[rng.integers(len(b))] if len(b) and rng.random() < .9 else None
    for n, i in ((W, 0), (Hh, 1)):
        lo, hi = min(0, n - side), max(0, n - side)
        if k is not None and hi > 0: c = (k[i] + k[i + 2]) / 2; lo, hi = max(lo, math.ceil(c - side * .95)), min(hi, math.floor(c - side * .05)); lo, hi = min(lo, n - side), max(hi, 0) if hi < lo else hi
        o.append(int(rng.integers(min(lo, hi), max(lo, hi) + 1)))
    x, y = o; out = np.zeros((side, side), np.uint8); x0, y0 = max(x, 0), max(y, 0); cut = a[y0:max(y, 0) + side - max(-y, 0), x0:max(x, 0) + side - max(-x, 0)]
    out[y0 - y:y0 - y + cut.shape[0], x0 - x:x0 - x + cut.shape[1]] = cut
    b = b - np.array([x, y] * 2, "float32"); area = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1]); q = np.clip(b, 0, side); seen = (q[:, 2] - q[:, 0]) * (q[:, 3] - q[:, 1])
    return out, q[(seen >= .3 * area) & ((q[:, 2:] - q[:, :2]).min(1) >= 2)]


def turn(a, b, rng):
    """水平、垂直翻轉與轉置，共八種方向。"""
    n = a.shape[0]
    if rng.random() < .5: a = a[:, ::-1]; b = np.stack([n - b[:, 2], b[:, 1], n - b[:, 0], b[:, 3]], 1)
    if rng.random() < .5: a = a[::-1]; b = np.stack([b[:, 0], n - b[:, 3], b[:, 2], n - b[:, 1]], 1)
    if rng.random() < .5: a = a.T; b = b[:, [1, 0, 3, 2]]
    return np.ascontiguousarray(a), b


def sample(R, i, rng):
    """一張訓練畫布與框（中心 x, y, 寬, 高，0–1）。小圖有一半機會改為四張拼接。"""
    one = lambda r, side: place(read(r), r["box"], base_scale(r["w"], r["h"]) * math.exp(rng.uniform(math.log(.6), math.log(1.6))) * side / SIDE, rng, side)
    r = R[i[0]]
    if max(r["w"], r["h"]) <= 256 and rng.random() < .5:
        h = SIDE // 2; a = np.zeros((SIDE, SIDE), np.uint8); B = []
        for k, j in enumerate(i):
            q, b = one(R[j], h); y, x = divmod(k, 2); a[y * h:y * h + h, x * h:x * h + h] = q; B.append(b + np.array([x * h, y * h] * 2, "float32"))
        b = np.concatenate(B)
    else: a, b = one(r, SIDE)
    a, b = turn(a, b, rng); return a, np.concatenate([(b[:, :2] + b[:, 2:]) / 2, b[:, 2:] - b[:, :2]], 1) / SIDE


def batches(R, epoch, batch, steps, start=0, workers=10, ahead=6):
    """可重現的批次：內容只由種子、輪次與步數決定，與執行緒順序無關。"""
    p = np.array([r["weight"] for r in R]); p /= p.sum(); idx = np.random.default_rng([SEED, epoch]).choice(len(R), (steps, batch, 4), p=p)
    with ThreadPoolExecutor(workers) as e:
        put = lambda s: [e.submit(sample, R, idx[s, k], np.random.default_rng([SEED, epoch, s, k])) for k in range(batch)]; Q = {s: put(s) for s in range(start, min(start + ahead, steps))}
        for s in range(start, steps):
            got = [f.result() for f in Q.pop(s)]
            if s + ahead < steps: Q[s + ahead] = put(s + ahead)
            yield torch.from_numpy(np.stack([g[0] for g in got])), [torch.from_numpy(g[1].astype("float32")) for g in got]


def photometric(x, g):
    """亮度、對比與斑點變化（在 GPU 上）。各衛星與本站影像的灰階轉換不同，不讓模型依賴特定亮度。"""
    n = len(x); u = lambda a, b: torch.rand(n, 1, 1, device=x.device, generator=g) * (b - a) + a
    x = x.float() / 255; x = x.clamp_min(1e-4) ** torch.exp(u(-.5, .5)) * torch.exp(u(-.4, .4))
    noisy = torch.rand(n, 1, 1, device=x.device, generator=g) < .3; x = torch.where(noisy, x * (1 + torch.randn(x.shape, device=x.device, generator=g) * u(.05, .3)), x)
    return x.clamp(0, 1)[:, None].expand(-1, 3, -1, -1)


# ---------- 模型 ----------
def loss_without_leak(logits, labels, device, boxes, *a, denoising_meta_values=None, **k):
    """transformers 5.5.0 的 D-FINE 主損失沒有排除去噪查詢（由答案加雜訊而來），答案會配對到它們，
    真正的查詢因此全被當成背景、信心趨近 0。輔助層沒有這個問題，總損失仍會下降，不易察覺。這裡只留真正的查詢。"""
    from transformers.loss.loss_d_fine import DFineForObjectDetectionLoss as F
    if denoising_meta_values is not None: n = denoising_meta_values["dn_num_split"][0]; logits, boxes = logits[:, n:], boxes[:, n:]
    return F(logits, labels, device, boxes, *a, denoising_meta_values=denoising_meta_values, **k)


def model(size):
    from transformers import DFineForObjectDetection as M
    name, rev = BASE[size]; m = M.from_pretrained(name, revision=rev, id2label={0: "ship"}, label2id={"ship": 0}, ignore_mismatched_sizes=True, freeze_backbone_batch_norms=False)
    for k, p in m.named_parameters():
        if ("class_embed" in k and "denoising" not in k or "enc_score_head" in k) and k.endswith("bias"): torch.nn.init.constant_(p, -math.log(99))   # 起始信心約 1%
    m.loss_function = loss_without_leak; return m


def groups(m, lr):
    g = defaultdict(list)
    for k, p in m.named_parameters():
        if p.requires_grad: g[("backbone" in k, p.ndim < 2)].append(p)
    return [dict(params=v, lr=lr * (.5 if b else 1), top=lr * (.5 if b else 1), weight_decay=0. if n else 1e-4) for (b, n), v in g.items()]


class Ema:
    def __init__(self, m, decay=.9995): import copy; self.m = copy.deepcopy(m).eval().requires_grad_(False); self.d, self.n = decay, 0
    @torch.no_grad()
    def update(self, m):
        self.n += 1; d = self.d * (1 - math.exp(-self.n / 1000)); E, S = [], []
        for e, s in zip(self.m.state_dict().values(), m.state_dict().values()):
            if e.is_floating_point(): E.append(e); S.append(s)
            else: e.copy_(s)
        torch._foreach_lerp_(E, S, 1 - d)


def step(m, x, boxes):
    """只有前向傳遞用 bf16；損失在全精度計算。"""
    lab = [dict(class_labels=torch.zeros(len(b), dtype=torch.long, device=x.device), boxes=b.to(x.device)) for b in boxes]
    with torch.autocast("cuda", torch.bfloat16): return m(pixel_values=x, labels=lab)


# ---------- 評估 ----------
@torch.no_grad()
def predict(m, R, batch=32):
    """每張影像整張評估，尺寸補零到 32 的倍數。回傳 {影像編號: (框 x y 寬 高, 信心)}，座標為原始像素。"""
    out = {}; sizes = defaultdict(list)
    for r in R: s = base_scale(r["w"], r["h"]); sizes[tuple(math.ceil(v * s / 32) * 32 for v in (r["h"], r["w"]))].append(r)
    def prep(r, hw):
        s = base_scale(r["w"], r["h"]); a = read(r); a = cv2.resize(a, None, fx=s, fy=s, interpolation=cv2.INTER_LINEAR) if s != 1 else a; o = np.zeros(hw, np.uint8); o[:a.shape[0], :a.shape[1]] = a; return o
    with ThreadPoolExecutor(10) as e:
        for hw, q in sizes.items():
            n = max(1, batch * SIDE * SIDE // (hw[0] * hw[1]))
            for i in range(0, len(q), n):
                c = q[i:i + n]; x = torch.from_numpy(np.stack(list(e.map(lambda r: prep(r, hw), c)))).cuda().float()[:, None].expand(-1, 3, -1, -1) / 255
                with torch.autocast("cuda", torch.bfloat16): y = m(pixel_values=x)
                p, k = y.logits[..., 0].float().sigmoid().topk(100, 1); b = y.pred_boxes.float().gather(1, k[..., None].expand(-1, -1, 4)).cpu().numpy(); p = p.cpu().numpy()
                for r, bb, pp in zip(c, b, p): v = bb * np.array([hw[1], hw[0]] * 2) / base_scale(r["w"], r["h"]); v[:, :2] -= v[:, 2:] / 2; out[r["id"]] = v, pp
    return out


def ap(R, P):
    """COCO 指標：AP50、AP50–95（0–1）；以及信心 0.5 時的召回率與每張影像多報數（IoU 0.5）。"""
    import contextlib, io
    from pycocotools.coco import COCO
    from pycocotools.cocoeval import COCOeval
    with contextlib.redirect_stdout(io.StringIO()):
        g = COCO(); an = [dict(id=0, image_id=r["id"], category_id=0, bbox=b.tolist(), area=float(b[2] * b[3]), iscrowd=0) for r in R for b in r["box"]]
        for k, a in enumerate(an): a["id"] = k + 1                                   # pycocotools 把編號 0 當成未配對
        g.dataset = dict(images=[dict(id=r["id"], width=r["w"], height=r["h"]) for r in R], annotations=an, categories=[dict(id=0, name="ship")]); g.createIndex()
        d = g.loadRes([dict(image_id=r["id"], category_id=0, bbox=b.tolist(), score=float(s)) for r in R for b, s in zip(*P[r["id"]])]); e = COCOeval(g, d, "bbox"); e.evaluate(); e.accumulate(); e.summarize()
    hit = false = 0
    for v in e.evalImgs[:len(R)]:
        if v is None: continue
        on = np.array(v["dtScores"]) >= .5; m = np.array(v["dtMatches"])[0] > 0; hit += int((on & m).sum()); false += int((on & ~m).sum())
    return dict(ap50=float(e.stats[1]), ap=float(e.stats[0]), recall=hit / max(1, len(an)), false_per_image=false / len(R), images=len(R), ships=len(an))


def evaluate(m, R):
    was = m.training; m.eval(); P = predict(m, R); m.train(was); S = {s: ap([r for r in R if r["source"] == s], P) for s in sorted({r["source"] for r in R})}
    return dict(mean_ap50=float(np.mean([v["ap50"] for v in S.values()])), mean_ap=float(np.mean([v["ap"] for v in S.values()])), sources=S)


# ---------- 訓練 ----------
def awake(on): 
    """訓練期間不讓電腦自動睡眠；程序結束即恢復。不改系統設定。"""
    if os.name == "nt": ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


def rate(it, total, warm=500): return min(1, (it + 1) / warm) * (.02 + .98 * (1 + math.cos(math.pi * min(1, it / total))) / 2)


def save(path, obj): torch.save(obj, str(path) + ".tmp"); os.replace(str(path) + ".tmp", path)


def run(a):
    out = RUNS / a.name; out.mkdir(parents=True, exist_ok=True); cfg = dict(size=a.size, epochs=a.epochs, batch=a.batch, lr=a.lr, side=SIDE, draws=DRAWS, seed=SEED, base=BASE[a.size], data="SARDet-100K ships, clean_sardet.py", license="CC BY-NC 4.0"); f = out / "config.json"
    if f.exists() and json.loads(f.read_text(encoding="utf8")) != json.loads(json.dumps(cfg)): sys.exit("設定與先前的同名訓練不同，請換名稱")
    f.write_text(json.dumps(cfg, indent=1), encoding="utf8"); awake(True); torch.manual_seed(SEED); torch.set_float32_matmul_precision("high")
    R, V = load_split("train"), load_split("val"); m = model(a.size).cuda().train(); opt = torch.optim.AdamW(groups(m, a.lr), betas=(.9, .999), fused=True); ema = Ema(m); steps = DRAWS // a.batch; total = steps * a.epochs; first = 0; ck = out / "last.pt"; log = out / "log.jsonl"
    def score(ep, info):
        """在另一個程序評估並記錄一輪。這台電腦在訓練程序內釋放 GPU 記憶體後再評估，會發生非法存取（可重現），因此分開執行。"""
        t = time.time(); w = out / f"ema_{ep:02}.pt"
        for k in range(3):
            q = subprocess.run([sys.executable, "-X", "utf8", str(H / "train.py"), "score", str(w), "--size", a.size], capture_output=True, text=True, encoding="utf8"); e = q.stdout.strip().splitlines()[-1:] if not q.returncode else []
            if e: e = json.loads(e[0]); break
            print(f"第 {ep} 輪評估失敗（第 {k + 1} 次）：{q.stderr[-300:]}", flush=True)
        else: return print(f"第 {ep} 輪沒有評估結果，權重保留在 {w.name}", flush=True)
        with open(log, "a", encoding="utf8") as h: h.write(json.dumps(dict(epoch=ep, **info, eval_s=round(time.time() - t), **e), ensure_ascii=False) + "\n")
        print(f"== 第 {ep} 輪：平均 AP50 {e['mean_ap50']:.3f} AP {e['mean_ap']:.3f}｜" + "，".join(f"{k} {v['ap50']:.3f}" for k, v in e["sources"].items()) + f"｜{info}", flush=True)
    if ck.exists():
        s = torch.load(ck, map_location="cuda", weights_only=True); m.load_state_dict(s["model"]); ema.m.load_state_dict(s["ema"]); ema.n = s["n"]; opt.load_state_dict(s["opt"]); first = s["epoch"]; print("已完成", first, "輪，接續", flush=True)
        if first not in ([json.loads(x)["epoch"] for x in open(log, encoding="utf8")] if log.exists() else []): score(first, s["info"])
    for ep in range(first, a.epochs):
        t = time.time(); tot = torch.zeros((), device="cuda"); bad = 0; g = torch.Generator("cuda").manual_seed(SEED + ep); torch.manual_seed(SEED + ep)
        for i, (x, b) in enumerate(batches(R, ep, a.batch, steps)):
            for q in opt.param_groups: q["lr"] = q["top"] * rate(ep * steps + i, total)
            loss = step(m, photometric(x.cuda(non_blocking=True), g), b).loss; opt.zero_grad(set_to_none=True); loss.backward(); n = torch.nn.utils.clip_grad_norm_(m.parameters(), .1)
            if not torch.isfinite(n):
                bad += 1
                if bad > 20: sys.exit("梯度多次非有限值，停止訓練")
                continue
            opt.step(); ema.update(m); tot += loss.detach()
            if i % 100 == 99: print(f"輪 {ep + 1} 步 {i + 1}/{steps} 損失 {tot.item() / (i + 1 - bad):.3f} {(time.time() - t) / (i + 1):.3f} 秒/步", flush=True)
        info = dict(loss=round(tot.item() / max(1, steps - bad), 3), skipped=bad, train_s=round(time.time() - t))
        save(ck, dict(model=m.state_dict(), ema=ema.m.state_dict(), n=ema.n, opt=opt.state_dict(), epoch=ep + 1, info=info)); save(out / f"ema_{ep + 1:02}.pt", ema.m.state_dict()); score(ep + 1, info)
    ema.m.save_pretrained(out / "model"); awake(False); print("訓練完成", flush=True)


def speed(a):
    R = load_split("train"); m = model(a.size).cuda().train(); opt = torch.optim.AdamW(groups(m, a.lr), fused=True); ema = Ema(m); g = torch.Generator("cuda").manual_seed(0); L = []; W = 0; t = time.time()
    it = batches(R, 0, a.batch, 60)
    for i in range(60):
        t0 = time.time(); x, b = next(it); W += (time.time() - t0) * (i >= 15); o = step(m, photometric(x.cuda(), g), b); opt.zero_grad(); o.loss.backward(); torch.nn.utils.clip_grad_norm_(m.parameters(), .1); opt.step(); ema.update(m); L.append(o.loss.item())
        if i == 14: t = time.time()
    s = (time.time() - t) / 45; print(f"{a.size} 批次 {a.batch}：{s:.3f} 秒/步（等資料 {W / 45:.3f}），{a.batch / s:.0f} 張/秒，每輪 {DRAWS / a.batch * s / 60:.1f} 分，記憶體 {torch.cuda.max_memory_allocated() / 2**30:.1f} GB，損失 {np.mean(L[:10]):.2f}→{np.mean(L[-10:]):.2f}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); p.add_argument("what", choices=("run", "speed", "eval", "score")); p.add_argument("name", nargs="?"); p.add_argument("--size", choices=BASE, default="small"); p.add_argument("--epochs", type=int, default=30); p.add_argument("--batch", type=int, default=32); p.add_argument("--lr", type=float, default=2e-4); a = p.parse_args()
    if a.what == "speed": return speed(a)
    if not a.name: p.error("需要名稱")
    if a.what == "run": return run(a)
    if a.what == "score":   # 供 run 呼叫：評估一份 EMA 權重，最後一行輸出 JSON
        m = model(a.size).cuda(); m.load_state_dict(torch.load(a.name, map_location="cuda", weights_only=True)); return print(json.dumps(evaluate(m, load_split("val"))))
    from transformers import DFineForObjectDetection as M
    print(json.dumps(evaluate(M.from_pretrained(RUNS / a.name / "model").cuda(), load_split("val")), ensure_ascii=False, indent=1))


if __name__ == "__main__": main()
