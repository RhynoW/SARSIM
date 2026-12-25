"""把模型放進一景真實 SAR 影像：由該點的拍攝幾何模擬，再投影回地圖，並產生同比例的真實／模擬對照圖。

ICEYE GRD 以零都卜勒排列，列往下為遠離雷達（shadows-down），所以疊掩與陰影都沿列方向，不需要斜視修正。
Umbra 為斜視拍攝，疊掩另有橫向分量，每公尺高度的位移由產品的 sarsim:skew 提供；陰影仍沿列方向。
位置以影像上的顯示位置為準：與底圖一樣採用產品控制點的高度，沒有地形或海面高度修正。
模擬亮度未校準：以較暗的四分位把模擬背景對齊真實背景後，用相同的明暗範圍顯示。"""
import base64, math
import cv2, numpy as np
from scipy.ndimage import map_coordinates
from sar import Shot, simulate

CHIP = 900              # 對照圖最長邊（像素）


def metres(lat):
    """緯度 lat 處，一度經度與一度緯度的公尺數（WGS84）。"""
    p = math.radians(lat); return 111412.84 * math.cos(p) - 93.5 * math.cos(3 * p), 111132.95 - 559.82 * math.cos(2 * p) + 1.175 * math.cos(4 * p)


def incidence_at(centre, altitude_km, offset):
    """由場景中心的入射角（度）推算沿遠離雷達方向 offset 公尺處的入射角：球面地球、同一衛星高度。"""
    R, S = 6371e3, 6371e3 + altitude_km * 1e3; t = math.radians(centre); g = t - math.asin(R * math.sin(t) / S) + offset / R
    return math.degrees(math.atan2(S * math.sin(g), S * math.cos(g) - R))


def geometry(product, props, lon, lat):
    """該點的入射角、遠離雷達的方位角與解析度。地理編碼影像（北方朝上）由 sarsim:away 提供方位角。"""
    if props.get("iceye:orientation") != "shadows-down": raise ValueError("這一景沒有註明影像方向，無法模擬")
    near, far = props.get("iceye:incidence_angle_near"), props.get("iceye:incidence_angle_far"); mid = props.get("view:incidence_angle")
    if not (near and far): near = far = mid
    if not (near and 5 < near <= far < 80): raise ValueError("這一景沒有入射角資料，無法模擬")
    row, col = (float(v) for v in product.locator.to_pixel(lon, lat)); h, w = product.shape
    if not (0 <= row < h and 0 <= col < w): raise ValueError("模型位置不在影像內")
    f = row / h; x, y = product.locator.to_lonlat(np.array([row - 50, row + 50]), np.array([col, col])); ex, ny = metres(lat); a, b = (x[1] - x[0]) * ex, (y[1] - y[0]) * ny
    angle = near + (far - near) * f
    if props.get("sarsim:altitude_km"):      # 只有場景中心角度的影像（Capella）：依離中心的距離推算
        cx, cy = props["sarsim:centre"]; t = math.radians(props["sarsim:away"]); angle = incidence_at(mid, props["sarsim:altitude_km"], ((lon - cx + 180) % 360 - 180) * ex * math.sin(t) + (lat - cy) * ny * math.cos(t))
    if not 10 <= angle <= 70: raise ValueError(f"這一點的入射角為 {angle:.1f}°，超出可模擬的範圍（10°–70°）")
    r0, r1 = props.get("iceye:resolution_range_near"), props.get("iceye:resolution_range_far"); rr = r0 + (r1 - r0) * f if r0 and r1 else props.get("sar:resolution_range"); ra = props.get("sar:resolution_azimuth")
    if not (rr and ra): raise ValueError("這一景沒有解析度資料，無法模擬")
    return dict(incidence=round(angle, 2), skew=float(np.clip(props.get("sarsim:skew") or 0., -3, 3)), away=props.get("sarsim:away", round(math.degrees(math.atan2(a, b)) % 360, 2)), range_res=round(float(np.clip(rr, .1, 20)), 3), azimuth_res=round(float(np.clip(ra, .1, 20)), 3), looks=int(np.clip((props.get("sar:looks_range") or 1) * (props.get("sar:looks_azimuth") or 1), 1, 16)))


def outline(v, f, dims):
    """由上往下看的外形（公尺）：[[向前, 向右], …]。"""
    p = (v - (v.max(0) + v.min(0)) / 2)[:, :2] / np.ptp(v, axis=0)[:2]; n = 400; q = np.round((p + .5) * (n - 1) + 4).astype("int32"); m = np.zeros((n + 8, n + 8), "uint8")
    for t in q[np.asarray(f)]: cv2.fillConvexPoly(m, t, 1)
    c = max(cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0], key=cv2.contourArea); c = cv2.approxPolyDP(c, 1.5, True)[:, 0].astype(float); c = (c - 4) / (n - 1) - .5
    return np.c_[c[:, 0] * dims[0], -c[:, 1] * dims[1]].round(2).tolist()


def mercator(lat): return math.degrees(math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)))
def data_url(a): return "data:image/png;base64," + base64.b64encode(cv2.imencode(".png", a)[1]).decode()


def overlay(product, props, v, f, dims, lon, lat, heading, low=None, high=None, surface="sea", material="metal", draft=0.):
    """heading：船頭的真方位角（由北順時針）。回傳地圖疊圖、範圍與對照圖。"""
    for k, x in dict(經度=lon, 緯度=lat, 船頭方向=heading, 吃水=draft).items():
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x): raise ValueError(f"{k}須為數字")
    if not (-180 <= lon <= 180 and -85 <= lat <= 85): raise ValueError("經緯度超出範圍")
    g = geometry(product, props, lon, lat); flight = g["away"] - 90        # 一律用右視座標：行方向的方位角＝遠離雷達方向−90°；正側視時左視結果相同
    base = max(20 * g["range_res"], .18 * dims[0])      # 斜視時模擬範圍再加寬，旋轉後的對照圖四角才不缺
    rel = (heading - flight + 180) % 360 - 180; shot = Shot(incidence=g["incidence"], heading=round(rel, 3), range_res=g["range_res"], azimuth_res=g["azimuth_res"], looks=g["looks"], surface=surface, material=material, draft=draft, skew=g["skew"], margin=base + abs(g["skew"]) * (dims[2] - draft))
    R = simulate(v, f, dims, shot); r0, r1, a0, a1 = R["extent"]; pr, pa = R["px"]; P = R["power"]; nr, na = P.shape
    # 對照圖：真實與模擬取同一塊地面，船頭一律朝右、右舷朝下
    ex, ny = metres(lat); t = math.radians(g["away"]); away = math.sin(t) / ex, math.cos(t) / ny; along = math.sin(t - math.pi / 2) / ex, math.cos(t - math.pi / 2) / ny
    H = dims[2] - draft; th = math.radians(g["incidence"]); lay, shade = H / math.tan(th), H * math.tan(th); q = math.radians(rel); pad = base / 1.42      # 除以 √2：任何方位的四角仍在模擬範圍內
    side_lay = g["skew"] * H
    ends = [(-lay * math.sin(q) + side_lay * math.cos(q), lay * math.cos(q) + side_lay * math.sin(q)), (shade * math.sin(q), shade * -math.cos(q)), (0., 0.)]      # 疊掩、陰影在（向前、向左）方向的位移
    F0, F1 = -dims[0] / 2 + min(p for p, _ in ends) - pad, dims[0] / 2 + max(p for p, _ in ends) + pad; Q0, Q1 = -dims[1] / 2 + min(-p for _, p in ends) - pad, dims[1] / 2 + max(-p for _, p in ends) + pad
    step = max((F1 - F0) / CHIP, (Q1 - Q0) / CHIP, min(pr, pa)); qq, ff = np.meshgrid(np.arange(Q0, Q1 - step / 2, step) + step / 2, np.arange(F0, F1 - step / 2, step) + step / 2, indexing="ij")      # qq：向右舷，ff：向前
    rr, aa = ff * math.sin(q) + qq * math.cos(q), ff * math.cos(q) - qq * math.sin(q)
    dn, ok = product.sample(*product.locator.to_pixel(lon + rr * away[0] + aa * along[0], lat + rr * away[1] + aa * along[1])); cal = product.calibration; real = product.display(dn, cal)
    db = 10 * np.log10(np.maximum(cv2.blur(P, (max(1, round(step / pa)), max(1, round(step / pr)))) if step > 1.5 * min(pr, pa) else P, 1e-9)); chip = map_coordinates(db, [(rr - r0) / pr - .5, (aa - a0) / pa - .5], order=1, mode="nearest")
    away_from = lambda r, a: (np.hypot(r, a) > .5 * math.hypot(*dims[:2]) + max(shade, math.hypot(lay, side_lay)) + 3 * g["range_res"])
    far = away_from(rr, aa); far = far if far.sum() > 200 else (abs(qq) > abs(qq).max() - 6 * step) | (abs(ff) > abs(ff).max() - 6 * step); matched = bool(ok.mean() > .3); shift = float(np.percentile(real[ok], 25) - np.percentile(chip[far], 25)) if matched else 0.      # 取較暗的四分位：目標或旁邊的船很亮時仍對到背景
    lo, hi = product.stretch(cal); lo, hi = lo if low is None else low, hi if high is None else high
    if not (math.isfinite(lo) and math.isfinite(hi) and lo < hi): raise ValueError("對比下限必須小於上限")
    grey = lambda x: np.clip((x - lo) / (hi - lo) * 255, 0, 255).astype("uint8")
    # 地圖疊圖：重取樣到 Web Mercator，四邊淡出
    c = [(lon + r * away[0] + a * along[0], lat + r * away[1] + a * along[1]) for r in (r0, r1) for a in (a0, a1)]; W, E = min(x for x, _ in c), max(x for x, _ in c); S, N = min(y for _, y in c), max(y for _, y in c); mn, ms = mercator(N), mercator(S)
    px = max(min(pr, pa), (E - W) * ex / 1600, (N - S) * ny / 1600); w, h = max(2, round((E - W) * ex / px)), max(2, round((N - S) * ny / px)); x = (W + (np.arange(w) + .5) / w * (E - W) - lon) * ex; m = np.radians(mn + (np.arange(h) + .5) / h * (ms - mn)); y = (np.degrees(2 * np.arctan(np.exp(m)) - math.pi / 2) - lat) * ny; x, y = np.meshgrid(x, y)
    r, a = x * math.sin(t) + y * math.cos(t), -x * math.cos(t) + y * math.sin(t); img = grey(map_coordinates(db, [(r - r0) / pr - .5, (a - a0) / pa - .5], order=1, mode="nearest") + shift); fade = 8 * max(g["range_res"], g["azimuth_res"]); edge = np.minimum(np.minimum(r - r0, r1 - r), np.minimum(a - a0, a1 - a)); alpha = (np.clip(edge / fade, 0, 1) * 255).astype("uint8")
    side, fake = np.dstack([grey(real)] * 3), np.dstack([grey(chip + shift)] * 3); side[~ok] = (90, 70, 60); fake[(rr < r0) | (rr > r1) | (aa < a0) | (aa > a1)] = (90, 70, 60)
    return dict(image=data_url(np.dstack([img, img, img, alpha])), bounds=[[S, W], [N, E]], real=data_url(side), simulated=data_url(fake), metres=[round(ff.shape[1] * step, 1), round(ff.shape[0] * step, 1)], centre=[round(-F0 / step, 1), round(-Q0 / step, 1)], beam=round((90 - rel) % 360, 1), geometry=dict(g, relative_heading=round(rel, 1), layover_m=round(lay, 1), shadow_m=round(shade, 1), skew_m=round(side_lay, 1), calibrated=cal is not None, matched=matched))
