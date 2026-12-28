"""匯入寄回的標註檔：python import_labels.py 檔案.json [--scan]

檢查後寫入 labels/<代號>/；掃描練習加上 --scan，寫入 labels_scan/<代號>/。不會覆蓋在本機標註的結果，也不會以舊檔蓋掉新檔。"""
import json, os, sys
from pathlib import Path
from label_app import WHO, check
H = Path(__file__).resolve().parent


def load(path, tasks=H / "tasks.json", store=H / "labels"):
    tasks = {t["scene"]: t for t in json.loads(Path(tasks).read_text(encoding="utf-8"))}
    try: j = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError): raise SystemExit("檔案無法讀取或不完整，請對方重新下載並寄回")
    who = str(j.get("who", "")).upper(); docs = j.get("scenes") or [j]
    if not WHO.fullmatch(who): raise SystemExit("檔案沒有有效的標註代號")
    plan = []
    for d in docs:  # 先全部檢查，再寫入
        t = tasks.get(d.get("scene"))
        if not t: raise SystemExit(f"不屬於工作清單的場景：{d.get('scene')}")
        check(d, t)
        if d.get("image_version") != t["image"]["version"]: raise SystemExit(f"{t['title']}：影像換算版本不同，不能直接比較")
        f = Path(store) / who / f"{d['scene']}.json"; old = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
        if old and not old.get("imported"): raise SystemExit(f"代號 {who} 已在本機標註過，拒絕覆蓋。請確認兩人的代號不同。")
        plan.append((t, d, f, old))
    for t, d, f, old in plan:
        done = f"{sum(bool(c.get('done')) for c in d['cells'].values())}/{len(t['cells'])} 格，{sum(b['kind'] == 'ship' for b in d['boxes'])} 艘"
        if old and old.get("rev", 0) >= d.get("rev", 0): print(f"{t['title']}：現有版本相同或較新，略過"); continue
        f.parent.mkdir(parents=True, exist_ok=True)
        if f.exists(): os.replace(f, f.with_suffix(".bak"))
        f.write_text(json.dumps({**d, "who": who, "imported": True}, ensure_ascii=False, indent=1), encoding="utf-8"); print(f"{t['title']}：已匯入，{done}")


if __name__ == "__main__": load(sys.argv[1], **(dict(tasks=H / "tasks_scan.json", store=H / "labels_scan") if "--scan" in sys.argv else {}))
