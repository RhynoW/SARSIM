"use strict";
// 線上版與離線版共用：以瀏覽器儲存空間代替標註伺服器。LABEL_DATA 由 build_portable.py 產生。
window.PORTABLE = (() => {
  const D = window.LABEL_DATA, key = (who, scene) => `iceye-label/${who}/${scene}`, el = (id) => document.getElementById(id);
  const read = (who, scene) => JSON.parse(localStorage.getItem(key(who, scene)) || "null");
  const BLANK = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
  const has = D.tiles && Object.fromEntries(Object.entries(D.tiles).map(([s, t]) => [s, new Set(t)]));
  const sentKey = (who) => `iceye-label/${who}/sent${D.set ? "-" + D.set : ""}`; // 兩種離線版可能共用瀏覽器儲存空間，下載紀錄要分開
  const revs = (who) => JSON.stringify(D.tasks.map((t) => read(who, t.scene)?.rev || 0));

  async function api(url, options) {
    let m;
    if ((m = url.match(/^\/api\/label\/([^/]+)\/tasks$/))) return D.tasks.map((t) => {
      const d = read(m[1], t.scene);
      return { ...t, total: t.cells.length, done: Object.values(d?.cells || {}).filter((c) => c.done).length, ships: (d?.boxes || []).filter((b) => b.kind === "ship").length };
    });
    if ((m = url.match(/^\/api\/label\/([^/]+)\/(.+)$/))) {
      const [, who, scene] = m, old = read(who, scene);
      if (options?.method !== "PUT") return { task: D.tasks.find((t) => t.scene === scene), saved: old };
      const doc = JSON.parse(options.body);
      if ((old?.rev || 0) !== (doc.rev || 0)) throw Object.assign(new Error("另一個視窗已更新這個場景，請重新整理後再繼續。"), { status: 409 });
      Object.assign(doc, { rev: (old?.rev || 0) + 1, who, saved: new Date().toISOString() });
      try { localStorage.setItem(key(who, scene), JSON.stringify(doc)); } catch { throw new Error("瀏覽器不允許儲存，請下載備份檔"); }
      return { rev: doc.rev, saved: doc.saved };
    }
    if (D.tiles && (m = url.match(/^\/api\/scenes\/([^/]+)\//))) return D.tasks.find((t) => t.scene === m[1]).image;
    return null; // 線上版的影像資訊向網站查詢
  }

  function home(who, list, refresh) {
    el("transfer").hidden = false;
    const now = revs(who), sent = localStorage.getItem(sentKey(who)), any = /[1-9]/.test(now), due = any && now !== sent;
    el("sent").className = due ? "due" : "";
    el("sent").textContent = !any ? "尚無標註。" : due ? "有尚未下載的標註。" : list.every((t) => t.done === t.total) ? "全部標完並已下載，請把檔案寄回。" : `目前的標註都已下載，但還有 ${list.reduce((n, t) => n + t.total - t.done, 0)} 格沒標完。`;
    el("send").disabled = !any;
    el("send").onclick = () => {
      const scenes = D.tasks.map((t) => read(who, t.scene)).filter(Boolean), a = document.createElement("a");
      const u = URL.createObjectURL(new Blob([JSON.stringify({ format: "iceye-label/1", who, made: new Date().toISOString(), scenes }, null, 1)], { type: "application/json" }));
      a.href = u; a.download = `${D.set === "scan" ? "掃描標註" : "標註"}_${who}_${new Date().toISOString().slice(0, 10)}.json`; a.click(); setTimeout(() => URL.revokeObjectURL(u), 10000);
      localStorage.setItem(sentKey(who), now); home(who, list, refresh);
    };
    el("restore").onclick = () => el("file").click();
    el("file").onchange = async () => {
      const f = el("file").files[0]; el("file").value = ""; if (!f) return;
      try {
        const j = JSON.parse(await f.text()), docs = j.scenes || [j];
        if (j.who !== who) throw new Error(`這是代號 ${j.who || "不明"} 的檔案，與目前的 ${who} 不同`);
        if (!docs.length || docs.some((d) => !D.tasks.some((t) => t.scene === d.scene) || !Array.isArray(d.boxes) || !d.cells)) throw new Error("檔案內容不符");
        const newer = docs.filter((d) => (d.rev || 0) > (read(who, d.scene)?.rev || 0)); // 只補上較新的，不蓋掉現有標註
        for (const d of newer) localStorage.setItem(key(who, d.scene), JSON.stringify(d));
        await refresh(); el("home-note").textContent = `已載入 ${newer.length} 個場景；${docs.length - newer.length} 個場景的現有標註相同或較新，保持不變。`;
      } catch (e) { el("home-note").textContent = "無法載入：" + e.message; }
    };
  }
  el("name").value = D.who; navigator.storage?.persist?.().catch(() => {});
  return { api, home, offline: !!D.tiles, url: has && ((scene) => ({ z, x, y }) => (has[scene].has(`${z}/${x}_${y}`) ? `tiles/${scene}/${z}/${x}_${y}.webp` : BLANK)) };
})();
