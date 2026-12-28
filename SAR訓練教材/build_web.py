"""由教材原稿產生網站上的教材：python build_web.py → ../iceye_web/static/course/
入口頁 index.html、基本版 basic.html、進階版 advanced.html、圖、PDF 和進階版實作檔。內容只改 index.html 和 進階/body.html（後者改完先執行 進階/build_adv.py）。
不公開：A9 的 AI 權重、丹麥 AIS 摘錄檔、期末作業的教師參考答案。"""
import re, shutil, zipfile
from pathlib import Path
H = Path(__file__).resolve().parent; OUT = H.parent / "iceye_web/static/course"; VER = "0.11"; PDF = f"SAR-basics-v{VER}.pdf"; A = H / "進階"; AVER = "0.14"; APDF = f"SAR-advanced-v{AVER}.pdf"; ZIP = "SAR-advanced-practice.zip"; LIVE = "https://rhynowu-iceye-open-data-viewer.hf.space"
plain = lambda s: re.sub(r"<[^>]+>", "", s).strip()


def one(s, a, b):
    if s.count(a) != 1: raise SystemExit(f"原稿改過，找不到唯一的：{a}")
    return s.replace(a, b)


# 學生實作需要的檔案；新增檔案要逐一列入，不用萬用字元，以免誤放不公開的資料
PRACTICE = """a1_metadata.py a1_metadata.json a2_sigma0.csv a3_measure.py a3_samples.npz a4_measure.py a4_matrices.json a5_cfar.py a5_samples.npz a5_rules.md a6_result.json a6_result_dk.json a6_rules.md
a7_change.py a7_samples.npz a7_rules.md a8_insar.py a8_samples.npz a8_rules.md a9_detect.py a9_samples.npz a9_score.py a10_windows.py a10_orbits.json a10_rules.md a10_report_template.md A10_期末作業單.pdf""".split()
README = """SAR 影像判讀訓練教材　進階版　實作檔案

安裝：pip install numpy scipy opencv-python sgp4
執行方式見教材各單元的「實作」。除了 a1_metadata.py（可加 --offline），都不連網。
沒有附 A9 的 AI 權重：a9_detect.py 會改用已算好的輸出，仍可改門檻做練習。

資料來源與授權
- ICEYE 影像：ICEYE Open Data，CC BY 4.0，經裁切與重採樣。
- a4_matrices.json：由 SpaceNet 6（Capella Space 影像）計算，CC BY-SA 4.0。
- a8_samples.npz 的高程：Copernicus DEM GLO-30。(c) DLR e.V. 2010-2014 and (c) Airbus Defence and Space GmbH 2014-2018, provided under COPERNICUS by the European Union and ESA; all rights reserved.
- a6_result.json：由 MarineCadastre AIS 計算；a6_result_dk.json：由丹麥海事局 AIS 計算。船名與識別碼已移除，請勿用來識別個人或船舶。
- a9_samples.npz 的偵測輸出：模型以 SARDet-100K（CC BY-NC 4.0）訓練，限非商業使用。
- a10_orbits.json：CelesTrak，2026-12-28 下載。
"""


def answers_adv(s):
    tail = s[s.index('id="answers"'):]; ans = {u: re.findall(r"<li>(.*?)</li>", b, re.S) for u, b in re.findall(r"<h3>(A\d+)</h3>\s*<ol>(.*?)</ol>", tail, re.S)}; count = {}
    def box(m):
        q = re.findall(r"<li>(.*?)</li>", m[3], re.S); count[m[2]] = len(q)
        if len(q) != len(ans[m[2]]): raise SystemExit(f"{m[2]} 練習和解答題數不同")
        return m[1] + "".join(f"<li>{a}<details><summary>看解答</summary><p>{b}</p></details></li>" for a, b in zip(q, ans[m[2]])) + "</ol></div>"
    s = re.sub(r'(<div class="box"><b>練習 (A\d+)</b><ol>)(.*?)</ol></div>', box, s, flags=re.S)
    if set(count) != set(ans): raise SystemExit("有單元缺練習或解答")
    print("進階版練習與解答", sum(count.values())); return s


def answers(s):
    """在每題練習下方放可展開的解答。題數和解答表必須完全對上。"""
    table = s[s.index('id="answers"'):]; ans = {re.sub(r"進階\D*", "進階 ", plain(k)).replace("\u2011", "-"): v for k, v in re.findall(r"<tr><th[^>]*>([^<]*\d)</th><td>(.*?)</td></tr>", table[:table.index("</table>")])}; used = []
    def box(m):
        n = [0]; head = m[2] or "進階 "
        def li(q): n[0] += 1; k = f"{m[2]}-{n[0]}" if m[2] else f"進階 {n[0]}"; used.append(k); a = ans[k].replace("用下方的評分表檢查", '用<a href="#rubric">評分表</a>檢查'); return f"<li>{q[1]}<details><summary>看解答</summary><p>{a}</p></details></li>"
        return m[1] + re.sub(r"<li>(.*?)</li>", li, m[3], flags=re.S) + "</ol></div>"
    s = re.sub(r'(<div class="box"><b>(?:練習 (\d)|進階練習)</b><ol>)(.*?)</ol></div>', box, s, flags=re.S)
    if sorted(used) != sorted(ans): raise SystemExit(f"練習和解答對不上：{set(used) ^ set(ans)}")
    print("練習與解答", len(used)); return s


CSS = """
.bar{position:sticky;top:0;z-index:5;background:#17252c;color:#fff;display:flex;align-items:center;gap:8px 18px;padding:10px 20px;font-size:17px;flex-wrap:wrap}.bar a{color:#fff;text-decoration:none;font-weight:700;padding:6px 0}.bar a:hover{text-decoration:underline}.bar label{margin-left:auto;display:flex;align-items:center;gap:8px;min-width:0}.bar select{font:inherit;padding:7px 8px;border-radius:6px;border:0;max-width:min(62vw,24em)}
html{scroll-padding-top:76px;scroll-behavior:auto}details{margin-top:4px}summary{cursor:pointer;color:var(--link);font-weight:700;padding:4px 0;width:max-content}details p{border-left:3px solid var(--mark);padding:2px 0 2px 14px}a:focus-visible,summary:focus-visible,select:focus-visible{outline:3px solid #ff9a3d;outline-offset:2px}figure{overflow-x:auto}table{font-size:18px}.next{font-weight:700}
@media(max-width:700px){table{display:block;overflow-x:auto}td,th{min-width:5.5em}.bar{padding-inline:14px}.bar label span,.bar a+a{display:none}.bar{flex-wrap:nowrap}.bar a{white-space:nowrap}.bar select{width:100%}}@media print{.bar,.next,details{display:none!important}}
"""
JS = """const pick=document.getElementById('pick'),S=[...pick.options].map(o=>document.getElementById(o.value));pick.onchange=()=>{const id=pick.value;history.pushState(null,'','#'+id);document.getElementById(id).scrollIntoView()};
let wait=0;addEventListener('scroll',()=>{if(!wait)wait=requestAnimationFrame(()=>{wait=0;let k=0;S.forEach((e,i)=>{if(e.getBoundingClientRect().top<innerHeight*.35)k=i});pick.selectedIndex=k})},{passive:true});"""


def lesson(s, units):
    s = answers(s); s = one(s, "<h3>練習 7‑2 和 7‑3 的評分表</h3>", '<h3 id="rubric">練習 7‑2 和 7‑3 的評分表</h3>'); s = one(s, "<title>SAR 影像判讀訓練教材</title>", '<title>SAR 影像判讀訓練教材</title>\n<meta name="description" content="給第一次接觸雷達影像的判讀人員：8 個單元，附練習與解答。">'); s = one(s, "解答集中在書末", "按「看解答」就會展開，書末也有整理")
    return frame(s, units, '<option value="lab">進階實作</option>', ("advanced.html", "進階版"))


def lesson_adv(s, units):
    s = answers_adv(s); s = one(s, "，解答在書末。", "，按「看解答」就會展開，書末也有整理。"); s = one(s, "<p>程式和資料在同一個資料夾。", f'<p><a href="{ZIP}">下載實作檔案</a>，解壓縮後，程式和資料在同一個資料夾。A9 的 AI 權重不公開；沒有權重時，程式會改用已算好的輸出。')
    s = one(s, "<title>SAR 影像判讀訓練教材　進階版</title>", '<title>SAR 影像判讀訓練教材　進階版</title>\n<meta name="description" content="給已讀完基本版的判讀人員：校正、極化、偵測、AIS 配對、時序、干涉、AI 與取像規劃，共 10 個單元。">')
    s = s.replace("<code>A10_期末作業單.pdf</code>", '<a href="A10-worksheet.pdf">A10_期末作業單.pdf</a>').replace('src="img/', 'src="img-adv/')
    return frame(s, units, "", ("basic.html", "基本版"))


def frame(s, units, extra, other):
    s = one(s, "</style>", CSS + "</style>")
    opts = '<option value="start">怎麼使用</option>' + "".join(f'<option value="{i}">{t}</option>' for i, t, _ in units) + extra + '<option value="answers">練習解答</option><option value="notes">參考資料與勘誤</option>'
    s = one(s, "<body>\n", f'<body>\n<nav class="bar" aria-label="教材導覽"><a href="index.html">教材首頁</a><a href="{other[0]}">{other[1]}</a><a href="/">影像瀏覽器</a><label><span>前往</span><select id="pick" aria-label="前往單元">{opts}</select></label></nav>\n')
    s = s.replace(f'href="{LIVE}"', 'href="/"')
    for (a, *_), (b, t, _) in zip(units, units[1:]): i = s.index("</div></section>", s.index(f'<section id="{a}"')); s = s[:i] + f'<p class="next"><a href="#{b}">下一單元：{t}</a></p>\n' + s[i:]
    return one(s, "</body>", '<script src="course.js"></script>\n</body>')


LAND = """<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>看懂雷達影像｜SAR 影像判讀訓練教材</title><meta name="description" content="免費的中文 SAR 影像判讀教材：從入門到進階共 18 個單元，用真實衛星雷達影像學會看懂高塔、海面和船。"><meta property="og:title" content="看懂雷達影像｜SAR 影像判讀訓練教材"><meta property="og:description" content="從入門到進階共 18 個單元，用真實衛星雷達影像學判讀。"><meta property="og:image" content="@LIVE/static/course/img/taipei101.jpg">
<style>
:root{color-scheme:light;--ink:#14222a;--night:#0f1a1f;--soft:#e8f1f3;--line:#c3d0d4;--link:#075a6c;--sun:#ffb454}*{box-sizing:border-box;min-width:0}body{margin:0;background:#fff;color:var(--ink);font:19px/1.7 "Noto Sans TC","Microsoft JhengHei","PingFang TC",sans-serif}h1,h2,h3,p,ol,figure{margin:0}a{color:var(--link);text-underline-offset:4px}a:focus-visible{outline:3px solid #ff9a3d;outline-offset:3px}img{display:block;max-width:100%;height:auto}.w{max-width:1120px;margin:auto;padding-inline:24px}
.hero{background:var(--night);color:#fff}.hero nav{display:flex;flex-wrap:wrap;gap:4px 26px;padding-block:18px;font-size:17px}.hero nav a{color:#fff;text-decoration:none;padding:6px 0}.hero nav a:hover{text-decoration:underline}.hero nav b{margin-right:auto;padding:6px 0}
.top{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:56px;align-items:center;padding-block:32px 72px}h1{font-size:clamp(42px,6vw,72px);line-height:1.15;letter-spacing:.01em}.lead{font-size:22px;margin-top:22px;max-width:24em}.go{display:flex;flex-wrap:wrap;gap:14px 26px;align-items:center;margin-top:32px}.btn{background:var(--sun);color:#1c1200;font-weight:700;text-decoration:none;padding:13px 26px;border-radius:6px}.btn:hover{background:#ffc57d}.hero .go a:not(.btn){color:#fff}
.hero figure img{border-radius:6px}.hero figcaption{font-size:16px;line-height:1.6;color:#c5d3d8;padding-top:12px}.hero figcaption b{color:#fff}
section{padding-block:72px}h2{font-size:clamp(30px,3.6vw,42px);line-height:1.3}.sub{margin-top:10px;max-width:36em}.units{list-style:none;padding:0;margin-top:32px;border-top:2px solid var(--ink)}.units a{display:grid;grid-template-columns:2.2em minmax(0,5fr) minmax(0,7fr);gap:6px 20px;padding:17px 0;border-bottom:1px solid var(--line);color:inherit;text-decoration:none}.units a:hover{background:var(--soft)}.units i{font:700 24px/1.4 Arial,sans-serif;color:var(--link)}.units b{font-size:21px;line-height:1.5}.units span{color:#3b4c54}
.look{background:var(--soft)}.look .w{display:grid;grid-template-columns:minmax(0,6fr) minmax(0,5fr);gap:52px;align-items:center}.look figcaption{font-size:16px;color:#45565e;padding-top:8px}.look p+p{margin-top:16px}.look h2{margin-bottom:16px}.look figure img{border-radius:6px;background:#fff;padding:8px}
.use{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:36px;margin-top:30px}.use h3{font-size:22px;line-height:1.4;margin-bottom:6px}footer{border-top:1px solid var(--line);padding-block:32px 56px;font-size:16px;color:#45565e}footer p+p{margin-top:8px}
@media(max-width:820px){.top,.look .w,.use{grid-template-columns:minmax(0,1fr);gap:32px}.top{padding-block:16px 48px}section{padding-block:52px}.units a{grid-template-columns:1.8em minmax(0,1fr)}.units span{grid-column:2}.hero nav b{width:100%}}.tint{background:var(--soft)}.units .n{white-space:nowrap}#advanced .units a{grid-template-columns:3em minmax(0,5fr) minmax(0,7fr)}@media(max-width:820px){#advanced .units a{grid-template-columns:2.6em minmax(0,1fr)}}
</style></head><body>
<header class="hero"><div class="w"><nav aria-label="網站"><b>SAR 影像判讀訓練教材</b><a href="#units">基本版</a><a href="#advanced">進階版</a><a href="/">影像瀏覽器</a></nav>
<div class="top"><div><h1>看懂<br>雷達影像</h1><p class="lead">雷達衛星在夜裡、有雲時都能拍到地面，但它的影像不是照片。這份教材用真實影像，教你看懂亮點、陰影和變形。</p><div class="go"><a class="btn" href="basic.html">開始閱讀</a><a href="#advanced">已經會基礎？看進階版</a></div></div>
<figure><img src="img/taipei101.jpg" width="1060" height="1022" alt="臺北 101 的衛星雷達影像，塔身看起來倒向右下方"><figcaption><b>臺北 101 為什麼倒下來了？</b>1 是塔底真正的位置，2 是塔頂出現的位置。雷達依距離排列影像，塔頂離雷達比較近，就排到前面去了。<a href="basic.html#u3" style="color:#a5e4f0">看第 3 單元</a></figcaption></figure></div></div></header>
<main><section id="units"><div class="w"><h2>基本版：8 個單元，從成像原理到找船</h2><p class="sub">給第一次接觸雷達影像的人。需要高中程度的三角函數；每個單元都有練習和解答。</p><ol class="units">@UNITS</ol></div></section>
<section class="look"><div class="w"><figure><img src="img/lookalikes.jpg" width="1351" height="1010" loading="lazy" alt="六張海面雷達影像：大型貨船、錨泊船、碼頭、長浪、碎浪亮點和疑似養殖設施"><figcaption>名稱是看圖判讀的結果，沒有現地資料確認。</figcaption></figure><div><h2>亮點不一定是船</h2><p>這六個亮點都被程式列為候選目標。碼頭、長浪、碎浪和養殖設施，都可能被當成船。</p><p>第 7 單元教你用五個步驟檢查，並用船舶自動識別系統（AIS）的紀錄核對，最後寫出有依據的結論。</p><p><a href="basic.html#u7">閱讀第 7 單元</a></p></div></div></section>
<section id="advanced"><div class="w"><h2>進階版：10 個單元，學會驗證和量測</h2><p class="sub">給讀完基本版的人。目標是能檢查自己的判讀、量出數字，並說明有多少把握。A9 的正式測試成績還沒完成，教材中有註明。</p><ol class="units">@ADV</ol><div class="go"><a class="btn" href="advanced.html">閱讀進階版</a><a href="@APDF">下載 PDF（@APAGES 頁，10 MB）</a><a href="@ZIP">下載實作檔案（@ZMB MB）</a></div></div></section>
<section class="tint"><div class="w"><h2>邊讀邊練習</h2><div class="use"><div><h3>打開真實影像</h3><p>標有「實作」的題目，用<a href="/">影像瀏覽器</a>就能做，免安裝、免登入。第一次使用請先看<a href="/static/manual/index.html">操作手冊</a>。</p></div><div><h3>重算教材的數字</h3><p>會用 Python 的人可以自己驗算：基本版的程式在 <a href="https://github.com/RhynoW/SARSIM/tree/main/SAR%E8%A8%93%E7%B7%B4%E6%95%99%E6%9D%90">GitHub</a>，進階版請<a href="@ZIP">下載實作檔案</a>。</p></div><div><h3>印出來上課</h3><p><a href="@PDF">基本版 PDF</a> 共 24 頁，<a href="@APDF">進階版 PDF</a> 共 @APAGES 頁，都是 A4 大小，解答在書末。</p></div></div></div></section></main>
<footer><div class="w"><p>基本版第 @VER 版（草稿）、進階版第 @AVER 版（試寫版），2026 年 12 月。還沒有文獻佐證的內容，教材中標示為〔補充〕。發現錯誤請到 <a href="https://github.com/RhynoW/SARSIM/issues">GitHub</a> 回報。</p><p>影像：ICEYE Open Data、Capella Space Open Data（皆為 <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>），經裁切與對比調整；進階版單元 A4 的圖由 SpaceNet 6 衍生（<a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>）。其他資料來源見各版教材書末。本教材與這些公司無隸屬或背書關係。</p></div></footer></body></html>
"""

if __name__ == "__main__":
    src = (H / "index.html").read_text(encoding="utf-8"); units = [(m[1], re.sub(r"^\d\s*", "", plain(m[2])), re.sub("^學會：", "", plain(m[3]))) for m in re.finditer(r'<section id="(u\d)">.*?<h2>(.*?)</h2>\s*<p class="goal">(.*?)</p>', src, re.S)]; assert len(units) == 8 and f"第 {VER} 版" in src
    OUT.mkdir(exist_ok=True); (OUT / "img").mkdir(exist_ok=True); [shutil.copy(H / f, OUT / "img") for f in sorted(set(re.findall(r'src="(img/[^"]+)"', src)))]; shutil.copy(H / f"SAR影像判讀訓練教材_v{VER}.pdf", OUT / PDF)
    asrc = (A / "index.html").read_text(encoding="utf-8"); adv = [(m[1], re.sub(r"^(A\d+)\s*", r"\1　", plain(m[2])), re.sub("^學會：", "", plain(m[3]))) for m in re.finditer(r'<section id="(a\d+)">.*?<h2>(.*?)</h2>\s*<p class="goal">(.*?)</p>', asrc, re.S)]; assert len(adv) == 10 and f"試寫版 {AVER}" in asrc
    (OUT / "img-adv").mkdir(exist_ok=True); [shutil.copy(A / f, OUT / "img-adv") for f in sorted(set(re.findall(r'src="(img/[^"]+)"', asrc)))]; shutil.copy(A / f"SAR影像判讀訓練教材_進階版_v{AVER}.pdf", OUT / APDF); shutil.copy(A / "A10_期末作業單.pdf", OUT / "A10-worksheet.pdf")
    with zipfile.ZipFile(OUT / ZIP, "w", zipfile.ZIP_DEFLATED) as z:
        for n in [*PRACTICE, "README.txt"]: z.writestr(zipfile.ZipInfo("SAR進階版實作/" + n, (2026, 12, 28, 0, 0, 0)), README.encode("utf-8-sig") if n == "README.txt" else (A / n).read_bytes(), zipfile.ZIP_DEFLATED)
    import pymupdf
    row = lambda f, L, k: "".join(f'<li><a href="{f}#{i}"><i>{k(i)}</i><b>{t.split("　", 1)[-1]}</b><span>{g}</span></a></li>' for i, t, g in L); page = LAND
    for k, v in {"@UNITS": row("basic.html", units, lambda i: i[1:]), "@ADV": row("advanced.html", adv, str.upper), "@APAGES": str(len(pymupdf.open(OUT / APDF))), "@ZMB": str(round((OUT / ZIP).stat().st_size / 1e6)), "@APDF": APDF, "@PDF": PDF, "@AVER": AVER, "@VER": VER, "@ZIP": ZIP, "@LIVE": LIVE}.items(): page = page.replace(k, v)
    (OUT / "course.js").write_text(JS + "\n", encoding="utf-8", newline="\n")  # 網站的安全設定不允許寫在網頁內的程式碼
    for f, t in (("basic.html", lesson(src, units)), ("advanced.html", lesson_adv(asrc, adv)), ("index.html", page)): (OUT / f).write_text(t, encoding="utf-8", newline="\n")
