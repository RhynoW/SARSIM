"use strict";
const $ = (s) => document.querySelector(s);
const form = $("#filters");
const COLOR = "#0b6478", PICK = "#c2410c";

const map = L.map("map", { preferCanvas: true, worldCopyJump: true, minZoom: 1, maxZoom: 22 }).setView([25, 10], 2);
L.control.scale({ imperial: false }).addTo(map);
const layer = L.layerGroup().addTo(map);
const picked = L.layerGroup().addTo(map);

let scenes = [], selected = null, current = null, searchNo = 0; // current：已載入資料的選取場景

// 一律用 textContent 建立內容，不插入 HTML 字串
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}
async function api(url, options) {
  let response;
  for (let tries = options?.method ? 0 : 2; ; tries -= 1) { // 只有讀取可安全重試
    response = await fetch(url, options).catch((e) => { if (tries <= 0 || e.name === "AbortError") throw e; });
    if (tries <= 0 || (response && ![429, 502, 503, 504].includes(response.status))) break;
    await new Promise((done) => setTimeout(done, response?.status === 429 ? 15000 : 700));
    if (options?.signal?.aborted) throw new DOMException("", "AbortError");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || (response.status === 429 ? "目前請求過多，請等約半分鐘再試" : `伺服器回應 ${response.status}`));
  return body;
}
const collapse = () => el("button", { type: "button", className: "collapse", textContent: "收折" });
const placeName = (s) => [s.country || s.sea, s.site || s.place].filter(Boolean).join("・")
  || `${s.lat.toFixed(3)}, ${s.lon.toFixed(3)}`;
const time = (s) => s.datetime.slice(0, 16).replace("T", " ") + " UTC";

function params() {
  const p = new URLSearchParams();
  for (const [k, v] of new FormData(form)) if (v) p.append(k, v);
  if ($("#in-view").checked) {
    const b = map.getBounds();
    if (b.getEast() - b.getWest() < 360) {
      const wrap = (x) => L.Util.wrapNum(x, [-180, 180], true);
      p.set("bbox", [wrap(b.getWest()), Math.max(-90, b.getSouth()), wrap(b.getEast()), Math.min(90, b.getNorth())].join(","));
    }
  }
  return p;
}

async function search() {
  const no = ++searchNo, p = params();
  $("#csv").href = "/api/export.csv?" + p;
  $("#geojson").href = "/api/export.geojson?" + p;
  try {
    const data = await api("/api/scenes?" + p);
    if (no !== searchNo) return; // 已有更新的查詢
    scenes = data.scenes;
    $("#count").textContent = `${data.total} 個場景`;
    renderList();
    renderMap();
  } catch (e) {
    if (no === searchNo) $("#count").textContent = "查詢失敗：" + e.message;
  }
}

const thumbImage = (id) => { const x = el("img", { alt: "", width: 52, height: 52 }); x.dataset.scene = id; return x; };
// 縮圖：捲到附近才載入，並合併成一個請求；公開主機對單一 IP 的請求數有限制
const thumbs = new Map(), wanted = new Set();
let thumbTimer;
const showThumb = (img) => { img.src = thumbs.get(img.dataset.scene); };
const thumbWatch = new IntersectionObserver((entries) => {
  for (const { isIntersecting, target } of entries) {
    if (!isIntersecting) continue;
    thumbWatch.unobserve(target);
    if (thumbs.has(target.dataset.scene)) showThumb(target); else wanted.add(target);
  }
  clearTimeout(thumbTimer);
  if (wanted.size) thumbTimer = setTimeout(loadThumbs, 150);
}, { root: $("#list"), rootMargin: "600px 0px" });
async function loadThumbs() {
  const images = [...wanted].filter((x) => x.isConnected);
  wanted.clear();
  for (let i = 0; i < images.length; i += 60) {
    const part = images.slice(i, i + 60);
    let data;
    try { data = await api("/api/thumbs?" + new URLSearchParams(part.map((x) => ["id", x.dataset.scene]))); }
    catch { return; } // 縮圖只是輔助，失敗時留白
    for (const img of part) {
      const id = img.dataset.scene;
      thumbs.set(id, data[id] ? "data:image/jpeg;base64," + data[id] : `/api/scenes/${encodeURIComponent(id)}/thumb.jpg`);
      showThumb(img);
    }
  }
}

function renderList() {
  thumbWatch.disconnect();
  const items = scenes.map((s) => {
    const b = el("button", { type: "button", onclick: () => select(s.id, true) },
      thumbImage(s.id),
      el("div", {}, placeName(s), el("span", { textContent: `${time(s)}｜${s.satellite}｜${s.mode}` })));
    b.dataset.id = s.id;
    b.setAttribute("aria-current", s.id === selected);
    return el("li", {}, b);
  });
  if (!items.length) items.push(el("li", { className: "empty", textContent: "沒有符合的場景，請放寬條件。" }));
  $("#list").replaceChildren(...items);
  document.querySelectorAll("#list img").forEach((x) => thumbWatch.observe(x));
}

function renderMap() {
  layer.clearLayers();
  const detailed = map.getZoom() >= 8; // 足跡僅數公里，縮小時改用圓點
  for (const s of scenes) {
    const shape = detailed
      ? L.geoJSON(s.footprint, { style: { color: COLOR, weight: 2, fillOpacity: 0.12 } })
      : L.circleMarker([s.lat, s.lon], { radius: 5, color: "#fff", weight: 1, fillColor: COLOR, fillOpacity: 0.85 });
    shape.bindTooltip(el("span", { textContent: `${placeName(s)} ${time(s)}` }));
    shape.on("click", () => select(s.id, false)).addTo(layer);
  }
}

async function select(id, zoom) {
  closeViewer();
  selected = id;
  for (const b of document.querySelectorAll("#list button")) {
    const on = b.dataset.id === id;
    b.setAttribute("aria-current", on);
    if (on) b.scrollIntoView({ block: "nearest" });
  }
  let s;
  try { s = await api("/api/scenes/" + encodeURIComponent(id)); }
  catch (e) { $("#count").textContent = "無法載入場景：" + e.message; return; }
  if (selected !== id) return;

  picked.clearLayers();
  const outline = L.geoJSON(s.footprint, { style: { color: PICK, weight: 3, fillOpacity: 0.08 }, interactive: false }).addTo(picked);
  const facts = [["拍攝時間", time(s)], ["衛星", s.satellite], ["成像模式", s.mode], ["資料分類", s.category],
    ["極化", s.polarization], ["中心座標", `${s.lat.toFixed(5)}, ${s.lon.toFixed(5)}`],
    ["最近聚落", s.place ? `${s.place}（${s.place_original}），約 ${s.place_km} 公里` : "無資料"], ["授權", s.license]];
  const link = (text, href) => el("a", { textContent: text, href, target: "_blank", rel: "noopener" });
  const children = [
    el("div", { className: "row" }, el("button", { type: "button", className: "close", textContent: "關閉", onclick: closeDetail }), collapse()),
    el("h2", { textContent: placeName(s) }), el("div", { className: "id", textContent: s.id }),
  ];
  if (s.assets.graphic) {
    const img = el("img", { alt: "場景縮圖", src: s.assets.graphic });
    img.onerror = () => img.replaceWith(el("p", { textContent: "縮圖無法載入。" }));
    children.push(img);
  }
  children.push(
    el("button", { type: "button", className: "primary", textContent: "開啟影像", onclick: () => openViewer(s) }),
    el("dl", {}, ...facts.flatMap(([k, v]) => [el("dt", { textContent: k }), el("dd", { textContent: v })])),
    el("strong", { textContent: "下載檔案" }),
    el("div", { className: "assets" }, ...Object.entries(s.assets).map(([k, v]) => link(k === "graphic" ? "縮圖" : k, v)), link(s.provider ? "原始中繼資料" : "STAC", s.stac)));
  $("#detail").replaceChildren(...children);
  $("#detail").hidden = false;
  $("#detail").scrollTop = 0;
  current = s;
  map.invalidateSize({ animate: false }); // 面板佔用寬度後再定位，場景才會置中
  // 只查目前範圍時不移動地圖，以免改變查詢結果
  if (zoom && !$("#in-view").checked) map.fitBounds(outline.getBounds(), { maxZoom: 11, animate: false });
  map.fire("scenechange");
}
function closeDetail() {
  closeViewer();
  selected = current = null;
  $("#detail").hidden = true;
  map.fire("scenechange");
  syncRail();
  picked.clearLayers();
  document.querySelectorAll("#list [aria-current=true]").forEach((b) => b.setAttribute("aria-current", false));
}

async function loadFacets() {
  const f = await api("/api/facets");
  for (const [id, name] of [["modes", "mode"], ["products", "product"]]) {
    const on = new Set(new FormData(form).getAll(name));
    $("#" + id).replaceChildren(...f[id].map((o) => el("label", {},
      el("input", { type: "checkbox", name, value: o.value, checked: on.has(o.value) }), ` ${o.value} (${o.count})`)));
  }
  for (const id of ["categories", "satellites"]) {
    const box = $("#" + id), current = box.value;
    box.replaceChildren(new Option("全部", ""), ...f[id].map((o) => new Option(`${o.value} (${o.count})`, o.value)));
    box.value = current;
  }
}

// ---- 影像瀏覽 ----
map.createPane("sar").style.zIndex = 250; // 底圖之上、向量之下
let viewer = null;

// 先用較粗的影像填滿畫面，所有粗圖到齊後才逐塊換成全解析度
const ProgressiveLayer = L.TileLayer.extend({
  initialize(url, options) {
    L.TileLayer.prototype.initialize.call(this, url, options);
    this._previews = new Set(); this._queue = []; this._active = new Map(); this._retries = new Map();
    this.on("tileunload", (e) => this._forget(e.tile));
  },
  refining() { return this._previews.size + this._queue.length + this._active.size + this._retries.size > 0; },
  createTile(coords, done) {
    const full = this.getTileUrl(coords);
    // 較小的縮放層級本來就讀縮圖，不需要分兩步
    if (coords.z < this.options.maxNativeZoom - 2) return L.TileLayer.prototype.createTile.call(this, coords, done);
    const tile = el("img", { alt: "" });
    this._previews.add(tile);
    const next = (error) => {
      tile.onload = tile.onerror = null;
      if (!this._previews.delete(tile)) return;
      this._queue.push({ tile, full, failed: error, done });
      if (!error) done(null, tile);
      this._pump();
    };
    tile.onload = () => next(false);
    tile.onerror = () => next(true);
    tile.src = full + "&preview=1";
    return tile;
  },
  _pump() {
    while (!this._previews.size && this._queue.length && this._active.size < 6) {
      const job = this._queue.shift(), image = new Image();
      this._active.set(job.tile, image);
      const finish = (error) => {
        if (this._active.get(job.tile) !== image) return;
        this._active.delete(job.tile);
        const wait = [2500, 10000, 25000][job.tries || 0]; // 主機限流約需半分鐘解除
        if (error && wait) { // 暫時性失敗：稍候自動重試，不停留在粗略影像
          job.tries = (job.tries || 0) + 1;
          this._retries.set(job.tile, setTimeout(() => { this._retries.delete(job.tile); this._queue.push(job); this._pump(); }, wait));
          this._pump();
          return;
        }
        if (!error) job.tile.src = image.src; // 已在瀏覽器快取
        if (job.failed) job.done(error ? new Error("tile") : null, job.tile);
        else if (error) this.fire("tileerror", { tile: job.tile });
        this._pump();
        if (!this.refining()) this.fire("refined");
      };
      image.onload = () => finish(false);
      image.onerror = () => finish(true);
      image.src = job.full;
    }
  },
  _forget(tile) {
    this._previews.delete(tile);
    clearTimeout(this._retries.get(tile));
    this._retries.delete(tile);
    this._queue = this._queue.filter((job) => job.tile !== tile);
    const image = this._active.get(tile);
    if (image) { this._active.delete(tile); image.onload = image.onerror = null; image.src = ""; }
    this._pump();
  },
});

function closeViewer() {
  if (!viewer) return;
  viewer.stopDrawing();
  viewer.compare?.close();
  for (const x of [viewer.qlk, viewer.grd, viewer.box, viewer.marker, viewer.seaMark]) if (x) x.remove();
  viewer = null;
  $("#compare").hidden = true;
  map.fire("viewchange");
  $("#sync-status").textContent = "";
  layer.addTo(map);
  picked.addTo(map);
}

// link：由分享網址還原的設定
async function openViewer(s, link) {
  closeViewer();
  const base = `/api/scenes/${encodeURIComponent(s.id)}/image/`;
  const v = viewer = { stopDrawing() {} };
  const status = el("p", { className: "note", textContent: "開啟影像中…" });
  status.setAttribute("role", "status");
  const back = el("button", { type: "button", textContent: "返回場景資料", onclick: () => select(s.id, false) });
  $("#detail").replaceChildren(el("div", { className: "row" }, back, collapse()), el("h2", { textContent: placeName(s) }),
    el("div", { className: "id", textContent: s.id }), status);
  layer.remove();
  picked.eachLayer((x) => x.setStyle({ fill: false, weight: 2 })); // 填色會染到影像
  map.getPane("sar").style.opacity = 1;
  $("#compare").replaceChildren(el("span", { className: "note", textContent: "開啟影像中…" }));
  $("#compare").hidden = false;
  $("#filters").hidden = true; // 把空間留給影像；可由左側圖示再展開
  map.invalidateSize({ animate: false });

  const show = (info, extra) => {
    const [w, so, e, n] = info.bounds;
    return new ProgressiveLayer(`${base}${info.product}/{z}/{x}/{y}.png?size=512&v=${info.version}{style}`, {
      pane: "sar", tileSize: 512, zoomOffset: -1, minZoom: 1, bounds: [[so, w], [n, e]], maxZoom: 22, maxNativeZoom: info.max_zoom, style: "", keepBuffer: 1, ...extra,
    }).on("tileerror", () => { if (viewer === v) status.textContent = "部分影像讀取失敗，移動地圖可重試。"; }).addTo(map);
  };
  // GRD 檔頭較慢，與快視同時讀取
  const grdRequest = api(base + "GRD");
  grdRequest.catch(() => {});
  let qlk, grd;
  try {
    qlk = await api(base + "QLK");
    if (viewer !== v) return;
    const [w, so, e, n] = qlk.bounds;
    if (!link && !$("#in-view").checked) map.fitBounds([[so, w], [n, e]], { animate: false });
    v.qlk = show(qlk, {});
    status.textContent = "快視已載入，正在準備 GRD…";
    grd = await grdRequest;
  } catch (error) {
    if (viewer === v) { status.textContent = "無法開啟影像：" + error.message; $("#compare").hidden = true; }
    return;
  }
  if (viewer !== v) return;
  // 快視解析度不足時才疊上 GRD；快視留在下方，載入時不會空白
  const grdZoom = Math.min(qlk.max_zoom + 1, grd.max_zoom);
  v.grd = show(grd, { minZoom: grdZoom });
  v.grd.on("load refined", () => v.describe?.());

  const mode = el("select", {}, new Option("自動（放大後用 GRD）", "auto"), new Option("只看 QLK 快視", "QLK"), new Option("只看 GRD", "GRD"));
  const active = () => (mode.value === "auto" ? (map.getZoom() >= grdZoom ? grd : qlk) : mode.value === "GRD" ? grd : qlk);
  const describe = () => { if (viewer === v) status.textContent = `目前顯示 ${active().product}（像素約 ${active().pixel_size.toFixed(2)} 公尺）`
    + (active() === grd && v.grd?.refining() ? "，正在補上全解析度…" : ""); };
  mode.onchange = () => {
    v.grd.options.minZoom = mode.value === "GRD" ? 1 : grdZoom;
    v.qlk[mode.value === "GRD" ? "remove" : "addTo"](map);
    v.grd.remove();
    if (mode.value !== "QLK") v.grd.addTo(map);
    describe();
    map.fire("viewchange");
  };
  // 對比：滑桿與預設；預設值依整景亮度分布換算，σ⁰ 與振幅都適用
  const auto = [+grd.low.toFixed(1), +grd.high.toFixed(1)], span = auto[1] - auto[0];
  const PRESETS = { auto: ["自動", 0, 1], sea: ["海面（加強暗部）", -0.05, 0.5], city: ["都市（加強亮部）", 0.4, 1.25] };
  let custom = "", range = auto;
  const preset = el("select", {}, ...Object.entries(PRESETS).map(([k, [name]]) => new Option(name, k)), new Option("自訂", "own"));
  const slide = (name) => {
    const input = el("input", { type: "range", min: Math.floor(auto[0] - 20), max: Math.ceil(auto[1] + 20), step: 0.5 });
    const exact = el("input", { type: "number", step: 0.5 }), shown = el("output", {});
    return { input, exact, shown, row: el("label", {}, name + " ", shown, input) };
  };
  const low = slide("最暗"), high = slide("最亮");
  const label = (a, b) => [[low, a], [high, b]].forEach(([x, value]) => { x.shown.textContent = `${value.toFixed(1)} ${grd.unit}`; });
  const setRange = (a, b, name = "own") => {
    if (!Number.isFinite(a) || !Number.isFinite(b) || a >= b) { status.textContent = "對比下限必須小於上限。"; return; }
    range = [+a.toFixed(1), +b.toFixed(1)];
    preset.value = name;
    [low, high].forEach((x, i) => { x.input.value = range[i]; x.exact.value = range[i].toFixed(1); });
    label(...range);
    const style = name === "auto" ? "" : `&low=${range[0]}&high=${range[1]}&calibrated=${+grd.calibrated}`;
    if (style !== custom) { custom = v.grd.options.style = style; v.grd.redraw(); }
    describe();
    map.fire("viewchange");
  };
  const usePreset = (k) => setRange(...PRESETS[k].slice(1).map((f) => auto[0] + f * span), k);
  preset.onchange = () => { if (preset.value !== "own") usePreset(preset.value); };
  // 拖曳時只更新數字，放開才重畫，避免送出大量圖磚要求；兩端至少相隔 1 dB
  const dragged = (x) => { const a = +low.input.value, b = +high.input.value; return x === low ? [Math.min(a, b - 1), b] : [a, Math.max(b, a + 1)]; };
  for (const x of [low, high]) {
    x.input.oninput = () => label(...dragged(x));
    x.input.onchange = () => setRange(...dragged(x));
    x.exact.onchange = () => setRange(low.exact.value === "" ? NaN : +low.exact.value, high.exact.value === "" ? NaN : +high.exact.value);
  }

  const reading = el("p", { className: "note lines", textContent: "點選影像可查詢像素值。" });
  reading.setAttribute("role", "status");
  // 面板收折時，把讀數顯示在地圖下方
  const read = (text) => { reading.textContent = text; $("#sync-status").textContent = $("#detail").hidden ? text : ""; };
  const exports = el("div", { className: "assets" });
  let drawing = false, pointNo = 0;

  const seaText = (r) => {
    if (r.sea_error) return "\n海面位置：修正參數暫時無法讀取，請再點一次。";
    if (!r.sea) return "";
    return r.sea.shift_m < 10 ? `\n若為海面目標：位置修正不到 10 公尺。`
      : `\n若為海面目標，實際約在 ${r.sea.lat.toFixed(6)}, ${r.sea.lon.toFixed(6)}（相距 ${r.sea.shift_m.toFixed(0)} 公尺）。\n白點是地圖上的正確位置；影像本身沒有移動，所以白點可能落在影像的陸地上。`;
  };
  v.query = async (latlng) => {
    if (drawing) return;
    const p = latlng.wrap(), info = active(), no = ++pointNo;
    v.marker ??= L.circleMarker(p, { radius: 6, color: PICK, weight: 2, fill: false, interactive: false });
    v.marker.setLatLng(latlng).addTo(map);
    v.seaMark?.remove();
    read("讀取像素中…");
    try {
      const r = await api(`${base}${info.product}/point?lon=${p.lng}&lat=${p.lat}`);
      if (viewer !== v || no !== pointNo) return;
      read(!r.inside ? "此處不在影像內。"
        : `${p.lat.toFixed(6)}, ${p.lng.toFixed(6)}｜${info.product} 第 ${r.row} 列、第 ${r.col} 行｜DN ${r.dn}`
          + (r.amplitude === null ? "" : `｜振幅 ${r.amplitude.toPrecision(5)}`)
          + (r.sigma0_db === null ? "" : `｜σ⁰ ${r.sigma0_db.toFixed(2)} dB`) + (r.at_limit ? "（達編碼上限，實際值可能更高）" : "") + seaText(r));
      if (r.sea?.shift_m >= 10) {
        const lng = r.sea.lon + 360 * Math.round((latlng.lng - r.sea.lon) / 360), at = [r.sea.lat, lng]; // 與點選處落在同一圈地圖
        v.seaMark = L.layerGroup([L.polyline([latlng, at], { color: PICK, weight: 2, dashArray: "4 5", interactive: false }),
          L.circleMarker(at, { radius: 6, color: PICK, weight: 2, fillColor: "#fff", fillOpacity: 1, interactive: false })]).addTo(map);
      }
    } catch (error) { if (viewer === v && no === pointNo) read("查詢失敗：" + error.message); }
  };

  const draw = el("button", { type: "button", textContent: "框選匯出" });
  draw.onclick = () => {
    if (drawing) { v.stopDrawing(); return; }
    drawing = true;
    draw.textContent = "取消框選";
    exports.replaceChildren("在地圖上拖曳出範圍");
    map.dragging.disable();
    const box = map.getContainer();
    box.classList.add("drawing");
    let start = null;
    const at = (ev) => map.mouseEventToLatLng(ev);
    const down = (ev) => { if (!ev.target.closest(".leaflet-control")) { start = at(ev); box.setPointerCapture(ev.pointerId); } };
    const move = (ev) => {
      if (!start) return;
      const b = L.latLngBounds(start, at(ev));
      if (v.box) v.box.setBounds(b); else v.box = L.rectangle(b, { color: PICK, weight: 2, fillOpacity: 0.05, interactive: false }).addTo(map);
    };
    const up = () => {
      if (!start) return;
      start = null;
      if (v.box) offer(v.box.getBounds()); else exports.replaceChildren("範圍太小，請重新框選。");
      setTimeout(v.stopDrawing); // 等這次點擊事件結束，避免觸發像素查詢
    };
    if (v.box) { v.box.remove(); v.box = null; }
    box.addEventListener("pointerdown", down);
    box.addEventListener("pointermove", move);
    box.addEventListener("pointerup", up);
    v.stopDrawing = () => {
      box.removeEventListener("pointerdown", down);
      box.removeEventListener("pointermove", move);
      box.removeEventListener("pointerup", up);
      box.classList.remove("drawing");
      map.dragging.enable();
      if (drawing && !v.box) exports.replaceChildren();
      drawing = false;
      draw.textContent = "框選匯出";
      v.stopDrawing = () => {};
    };
  };
  const wrap = (x) => L.Util.wrapNum(x, [-180, 180], true);
  function offer(b) {
    const bbox = [wrap(b.getWest()), b.getSouth(), wrap(b.getEast()), b.getNorth()].join(",");
    const save = (kind, label) => {
      const button = el("button", { type: "button", textContent: label });
      button.onclick = async () => {
        const info = active(), style = info.product === "GRD" && custom ? custom : "";
        button.disabled = true;
        status.textContent = `正在匯出 ${info.product}…`;
        try {
          const response = await fetch(`${base}${info.product}/export.${kind}?bbox=${bbox}${style}`);
          if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || `伺服器回應 ${response.status}`);
          const url = URL.createObjectURL(await response.blob());
          el("a", { href: url, download: `${s.id}_${info.product}_subset.${kind}` }).click();
          setTimeout(() => URL.revokeObjectURL(url), 60000);
          if (viewer === v) status.textContent = `已匯出 ${info.product} ${kind.toUpperCase()}`;
        } catch (error) { if (viewer === v) status.textContent = "匯出失敗：" + error.message; }
        button.disabled = false;
      };
      return button;
    };
    exports.replaceChildren(save("tif", "GeoTIFF（原始 DN）"), save("png", "PNG（畫面樣式）"));
  }

  v.describe = describe;
  v.compare = compareTools(link);
  describe();
  // 供分享網址使用
  v.state = () => ({ product: mode.value, contrast: preset.value, ...(preset.value === "own" ? { low: range[0], high: range[1] } : {}) });
  setRange(...auto, "auto");
  if (link) {
    if (["QLK", "GRD"].includes(link.get("product"))) { mode.value = link.get("product"); mode.onchange(); }
    if (link.get("contrast") === "own") setRange(parseFloat(link.get("low")), parseFloat(link.get("high")));
    else if (Object.hasOwn(PRESETS, link.get("contrast"))) usePreset(link.get("contrast"));
  }
  const note = (text) => el("p", { className: "note", textContent: text });
  $("#detail").replaceChildren(el("div", { className: "row" }, back, collapse()), el("h2", { textContent: placeName(s) }), status,
    el("label", {}, "顯示產品", mode), el("label", {}, "GRD 對比", preset), low.row, high.row,
    el("details", {}, el("summary", { textContent: "輸入精確對比值" }),
      el("div", { className: "two" }, el("label", {}, `下限（${grd.unit}）`, low.exact), el("label", {}, "上限", high.exact))),
    reading, draw, exports,
    ...(grd.calibration_pending ? [el("button", { type: "button", textContent: "重新讀取校正資料", onclick: () => openViewer(s) })] : []),
    el("details", {}, el("summary", { textContent: "詳細資訊" }), el("div", { className: "id", textContent: s.id }),
      note(s.position_note || `定位使用場景平均高度 ${grd.reference_height.toFixed(0)} 公尺，未做地形校正；地面高度每差 100 公尺，位置可能偏移 100 公尺以上。點選影像時會另列海面目標的修正位置；影像、匯出檔與陸地目標不修正。`),
      note("GRD 校正：" + grd.calibration_note + (grd.calibrated ? "。未扣除雜訊，絕對輻射精度未經本工具驗證。" : "")),
      ...(grd.rejected_gcps ? [note(`已排除 ${grd.rejected_gcps} 個異常的產品控制點。`)] : [])));
}
map.on("click", (e) => viewer?.query?.(e.latlng));
map.on("zoomend", () => viewer?.describe?.());

let timer;
const later = () => { clearTimeout(timer); timer = setTimeout(search, 250); };
form.addEventListener("input", later);
form.addEventListener("submit", (e) => { e.preventDefault(); search(); });
form.addEventListener("reset", () => setTimeout(search));
let wasDetailed = false;
map.on("moveend", () => {
  const detailed = map.getZoom() >= 8;
  if ($("#in-view").checked) later();
  else if (detailed !== wasDetailed) renderMap();
  wasDetailed = detailed;
});
$("#sync").addEventListener("click", async () => {
  const status = $("#sync-status");
  $("#sync").disabled = true;
  status.textContent = "同步中…";
  try {
    const r = await api("/api/sync", { method: "POST" });
    status.textContent = (r.added.length ? `新增 ${r.added.length} 個場景` : "沒有新場景")
      + (r.errors.length ? `，${r.errors.length} 筆讀取失敗` : "");
    await loadFacets();
    await search();
  } catch (e) { status.textContent = "同步失敗：" + e.message; }
  $("#sync").disabled = false;
});
loadFacets().catch((e) => { $("#sync-status").textContent = "無法載入篩選選項：" + e.message; });
search();
