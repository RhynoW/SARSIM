"""Umbra 公開 SICD 影像 → 地距縮圖與拍攝條件：python overview.py <SICD 資料夾> <輸出資料夾>（需要 sarpy，MIT 授權；影像 Umbra，CC BY 4.0）

縮圖向下為遠離雷達、向右為方位；地距假設地面水平，未做地形校正。"""
import json, math, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import cv2, numpy as np
SIDE = 1400


def one(job):
    from sarpy.io.complex.converter import open_complex
    p, out = job; r = open_complex(str(p)); m = r.sicd_meta; c = m.SCPCOA; a = np.abs(r[:, :]).astype("float32") ** 2; dr, da = m.Grid.Row.SS / math.sin(math.radians(c.IncidenceAng)), m.Grid.Col.SS; g = max(a.shape[0] * dr, a.shape[1] * da) / SIDE
    k = max(1, int(g / max(dr, da))); q = np.sqrt(cv2.resize(cv2.blur(a, (max(1, round(g / da)), max(1, round(g / dr)))), (round(a.shape[1] * da / g), round(a.shape[0] * dr / g)), interpolation=cv2.INTER_LINEAR)); v = q[q > 0]; lo, hi = np.percentile(v, (2, 99.5)); cv2.imwrite(str(Path(out) / (p.stem[:12] + ".jpg")), (np.clip((q - lo) / (hi - lo), 0, 1) ** .6 * 255).astype("uint8"))
    s = m.GeoData.SCP.LLH; return dict(id=p.stem[:12], time=str(m.Timeline.CollectStart)[:19], lat=round(s.Lat, 4), lon=round(s.Lon, 4), incidence=round(c.IncidenceAng, 2), look=c.SideOfTrack, azimuth_to_radar=round(c.AzimAng, 1), layover_azimuth=round(c.LayoverAng, 1), plane=m.Grid.ImagePlane, grid=m.Grid.Type, algo=m.ImageFormation.ImageFormAlgo, shape=list(a.shape), pixel=[round(dr, 4), round(da, 4)], res=[round(m.Grid.Row.ImpRespWid, 3), round(m.Grid.Col.ImpRespWid, 3)], pol=m.ImageFormation.TxRcvPolarizationProc, metres_per_px=round(g, 3))


if __name__ == "__main__":
    src, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(4) as pool: R = list(pool.map(one, [(p, out) for p in sorted(src.glob("*_SICD.nitf"))]))
    (out / "scenes.json").write_text(json.dumps(R, indent=1), encoding="utf8"); [print(x["id"], x["time"], x["lat"], x["lon"], x["incidence"], x["look"], x["grid"], x["algo"], x["res"], x["pol"], x["metres_per_px"]) for x in R]
