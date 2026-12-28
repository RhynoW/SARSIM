"use strict";
document.getElementById("broken")?.remove(); // 離線版：程式能執行，表示已正確解壓縮
const $ = (id) => document.getElementById(id);
const COLOR = { ship: "#ff4fa8", other: "#ffd400", ignore: "#49b7ff" };
const HINT = { ship: "點船身的一端。", other: "點目標的一端。", ignore: "點要略過區域的一邊。" };
// 掃描模式解析度太粗，看不出船身：task.point 為真時，船和「不是船」只點中心（point），corners 只是佔位的小方塊
const dot = () => !!task?.point && kind() !== "ignore";
const hint = () => (dot() ? "先放大到看得清楚，再點目標的中心，點一下就完成。" : HINT[kind()]);
// 影像只有一種灰階（task.image.view，涵蓋三種明暗），明暗由瀏覽器換算；所有標註者因此看到相同的影像
const TONE = { auto: [0, 1], sea: [-0.05, 0.5], bright: [0.4, 1.25] };
const portable = window.PORTABLE; // 線上版與離線版：標註存在瀏覽器，見 portable.js
const map = L.map("map", { doubleClickZoom: false, zoomAnimation: false, fadeAnimation: false, maxZoom: 22, zoomSnap: 0.5 });
L.control.scale({ imperial: false }).addTo(map);
let who = "", task, doc, info, tiles, at = 0, drawing = [], picked = null, history = [], saveTimer, saving = false, dirty = false, blocked = false, openNo = 0;
const boxes = L.layerGroup().addTo(map), draft = L.layerGroup().addTo(map), frame = L.layerGroup().addTo(map);

async function api(url, options) {
  if (portable) { const p = await portable.api(url, options); if (p) return p; }
  const r = await fetch(url, options), body = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(body.error || `伺服器回應 ${r.status}`), { status: r.status });
  return body;
}
const url = (scene) => `/api/label/${encodeURIComponent(who)}/${scene}`;

// ---- 場景清單 ----
async function home() {
  $("work").hidden = true; $("home").hidden = false;
  const list = await api(`/api/label/${encodeURIComponent(who)}/tasks`);
  portable?.home(who, list, home);
  $("tasks").replaceChildren(...list.map((t) => {
    const b = document.createElement("button"), li = document.createElement("li"), a = document.createElement("b"), n = document.createElement("span"), s = document.createElement("small");
    a.textContent = `${t.order}. ${t.title}`; n.textContent = t.done === t.total ? `完成｜${t.ships} 艘` : `${t.done} / ${t.total} 格`; s.textContent = `${t.time.slice(0, 10)}｜${t.mode}`;
    b.append(a, n, s); b.onclick = () => open(t.scene).catch((e) => { $("home-note").textContent = "無法開啟：" + e.message; }); li.append(b); return li;
  }));
}
$("who").onsubmit = (e) => {
  e.preventDefault(); who = $("name").value.trim().toUpperCase();
  try { localStorage.setItem("label.who", who); } catch { /* 無法記住時不影響使用 */ }
  home().catch((x) => { $("home-note").textContent = "無法載入：" + x.message; });
};
try { $("name").value = localStorage.getItem("label.who") || $("name").value; } catch { /* 同上 */ }

// ---- 開啟場景 ----
async function open(scene) {
  const no = ++openNo;
  $("home-note").textContent = "開啟影像中，第一次約需十幾秒…";
  const [d, i] = await Promise.all([api(url(scene)), api(`/api/scenes/${scene}/image/GRD`)]);
  if (no !== openNo) return;
  if (i.version !== d.task.image.version) throw new Error("影像換算方式已更新，與工作清單不符。請通知管理者重新產生工作清單。");
  task = d.task; info = d.task.image; blocked = dirty = false; drawing = []; picked = null; history = [];
  doc = d.saved || { scene, rev: 0, boxes: [], cells: {}, started: new Date().toISOString() };
  doc.image_version = info.version; // 記錄座標換算版本，供日後追查
  at = 0; start = last = Date.now(); // 新場景重新計時
  const w = info.bounds; $("home").hidden = true; $("work").hidden = false; $("home-note").textContent = "";
  map.invalidateSize(); tiles?.remove();
  const v = info.view, address = portable?.offline ? "{file}" : `/api/scenes/${scene}/image/GRD/{z}/{x}/{y}.png?size=512&v=${info.version}&low=${v.low}&high=${v.high}&calibrated=${+info.calibrated}`;
  tiles = L.tileLayer(address,
    { tileSize: 512, zoomOffset: -1, minZoom: 1, maxZoom: 22, maxNativeZoom: v.zoom, bounds: [[w[1], w[0]], [w[3], w[2]]], keepBuffer: 1, file: portable?.offline ? portable.url(scene) : null });
  // 讀不到的圖磚記為 bad：自動重試 4 次（3、6、12、24 秒），補齊以前不能按「標完」，免得把空白當成沒有船
  tiles.on("tileerror", (e) => { const t = e.tile; t.bad = true; t.tried = (t.tried || 0) + 1; if (t.tried <= 4) setTimeout(() => { if (t.isConnected) t.src = t.src; }, 1500 * 2 ** t.tried); say(t.tried <= 4 ? "部分影像沒讀到，正在重試，請稍候。" : "部分影像無法讀取。請檢查網路，再按「回到這格」重試；也可以先跳過。"); });
  tiles.on("tileload", (e) => { if (!e.tile.bad) return; e.tile.bad = false; if (!missing()) say(hint()); });
  $("title").textContent = task.title; $("how-box").hidden = !!task.point; $("how-dot").hidden = !task.point;
  if (portable?.offline) $("viewer").hidden = true; else $("viewer").href = "/#" + new URLSearchParams({ scene, view: 1, base: "esri" });
  const next = task.cells.findIndex((c) => !doc.cells[c.id]?.done);
  go(next < 0 ? 0 : next); tone(); tiles.addTo(map); paint(); status("");
}
function tone() {
  const v = info.view, span = info.high - info.low, [a, b] = TONE[$("tone").value].map((k) => (info.low + k * span - v.low) / (v.high - v.low));
  for (const f of document.querySelectorAll("#tone-filter feFuncR,#tone-filter feFuncG,#tone-filter feFuncB")) { f.setAttribute("slope", 1 / (b - a)); f.setAttribute("intercept", -a / (b - a)); }
}
$("tone").onchange = tone;

// ---- 格子 ----
function missing() { const m = $("map").getBoundingClientRect(); return [...document.querySelectorAll("#map img.leaflet-tile")].some((t) => { const r = t.getBoundingClientRect(); return t.bad && r.right > m.left && r.left < m.right && r.bottom > m.top && r.top < m.bottom; }); }
const area = (c) => L.latLngBounds([c.bounds[1], c.bounds[0]], [c.bounds[3], c.bounds[2]]);
function fit() { map.fitBounds(area(task.cells[at]), { animate: false, padding: [10, 10] }); }
function go(i) {
  tick(); at = (i + task.cells.length) % task.cells.length; cancel(); pick(null);
  frame.clearLayers();
  task.cells.forEach((c, k) => L.rectangle(area(c), { color: k === at ? "#ffe600" : "#7d8f97", weight: k === at ? 3 : 1, dashArray: k === at ? "8 6" : null, fill: false, interactive: false }).addTo(frame));
  fit(); progress(); start = Date.now();
}
function progress() {
  const n = task.cells.filter((c) => doc.cells[c.id]?.done).length, all = task.cells.length;
  $("progress").textContent = `第 ${at + 1} 格，共 ${all} 格。已完成 ${n} 格，標了 ${doc.boxes.filter((b) => b.kind === "ship").length} 艘船。${n === all ? "這個場景已全部完成。" : doc.cells[task.cells[at].id]?.done ? "這格已標完。" : ""}`;
  $("fill").style.width = `${n / all * 100}%`;
}
$("done").onclick = () => {
  if (drawing.length) { say("還有一個框沒畫完。請完成或取消。"); return; }
  if (tiles.isLoading()) { say("影像還在載入，請看完整格再標完。"); return; }
  if (missing()) { say("這格還有影像沒讀到，不能標完。請等影像出現，或先跳過這格。"); return; }
  tick(); const c = doc.cells[task.cells[at].id] ??= { seconds: 0 };
  c.done = true; change();
  const later = task.cells.findIndex((x, k) => k > at && !doc.cells[x.id]?.done), any = task.cells.findIndex((x) => !doc.cells[x.id]?.done);
  if (any < 0) { progress(); say("這個場景已全部完成，可以回場景清單。"); } else go(later < 0 ? any : later);
};
$("skip").onclick = () => go(at + 1); $("prev").onclick = () => go(at - 1); $("fit").onclick = () => { fit(); for (const t of document.querySelectorAll("#map img.leaflet-tile")) if (t.bad) t.src = t.src; }; // 立即重讀失敗的圖磚；不可用 redraw()，半級縮放時會要求不存在的層級

// ---- 工時：60 秒沒有動作就不計 ----
let start = Date.now(), last = Date.now();
function tick() {
  if (!doc || !task || $("work").hidden) return;
  const s = Math.max(0, Math.min(Date.now(), last + 60000) - start) / 1000;
  const c = doc.cells[task.cells[at].id] ??= { seconds: 0 };
  c.seconds = Math.round((c.seconds + s) * 10) / 10; start = Date.now();
}
for (const k of ["pointermove", "pointerdown", "keydown", "wheel"]) addEventListener(k, () => { if (Date.now() - last > 60000) { tick(); start = Date.now(); } last = Date.now(); }, { capture: true, passive: true });

// ---- 畫框：兩端定長度，第三點定寬度 ----
const R = 6378137, rad = Math.PI / 180;
function plane(o) { const k = Math.cos(o.lat * rad) * R * rad; return { to: (p) => [(p.lng - o.lng) * k, (p.lat - o.lat) * R * rad], from: ([x, y]) => L.latLng(o.lat + y / R / rad, o.lng + x / k) }; }
function rect(a, b, c) {
  const P = plane(a), [x, y] = P.to(b), [u, v] = P.to(c), len = Math.hypot(x, y), nx = -y / len, ny = x / len, d = u * nx + v * ny, w = Math.max(1, Math.abs(d) * 2);
  // 第三點為船身一側；以長軸為中心，兩側等寬
  return { corners: [[0, 0, 1], [x, y, 1], [x, y, -1], [0, 0, -1]].map(([p, q, s]) => P.from([p + nx * w / 2 * s, q + ny * w / 2 * s])), length: len, width: w };
}
const ring = (b) => b.corners.map(([lng, lat]) => [lat, lng]);
function paint() {
  boxes.clearLayers();
  for (const b of doc.boxes) {
    const p = b.point ? L.circleMarker([b.point[1], b.point[0]], { radius: b === picked ? 13 : 10, color: COLOR[b.kind], weight: b === picked ? 5 : 2.5, dashArray: b.sure ? null : "5 5", fillOpacity: .01, bubblingMouseEvents: false }).addTo(boxes) : L.polygon(ring(b), { color: COLOR[b.kind], weight: b === picked ? 5 : 2.5, dashArray: b.sure ? null : "5 5", fillOpacity: b.kind === "ignore" ? .18 : .01, bubblingMouseEvents: false }).addTo(boxes);
    p.on("click", (e) => { if (drawing.length) return click(e); pick(b); });
  }
}
function say(t) { $("hint").textContent = t; }
function cancel() { drawing = []; draft.clearLayers(); $("cancel").hidden = true; if (doc) say(hint()); }
const kind = () => document.querySelector("[name=kind]:checked").value;
function click(e) {
  if (!doc || blocked) return;
  if (picked) pick(null); // 直接接著畫下一個，不必先取消選取
  const p = e.latlng;
  if (dot()) return add(rect(p, plane(p).from([2, 0]), plane(p).from([1, 1])), p);
  if (drawing.length === 1 && map.distance(drawing[0], p) < 2) { say("兩點太近。請點船身的另一端。"); return; }
  drawing.push(p); $("cancel").hidden = false;
  if (drawing.length === 1) { L.circleMarker(p, { radius: 5, color: COLOR[kind()], interactive: false }).addTo(draft); say("再點另一端。"); return; }
  if (drawing.length === 2) { say("移動滑鼠拉出寬度，再點一下完成。"); return; }
  add(rect(...drawing));
}
function add(r, point) {
  const k = kind();
  const b = { id: crypto.randomUUID?.() || String(Date.now() + Math.random()), kind: k, sure: true, corners: r.corners.map((q) => [+q.lng.toFixed(8), +q.lat.toFixed(8)]), length_m: +r.length.toFixed(1), width_m: +r.width.toFixed(1), cell: task.cells[at].id, made: new Date().toISOString() };
  if (point) Object.assign(b, { point: [+point.lng.toFixed(8), +point.lat.toFixed(8)], length_m: null, width_m: null });
  remember(); doc.boxes.push(b); cancel(); change(); paint(); pick(b);
}
map.on("click", click);
map.on("mousemove", (e) => {
  if (!drawing.length) return;
  draft.clearLayers(); const style = { color: COLOR[kind()], weight: 2, interactive: false, fillOpacity: .05 };
  if (drawing.length === 1) L.polyline([drawing[0], e.latlng], style).addTo(draft); else L.polygon(rect(...drawing, e.latlng).corners, style).addTo(draft);
});
function pick(b) {
  picked = b; $("picked").hidden = !b; if (doc) paint();
  if (b) { $("size").textContent = `${{ ship: "船", other: "不是船", ignore: "不評分區" }[b.kind]}｜${b.point ? "只標中心" : `亮區約 ${b.length_m.toFixed(0)} × ${b.width_m.toFixed(0)} 公尺`}｜${b.sure ? "確定" : "不確定"}`; $("sure").textContent = b.sure ? "改為不確定（U）" : "改為確定（U）"; say("已選取這個框，可修改或刪除。要畫下一個，直接點即可。"); }
  else if (doc && !drawing.length) say(hint());
}
const remember = () => { history.push(JSON.stringify(doc.boxes)); if (history.length > 100) history.shift(); };
$("sure").onclick = () => { remember(); picked.sure = !picked.sure; change(); pick(picked); };
$("drop").onclick = () => { remember(); doc.boxes = doc.boxes.filter((b) => b !== picked); pick(null); change(); };
$("undo").onclick = () => { if (drawing.length) { cancel(); return; } if (!history.length) { say("沒有可復原的步驟。"); return; } doc.boxes = JSON.parse(history.pop()); pick(null); change(); };
$("cancel").onclick = () => { if (picked) pick(null); cancel(); };
$("kinds").onchange = () => { cancel(); pick(null); };
addEventListener("keydown", (e) => {
  if (e.repeat || $("work").hidden || e.ctrlKey && e.key !== "z" || e.metaKey || e.altKey || e.target.matches("select,input:not([type=radio])")) return;
  const k = e.key.toLowerCase();
  const act = { n: "done", escape: "cancel", u: picked && "sure", delete: picked && "drop", z: e.ctrlKey && "undo" }[k];
  if (act) { e.preventDefault(); $(act).click(); }
  else if ("123".includes(k) && k) { document.querySelectorAll("[name=kind]")[k - 1].checked = true; $("kinds").onchange(); }
});

// ---- 儲存：改動後自動存到本機資料夾 ----
function status(t, bad) { $("saved").textContent = t; $("saved").className = bad ? "bad" : ""; }
function change() { dirty = true; progress(); status("儲存中…"); clearTimeout(saveTimer); saveTimer = setTimeout(save, 400); }
async function save() {
  if (!dirty || blocked) return true;
  if (saving) { clearTimeout(saveTimer); saveTimer = setTimeout(save, 300); return false; }
  saving = true; dirty = false; const mine = doc;
  try {
    const r = await api(url(mine.scene), { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(mine) });
    mine.rev = r.rev; if (mine === doc && !dirty) status("已儲存");
    return true;
  } catch (e) {
    dirty = true; blocked = e.status === 409;
    status(blocked ? e.message : `尚未儲存：${e.message}。會自動重試，也可下載備份檔。`, true);
    if (!blocked) { clearTimeout(saveTimer); saveTimer = setTimeout(save, 5000); }
    return false;
  } finally { saving = false; }
}
async function flush() { for (let i = 0; i < 20 && (saving || dirty) && !blocked; i++) { clearTimeout(saveTimer); if (!saving && !await save()) return false; await new Promise((r) => setTimeout(r, 50)); } return !dirty; }
$("back").onclick = async () => { cancel(); tick(); dirty = true; if (!await flush()) { say("還沒存好，請先下載備份檔。"); return; } doc = null; home(); };
addEventListener("beforeunload", (e) => { if (dirty || saving) e.preventDefault(); });
$("export").onclick = () => {
  const a = document.createElement("a"), u = URL.createObjectURL(new Blob([JSON.stringify({ ...doc, who }, null, 1)], { type: "application/json" }));
  a.href = u; a.download = `${who}_${doc.scene}.json`; a.click(); setTimeout(() => URL.revokeObjectURL(u), 10000);
};
