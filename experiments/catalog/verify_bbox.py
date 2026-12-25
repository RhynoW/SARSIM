"""以 Shapely 獨立核對地圖範圍查詢：python verify_bbox.py（固定種子，每景 20 個框，多數落在足跡邊緣附近）"""
import random, sys
from pathlib import Path
from shapely.geometry import box, shape
R = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(R / "iceye_web"))
from catalog import covers, load_local, overlaps  # noqa: E402
rng = random.Random(17); n = wrong = only_rectangle = 0
for s in load_local(R / "data").values():
    g = shape(s["footprint"]); w, so, e, no = s["_bounds"]
    for _ in range(20):
        x, y = rng.uniform(w, e), rng.uniform(so, no); a, b = (rng.uniform(.001, .3) * d for d in (e - w, no - so)); q = (x - a, y - b, x + a, y + b); new, true = overlaps(s["_bounds"], q) and covers(s["footprint"], q), g.intersects(box(*q)); n += 1; wrong += new != true; only_rectangle += overlaps(s["_bounds"], q) and not true
print(f"{n} 個框：新判定與 Shapely 不同 {wrong} 個；舊判定（外接矩形）誤列 {only_rectangle} 個")
