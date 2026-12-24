"use strict";
const $ = (s) => document.querySelector(s);
const form = $("#filters");
const COLOR = "#0b6478", PICK = "#c2410c";

const map = L.map("map", { preferCanvas: true, worldCopyJump: true, minZoom: 1, maxZoom: 22 }).setView([25, 10], 2);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 22, maxNativeZoom: 19, attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors | SAR data © ICEYE (<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>)',
}).addTo(map);
const layer = L.layerGroup().addTo(map);
const picked = L.layerGroup().addTo(map);

let scenes = [], selected = null, searchNo = 0;

// 一律用 textContent 建立內容，不插入 HTML 字串
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}
async function api(url, options) {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `伺服器回應 ${response.status}`);
  return body;
}
const placeName = (s) => [s.country || s.sea, s.place].filter(Boolean).join("・")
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

function renderList() {
  const items = scenes.map((s) => {
    const b = el("button", { type: "button", onclick: () => select(s.id, true) },
      placeName(s), el("span", { textContent: `${time(s)}｜${s.satellite}｜${s.mode}` }));
    b.dataset.id = s.id;
    b.setAttribute("aria-current", s.id === selected);
    return el("li", {}, b);
  });
  if (!items.length) items.push(el("li", { className: "empty", textContent: "沒有符合的場景，請放寬條件。" }));
  $("#list").replaceChildren(...items);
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
  // 只查目前範圍時不移動地圖，以免改變查詢結果
  if (zoom && !$("#in-view").checked) map.fitBounds(outline.getBounds(), { maxZoom: 11, animate: false });

  const facts = [["拍攝時間", time(s)], ["衛星", s.satellite], ["成像模式", s.mode], ["資料分類", s.category],
    ["極化", s.polarization], ["中心座標", `${s.lat.toFixed(5)}, ${s.lon.toFixed(5)}`],
    ["最近聚落", s.place ? `${s.place}（${s.place_original}），約 ${s.place_km} 公里` : "無資料"], ["授權", s.license]];
  const link = (text, href) => el("a", { textContent: text, href, target: "_blank", rel: "noopener" });
  const children = [
    el("button", { type: "button", className: "close", textContent: "關閉", onclick: closeDetail }),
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
    el("div", { className: "assets" }, ...Object.entries(s.assets).map(([k, v]) => link(k === "graphic" ? "縮圖" : k, v)), link("STAC", s.stac)));
  $("#detail").replaceChildren(...children);
  $("#detail").hidden = false;
  $("#detail").scrollTop = 0;
}
function closeDetail() {
  closeViewer();
  selected = null;
  $("#detail").hidden = true;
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

function closeViewer() {
  if (!viewer) return;
  viewer.stopDrawing();
  for (const x of [viewer.qlk, viewer.grd, viewer.box, viewer.marker]) if (x) x.remove();
  viewer = null;
  layer.addTo(map);
  picked.addTo(map);
}

async function openViewer(s) {
  closeViewer();
  const base = `/api/scenes/${encodeURIComponent(s.id)}/image/`;
  const v = viewer = { stopDrawing() {} };
  const status = el("p", { className: "note", textContent: "開啟影像中…" });
  status.setAttribute("role", "status");
  const back = el("button", { type: "button", textContent: "返回場景資料", onclick: () => select(s.id, false) });
  $("#detail").replaceChildren(back, el("h2", { textContent: placeName(s) }),
    el("div", { className: "id", textContent: s.id }), status);
  layer.remove();
  picked.eachLayer((x) => x.setStyle({ fill: false, weight: 2 })); // 填色會染到影像
  map.getPane("sar").style.opacity = 1;

  const show = (info, extra) => {
    const [w, so, e, n] = info.bounds;
    return L.tileLayer(`${base}${info.product}/{z}/{x}/{y}.png{style}`, {
      pane: "sar", bounds: [[so, w], [n, e]], maxZoom: 22, maxNativeZoom: info.max_zoom, style: "", keepBuffer: 1, ...extra,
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
    if (!$("#in-view").checked) map.fitBounds([[so, w], [n, e]], { animate: false });
    v.qlk = show(qlk, {});
    status.textContent = "快視已載入，正在準備 GRD…";
    grd = await grdRequest;
  } catch (error) {
    if (viewer === v) status.textContent = "無法開啟影像：" + error.message;
    return;
  }
  if (viewer !== v) return;
  // 快視解析度不足時才疊上 GRD；快視留在下方，載入時不會空白
  const grdZoom = Math.min(qlk.max_zoom + 1, grd.max_zoom);
  v.grd = show(grd, { minZoom: grdZoom });

  const mode = el("select", {}, new Option("自動（放大後用 GRD）", "auto"), new Option("只看 QLK 快視", "QLK"), new Option("只看 GRD", "GRD"));
  const active = () => (mode.value === "auto" ? (map.getZoom() >= grdZoom ? grd : qlk) : mode.value === "GRD" ? grd : qlk);
  const describe = () => { if (viewer === v) status.textContent = `目前顯示 ${active().product}（像素約 ${active().pixel_size.toFixed(2)} 公尺）`; };
  mode.onchange = () => {
    v.grd.options.minZoom = mode.value === "GRD" ? 0 : grdZoom;
    v.qlk[mode.value === "GRD" ? "remove" : "addTo"](map);
    v.grd.remove();
    if (mode.value !== "QLK") v.grd.addTo(map);
    describe();
  };
  const opacity = el("input", { type: "range", min: 0, max: 1, step: 0.05, value: 1 });
  opacity.oninput = () => { map.getPane("sar").style.opacity = opacity.value; };

  const number = (value) => el("input", { type: "number", step: 0.5, value: value.toFixed(1) });
  const low = number(grd.low), high = number(grd.high);
  let custom = "";
  const restyle = () => {
    if (low.value === "" || high.value === "" || +low.value >= +high.value) { status.textContent = "對比下限必須小於上限。"; return; }
    custom = `?low=${+low.value}&high=${+high.value}&calibrated=${+grd.calibrated}`;
    v.grd.options.style = custom;
    v.grd.redraw();
    describe();
  };
  low.onchange = high.onchange = restyle;
  const reset = el("button", { type: "button", textContent: "還原對比", onclick: () => {
    low.value = grd.low.toFixed(1); high.value = grd.high.toFixed(1);
    custom = ""; v.grd.options.style = ""; v.grd.redraw(); describe();
  } });

  const reading = el("p", { className: "note", textContent: "點選影像可查詢像素值。" });
  reading.setAttribute("role", "status");
  const exports = el("div", { className: "assets" });
  let drawing = false, pointNo = 0;

  v.query = async (latlng) => {
    if (drawing) return;
    const p = latlng.wrap(), info = active(), no = ++pointNo;
    v.marker ??= L.circleMarker(p, { radius: 6, color: PICK, weight: 2, fill: false, interactive: false });
    v.marker.setLatLng(latlng).addTo(map);
    reading.textContent = "讀取像素中…";
    try {
      const r = await api(`${base}${info.product}/point?lon=${p.lng}&lat=${p.lat}`);
      if (viewer !== v || no !== pointNo) return;
      reading.textContent = !r.inside ? "此處不在影像內。"
        : `${p.lat.toFixed(6)}, ${p.lng.toFixed(6)}｜${info.product} 第 ${r.row} 列、第 ${r.col} 行｜DN ${r.dn}`
          + (r.amplitude === null ? "" : `｜振幅 ${r.amplitude.toPrecision(5)}`)
          + (r.sigma0_db === null ? "" : `｜σ⁰ ${r.sigma0_db.toFixed(2)} dB`) + (r.at_limit ? "（達編碼上限，實際值可能更高）" : "");
    } catch (error) { if (viewer === v && no === pointNo) reading.textContent = "查詢失敗：" + error.message; }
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
        const info = active(), style = info.product === "GRD" && custom ? "&" + custom.slice(1) : "";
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
  describe();
  $("#detail").replaceChildren(back, el("h2", { textContent: placeName(s) }), el("div", { className: "id", textContent: s.id }),
    status, el("label", {}, "顯示產品", mode), el("label", {}, "透明度", opacity),
    el("div", { className: "two" }, el("label", {}, `GRD 下限（${grd.unit}）`, low), el("label", {}, "GRD 上限", high)), reset,
    reading, draw, exports,
    el("p", { className: "note", textContent: `定位使用場景平均高度 ${grd.reference_height.toFixed(0)} 公尺，未做地形校正；地面高度每差 100 公尺，位置可能偏移 100 公尺以上。` }),
    el("p", { className: "note", textContent: "GRD 校正：" + grd.calibration_note }),
    ...(grd.calibration_pending ? [el("button", { type: "button", textContent: "重新讀取校正資料", onclick: () => openViewer(s) })] : []),
    ...(grd.rejected_gcps ? [el("p", { className: "note", textContent: `已排除 ${grd.rejected_gcps} 個異常的產品控制點。` })] : []));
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
