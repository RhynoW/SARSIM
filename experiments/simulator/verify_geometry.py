"""以軌道資料獨立檢查「加入模型」使用的雷達方向與入射角：python verify_geometry.py [每類景數]（需連網）

功能本身由控制點與近、遠端入射角推得幾何（simulator/place.py）。這裡另由衛星位置與速度算出零都卜勒時刻的視線，兩者互相比較。
每景取近端 5%、中央、遠端 95% 三點；依左右視與成像模式分層隨機抽景，種子固定。"""
import json, math, random, sys
from datetime import datetime
from pathlib import Path
import numpy as np
R = Path(__file__).resolve().parents[2]; sys.path[:0] = [str(R / "iceye_web"), str(R / "simulator")]
from catalog import find_data_dir, load_local  # noqa: E402
from imagery import Viewer, product_properties  # noqa: E402
from place import geometry  # noqa: E402
A, E2 = 6378137., 6.69437999014e-3


def line_of_sight(p, lon, lat, h):
    """零都卜勒時刻由衛星指向地面點的方位角與當地入射角（度）。"""
    S = p["iceye:orbit_states"]; t = np.array([datetime.fromisoformat(s["time"].replace("Z", "+00:00")).timestamp() for s in S]); t -= t[0]; X, V = (np.array([s[k] for s in S], float) for k in ("position", "velocity")); f, l = math.radians(lat), math.radians(lon); n = A / math.sqrt(1 - E2 * math.sin(f) ** 2)
    g = np.array([(n + h) * math.cos(f) * math.cos(l), (n + h) * math.cos(f) * math.sin(l), (n * (1 - E2) + h) * math.sin(f)]); d = ((g - X) * V).sum(1); k = int(np.clip(np.searchsorted(-d, 0) - 1, 0, len(t) - 2)); w = d[k] / (d[k] - d[k + 1])
    v = g - (X[k] + w * (X[k + 1] - X[k])); east, up = np.array([-math.sin(l), math.cos(l), 0]), np.array([math.cos(f) * math.cos(l), math.cos(f) * math.sin(l), math.sin(f)]); north = np.cross(up, east)
    return math.degrees(math.atan2(v @ east, v @ north)) % 360, math.degrees(math.acos(-(v @ up) / np.linalg.norm(v))), bool(0 <= w <= 1)


def main(each=3):
    scenes = [s for s in load_local(find_data_dir()).values() if "grd-json" in s["assets"]]; random.Random(1).shuffle(scenes); view = Viewer(None); got, rows = {}, []
    for s in scenes:
        if len(got) == 6 and min(got.values()) >= each or len(rows) > 400: break
        if s["mode"] not in ("spotlight", "stripmap", "scan") or min(got.get((s["mode"], q), 0) for q in ("left", "right")) >= each: continue
        try:
            p = product_properties(s, s["assets"]["grd-cog"]); key = s["mode"], p["sar:observation_direction"]
            if got.get(key, 0) >= each: continue
            q = view.product(s, "GRD")
            for name, f in (("near", .05), ("centre", .5), ("far", .95)):
                lon, lat = (float(x[0]) for x in q.locator.to_lonlat(np.array([f * q.shape[0]]), np.array([q.shape[1] / 2]))); g = geometry(q, p, lon, lat); az, inc, inside = line_of_sight(p, lon, lat, q.locator.gcp_height)
                rows.append(dict(scene=s["id"], mode=s["mode"], look=key[1], orbit=p.get("sat:orbit_state"), place=name, direction_error=round((g["away"] - az + 180) % 360 - 180, 3), incidence_error=round(g["incidence"] - inc, 3), in_orbit_span=inside)); print(rows[-1])
            got[key] = got.get(key, 0) + 1
        except (OSError, KeyError, ValueError) as e: print("略過", s["id"], repr(e)[:120])
    ok = [r for r in rows if r["in_orbit_span"]]; out = dict(scenes=len({r["scene"] for r in ok}), points=len(ok), outside_orbit_span=len(rows) - len(ok), groups={" ".join(k): v for k, v in sorted(got.items())})
    for k in ("direction_error", "incidence_error"):
        for where in ("near", "centre", "far"): v = np.abs([r[k] for r in ok if r["place"] == where]); out[f"{k}_{where}"] = dict(median=round(float(np.median(v)), 3), max=round(float(v.max()), 3))
    print(json.dumps(out, ensure_ascii=False, indent=1)); Path(__file__).with_suffix(".json").write_text(json.dumps(dict(summary=out, rows=rows), indent=1), encoding="utf8")


if __name__ == "__main__": main(*map(int, sys.argv[1:]))
