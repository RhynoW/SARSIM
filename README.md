# SARSIM：ICEYE 開放 SAR 影像瀏覽與模擬工具

在地圖上搜尋、瀏覽 [ICEYE Open Data](https://www.iceye.com/open-data-initiative) 的合成孔徑雷達（SAR）影像，不必下載整個檔案；另含船舶偵測實驗，以及由照片建立 3D 模型並模擬 SAR 成像的工具。

**線上試用影像瀏覽器：** https://rhynowu-iceye-open-data-viewer.hf.space （不需安裝；不含 SAR 模擬）

![雙視窗比對：左為光學影像，右為 ICEYE SAR 影像](操作手冊/img/dual.jpg)

## 內容與狀態

| 資料夾 | 用途 | 狀態 |
|---|---|---|
| `iceye_web/` | 影像瀏覽器：728 個場景的搜尋、瀏覽、取值、匯出，以及與光學影像比對 | 可使用，徵求同儕審查 |
| `data/` | 場景目錄（CSV）與影像邊界（GeoJSON） | 隨附 |
| `simulator/` | 照片（自動去背、建立 3D 模型）或 3D 模型檔（STL、OBJ、PLY、GLB） → SAR 成像模擬，附 12 級大型艦艇資料 | 可使用；公開網站提供 11 個現成模型的模擬與影像比對，照片建模與模型檔匯入只在本機執行 |
| `detection/` | 船舶偵測：傳統偵測法（CFAR）、訓練資料清理、D-FINE 模型訓練 | 實驗中，尚無可用的訓練模型 |
| `labeling/` | 船舶標註工具與標註規則 | 工具完成，尚無標註成果 |
| `experiments/` | 定位、載入速度、多人負載等實驗的紀錄與結果 | 紀錄 |
| `ui_tests/` | 瀏覽器自動測試 | — |
| `space/` | 線上版的部署設定 | — |

文件：[操作手冊（PDF）](操作手冊/ICEYE影像瀏覽器操作手冊_v0.1.5.pdf)、[系統架構](系統架構.md)、[目標偵測計劃書](目標偵測計劃書.md)、[標註規則](labeling/標註規則.md)

## 安裝影像瀏覽器

需要 Git、Python 3.13（開發時使用的版本）與網路連線。以下是 Windows PowerShell 指令。

```powershell
git clone https://github.com/RhynoW/SARSIM.git
cd SARSIM/iceye_web
python -m pip install -r requirements.txt
python app.py
```

開啟 http://127.0.0.1:8000 。

場景目錄隨附在 `data/`（728 景，2026-12-23 整理），更新的場景可用介面左側的「同步」取得。程式依序使用環境變數 `ICEYE_DATA_DIR` 指定的資料夾、儲存庫**旁邊**的 `data` 資料夾（若有目錄檔），最後才是內附的 `data/`。

## Capella 影像

瀏覽器也收錄 2,285 景 [Capella Open Data](https://registry.opendata.aws/capella_opendata/)（目錄建於 2026-12-25），以關鍵字 `capella` 搜尋。影像直接由 Capella 的公開儲存區串流，不需下載或轉檔。

- 使用 GEO 產品：已用 AW3D30 高程做地形校正，畫面上的「GRD」即為此產品。沒有海面位置修正。
- 只有產品標示完整校正（`full`）的 1,843 景顯示 σ⁰，其餘只顯示振幅。
- 更新目錄：`python iceye_web/build_capella.py <空資料夾>`（需要 `shapely`，約 15 分鐘）。「同步」按鈕只更新 ICEYE。

## 加入 Umbra 影像（選用）

可把 6 景 [Umbra Open Data](https://umbra.space/open-data/) 影像加入瀏覽器：三亞榆林港、湛江港、陽江河口、永興島、葫蘆島港與麥寮港。影像不隨儲存庫提供；沒有轉檔時，這些場景不會出現。

1. 依 `iceye_web/umbra.json` 各景的 `sicd` 網址下載 SICD 檔（每景約 210–270 MB）。
2. 在裝有 `sarpy`、`rasterio`、`opencv-python` 的環境執行 `python iceye_web/build_umbra.py data/umbra <SICD 檔> …`，6 景約半分鐘。
3. 重新啟動服務，以關鍵字 `umbra` 或地名搜尋。

三亞、湛江、陽江、永興島可顯示 σ⁰；葫蘆島與麥寮的原始檔沒有校正係數，只顯示振幅。這些場景沒有海面位置修正。

## 啟用 SAR 模擬（選用）

需要支援 CUDA 的 NVIDIA 顯示卡，以及約 4 GB 磁碟空間存放模型權重。

1. 依 [PyTorch 官網](https://pytorch.org/get-started/locally/)安裝支援 CUDA 的 `torch` 與 `torchvision`，再安裝其他套件：

   ```powershell
   python -m pip install warp-lang trimesh scipy scikit-image pillow safetensors tqdm
   ```

2. 從 [TripoSplat 程式庫](https://github.com/VAST-AI-Research/TripoSplat)取得 `triposplat.py` 與 `model.py`，放入 `simulator/external/triposplat/`。本專案使用的版本是 `d8db9e018b413dd9c4a9fe22463781bf98e8e68d`。
3. 從 [TripoSplat 模型頁](https://huggingface.co/VAST-AI/TripoSplat)下載權重，保留原資料夾名稱，放入 `simulator/external/ckpts/`：

   ```text
   background_removal/birefnet.safetensors
   clip_vision/dino_v3_vit_h.safetensors
   diffusion_models/triposplat_fp16.safetensors
   vae/flux2-vae.safetensors
   vae/triposplat_vae_decoder_fp16.safetensors
   ```

4. 在 `simulator/` 執行 `python get_fleet.py`，下載艦艇庫的授權照片。只用自己的照片時可略過。
5. 重新啟動 `app.py`，左側工具條會出現「模擬」。

### 把模型放到真實影像上比對

1. 在瀏覽器開啟一景 SAR 影像並放大到目標。
2. 在影像上按滑鼠右鍵（觸控裝置請長按約 0.6 秒），選「加入模型」，再選一個模型。
3. 拖曳 ✛ 移動位置，拖曳 ⟳ 轉動船頭；也可在右側面板輸入角度或微調公尺數。放開後約 3 秒內會重新模擬。
4. 用「模擬／真實／交替顯示」切換，或看面板下方的並排圖，並可下載對照圖。

模擬使用該位置的入射角、雷達方向與解析度。亮度只對齊背景，未經校準；看起來相似不代表確認艦型。

艦艇庫的尺寸、來源與照片授權記在 [`simulator/fleet.json`](simulator/fleet.json)。照片與 3D 模型不在儲存庫內，需自行下載與建立。

## 已知限制

- **定位**：沒有地形校正，山區位置可能偏移數百公尺；絕對地面精度尚未驗證。
- **數值**：並非所有場景都能換算 σ⁰，無法確認時只顯示原始值與振幅。
- **SAR 模擬**：屬於幾何模擬，亮度未校準，不能用來推算雷達截面積。成像位置已與一處真實影像（儲油槽）比較：槽底弧線相差 1 m 以內，陰影終點平均差 4.5 m，改用同景重新擬合的直徑後縮小為 2.5 m；其他目標只有初步比較（[`experiments/umbra`](experiments/umbra/README.md)）。平坦金屬面的亮度已依兩艘真實船艦調整，仍屬近似值，只在一個入射角（48°）檢查過。照片看不到的面由模型推測，細長結構會遺失。未輸入寬度時，只依照片推估的寬度誤差中位數為 22%，最大 165%；選擇船型後改用同類船的典型比例，12 級艦艇的誤差中位數為 4%，最大 25%。請儘量輸入實際尺寸。
- **艦艇資料**：整理自公開來源，同級各艦共用一個模型，高度多由照片推估，只供參考。

## 測試

```powershell
python -m pip install pytest
cd iceye_web
python -m pytest
```

`simulator/` 的測試需先完成模擬功能的安裝。瀏覽器測試另需 Playwright，並先啟動服務，例如在儲存庫根目錄執行 `python ui_tests/check_ui.py panels`。

## 授權與資料來源

程式碼採 [MIT 授權](LICENSE)。影像、資料與第三方元件**不在** MIT 範圍內，各依原授權：

- **SAR 影像與目錄**：ICEYE Open Data，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，經裁切、重採樣與對比調整。
- **光學影像**：Esri World Imagery 與 Wayback（Powered by Esri）；[Sentinel-2 cloudless](https://s2maps.eu) by EOX（CC BY-NC-SA 4.0，限非商業使用）；定位實驗含修改過的 Copernicus Sentinel 資料（2025–2026）。說明文件中的截圖也適用。
- **Capella 影像**：Capella Space Open Data，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，經重採樣與對比調整；Capella 另要求使用與轉散布時遵守美國制裁與出口管制規定。
- **Umbra 影像**：Umbra Open Data，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，由 SICD 投影到地面並重採樣；最近城市取自 GeoNames（CC BY 4.0）。
- **底圖與地名**：© OpenStreetMap contributors；Natural Earth。
- **海陸篩選**：ESA WorldCover 2021，CC BY 4.0。
- **船舶訓練資料**：SARDet-100K 限非商業使用，不隨附。以它訓練的模型也應標明 CC BY-NC。
- **艦艇照片**：來自 Wikimedia Commons，不隨附；作者與授權逐張記在 `fleet.json`。
- **隨附元件**：Leaflet（BSD-2-Clause）、three.js（MIT）。

本專案與 ICEYE、Umbra、Capella 無隸屬或背書關係。

## 意見回饋

歡迎在 [Issues](https://github.com/RhynoW/SARSIM/issues) 提出問題。回報影像瀏覽器的問題時，請附上介面中「複製連結」產生的網址，方便重現同一畫面。
