"""把可公開的模型匯出給公開網站：python simulator/export_public.py [輸出資料夾]（預設 simulator/public_models/，不進版本庫）

只收每張照片都註明作者與授權（CC BY、CC BY-SA 或公有領域）的艦艇庫模型；自備照片建立的模型一律不匯出。
每個模型只留採用的網格、縮小的去背照片與來源紀錄。模型是照片的衍生物，依照片的授權釋出，見 LICENSES.md。
輸出資料夾必須是空的或不存在，避免留下已撤回的模型。"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

H = Path(__file__).resolve().parent
ALLOWED = ("CC BY 4.0", "CC BY-SA 4.0", "Public domain")
KEEP = ("id", "name", "created", "photos", "state", "text", "done", "turn", "dims", "known", "given", "candidates", "chosen", "fleet", "prefer", "symmetric", "credits")


def shareable(model, entry):
    credits = model.get("credits") or []
    return (not model.get("source") and not entry.get("local_photos") and len(credits) == model["photos"] > 0
            and all(x["license"] in ALLOWED and x["author"] and x["page"] for x in credits))


def newest_models():
    fleet = {c["id"]: c for c in json.loads((H / "fleet.json").read_text(encoding="utf8"))["classes"]}
    latest = {}
    for f in (H / "models").glob("*/meta.json"):
        m = json.loads(f.read_text(encoding="utf8"))
        entry = fleet.get(m.get("fleet"))
        if not entry or not shareable(m, entry):
            print("不匯出：", m["name"])
        elif m["state"] == "ready" and m["dims"] and (m["fleet"] not in latest or m["created"] > latest[m["fleet"]][0]["created"]):
            latest[m["fleet"]] = m, f.parent
    return [latest[k] for k in sorted(latest, reverse=True)]


def main(out):
    if out.exists() and any(out.iterdir()):
        sys.exit(f"{out} 不是空的，請指定新的輸出資料夾")
    lines = ["# 模型的照片來源與授權", "",
             "三維模型由下列照片自動推測而成（去背、裁切、推測看不到的面），不是測繪資料。模型與去背照片依原照片授權釋出；"
             "含 CC BY-SA 4.0 照片的模型以 CC BY-SA 4.0 釋出。", ""]
    models = newest_models()
    for m, source in models:
        folder = out / m["id"]
        folder.mkdir(parents=True)
        (folder / "meta.json").write_text(json.dumps({**{k: m[k] for k in KEEP if k in m}, "shots": []}, ensure_ascii=False, indent=1), encoding="utf8")
        name = f"mesh_{m['chosen']:02}.npz"
        z = np.load(source / name)
        np.savez_compressed(folder / name, v=z["v"], f=z["f"], c=z["c"])
        for k in range(m["photos"]):
            photo = Image.open(source / f"photo_{k:02}.png").convert("RGB")
            photo.thumbnail((480, 480))
            photo.save(folder / f"photo_{k:02}.png")
        lines += [f"## {m['name']}", ""]
        for k, x in enumerate(m["credits"]):
            link = f"（{x['license_url']}）" if x.get("license_url") else ""
            lines.append(f"- 照片 {k + 1}：{x['author']}，{x['license']}{link}，{x['page']}")
        lines.append("")
    (out / "LICENSES.md").write_text("\n".join(lines), encoding="utf8")
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file()) / 1e6
    print("匯出", len(models), "個模型，", round(size, 1), "MB")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else H / "public_models")
