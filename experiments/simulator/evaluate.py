"""不提供寬度時，建模推估的比例有多準？python evaluate.py build <暫存資料夾>（12 級，需要 GPU，約 30 分鐘）；python evaluate.py score <暫存資料夾>

1. 寬長比：建模時不給寬度、不人工指定，結果與公開資料的長寬比較。寬長比沒有參與建模，屬於獨立檢查。
2. 留一張照片：選模與比例修正只用其餘照片，再量未使用的那張的輪廓吻合度（至少三張照片的艦級）。
   限制：各候選由單張照片產生，因此不會選用由被保留照片產生的候選。"""
import json, subprocess, sys
from pathlib import Path
import numpy as np
H = Path(__file__).resolve().parent; S = H.parents[1] / "simulator"; T = Path(sys.argv[2]).resolve(); sys.path.insert(0, str(S))
F = json.loads((S / "fleet.json").read_text(encoding="utf8"))["classes"]


def build():
    for c in F:
        P = sorted((S / "examples" / c.get("folder", c["id"])).glob("[1-9].png")); bow = [p["bow"] for p in c["photos"]] or c["local_photos"]; d = T / c["id"]; d.mkdir(parents=True, exist_ok=True)
        if (d / "result.json").exists(): continue
        r = subprocess.run([sys.executable, "-X", "utf8", str(S / "build_model.py"), str(d), "--bow=" + ",".join(bow), *(["--symmetric=1"] if c.get("symmetric") else []), *map(str, P)], capture_output=True, text=True, encoding="utf8")
        if r.returncode: print(c["id"], "失敗", r.stderr[-300:], flush=True); continue
        (d / "result.json").write_text(r.stdout.strip().splitlines()[-1], encoding="utf8"); print(c["id"], "完成", flush=True)


def score():
    from PIL import Image
    from agree import mask_of, proportions, score as match
    from build_model import sampled
    R = []
    for c in F:
        d = T / c["id"]
        if not (d / "result.json").exists(): continue
        r = json.loads((d / "result.json").read_text(encoding="utf8")); C = r["candidates"]; n = len(C); e = C[r["chosen"]]["extent"]; true = c["dims"][1] / c["dims"][0]
        row = dict(id=c["id"], photos=n, true=round(true, 4), estimated=round(e[1] / e[0], 4), error_percent=round((e[1] / e[0] / true - 1) * 100, 1), height_ratio=round(e[2] / e[0], 4), used=C[r["chosen"]]["mean"])
        if n >= 3:
            M = [mask_of(Image.open(d / f"photo_{k:02}.png")) for k in range(n)]; V = []
            for k in range(n):
                z = np.load(d / f"mesh_{k:02}.npz"); V.append((z["v"] / [1, *C[k]["correct"]], z["f"]))      # 還原比例修正
            Q = [match(sampled(*v), M) for v in V]; held = []
            for k in range(n):
                rest = [j for j in range(n) if j != k]; b = max(rest, key=lambda j: np.mean([Q[j][i] for i in rest])); w, h, _ = proportions(sampled(*V[b]), [M[i] for i in rest]); held.append(match(sampled(V[b][0] * [1, w, h], V[b][1]), [M[k]])[0])
            row.update(held_out=held, held_out_mean=round(float(np.mean(held)), 4))
        R.append(row); print(row, flush=True)
    x = np.abs([r["error_percent"] for r in R]); y = [v for r in R for v in r.get("held_out", [])]
    out = dict(classes=len(R), beam_error_percent=dict(median=round(float(np.median(x)), 1), max=float(x.max()), within_15=int((x <= 15).sum())), held_out=dict(photos=len(y), mean=round(float(np.mean(y)), 4), min=min(y)), rows=R)
    (H / "results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"); print({k: v for k, v in out.items() if k != "rows"})


build() if sys.argv[1] == "build" else score()
