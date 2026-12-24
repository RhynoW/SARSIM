"""下載 SARDet-100K（儲存庫授權 CC BY-NC 4.0，限非商業；6.6 GB）：python get_sardet.py。
來源為作者在 Kaggle 的公開檔案。可續傳；核對大小與 MD5，並檢查壓縮檔路徑後才解壓到 external/sardet/data。"""
import base64, hashlib, sys, time, urllib.request as U, zipfile
from collections import Counter
from pathlib import Path
URL = "https://www.kaggle.com/api/v1/datasets/download/greatbird/sardet-100k"
SIZE, MD5 = 6639572382, base64.b64decode("gxml0PcMt9kRBZUKBOwzgQ==").hex()
D = Path(__file__).resolve().parent / "external" / "sardet"; D.mkdir(parents=True, exist_ok=True)
out, part = D / "sardet-100k.zip", D / "sardet-100k.zip.part"
if not out.exists():
    for _ in range(60):
        have = part.stat().st_size if part.exists() else 0
        if have >= SIZE: break
        t = time.time()
        try:
            with U.urlopen(U.Request(URL, headers={"Range": f"bytes={have}-"}), timeout=60) as r:
                if r.status != 206: raise SystemExit("伺服器不支援續傳，停止")
                with open(part, "ab") as h:
                    while b := r.read(1 << 20):
                        h.write(b); have += len(b)
                        if time.time() - t > 30: print(f"{have / SIZE:.0%}", flush=True); t = time.time()
        except OSError as e: print("中斷，續傳", repr(e)[:120], flush=True); time.sleep(15)
    if part.stat().st_size != SIZE: raise SystemExit("大小不符，保留 .part 供續傳")
    h = hashlib.md5()
    with open(part, "rb") as s:
        while b := s.read(1 << 22): h.update(b)
    if h.hexdigest() != MD5: raise SystemExit("MD5 不符，未解壓")
    part.replace(out); print("MD5 相符", flush=True)
data = (D / "data").resolve()
with zipfile.ZipFile(out) as z:
    names = z.infolist()
    if any(not (data / n.filename).resolve().is_relative_to(data) for n in names): raise SystemExit("壓縮檔含可疑路徑")
    print("解壓", len(names), "個檔案，共", round(sum(n.file_size for n in names) / 1e9, 1), "GB", flush=True)
    z.extractall(data)
print(Counter((p.parent.relative_to(data).as_posix(), p.suffix.lower()) for p in data.rglob("*") if p.is_file()))
