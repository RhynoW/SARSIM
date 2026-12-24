"""由 screening.csv、cells.json 產生試標工作清單 tasks.json：python make_tasks.py

每景外海格超過上限時隨機抽樣（固定種子，不看有沒有船），避免挑到「好標」的格子。
試標地點已被看過，之後只能放進訓練集，不得作為測試集。"""
import csv, json, random, sys
from pathlib import Path
H = Path(__file__).resolve().parent
sys.path.insert(0, str(H.parent / "iceye_web"))
from catalog import find_data_dir, load_local  # noqa: E402
from imagery import Viewer  # noqa: E402
DATA = find_data_dir()
CAP = 20
PILOT = [  # 場景編號、顯示名稱、選入原因
    ("6934719", "巴拿馬 巴爾博亞外海", "大船錨地"), ("4770346", "秘魯 卡亞俄外海", "中小型船、晃動散焦"), ("10399690", "新加坡周邊", "條帶模式、船多"),
    ("10286976", "希臘 科林斯灣", "船少的海面"), ("3050291", "南非 開普敦外海", "大浪，容易誤認")]


def image(viewer, scene):
    """固定每景的顯示方式：一份涵蓋三種明暗的灰階，以及放大上限（圖磚約為原始像素的 1–2 倍大小）。"""
    i = viewer.product(scene, "GRD").info(); lo, span = i["low"], i["high"] - i["low"]
    keep = {k: i[k] for k in ("version", "low", "high", "calibrated", "bounds", "pixel_size")}
    return dict(keep, view=dict(low=round(lo - .05 * span, 1), high=round(lo + 1.25 * span, 1), zoom=i["max_zoom"] - 1))


def main():
    scenes, viewer = load_local(DATA), Viewer(DATA + "/iceye")
    rows = {r["scene"]: r for r in csv.DictReader((H / "screening.csv").open(encoding="utf-8-sig"))}
    cells = json.loads((H / "cells.json").read_text(encoding="utf-8")); out = []
    for n, (key, title, why) in enumerate(PILOT, 1):
        scene = next(s for s in cells if f"_{key}_" in s); r = rows[scene]
        c = [x for x in cells[scene] if x["zone"] == "外海"]
        if len(c) > CAP: keep = {x["id"] for x in random.Random(key).sample(c, CAP)}; c = [x for x in c if x["id"] in keep]
        out.append(dict(scene=scene, order=n, title=title, why=why, group=r["group"], use="pilot", time=r["time"], mode=r["mode"], image=image(viewer, scenes[scene]), cells=c))
        print(n, title, r["group"], r["mode"], len(c), "格")
    if len({t["group"] for t in out}) != len(out): raise SystemExit("試標場景的地點重複")
    (H / "tasks.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__": main()
