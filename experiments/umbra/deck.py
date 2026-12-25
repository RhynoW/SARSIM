"""平坦甲板有多亮：python deck.py <ships.py cut 的輸出資料夾>。真實三艘與同型模擬，各用人工框選的甲板、上層建築與海面。"""
import json, sys
from pathlib import Path
import cv2, numpy as np
R = Path(__file__).resolve().parents[2] / "simulator"; sys.path.insert(0, str(R)); from sar import Shot, simulate  # noqa: E402


def report(name, a, deck, upper, sea):
    m = [a[y0:y1, x0:x1].mean() for x0, x1, y0, y1 in (deck, upper, sea)]; print(name, "甲板比海面亮", round(float(10 * np.log10(m[0] / m[2])), 1), "dB；上層建築比甲板亮", round(float(10 * np.log10(m[1] / m[0])), 1), "dB")


for k, *b in (("A", (345, 400, 153, 166), (170, 300, 150, 185), (100, 500, 290, 350)), ("B", (390, 460, 155, 164), (200, 340, 140, 180), (100, 500, 290, 350)), ("C", (75, 190, 235, 262), (250, 360, 145, 175), (100, 500, 310, 350))): report("真實 " + k, np.load(Path(sys.argv[1]) / f"ship{k}.npy"), *b)
for f, h, *b in (("071", 172.2, (375, 465, 122, 138), (190, 330, 140, 160), (100, 500, 20, 80)), ("075", 169.7, (440, 510, 140, 155), (280, 390, 130, 140), (100, 500, 20, 80))):
    p, m = next((p, m) for p in R.glob("models/*/meta.json") if (m := json.loads(p.read_text(encoding="utf8"))).get("fleet") == f); z = np.load(p.parent / f"mesh_{m['chosen']:02}.npz"); q = simulate(z["v"] @ np.array(m["turn"], float).T, z["f"], m["dims"], Shot(incidence=48.12, heading=h, range_res=1., azimuth_res=.975, looks=2, skew=.313))
    report("模擬 " + f, cv2.resize(q["power"].astype("float32"), None, fx=q["px"][1] / .5, fy=q["px"][0] / .5, interpolation=cv2.INTER_AREA), *b)
