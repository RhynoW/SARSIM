"""下載 iVision-MRSSD（CC0，約 1.5 GB）：python get_mrssd.py [最多等待小時數]。
官方站停機時每小時檢查一次；下載可續傳，核對大小與 MD5 後才解壓到 external/mrssd/data。"""
import hashlib, json, subprocess, sys, time, urllib.request as U
from collections import Counter
from pathlib import Path
BASE = "https://dataverse.harvard.edu/api/"; DOI = "doi:10.7910/DVN/0NUWST"
D = Path(__file__).resolve().parent / "external" / "mrssd"; D.mkdir(parents=True, exist_ok=True)

def listing():
    with U.urlopen(BASE + "datasets/:persistentId/?persistentId=" + DOI, timeout=40) as r:
        v = json.load(r)["data"]["latestVersion"]
    (D / "metadata.json").write_text(json.dumps(v, ensure_ascii=False, indent=1), "utf-8")
    print("授權", v.get("license"), v.get("termsOfUse"), flush=True)
    return [f["dataFile"] for f in v["files"]]

def fetch(f):
    out = D / Path(f["filename"]).name; part = out.with_name(out.name + ".part"); size = f["filesize"]
    if not (out.exists() and out.stat().st_size == size):
        for n in range(8):
            have = part.stat().st_size if part.exists() else 0
            if have == size: break
            try:
                with U.urlopen(U.Request(f"{BASE}access/datafile/{f['id']}", headers={"Range": f"bytes={have}-"} if have else {}), timeout=60) as r, open(part, "ab" if r.status == 206 else "wb") as h:
                    while b := r.read(1 << 20): h.write(b)
            except OSError as e: print("中斷，續傳", repr(e)[:120], flush=True); time.sleep(20)
        if not part.exists() or part.stat().st_size != size: raise SystemExit("大小不符，保留 .part 供續傳")
        c = f.get("checksum") or {"type": "MD5", "value": f.get("md5")}; h = hashlib.new(c["type"].replace("-", "").lower())
        with open(part, "rb") as s:
            while b := s.read(1 << 22): h.update(b)
        if h.hexdigest() != c["value"]: raise SystemExit("檢查碼不符，未解壓")
        part.replace(out)
    print("已核對", out.name, size, flush=True); return out

def main():
    end = time.time() + float(sys.argv[1] if len(sys.argv) > 1 else 0) * 3600
    while True:
        try: files = listing(); break
        except (OSError, ValueError, KeyError) as e:
            print(time.strftime("%m-%d %H:%M"), "官方站尚無法使用：", repr(e)[:100], flush=True)
            if time.time() + 3600 > end: raise SystemExit(2)
            time.sleep(3600)
    for a in map(fetch, files):
        if a.suffix.lower() in (".rar", ".zip", ".7z"):
            subprocess.run([r"C:\Program Files\7-Zip\7z.exe", "x", "-y", f"-o{D / 'data'}", str(a)], check=True, stdout=subprocess.DEVNULL)
    print("檔案數", Counter(p.suffix.lower() for p in (D / "data").rglob("*") if p.is_file()), "（論文：影像與標註各 11,590）")

if __name__ == "__main__": main()
