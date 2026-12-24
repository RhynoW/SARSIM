"""模擬頁面的實機檢查（會真的跑 TripoSplat，四張照片約數分鐘）：python check_simulator.py <截圖資料夾> [--keep] [--fleet 只檢查艦艇庫]
流程：載入內建範例 → 自動去背、建模、成像 → 換角度 → 換模型 → 下載 → 刪除。"""
import sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright
U = "http://127.0.0.1:8000"


def fleet(g, out):
    """艦艇庫：每個已建立的艦級都能開啟，尺寸、授權標示與 SAR 影像正確。"""
    n = 0
    for c in g.request.get(U + "/api/sim/fleet").json()["classes"]:
        if not (c["model"] and c["model"]["state"] == "ready"): continue
        g.click(f".ship[data-id='{c['id']}'] button"); g.wait_for_function("n => document.querySelector('#model-info').textContent.startsWith(n)", arg=c["name"]); g.wait_for_function("() => { const i = document.querySelector('#sar img'); return i.complete && i.naturalWidth > 0; }"); n += 1
        assert float(g.input_value("#L")) == c["dims"][0] and float(g.input_value("#W")) == c["dims"][1], c["id"]; assert g.locator("#credits li").count() == len(c["photos"]), c["id"]; g.wait_for_timeout(700); g.screenshot(path=out / f"fleet_{c['id']}.png")
    print("艦艇庫", g.locator(".ship").count(), "級，已開啟", n, "級")


def main(out, keep):
    out = Path(out); out.mkdir(parents=True, exist_ok=True); err = []
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]); g = b.new_page(viewport=dict(width=1440, height=900)); g.on("console", lambda m: err.append(m.text) if m.type == "error" else None); g.on("pageerror", lambda e: err.append(str(e)))
        for _ in range(30):
            try: g.goto(U); break
            except Exception: time.sleep(1)
        g.click("#rail a[href='/simulator']"); g.wait_for_selector(".ship"); g.wait_for_timeout(1500); g.screenshot(path=out / "sim_0_start.png"); fleet(g, out)
        if "--fleet" in sys.argv: assert not err, err; print("艦艇庫通過"); return b.close()
        g.click("#step1 summary"); had = g.locator("#models li").count()
        g.click(".example"); t = time.time(); g.wait_for_selector("#models li.running", timeout=30000); g.wait_for_timeout(8000); g.screenshot(path=out / "sim_1_building.png")
        g.wait_for_function("() => document.querySelector('#message').textContent.includes('已自動產生') || document.querySelector('#message.error')", timeout=1200000); assert "已自動產生" in g.inner_text("#message"), g.inner_text("#message"); print("全自動流程", round(time.time() - t), "秒")
        print("尺寸", [g.input_value(x) for x in ("#L", "#W", "#H")], g.inner_text("#ratio"), "|", g.locator("#cuts button").all_inner_texts(), g.inner_text("#cut-note")); g.wait_for_function("() => document.querySelector('#sar img').naturalWidth > 0"); g.wait_for_timeout(500); g.screenshot(path=out / "sim_2_auto.png")
        assert g.evaluate("() => document.documentElement.scrollHeight <= innerHeight && document.querySelector('#stage').getBoundingClientRect().bottom <= innerHeight"), '桌面版畫面超出視窗'
        for n, v in (("incidence", 45), ("heading", 60)): g.locator(f"[name={n}]").evaluate("(e, v) => { e.value = v; e.oninput(); }", v)
        g.click("#shoot button.main"); g.wait_for_function("() => document.querySelectorAll('#shots button').length === 2 && document.querySelector('#message').textContent === '完成'", timeout=60000); assert "船頭 60°" in g.inner_text("#shot-info"); g.wait_for_timeout(500); g.screenshot(path=out / "sim_3_image.png"); g.click("[data-kind=parts]"); g.wait_for_timeout(500); g.screenshot(path=out / "sim_4_parts.png")
        for a in g.locator("#files a, #obj").all(): r = g.request.get(U + a.get_attribute("href")); assert r.ok and len(r.body()) > 100, a.get_attribute("href")
        k = g.locator("#cuts button[aria-pressed=false]").first; k.click(); g.wait_for_function("() => document.querySelector('#cut-note').textContent.includes('手動選擇')"); g.locator("#cuts button").first.click(); g.wait_for_function("() => !document.querySelector('#cut-note').textContent.includes('手動選擇')")
        g.reload(); g.wait_for_selector("#shots button"); assert g.input_value("#L") == "304.5"      # 重新整理後設定仍在
        g.set_viewport_size(dict(width=390, height=844)); assert g.evaluate("() => document.documentElement.scrollWidth <= innerWidth"), "手機寬度溢出"
        if not keep: g.on("dialog", lambda d: d.accept()); g.locator("#models li").first.locator("button", has_text="刪除").click(); g.wait_for_function(f"() => document.querySelectorAll('#models li').length === {had}")
        assert not err, err; print("通過"); b.close()


if __name__ == "__main__": main(sys.argv[1], "--keep" in sys.argv)
