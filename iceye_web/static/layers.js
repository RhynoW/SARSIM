"use strict";
// ---- 底圖與光學衛星影像 ----
// 全部由瀏覽器直接向供應者讀取，不經過本站伺服器，也不另存圖磚。
const WAYBACK_CONFIG = "https://s3-us-west-2.amazonaws.com/config.maptiles.arcgis.com/waybackconfig.json";
const ESRI_CREDIT = 'Powered by <a href="https://www.esri.com">Esri</a> | Esri, Maxar, Earthstar Geographics, and the GIS User Community';

const store = { // 嵌入其他網站時瀏覽器可能禁止儲存
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { if (v) localStorage.setItem(k, v); else localStorage.removeItem(k); } catch { /* 不保存 */ } },
};

// 偏遠地區常缺最細的圖磚；缺圖時改用上層圖磚放大，避免破洞
const OpticalLayer = L.GridLayer.extend({
  initialize(url, options) { this._url = url; L.GridLayer.prototype.initialize.call(this, options); },
  createTile(coords, done) {
    const tile = el("div"), img = el("img", { alt: "" }), size = this.getTileSize().x;
    tile.style.overflow = "hidden";
    tile.append(img);
    let up = 0;
    const load = () => {
      const n = 2 ** up, x = Math.floor(coords.x / n), y = Math.floor(coords.y / n), z = coords.z - up;
      Object.assign(img.style, { position: "absolute", width: `${size * n}px`, height: `${size * n}px`,
        left: `${-(coords.x - x * n) * size}px`, top: `${-(coords.y - y * n) * size}px` });
      img.src = L.Util.template(this._url, { x, y, z, q: quadkey(x, y, z), s: (this.options.servers || [""])[(x + y) % (this.options.servers?.length || 1)] });
    };
    img.onload = () => done(null, tile);
    img.onerror = () => { if (up < 7 && coords.z - up > 1) { up += 1; load(); } else done(new Error("tile"), tile); };
    load();
    return tile;
  },
});
function quadkey(x, y, z) {
  let q = "";
  for (let i = z - 1; i >= 0; i--) q += ((x >> i) & 1) + 2 * ((y >> i) & 1);
  return q;
}
const optical = (url, options) => new OpticalLayer(url, { maxZoom: 22, maxNativeZoom: 19, ...options });

let releases = null; // Wayback 版本，由新到舊
async function loadReleases() {
  if (releases) return releases;
  const raw = await api(WAYBACK_CONFIG);
  return (releases = Object.values(raw).map((v) => ({
    date: /\d{4}-\d{2}-\d{2}/.exec(v.itemTitle)?.[0], meta: v.metadataLayerUrl,
    url: v.itemURL.replace("{level}", "{z}").replace("{row}", "{y}").replace("{col}", "{x}"),
  })).filter((r) => r.date).sort((a, b) => b.date.localeCompare(a.date)));
}
const nearestRelease = (date) => releases.reduce((best, r) =>
  (Math.abs(Date.parse(r.date) - Date.parse(date)) < Math.abs(Date.parse(best.date) - Date.parse(date)) ? r : best));

const BASES = {
  osm: { name: "街道圖（OpenStreetMap）", make: () => L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 22, maxNativeZoom: 19,
    attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' }) },
  esri: { name: "Esri 衛星影像（最新）", make: () => optical("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}?blankTile=false", { attribution: ESRI_CREDIT }) },
  wayback: { name: "Esri Wayback（歷史影像）", make: async () => {
    await loadReleases();
    if (!wayback.options.length) {
      wayback.append(...releases.map((r, i) => new Option(r.date + (i ? "" : "（最新）"), r.date)));
      if (selectedDate()) wayback.value = nearestRelease(selectedDate()).date;
      if (link.get("release") && releases.some((r) => r.date === link.get("release"))) wayback.value = link.get("release");
    }
    return optical(currentRelease().url, { attribution: ESRI_CREDIT + `（Wayback ${wayback.value}）` });
  } },
  s2: { name: "Sentinel-2 無雲合成（2024，10 公尺）", make: () => optical("https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2024_3857/default/g/{z}/{y}/{x}.jpg", { maxNativeZoom: 14,
    attribution: '<a href="https://s2maps.eu">Sentinel-2 cloudless</a> by EOX（Contains modified Copernicus Sentinel data 2024，<a href="https://creativecommons.org/licenses/by-nc-sa/4.0/">CC BY-NC-SA 4.0</a>）' }) },
  bing: { name: "Bing Maps 衛星（需金鑰）", key: "bing-key", make: async () => {
    const r = await api("https://dev.virtualearth.net/REST/v1/Imagery/Metadata/Aerial?output=json&uriScheme=https&key=" + encodeURIComponent(store.get("bing-key") || keys["bing-key"]))
      .catch(() => { throw new Error("金鑰無效，或無法連線到 Bing Maps。"); });
    const info = r.resourceSets?.[0]?.resources?.[0];
    if (!info) throw new Error("Bing Maps 沒有回傳影像設定。");
    return optical(info.imageUrl.replace("{subdomain}", "{s}").replace("{quadkey}", "{q}").replace("{culture}", "zh-TW"),
      { servers: info.imageUrlSubdomains, maxNativeZoom: Math.min(19, info.zoomMax), attribution: "© Microsoft Bing Maps" });
  } },
  azure: { name: "Azure Maps 衛星（需金鑰）", key: "azure-key", make: async () => {
    const url = "https://atlas.microsoft.com/map/tile?api-version=2024-04-01&tilesetId=microsoft.imagery&tileSize=256&zoom={z}&x={x}&y={y}&subscription-key="
      + encodeURIComponent(store.get("azure-key") || keys["azure-key"]);
    const ok = await fetch(L.Util.template(url, { x: 0, y: 0, z: 1 })).then((r) => r.ok, () => false);
    if (!ok) throw new Error("金鑰無效，或無法連線到 Azure Maps。");
    return optical(url, { attribution: "© Microsoft Azure Maps" });
  } },
};
const keys = {}; // 無法使用 localStorage 時的暫存
const baseStatus = $("#base-status"), wayback = $("#wayback-date"), captured = $("#captured");
const currentRelease = () => releases.find((r) => r.date === wayback.value) || releases[0];
const selectedDate = () => current?.datetime.slice(0, 10);
const opticalId = () => (dual.on && (!baseId || baseId === "osm") ? "esri" : baseId); // 雙視窗左側不放街道圖
let base = null, baseId = null, baseNo = 0;
const shown = []; // 目前在地圖上的底圖，由舊到新

async function setBase(id) {
  const no = ++baseNo, spec = BASES[id];
  document.querySelectorAll("[name=base]").forEach((r) => { r.checked = r.value === id; });
  $("#wayback-box").hidden = id !== "wayback";
  $("#key-box").hidden = !spec.key;
  captured.textContent = "";
  if (spec.key) {
    $("#key").value = store.get(spec.key) || keys[spec.key] || "";
    if (!$("#key").value) { baseStatus.textContent = "請先輸入金鑰；目前仍顯示原本的底圖。"; return; }
  }
  baseStatus.textContent = "載入中…";
  let next;
  try { next = await spec.make(); }
  catch (e) { if (no === baseNo) baseStatus.textContent = "無法載入：" + e.message; return; }
  if (no !== baseNo) return;
  const older = shown.splice(0);  // 快速連換時可能不只一層
  shown.push(...older, next);
  const clear = () => older.forEach((x) => { x.remove(); if (shown.includes(x)) shown.splice(shown.indexOf(x), 1); });
  base = next; baseId = id;
  let failed = 0;
  next.on("loading", () => { failed = 0; });
  next.on("tileerror", () => { failed += 1; });
  // 新圖層載完才移除舊圖層，切換年份時畫面不會閃白
  next.on("load", () => {
    clear();
    if (base === next) baseStatus.textContent = failed ? "此處部分影像無法載入。" : "";
  });
  next.addTo(map);
  // 舊圖層的來源標示與畫面同步；載入過久時也不保留
  setTimeout(clear, 8000);
  store.set("base", id);
  map.fire("baseready");
}

// Wayback 的版本日期是發布日；實際拍攝日期要另外查詢，且只代表畫面中心
let captureNo = 0, lastCapture = "", opticalDate = null, opticalNote = "";
async function showCapture() {
  const id = opticalId(), c = map.getCenter().wrap(), z = Math.min(19, map.getZoom());
  const key = [id, id === "wayback" && wayback.value, c.lat.toFixed(5), c.lng.toFixed(5), z].join();
  if (key === lastCapture) { showDates(); return; }
  lastCapture = key;
  const no = ++captureNo;
  const done = (date, note, long) => { opticalDate = date; opticalNote = note; captured.textContent = long || ""; showDates(); };
  if (!["wayback", "esri"].includes(id)) { done(null, { s2: "2024 年合成", osm: "" }[id] ?? "拍攝日不明"); return; }
  if (z < 12) { done(null, "放大後顯示拍攝日", "放大後可查詢畫面中心的實際拍攝日期。"); return; }
  done(null, "查詢拍攝日…", "查詢拍攝日期…");
  const query = new URLSearchParams({ f: "json", where: "1=1", outFields: "SRC_DATE2,SRC_DATE,SRC_RES,SRC_DESC,NICE_DESC", geometry: `${c.lng},${c.lat}`,
    geometryType: "esriGeometryPoint", inSR: "4326", spatialRel: "esriSpatialRelIntersects", returnGeometry: "false" });
  // 圖層依解析度分 14 級；最新影像服務的分級從第 5 層開始
  const [meta, offset] = id === "esri" ? ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer", 5] : [currentRelease().meta, 0];
  const first = Math.min(13, 23 - z);
  for (const n of [first, first + 1, first - 1, first + 2]) { // 缺資料時查相鄰級別
    if (n < 0 || n > 13) continue;
    let a;
    try { a = (await api(`${meta}/${n + offset}/query?${query}`)).features?.[0]?.attributes; } catch { /* 換下一級 */ }
    if (no !== captureNo) return;
    if (!a) continue;
    const raw = String(a.SRC_DATE || "");
    const date = typeof a.SRC_DATE2 === "number" ? new Date(a.SRC_DATE2).toISOString().slice(0, 10)
      : /^\d{8}$/.test(raw) ? `${raw.slice(0, 4)}-${raw.slice(4, 6)}-${raw.slice(6)}` : null;
    if (!date) continue;
    done(date, "", `畫面中心拍攝日：${date}` + (a.SRC_RES ? `｜解析度約 ${a.SRC_RES} 公尺` : "") + (a.NICE_DESC ? `｜${a.NICE_DESC}` : ""));
    return;
  }
  done(null, "拍攝日不明", "查不到畫面中心的拍攝日期。");
}

const dates = el("span", { id: "dates" });
dates.setAttribute("role", "status");
dates.title = "光學拍攝日只代表畫面中心；同一畫面可能由不同日期的影像拼成。";
function showDates() {
  const sar = selectedDate(), id = opticalId();
  if (!sar || !id) return;
  const when = opticalDate || opticalNote, name = BASES[id].name.replace(/（.*/, "");
  $("#right-name").textContent = `SAR｜${sar}`;
  $("#left-name").textContent = `光學｜${name}${when ? "｜" + when : ""}`;
  document.querySelectorAll(".swipe span").forEach((x, i) => { x.textContent = i ? `SAR ${sar}` : id === "osm" ? "街道圖" : `光學 ${when}`; });
  const days = opticalDate ? Math.round(Math.abs(Date.parse(sar) - Date.parse(opticalDate)) / 864e5) : null;
  dates.textContent = `SAR ${sar}` + (id === "osm" ? "｜底圖為街道圖" : `｜光學 ${when}`) + (days === null ? "" : `｜相差 ${days} 天`);
  dates.classList.toggle("far", days > 180);
}

$("#bases").replaceChildren(...Object.entries(BASES).map(([id, b]) =>
  el("label", {}, el("input", { type: "radio", name: "base", value: id, onchange: () => setBase(id) }), " " + b.name)));
wayback.onchange = () => setBase("wayback");
const step = (d) => { const i = wayback.selectedIndex + d; if (i >= 0 && i < wayback.options.length) { wayback.selectedIndex = i; setBase("wayback"); } };
$("#older").onclick = () => step(1);
$("#newer").onclick = () => step(-1);
$("#nearest").onclick = () => {
  if (!selectedDate()) { baseStatus.textContent = "請先選擇一個場景。"; return; }
  if (!releases) return;
  wayback.value = nearestRelease(selectedDate()).date;
  setBase("wayback");
};
$("#key-box").onsubmit = (e) => {
  e.preventDefault();
  const id = $("[name=base]:checked").value, name = BASES[id].key;
  keys[name] = $("#key").value.trim();
  store.set(name, keys[name]);
  setBase(id);
};
let captureTimer;
map.on("moveend", () => { clearTimeout(captureTimer); captureTimer = setTimeout(showCapture, 600); });
map.on("baseready viewchange", () => showCapture());
let lastScene = null;
map.on("scenechange", () => { // 換場景時，Wayback 改用最接近該場景日期的版本
  if (current && current.id !== lastScene && wayback.options.length) {
    const date = nearestRelease(selectedDate()).date;
    if (date !== wayback.value) { wayback.value = date; if (baseId === "wayback") setBase("wayback"); }
  }
  if (current) lastScene = current.id;
  showDates();
});
const credit = (name) => `SAR data © ${name} (<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>)`;
let credited = "ICEYE";
map.attributionControl.addAttribution(credit(credited));
map.on("scenechange", () => { // 標示目前場景的影像提供者
  const name = current?.provider || "ICEYE";
  if (name === credited) return;
  map.attributionControl.removeAttribution(credit(credited)).addAttribution(credit(name)); credited = name;
});
// 分享網址：#scene=…；由 share() 產生
const link = new URLSearchParams(location.hash.slice(1));
const linked = /^(ICEYE|UMBRA|CAPELLA)_[\w.-]+$/.test(link.get("scene") || "");
const savedBase = linked ? (BASES[link.get("base")] ? link.get("base") : "esri") : store.get("base");
const restorable = BASES[savedBase] && (!BASES[savedBase].key || store.get(BASES[savedBase].key));

// ---- 雙視窗：左為光學（#left-map），右為 SAR（主地圖），位置與縮放同步 ----
const dual = (() => {
  const area = $("#stage"), status = $("#left-status");
  let left = null, layerNo = 0, optic = null, busy = false, cursors = [];

  function follow(from, to) {
    if (busy) return;
    busy = true;
    const center = from.getCenter(), zoom = from.getZoom();
    if (to.getZoom() !== zoom) to.setView(center, zoom, { animate: false });
    else { // 同一縮放層級用平移，避免圖磚整批重載
      const d = to.project(center, zoom).subtract(to.project(to.getCenter(), zoom)).round();
      if (d.x || d.y) to.panBy(d, { animate: false });
    }
    busy = false;
  }
  const fromMain = () => follow(map, left), fromLeft = () => follow(left, map);
  const resized = () => { left.invalidateSize({ animate: false }); fromMain(); };

  async function setOptic() {
    const no = ++layerNo, id = opticalId();
    status.textContent = "載入中…";
    let next;
    try { next = await BASES[id].make(); }
    catch (e) { if (no === layerNo) status.textContent = "無法載入光學影像：" + e.message; return; }
    if (no !== layerNo || !left) return;
    const old = optic;
    optic = next.addTo(left);
    next.on("load", () => old?.remove());
    setTimeout(() => old?.remove(), 8000);
    status.textContent = "";
  }

  const track = (e) => { // 在另一側標出同一位置
    const other = e.target === map ? 0 : 1;
    cursors[other].setLatLng(e.latlng).setStyle({ opacity: 1 });
    cursors[1 - other].setStyle({ opacity: 0 });
  };
  const untrack = () => cursors.forEach((c) => c.setStyle({ opacity: 0 }));

  return {
    get on() { return !!left; },
    get map() { return left; },
    open() {
      if (left) return;
      const center = map.getCenter(), zoom = map.getZoom();
      area.classList.add("dual");
      left = L.map("left-map", { zoomControl: false, minZoom: 1, maxZoom: 22, zoomAnimation: false, worldCopyJump: false }).setView(center, zoom);
      map.invalidateSize({ pan: false });
      map.setView(center, zoom, { animate: false });
      cursors = [left, map].map((m) => L.circleMarker(center, { radius: 8, color: "#ffd400", weight: 2, fill: false, opacity: 0, interactive: false }).addTo(m));
      map.on("move", fromMain).on("resize", resized).on("baseready", setOptic).on("mousemove", track).on("mouseout", untrack);
      left.on("move", fromLeft).on("mousemove", track).on("mouseout", untrack).on("click", (e) => viewer?.query?.(e.latlng));
      fromMain();
      setOptic();
    },
    close() {
      if (!left) return;
      map.off("move", fromMain).off("resize", resized).off("baseready", setOptic).off("mousemove", track).off("mouseout", untrack);
      const center = map.getCenter();
      cursors.forEach((c) => c.remove());
      left.remove();
      left = optic = null; layerNo += 1;
      area.classList.remove("dual");
      map.invalidateSize({ pan: false });
      map.setView(center, map.getZoom(), { animate: false });
    },
  };
})();

// ---- SAR 與底圖比對：卷簾（Swipe）與混合（Blend） ----
let compareMode = ""; // 換場景時沿用：""、"swipe" 或 "dual"
const BLENDS = { normal: "一般（疊加）", multiply: "色彩增值（保留暗部）", screen: "濾色（保留亮部）", overlay: "覆蓋（加強對比）",
  luminosity: "明度（SAR 明暗＋光學色彩）", difference: "差異（相同處變黑）" };

function compareTools(link) {
  const pane = map.getPane("sar"), box = map.getContainer();
  const hint = el("p", { className: "note" });
  hint.setAttribute("role", "status");
  const blend = el("select", {}, ...Object.entries(BLENDS).map(([value, name]) => new Option(name, value)));
  const buttons = Object.entries({ "": "疊加", swipe: "卷簾", dual: "雙視窗" }).map(([mode, name]) =>
    Object.assign(el("button", { type: "button", textContent: name, onclick: () => use(mode) }), { mode }));
  const opacity = el("input", { type: "range", min: 0, max: 1, step: 0.05, value: 1 });
  opacity.oninput = () => { pane.style.opacity = opacity.value; };
  opacity.onchange = () => map.fire("viewchange");
  const bar = el("div", { className: "swipe", tabIndex: 0 }, el("span", { textContent: "底圖" }), el("i", { textContent: "⇔" }), el("span", { textContent: "SAR" }));
  for (const [k, v] of [["role", "slider"], ["aria-label", "卷簾位置，右側為 SAR"], ["aria-valuemin", 0], ["aria-valuemax", 100]]) bar.setAttribute(k, v);
  let at = 0.5; // 佔地圖寬度的比例

  const active = () => bar.isConnected;
  const place = () => {
    if (!active()) return;
    const { x: w, y: h } = map.getSize();
    // 圖層座標隨平移改變，因此每次移動都要重算裁切範圍
    const a = map.containerPointToLayerPoint([w * at, 0]), b = map.containerPointToLayerPoint([w, h]);
    pane.style.clipPath = `polygon(${a.x}px ${a.y}px, ${b.x}px ${a.y}px, ${b.x}px ${b.y}px, ${a.x}px ${b.y}px)`;
    bar.style.left = `${at * 100}%`;
    bar.setAttribute("aria-valuenow", Math.round(at * 100));
  };
  const move = (value) => { at = Math.min(1, Math.max(0, value)); place(); remember(); };
  const explain = () => {
    hint.textContent = baseId !== "osm" ? "" : dual.on ? "目前底圖是街道圖，左側自動使用 Esri 衛星影像；可在「圖層」面板更換。"
      : active() || blend.value !== "normal" ? "目前底圖是街道圖；可在「圖層」面板改用衛星影像。" : "";
  };
  L.DomEvent.disableClickPropagation(bar); // 拖曳把手時不移動地圖，也不觸發像素查詢
  bar.addEventListener("pointerdown", (e) => { e.stopPropagation(); e.preventDefault(); bar.focus(); bar.setPointerCapture(e.pointerId); });
  bar.addEventListener("pointermove", (e) => {
    if (bar.hasPointerCapture(e.pointerId)) { const r = box.getBoundingClientRect(); move((e.clientX - r.left) / r.width); }
  });
  bar.addEventListener("keydown", (e) => {
    const next = { ArrowLeft: at - 0.02, ArrowRight: at + 0.02, Home: 0, End: 1 }[e.key];
    if (next === undefined) return;
    e.preventDefault(); e.stopPropagation();
    move(next);
  });
  const stop = () => {
    bar.remove();
    pane.style.clipPath = "";
    map.off("move zoom viewreset zoomend resize", place);
  };
  const use = (mode) => {
    compareMode = mode;
    if (active()) stop();
    if (mode === "dual") dual.open(); else dual.close();
    buttons.forEach((b) => b.setAttribute("aria-pressed", b.mode === mode));
    if (mode === "swipe") {
      box.append(bar);
      map.on("move zoom viewreset zoomend resize", place);
      place();
    }
    explain();
    map.fire("viewchange");
  };
  blend.onchange = () => { pane.style.mixBlendMode = blend.value; explain(); map.fire("viewchange"); };
  const copy = el("button", { type: "button", textContent: "複製連結" });
  copy.onclick = async () => {
    const url = share();
    try { await navigator.clipboard.writeText(url); copy.textContent = "已複製"; }
    catch { hint.replaceChildren("瀏覽器不允許自動複製，請手動複製：", el("input", { value: url, readOnly: true, onfocus: (e) => e.target.select() })); hint.lastChild.focus(); }
    setTimeout(() => { copy.textContent = "複製連結"; }, 2000);
  };
  map.on("baseready", explain);
  if (link) {
    if (Object.hasOwn(BLENDS, link.get("blend"))) blend.value = pane.style.mixBlendMode = link.get("blend");
    const o = parseFloat(link.get("op")), p = parseFloat(link.get("at"));
    if (o >= 0 && o <= 1) opacity.value = pane.style.opacity = o;
    if (p >= 0 && p <= 1) at = p;
  }
  const group = el("div", { className: "group" }, ...buttons);
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", "比對方式");
  $("#compare").replaceChildren(group, el("label", {}, "混合", blend), el("label", {}, "SAR 透明度", opacity), dates, copy, hint);
  const asked = link?.get("mode");
  use(["swipe", "dual"].includes(asked) ? asked : link ? "" : compareMode);
  return {
    state: () => ({ mode: compareMode, blend: blend.value, op: opacity.value, at: at.toFixed(3) }),
    close() { stop(); dual.close(); map.off("baseready", explain); pane.style.mixBlendMode = ""; },
  };
}

// ---- 分享網址：記錄場景、位置與比對方式；不含金鑰 ----
function share() {
  const p = new URLSearchParams();
  if (current) {
    const c = map.getCenter().wrap();
    p.set("scene", current.id);
    p.set("pos", [c.lat.toFixed(6), c.lng.toFixed(6), map.getZoom()].join());
    if (baseId) p.set("base", baseId);
    if (baseId === "wayback") p.set("release", wayback.value);
    if (viewer?.state) for (const [k, v] of Object.entries({ view: 1, ...viewer.state(), ...viewer.compare.state() })) p.set(k, v);
  }
  return location.origin + location.pathname + (current ? "#" + p : "");
}
let rememberTimer;
function remember() {
  clearTimeout(rememberTimer);
  rememberTimer = setTimeout(() => history.replaceState(null, "", share()), 300);
}
async function openLink() {
  await select(link.get("scene"), true);
  if (!current) return;
  lastScene = current.id; // 保留連結指定的 Wayback 版本
  const [lat, lng, z] = (link.get("pos") || "").split(",").map(Number);
  if (Math.abs(lat) <= 85 && Math.abs(lng) <= 180 && z >= 1 && z <= 22) map.setView([lat, lng], z, { animate: false });
  if (link.get("view")) await openViewer(current, link);
}
window.addEventListener("hashchange", () => location.reload()); // 在同一分頁貼上另一個分享網址

// ---- 左側工具條：收折與展開面板 ----
const narrow = matchMedia("(max-width:900px)");
const rail = [...document.querySelectorAll("#rail [data-panel]")];
const panelOf = (b) => document.getElementById(b.dataset.panel);
function syncRail() {
  for (const b of rail) b.setAttribute("aria-expanded", !panelOf(b).hidden);
  $("#rail [data-panel=detail]").disabled = !selected;
}
function toggle(id, open) {
  // 手機一次只開一個面板；瀏覽影像時左側也只開一個，保留地圖寬度
  if (open && narrow.matches) rail.forEach((b) => { panelOf(b).hidden = true; });
  else if (open && viewer && id !== "detail") for (const x of ["filters", "results", "layers"]) if (x !== id) document.getElementById(x).hidden = true;
  document.getElementById(id).hidden = !open;
  if (!narrow.matches) store.set("panels", rail.map((b) => b.dataset.panel).filter((p) => p !== "detail" && !document.getElementById(p).hidden).join(",") || "none");
}
for (const b of rail) b.onclick = () => toggle(b.dataset.panel, panelOf(b).hidden);
document.addEventListener("click", (e) => {
  const b = e.target.closest?.(".collapse");
  if (!b) return;
  const id = b.closest("[data-side]").id;
  toggle(id, false);
  $(`#rail [data-panel=${id}]`).focus();
});
narrow.addEventListener("change", () => { // 視窗變窄時只留一個面板，避免互相遮住
  if (!narrow.matches) return;
  const open = rail.map(panelOf).filter((x) => !x.hidden);
  const keep = open.find((x) => x.id === "detail") || open[0];
  for (const x of open) if (x !== keep) x.hidden = true;
});
const saved = store.get("panels");
for (const id of ["filters", "results", "layers"]) document.getElementById(id).hidden = narrow.matches || linked || (saved ? !saved.split(",").includes(id) : id === "layers");
new MutationObserver(() => {
  if (narrow.matches && !$("#detail").hidden) {
    // 只改仍展開的面板；重設相同屬性也會再次觸發監聽，形成無限迴圈
    for (const id of ["filters", "results", "layers"]) if (!document.getElementById(id).hidden) document.getElementById(id).hidden = true;
  }
  syncRail();
}).observe($("main"), { attributes: true, attributeFilter: ["hidden"], subtree: true });
syncRail();
new ResizeObserver(() => map.invalidateSize({ animate: false })).observe($("#map"));

// ---- 啟動 ----
map.on("moveend baseready scenechange viewchange", remember);
(async () => {
  if (linked) await openLink(); // 先選場景，Wayback 才知道要配合哪個日期
  await setBase(restorable ? savedBase : linked ? "esri" : "osm");
  if (!base) await setBase("osm");
})();
