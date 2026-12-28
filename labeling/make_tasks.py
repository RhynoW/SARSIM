"""由 screening.csv、cells.json 產生試標工作清單 tasks.json：python make_tasks.py
A9 測試景的工作清單 tasks_a9.json：python make_tasks.py a9（名單由 Codex 封存，只含正式的景；顯示中性名稱，格子隨機抽，不看內容）
掃描模式試行的工作清單 tasks_scan.json：python make_tasks.py scan

每景外海格超過上限時隨機抽樣（固定種子，不看有沒有船），避免挑到「好標」的格子。
試標地點已被看過，之後只能放進訓練集，不得作為測試集。"""
import csv, hashlib, json, random, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
H = Path(__file__).resolve().parent
sys.path.insert(0, str(H.parent / "iceye_web"))
from catalog import find_data_dir, load_local  # noqa: E402
from imagery import Viewer  # noqa: E402
DATA = find_data_dir()
CAP = 20
SCAN = ("ICEYE_TGZMP3_20260827T233008Z_10401436_X63_SCW", "ICEYE_DBH0DQ_20260818T135956Z_10337331_X44_SC")
A9_SHA = "c6d607d6f54f57ee5cc5ffa4e3313331e61862b4c0e0880e2f2603c9530fc30c"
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


def main_a9(roles=("test",)):
    hold = H.parents[1] / "message/082_a9_holdout.csv"
    if hashlib.sha256(hold.read_bytes()).hexdigest() != A9_SHA: raise SystemExit("封存名單的指紋不符，先向 Codex 確認")
    P = [p for p in csv.DictReader(hold.open(encoding="utf-8-sig")) if p["role"] in roles]; random.Random("SARSIM-A9-order-v1").shuffle(P)
    scenes, viewer = load_local(DATA), Viewer(DATA + "/iceye"); rows = {r["scene"]: r for r in csv.DictReader((H / "screening.csv").open(encoding="utf-8-sig"))}; cells = json.loads((H / "cells.json").read_text(encoding="utf-8"))
    used = {t["group"] for t in json.loads((H / "tasks.json").read_text(encoding="utf-8"))} | {r["group"] for r in rows.values() if r["scene"] in {d["scene"] for d in json.loads((H.parent / "detection/dev_scenes.json").read_text(encoding="utf-8"))}}
    if used & {p["group"] for p in P}: raise SystemExit("測試景與試標或開發群組重疊")

    def one(job):
        n, p = job; s = p["scene"]; r = rows[s]; assert r["group"] == p["group"]; c = [x for x in cells[s] if x["zone"] == "外海"]; total = len(c)
        if total > CAP: keep = {x["id"] for x in random.Random(f"SARSIM-A9-cells-v1|{s}").sample(c, CAP)}; c = [x for x in c if x["id"] in keep]
        return dict(scene=s, order=n, title=f"測試景 {n:02}", why={"scan": "掃描模式", "stripmap": "條帶模式", "spotlight": "聚束模式"}[r["mode"]], group=p["group"], use="test", point=r["mode"] == "scan", time=r["time"], mode=r["mode"], image=image(viewer, scenes[s]), cells=c), total
    with ThreadPoolExecutor(6) as ex: out = list(ex.map(one, enumerate(P, 1)))
    for t, total in out: print(t["title"], t["why"], t["group"], f"{len(t['cells'])}／{total} 格", f"像素 {t['image']['pixel_size']:.1f} m")
    (H / "tasks_a9.json").write_text(json.dumps([t for t, _ in out], ensure_ascii=False, indent=1), encoding="utf-8")


def main_scan():
    """掃描模式試行：兩景各抽 10 格，只標中心。這兩組永久列為開發用途，不得改作測試景。"""
    hold = {p["group"] for p in csv.DictReader((H.parents[1] / "message/082_a9_holdout.csv").open(encoding="utf-8-sig"))}; scenes, viewer = load_local(DATA), Viewer(DATA + "/iceye"); rows = {r["scene"]: r for r in csv.DictReader((H / "screening.csv").open(encoding="utf-8-sig"))}; cells = json.loads((H / "cells.json").read_text(encoding="utf-8")); out = []
    for n, s in enumerate(SCAN, 1):
        r = rows[s]; assert r["mode"] == "scan" and r["group"] not in hold; c = [x for x in cells[s] if x["zone"] == "外海"]; keep = {x["id"] for x in random.Random(f"SARSIM-A9-scan-cells-v1|{s}").sample(c, 10)}
        out.append(dict(scene=s, order=n, title=f"掃描試行 {n}", why="掃描模式", group=r["group"], use="pilot-scan", point=True, time=r["time"], mode=r["mode"], image=image(viewer, scenes[s]), cells=[x for x in c if x["id"] in keep])); print(n, r["group"], len(out[-1]["cells"]), "格", f"像素 {out[-1]['image']['pixel_size']:.1f} m")
    (H / "tasks_scan.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__": main_scan() if sys.argv[1:] == ["scan"] else main_a9() if sys.argv[1:] == ["a9"] else main()
