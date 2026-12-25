"""陰影長度與公式的差，兩個入射角各算一次：python shadow_stack.py <tank_heights.py 的輸出資料夾>

各座槽依疊掩量得的中心、半徑、槽高，把陰影邊界移到「公式預測位置＝0」，跨槽取中位數後找由暗轉亮的位置。
槽的挑選只看圓環擬合（分數、槽高未碰到搜尋邊界、半徑 >35 m），不看陰影。± 為對槽重抽樣 1000 次的標準差。
半徑敏感度：槽底弧固定時，半徑少估 1 m，陰影終點的預測會短 2 m。"""
import json, math, pickle, sys
from pathlib import Path
import numpy as np
from scipy.ndimage import map_coordinates
HALF, STEP, D = 120, .75, np.arange(-14, 16, .5); G = np.radians(np.r_[np.arange(-48, -11, 3), np.arange(12, 49, 3)]); W = 10


def edge(z): return D[max(range(W, len(D) - W), key=lambda k: z[k:k + W].mean() - z[k - W:k].mean())]


def main(folder):
    d = json.loads((folder / "tanks.json").read_text(encoding="utf8")); rng = np.random.default_rng(0); out = {}
    for name, s in d.items():
        crops = pickle.load(open(folder / f"{name}.pkl", "rb")); T = math.tan(math.radians(s["incidence"])); ok = [t for t in s["tanks"] if t["score"] > 1.1 and 19.2 < t["height"] < 26.8 and t["radius"] > 35]; row = {}
        for label, dr in (("measured_radius", 0), ("radius_minus_1", -1), ("radius_plus_1", 1)):
            P = []
            for t in ok:
                (cx, cy), r, H = t["center"], t["radius"], t["height"]; cy, r = cy + dr, r + dr      # 固定槽底近側弧
                P.append([map_coordinates(np.minimum(crops[t["tank"]], 3.), [(cy + r * math.cos(g) + H * T + D + HALF) / STEP, (cx + r * math.sin(g) + 0 * D + HALF) / STEP], order=1, mode="nearest") for g in G])
            P = np.array(P); f = lambda i: edge(np.median(P[i], 0).mean(0)); row[label] = float(f(np.arange(len(P))))
            if not dr: b = [f(rng.integers(0, len(P), len(P))) for _ in range(1000)]; row["bootstrap_sd"] = round(float(np.std(b)), 1); row["bootstrap_95"] = np.percentile(b, [2.5, 97.5]).tolist(); print(name, "剖面", np.median(P, 0).mean(0)[::4].round(2))
        out[name] = dict(incidence=s["incidence"], tanks=len(ok), radius_median=round(float(np.median([t["radius"] for t in ok])), 1), height_median=round(float(np.median([t["height"] for t in ok])), 1), shadow_minus_formula=row); print(name, out[name])
    (Path(__file__).parent / "shadow_stack.json").write_text(json.dumps(out, indent=1), encoding="utf8")


if __name__ == "__main__": main(Path(sys.argv[1]))
