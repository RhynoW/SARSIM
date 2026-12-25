"""平坦甲板有多亮：python deck.py <ships.py cut 的輸出資料夾>。真實三艘與同型模擬，各用人工框選的甲板、上層建築與海面。

模擬的框沿船身傾斜，避免切到船緣。平坦面的強度（sar.py 的 flat）只依 071（真實 A、B）選定：-22 dB，再低變化不到 1 dB；075（真實 C）沒有參與選定，用來檢驗。"""
import json, sys
from pathlib import Path
import cv2, numpy as np
R = Path(__file__).resolve().parents[2] / "simulator"; sys.path.insert(0, str(R)); import sar  # noqa: E402
SEA = 100, 500, 20, 80


def report(name, m): d = dict(deck_minus_sea=round(float(10 * np.log10(m[0] / m[2])), 1), upper_minus_deck=round(float(10 * np.log10(m[1] / m[0])), 1)); print(name, d); return d
def tilted(a, x0, x1, y, half, slope): return np.mean([a[int(round(y - slope * (x - x0))) - half:int(round(y - slope * (x - x0))) + half + 1, x].mean() for x in range(x0, x1)])


out = {}
for k, *b in (("A", (345, 400, 153, 166), (170, 300, 150, 185), (100, 500, 290, 350)), ("B", (390, 460, 155, 164), (200, 340, 140, 180), (100, 500, 290, 350)), ("C", (75, 190, 235, 262), (250, 360, 145, 175), (100, 500, 310, 350))):
    a = np.load(Path(sys.argv[1]) / f"ship{k}.npy"); out["real " + k] = report("真實 " + k, [a[y0:y1, x0:x1].mean() for x0, x1, y0, y1 in b])
for f, h, *b in (("071", 172.2, (385, 460, 136, 5, .137), (200, 330, 158, 8, .137)), ("075", 169.7, (440, 510, 149, 6, .18), (285, 385, 135, 4, 0.))):
    p, m = next((p, m) for p in R.glob("models/*/meta.json") if (m := json.loads(p.read_text(encoding="utf8"))).get("fleet") == f); z = np.load(p.parent / f"mesh_{m['chosen']:02}.npz"); now = sar.MATERIALS["metal"]["flat"]
    for flat in (0., -10., -14., -18., -22., -26.):
        sar.MATERIALS["metal"]["flat"] = flat; q = sar.simulate(z["v"] @ np.array(m["turn"], float).T, z["f"], m["dims"], sar.Shot(incidence=48.12, heading=h, range_res=1., azimuth_res=.975, looks=2, skew=.313)); a = cv2.resize(q["power"].astype("float32"), None, fx=q["px"][1] / .5, fy=q["px"][0] / .5, interpolation=cv2.INTER_AREA)
        out[f"simulated {f} flat {flat:g}"] = report(f"模擬 {f} flat={flat:g}{'（採用）' if flat == now else '（修正前）' if not flat else ''}", [tilted(a, *b[0]), tilted(a, *b[1]), a[SEA[2]:SEA[3], SEA[0]:SEA[1]].mean()])
    sar.MATERIALS["metal"]["flat"] = now
Path(__file__).with_suffix(".json").write_text(json.dumps(out, indent=1), encoding="utf8")
