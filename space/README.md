---
title: ICEYE Open Data Viewer
emoji: 🛰️
colorFrom: blue
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
license: mit
short_description: Stream and inspect ICEYE open SAR images on a map
---

# ICEYE Open Data 瀏覽器

在地圖上搜尋並直接瀏覽 ICEYE 公開 SAR 影像：不必下載整個檔案，可查詢像素值，並匯出小範圍 GeoTIFF 或 PNG。另收錄 6 景 Umbra 港口與海島影像（三亞、湛江、陽江、永興島、葫蘆島、麥寮），搜尋 `umbra` 即可列出；以及 2,285 景 Capella 影像，搜尋 `capella` 即可列出。

左側「模擬」可用 11 個現成的艦艇模型產生模擬 SAR 影像；開啟 GRD 影像後，在畫面上按右鍵（平板長按）選「加入模型」，可把模型放到真實影像上比對。公開版不能上傳照片或修改模型，模擬結果由所有訪客共用。模型由照片推測而成，亮度未校準，相似不代表確認艦型。

**這是階段成果，公開徵求同儕審查。** 測試方法、結果與限制見 [測試報告](https://rhynowu-iceye-open-data-viewer.hf.space/report)，意見請留在 Community 討論區。

- 定位沒有地形校正，山區位置可能偏移數百公尺；絕對地面精度尚未驗證。
- 並非所有場景都能顯示 σ⁰，無法確認時只顯示原始值與振幅。

### 給審查者

- 開啟影像後，「複製連結」會記下場景、位置、底圖與比對方式，可直接貼在討論區，讓其他人看到同一畫面。
- 已算好的圖磚由所有人共用，之後看同一地點的人會快很多。Space 休眠或重啟後快取會清空。

## English

Search 728 ICEYE Open Data scenes, plus 6 Umbra scenes of ports and islands (search `umbra`) and 2,285 Capella scenes (search `capella`), and view them on a map without downloading full files. Query pixel values and export small GeoTIFF or PNG subsets. The interface and report are in Traditional Chinese; the report includes an English summary.

The simulator page and the "add model" menu (right-click or long-press on a GRD image) render 11 ready-made ship models with a geometric SAR ray tracer, for visual comparison only. Models are inferred from photos and brightness is not calibrated. Uploading photos and building models are not available here.

**This is an interim result, published for peer review.** Geolocation has no terrain correction, and absolute accuracy has not been validated. Use the copy-link button in the viewer to share the exact view you are commenting on. Rendered tiles are shared between visitors until the Space restarts. Please comment in the Community tab.

## 檔案

| 路徑 | 內容 |
|---|---|
| `iceye_web/` | 網頁服務與單元測試（`pytest`，需設 `ICEYE_DATA_DIR`） |
| `data/` | 場景目錄與影像邊界；`data/umbra/` 為由 Umbra SICD 轉成的地距影像 |
| `experiments/geolocation/` | 卡亞俄港定位實驗：判讀圖、讀數、分析程式與結果 |
| `experiments/performance/` | 載入速度的原始紀錄與統計（放大改善前） |
| `experiments/load/` | 多人負載測試（8 人瀏覽、3 人匯出，本機執行） |
| `experiments/cache/` | 圖磚快取：先後開啟同一連結的時間（本機執行） |
| `simulator/` | SAR 成像模擬與影像比對；`public_models/` 為現成模型，照片來源見 [LICENSES.md](simulator/public_models/LICENSES.md) |
| `ui_tests/` | 瀏覽器測試（需安裝 Playwright） |
| `experiments/zoom/` | 放大改善前後的比較；要重跑舊版，請把提交 `da8a551a42` 的 `iceye_web/` 複製為 `experiments/zoom/before/` |

`prepare.py` 需要另外下載場景 4770346 的 GRD 檔到 `data/iceye/`；其餘分析可直接用附上的 `data.npz` 重跑；自動比對的末位數可能因浮點運算略有不同，人工判讀統計不受影響。

## 資料來源與授權

- SAR 影像與目錄：ICEYE Open Data，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)；經裁切、重採樣與對比調整。
- Capella 影像：Capella Space Open Data，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)；由 Capella 公開儲存區即時讀取，經重採樣與對比調整。使用與轉散布另須遵守美國制裁與出口管制規定。
- Umbra 影像：Umbra Open Data，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)；由 SICD 投影到地面、重採樣並轉為整數振幅。最近城市：GeoNames（CC BY 4.0）。
- 光學影像：Contains modified Copernicus Sentinel data 2025–2026.
- 地名比對：Natural Earth。底圖：© OpenStreetMap contributors。
- 光學圖層：Esri World Imagery 與 Wayback（Powered by Esri）；[Sentinel-2 cloudless](https://s2maps.eu) by EOX（CC BY-NC-SA 4.0，限非商業使用）；Bing Maps 與 Azure Maps 需自備金鑰。圖磚由瀏覽器直接向供應者讀取，各依其條款使用。
- 艦艇模型：由 Wikimedia Commons 照片推測並去背、裁切；依各照片授權（CC BY 4.0、CC BY-SA 4.0 或公有領域）釋出，逐張來源見 [LICENSES.md](simulator/public_models/LICENSES.md)。
- 地圖元件：Leaflet（BSD-2-Clause）；三維預覽：three.js（MIT）；射線追蹤：NVIDIA Warp（Apache-2.0）。

本專案與 ICEYE、Umbra、Capella 無隸屬或背書關係。程式碼採 [MIT 授權](LICENSE)；影像、目錄與第三方元件依上列各自的授權。
