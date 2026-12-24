"""彙整 raw.jsonl：python summarize.py。平移階段的 first 無效（沿用縮放階段的計時器），不採用。"""
import json
from pathlib import Path
from statistics import median
H = Path(__file__).resolve().parent
rows = [json.loads(l) for l in (H / "raw.jsonl").read_text(encoding="utf-8").splitlines()]
out = ["scene,phase,metric,version,n,median,min,max"]
for s in sorted({r["scene"] for r in rows}):
    for phase in ("zoom", "pan"):
        for k in ("filled", "refined", "MB"):
            for v in ("old", "new"):
                x = [r[phase][k] for r in rows if r["scene"] == s and r["version"] == v and phase in r]
                if x:
                    out.append(f"{s},{phase},{k},{v},{len(x)},{median(x):.2f},{min(x):.2f},{max(x):.2f}")
(H / "summary.csv").write_text("\n".join(out) + "\n", encoding="utf-8")
print("\n".join(out))
print("rows", len(rows), "failed", [r for r in rows if "failed" in r], "http/page errors", [r["errors"] for r in rows if r.get("errors")])
