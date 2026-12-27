"""把選定的 Umbra SICD（斜距複數影像）轉成網站可直接使用的地距影像。

執行（需要 sarpy、rasterio、opencv）：python build_umbra.py <輸出資料夾> <SICD> [<SICD> …]
每景輸出 <場景編號>/ 內的 GRD.tif（uint16 振幅）、GRD.json、QLK.tif、thumb.jpg，並更新 umbra.json（網站讀取的場景目錄）。

地面網格：高度固定為產品場景中心的橢球高，沒有地形校正；列往下為遠離雷達，行向右為該方向逆時針 90 度。
這些影像為斜視拍攝，高處目標的疊掩不只朝雷達，也有橫向分量；每公尺高度的橫向位移記在 sarsim:skew。
重新轉檔後，要刪除 tile_cache 才不會看到舊圖磚。"""
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np
import rasterio
from rasterio.control import GroundControlPoint
from rasterio.enums import Resampling

HERE = Path(__file__).resolve().parent
BUCKET = "https://umbra-open-data-catalog.s3.amazonaws.com/sar-data/tasks/ship_detection_testdata/"
LATTICE = 64  # 每隔幾個像素做一次嚴密投影，其間線性內插
CHINA, TAIWAN = ("中華人民共和國", "China"), ("中華民國", "Taiwan")
# 只收中國與台灣的港口與海島。拍攝時間 -> 地點、國家或地區、海域、最近城市（原名、公里；GeoNames cities15000）、極化、原始檔位置
SITES = {
    "20230412T020417": ("三亞榆林港", CHINA, "", "三亞市", "Sanya", 5.2, "VV", "4b388fdc-6045-4966-a149-6c214ecc1043/2023-04-12-02-04-15_UMBRA-05"),
    "20240206T020423": ("湛江港", CHINA, "", "湛江市", "Zhanjiang", 4.9, "VV", "709d9bb7-1de6-49af-a50f-3377a6ae0bd0/2024-02-06-02-04-22_UMBRA-04"),
    "20230711T133823": ("陽江河口", CHINA, "", "陽江市", "Yangjiang", 11.4, "HH", "ea83e3be-3d0b-44e3-a76a-e1162ecd6dbd/2023-07-11-13-38-22_UMBRA-05"),
    "20230826T022126": ("永興島", ("西沙群島", ""), "南海", "", "", None, "VV", "9fc2fff1-8b86-4b18-917c-35ced621816b/2023-08-26-02-21-25_UMBRA-05"),
    "20230125T011257": ("葫蘆島港", CHINA, "", "葫蘆島市", "Huludao", 15.7, "VV", "7731cf9c-1c76-4ed3-ae52-552ee24adb2f/2023-01-25-01-12-55_UMBRA-04"),
    "20230124T133602": ("麥寮港", TAIWAN, "", "二林", "Erlin", 22.2, "VV", "6ea5491e-15e3-4fba-85a6-6bdd0bebd1f5/2023-01-24-13-36-00_UMBRA-04"),
}


class Ground:
    """地面網格與 SICD 影像座標的對應。"""

    def __init__(self, meta):
        from sarpy.geometry.geocoords import ecf_to_geodetic, enu_to_ecf, geodetic_to_ecf
        from sarpy.geometry.point_projection import ground_to_image, image_to_ground_geo
        scp = meta.GeoData.SCP.LLH.get_array()
        self.meta, self.height = meta, float(scp[2])
        self._origin = geodetic_to_ecf(scp)
        self._to_ecf, self._to_geo, self._geo_to_ecf, self._project = enu_to_ecf, ecf_to_geodetic, geodetic_to_ecf, ground_to_image
        azimuth = math.radians(meta.SCPCOA.AzimAng)  # 場景中心看向雷達的方位角
        self.down = -np.array([math.sin(azimuth), math.cos(azimuth)])  # 遠離雷達（東、北）
        self.right = np.array([-self.down[1], self.down[0]])
        self.step = round(min(meta.Grid.Row.SS / math.sin(math.radians(meta.SCPCOA.IncidenceAng)), meta.Grid.Col.SS), 2)
        valid = np.array([(p.Row, p.Col) for p in meta.ImageData.ValidData], float)
        self.valid_lonlat = image_to_ground_geo(valid, meta, projection_type="HAE", hae0=self.height)[:, 1::-1]
        from sarpy.geometry.geocoords import ecf_to_enu
        ecf = geodetic_to_ecf(np.c_[self.valid_lonlat[:, ::-1], np.full(len(valid), self.height)])
        enu = ecf_to_enu(ecf, self._origin)[:, :2]
        x, y = enu @ self.right, enu @ self.down
        self.left, self.top = x.min(), y.min()
        self.shape = math.ceil(np.ptp(y) / self.step), math.ceil(np.ptp(x) / self.step)
        self.valid = np.c_[(x - self.left) / self.step, (y - self.top) / self.step]  # 行、列

    def lonlat(self, row, col):
        """整數列、行（像素中心）-> 經緯度；高度固定在 self.height。"""
        x, y = self.left + np.asarray(col, float) * self.step, self.top + np.asarray(row, float) * self.step
        enu = np.c_[np.outer(x, self.right) + np.outer(y, self.down), np.zeros(x.size)]
        return self._to_geo(self._to_ecf(enu, self._origin))[:, 1::-1]

    def image(self, lonlat, up=0.0):
        """經緯度 -> SICD 列、行；up 為高出地面的公尺數。"""
        llh = np.c_[lonlat[:, ::-1], np.full(len(lonlat), self.height + up)]
        return self._project(self._geo_to_ecf(llh), self.meta)[0]

    def layover(self):
        """每公尺高度的疊掩（橫向、遠離雷達方向，公尺）。"""
        r, c = -self.top / self.step, -self.left / self.step
        p = self.image(self.lonlat([r, r + 100, r], [c, c, c + 100]))
        jacobian = np.c_[p[2] - p[0], p[1] - p[0]] / (100 * self.step)
        raised = self.image(self.lonlat([r], [c]), 20)[0] - p[0]
        return np.linalg.solve(jacobian, raised) / 20


def write(path, data, gcps, **extra):
    scale = extra.pop("scale", None)
    with rasterio.open(path, "w", driver="GTiff", width=data.shape[1], height=data.shape[0], count=1, dtype=data.dtype, nodata=0,
                       tiled=True, blockxsize=512, blockysize=512, compress="deflate", predictor=2) as out:
        out.gcps = gcps, "EPSG:4326"
        out.update_tags(GCP_PIXEL_CENTRE="0.5")  # umbra.py 據此換回網站的整數像素中心
        if scale:
            out.scales = (scale,)
        out.update_tags(**extra)
        out.write(data, 1)
    levels = [f for f in (2, 4, 8, 16, 32) if min(data.shape) / f > 64]
    with rasterio.Env(GDAL_TIFF_OVR_BLOCKSIZE=512), rasterio.open(path, "r+") as out:
        out.build_overviews(levels, Resampling.rms if scale else Resampling.average)


def convert(source, folder):
    from sarpy.io.complex.converter import open_complex
    reader = open_complex(str(source))
    meta = reader.sicd_meta
    start = str(meta.Timeline.CollectStart)[:19]
    compact = start.replace("-", "").replace(":", "")
    site, (country, place_country), sea, place, original, distance, polarization, key = SITES[compact]
    satellite = meta.CollectionInfo.CollectorName
    scene_id = f"{satellite.upper().replace('-', '_')}_{compact}Z"
    ground = Ground(meta)
    height, width = ground.shape

    # 嚴密投影只算粗網格，再線性內插到每個像素
    rows, cols = np.arange(0, height + LATTICE, LATTICE), np.arange(0, width + LATTICE, LATTICE)
    rr, cc = np.meshgrid(rows, cols, indexing="ij")
    coarse = ground.image(ground.lonlat(rr.ravel(), cc.ravel())).reshape(*rr.shape, 2)
    x = np.tile(np.arange(width, dtype="float32") / LATTICE, (height, 1))
    y = np.tile(np.arange(height, dtype="float32")[:, None] / LATTICE, (1, width))
    fine = lambda a: cv2.remap(a.astype("float32"), x, y, cv2.INTER_LINEAR)
    row, col = fine(coarse[..., 0]), fine(coarse[..., 1])
    power = cv2.remap(np.abs(reader[:, :]).astype("float32") ** 2, col, row, cv2.INTER_LINEAR)
    radiometric = meta.Radiometric and meta.Radiometric.SigmaZeroSFPoly
    if radiometric:  # 多項式的自變數是距場景中心的斜距座標（公尺）
        scp = meta.ImageData.SCPPixel
        power *= fine(np.polynomial.polynomial.polyval2d((coarse[..., 0] - scp.Row) * meta.Grid.Row.SS, (coarse[..., 1] - scp.Col) * meta.Grid.Col.SS,
                                                         radiometric.Coefs))
    mask = np.zeros(ground.shape, "uint8")
    cv2.fillPoly(mask, [np.round(ground.valid).astype("int32")], 1)
    amplitude = np.sqrt(np.maximum(power, 0))
    scale = float(np.median(amplitude[mask > 0])) / 200  # 中位數約 200，最亮可到中位數以上 50 dB
    dn = np.where(mask > 0, np.clip(np.round(amplitude / scale), 1, 65535), 0).astype("uint16")

    lat = np.linspace(0, height - 1, 12), np.linspace(0, width - 1, 12)
    gr, gc = (a.ravel() for a in np.meshgrid(*lat, indexing="ij"))
    position = ground.lonlat(gr, gc)
    # GDAL 慣例：左上像素的中心是 (0.5, 0.5)，QGIS 等外部軟體才會放在正確位置
    points = lambda k: [GroundControlPoint((r + .5) / k, (c + .5) / k, lon, lat, ground.height) for r, c, (lon, lat) in zip(gr, gc, position)]
    out = folder / scene_id
    out.mkdir(parents=True, exist_ok=True)
    credit = {"SOURCE": "Umbra Open Data, CC BY 4.0; ground projected from SICD"}
    write(out / "GRD.tif", dn, points(1), scale=scale, **credit)

    k = 4
    size = width // k, height // k
    crop = slice(0, size[1] * k), slice(0, size[0] * k)
    small, inside = cv2.resize(power[crop], size, interpolation=cv2.INTER_AREA), cv2.resize(mask[crop], size, interpolation=cv2.INTER_NEAREST) > 0
    decibels = 10 * np.log10(np.maximum(small, 1e-20))
    low, high = np.percentile(decibels[inside], (1, 99.5))
    quick = np.where(inside, np.clip((decibels - low) / (high - low) * 254 + 1, 1, 255), 0).astype("uint8")
    write(out / "QLK.tif", quick, points(k), **credit)
    ratio = 112 / max(quick.shape)
    cv2.imwrite(str(out / "thumb.jpg"), cv2.resize(quick, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 80])

    skew, along = ground.layover()
    incidence = float(meta.SCPCOA.IncidenceAng)
    properties = {
        "platform": satellite, "datetime": start + "Z", "sar:instrument_mode": "spotlight", "sar:polarizations": [polarization],
        "view:incidence_angle": incidence, "sar:looks_range": 1, "sar:looks_azimuth": 1,
        "sar:resolution_range": float(meta.Grid.Row.ImpRespWid) / math.sin(math.radians(incidence)), "sar:resolution_azimuth": float(meta.Grid.Col.ImpRespWid),
        "iceye:orientation": "shadows-down", "sarsim:skew": round(float(skew), 4), "sarsim:layover_range": round(float(along), 4),
        "sarsim:source": BUCKET + key + f"/{key.split('/')[1]}_SICD.nitf",
    }
    if radiometric:  # 振幅已含 SICD 的 σ⁰ 比例，係數為 1
        properties |= {"iceye:calibration_factor": 1.0, "iceye:amplitude_mapping": {"function": "clip", "parameters": {"scale": 1, "exponent": 1}}}
    (out / "GRD.json").write_text(json.dumps({"properties": properties}, ensure_ascii=False, indent=1), encoding="utf8")

    ring = [[round(float(a), 6), round(float(b), 6)] for a, b in ground.valid_lonlat]
    centre = ground.lonlat([-ground.top / ground.step], [-ground.left / ground.step])[0]
    return {
        "id": scene_id, "datetime": start + "Z", "site": site, "country": country, "sea": sea, "place": place, "place_original": original,
        "place_country": place_country, "place_km": distance, "lat": round(float(centre[1]), 6), "lon": round(float(centre[0]), 6),
        "satellite": satellite, "mode": "spotlight", "category": "Umbra", "polarization": polarization, "license": "CC-BY-4.0", "provider": "Umbra",
        "stac": BUCKET + key + f"/{key.split('/')[1]}_METADATA.json", "sicd": properties["sarsim:source"],
        "footprint": {"type": "Polygon", "coordinates": [ring + ring[:1]]},
    }


if __name__ == "__main__":
    folder, listing = Path(sys.argv[1]), HERE / "umbra.json"
    scenes = {s["id"]: s for s in json.loads(listing.read_text(encoding="utf8"))} if listing.exists() else {}
    for source in sys.argv[2:]:
        scene = convert(Path(source), folder)
        scenes[scene["id"]] = scene
        print(scene["id"], scene["site"], flush=True)
    listing.write_text(json.dumps([scenes[k] for k in sorted(scenes)], ensure_ascii=False, indent=1), encoding="utf8")
