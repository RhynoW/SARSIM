"""以船型典型寬長比推估寬度，有多準？python -X utf8 beam_check.py（數秒，不需 GPU）

比例取自 simulator/beam.json（不含艦艇庫的船），用艦艇庫 12 級的公開尺寸檢驗，並與只靠照片的結果（results.json）比較。
船型由人工指定；選錯船型時誤差會變大。艦艇庫沒有商船，商船比例改以留一法檢查。"""
import json
from pathlib import Path
import numpy as np
H = Path(__file__).resolve().parent; S = H.parents[1] / "simulator"; T = json.loads((S / "beam.json").read_text(encoding="utf8"))["types"]
KIND = {"001": "carrier", "002": "carrier", "003": "carrier", "075": "helo", "076": "helo"}
R = {k: np.array([s["beam"] / s["length"] for s in t["ships"]]) for k, t in T.items()}; old = {r["id"]: r["error_percent"] for r in json.loads((H / "results.json").read_text(encoding="utf8"))["rows"]}
summary = lambda x: dict(median=round(float(np.median(np.abs(x))), 1), max=round(float(np.max(np.abs(x))), 1), within_15=int((np.abs(x) <= 15).sum()), count=len(x))
rows = [dict(id=c["id"], type=(k := KIND.get(c["id"], "surface")), true=round(c["dims"][1] / c["dims"][0], 4), typical=round(float(np.median(R[k])), 4), error_percent=round(float((np.median(R[k]) / (c["dims"][1] / c["dims"][0]) - 1) * 100), 1), photo_only_error_percent=old[c["id"]]) for c in json.loads((S / "fleet.json").read_text(encoding="utf8"))["classes"]]
loo = {k: summary([(np.median(np.delete(r, i)) / r[i] - 1) * 100 for i in range(len(r))]) for k, r in R.items()}
out = dict(typical=summary([r["error_percent"] for r in rows]), photo_only=summary([r["photo_only_error_percent"] for r in rows]), leave_one_out=loo, rows=rows)
(H / "beam_check.json").write_text(json.dumps(out, indent=1), encoding="utf8")
for r in rows: print(*r.values())
print({k: v for k, v in out.items() if k != "rows"})
