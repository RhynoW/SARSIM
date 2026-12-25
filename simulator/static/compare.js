// 在真實 SAR 畫面放入三維模型，依該點的拍攝幾何模擬，做視覺比對。公開版只能選用已建好的模型；沿用 app.js 的 map、viewer、el、$、api。
"use strict";
(() => {
  const STAGE = $("#stage"), items = [];
  let shared = false, models = [], active = null, view = "sim", blink = null, last = "", serial = 0;
  const post = (url, data) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
  const wrapDeg = (x) => ((Math.round(x * 10) / 10) % 360 + 360) % 360;
  const open = () => !!viewer?.state; // GRD 已就緒
  const limits = () => { const p = new URLSearchParams(viewer?.grd?.options.style || ""); return p.has("low") ? { low: +p.get("low"), high: +p.get("high") } : {}; };
  // 目標附近的平面近似：向前、向右（公尺）→ 經緯度
  const scale = (lat) => { const p = lat * Math.PI / 180; return [111412.84 * Math.cos(p) - 93.5 * Math.cos(3 * p), 111132.95 - 559.82 * Math.cos(2 * p) + 1.175 * Math.cos(4 * p)]; };
  const at = (m, forward, right) => { const h = m.heading * Math.PI / 180, [x, y] = scale(m.pos.lat); return L.latLng(m.pos.lat + (forward * Math.cos(h) - right * Math.sin(h)) / y, m.pos.lng + (forward * Math.sin(h) + right * Math.cos(h)) / x); };
  const grip = (m) => at(m, m.dims[0] / 2 + Math.max(12, m.dims[0] * .18), 0);

  // ---- 右鍵選單 ----
  const menu = el("div", { id: "sim-menu", hidden: true });
  menu.setAttribute("role", "menu"); STAGE.append(menu);
  L.DomEvent.disableClickPropagation(menu); L.DomEvent.disableScrollPropagation(menu);
  const entry = (text, run, note = "") => { const b = el("button", { type: "button", onclick: run }, text); if (note) b.append(el("small", { textContent: note })); b.setAttribute("role", "menuitem"); return b; };
  const hide = () => { menu.hidden = true; };
  const fit = (x, y) => { menu.hidden = false; const s = STAGE.getBoundingClientRect(); menu.style.left = `${Math.max(4, Math.min(x, s.width - menu.offsetWidth - 4))}px`; menu.style.top = `${Math.max(4, Math.min(y, s.height - menu.offsetHeight - 4))}px`; menu.querySelector("button:not(:disabled)")?.focus(); };
  async function choose(latlng, x, y) {
    menu.replaceChildren(el("p", { className: "note", textContent: "讀取模型中…" })); fit(x, y);
    try { models = (await api("/api/sim/models")).filter((m) => m.state === "ready"); } catch (e) { menu.replaceChildren(el("p", { className: "note", textContent: "無法讀取模型：" + e.message })); return; }
    if (menu.hidden) return;
    menu.replaceChildren(el("p", { className: "title", textContent: "選擇要加入的模型" }), ...models.map((m) => entry(m.name, () => { hide(); add(m.id, latlng); })),
      models.length ? "" : el("p", { className: "note", textContent: "還沒有模型。" }), el("a", { href: "/simulator", target: "_blank", rel: "noopener", textContent: shared ? "檢視模型與來源…" : "用照片建立新模型…" }));
    fit(x, y);
  }
  function popup(latlng, x, y) {
    menu.replaceChildren(entry("加入模型", () => choose(latlng, x, y)),
      ...(active ? [entry(`把「${active.name}」移到這裡`, () => { hide(); active.pos = latlng; draw(active); run(active); })] : []));
    fit(x, y);
  }
  map.on("contextmenu", (e) => {
    L.DomEvent.preventDefault(e.originalEvent);
    if (!open()) return;
    const a = map.getContainer().getBoundingClientRect(), s = STAGE.getBoundingClientRect(); popup(e.latlng, a.left - s.left + e.containerPoint.x, a.top - s.top + e.containerPoint.y);
  });
  // Safari 長按不會產生右鍵事件，改由 Leaflet 模擬；iPad 預設以電腦版身分瀏覽，Leaflet 不會自動啟用
  if (L.Browser.safari && navigator.maxTouchPoints > 0) { map.tapHold.enable(); map.getContainer().classList.add("sim-hold"); }
  map.on("movestart zoomstart click", hide);
  document.addEventListener("pointerdown", (e) => { if (!menu.contains(e.target)) hide(); });
  menu.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { hide(); map.getContainer().focus(); }
    const b = [...menu.querySelectorAll("button,a")], i = b.indexOf(document.activeElement), d = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (d) { e.preventDefault(); b[(i + d + b.length) % b.length].focus(); }
  });

  // ---- 模型 ----
  const icon = (cls, text) => L.divIcon({ className: "sim-grip " + cls, html: text, iconSize: [26, 26] });
  async function add(id, latlng) {
    const v = viewer; say("載入模型中…"); panel.hidden = false;
    let m; try { m = await api(`/api/sim/models/${id}/outline`); } catch (e) { say(e.message, true); return; }
    if (viewer !== v) return;
    Object.assign(m, { key: ++serial, pos: latlng, heading: 90, surface: "sea", draft: 0, no: 0, result: null });
    m.shape = L.polygon([], { color: "#ffd400", weight: 1.5, fill: false, interactive: false }).addTo(map); m.bow = L.polyline([], { color: "#ffd400", weight: 1.5, interactive: false }).addTo(map);
    m.move = L.marker(latlng, { icon: icon("move", "✛"), draggable: true, title: `移動 ${m.name}` }).addTo(map); m.turn = L.marker(latlng, { icon: icon("turn", "⟳"), draggable: true, title: `轉動 ${m.name} 的船頭` }).addTo(map);
    m.move.on("dragstart", () => { select(m); fade(m); }).on("drag", () => { m.pos = m.move.getLatLng(); draw(m, m.move); }).on("dragend", () => run(m)).on("click", () => select(m));
    m.turn.on("dragstart", () => { select(m); fade(m); }).on("drag", () => { const p = m.turn.getLatLng(), [x, y] = scale(m.pos.lat); m.heading = wrapDeg(Math.atan2((p.lng - m.pos.lng) * x, (p.lat - m.pos.lat) * y) * 180 / Math.PI); draw(m, m.turn); }).on("dragend", () => { draw(m); run(m); }).on("click", () => select(m));
    items.push(m); select(m); draw(m); run(m);
  }
  function draw(m, held) {
    const line = held !== undefined || $("#sim-line").checked; m.shape.setLatLngs(m.outline.map(([f, r]) => at(m, f, r))); m.bow.setLatLngs([at(m, m.dims[0] / 2, 0), grip(m)]); for (const x of [m.shape, m.bow]) x.setStyle({ opacity: line ? 1 : 0 });
    if (held !== m.move) m.move.setLatLng(m.pos); if (held !== m.turn) m.turn.setLatLng(grip(m)); for (const x of [m.move, m.turn]) x.getElement()?.classList.toggle("off", m !== active);
    if (m === active) for (const x of [slider, number]) if (x === slider || x !== document.activeElement) x.value = m.heading; // 正在輸入時不覆寫
  }
  const fade = (m) => m.image?.setOpacity(0); // 移動途中，舊位置的模擬圖不再有效
  function show() { const on = view === "sim"; for (const m of items) m.image?.setOpacity(on && !m.stale ? +strength.value : 0); for (const b of modes) b.setAttribute("aria-pressed", b.mode === view); }
  async function run(m) {
    const no = ++m.no, v = viewer; m.stale = true; fade(m); if (m === active) say("模擬中…");
    const p = m.pos.wrap(); last = v.grd.options.style;
    let r; try { r = await post(`/api/sim/models/${m.id}/overlay`, { scene: current.id, lon: p.lng, lat: p.lat, heading: m.heading, surface: m.surface, draft: m.draft, ...limits() }); }
    catch (e) { if (no === m.no && viewer === v) { m.error = e.message; m.result = null; if (m === active) select(m); } return; }
    if (no !== m.no || viewer !== v || !items.includes(m)) return;
    const d = m.pos.lng - p.lng, [[s, w], [n, e]] = r.bounds; m.image?.remove(); m.image = L.imageOverlay(r.image, [[s, w + d], [n, e + d]], { pane: "sar", zIndex: 10 + m.key, interactive: false }).addTo(map);
    m.stale = false; m.error = ""; m.result = r; show(); if (m === active) select(m);
  }
  let wait; const later = (m) => { fade(m); clearTimeout(wait); wait = setTimeout(() => items.includes(m) && run(m), 350); };
  function remove(m) { m.no++; for (const x of [m.image, m.shape, m.bow, m.move, m.turn]) x?.remove(); items.splice(items.indexOf(m), 1); active = items.at(-1) || null; select(active); }
  function clear() { while (items.length) remove(items[0]); hide(); }

  // ---- 控制面板 ----
  const button = (text, run, extra = {}) => el("button", { type: "button", textContent: text, onclick: run, ...extra });
  const status = el("p", { className: "note" }); status.setAttribute("role", "status");
  const say = (t, bad = false) => { status.textContent = t; status.classList.toggle("bad", bad); };
  const slider = el("input", { type: "range", min: 0, max: 359.5, step: .5 }), number = el("input", { type: "number", min: 0, max: 360, step: .5 }); number.setAttribute("aria-label", "船頭方向（度）");
  const face = (h) => { if (!active || !Number.isFinite(h)) return; active.heading = wrapDeg(h); draw(active); later(active); };
  slider.oninput = () => face(+slider.value); number.oninput = () => face(number.value === "" ? NaN : +number.value);
  number.onblur = () => { if (active) number.value = active.heading; };
  const pace = el("input", { type: "number", min: .5, max: 500, step: .5, value: 5 }); pace.setAttribute("aria-label", "每次移動（公尺）");
  const nudge = (north, east) => { if (!active) return; const [x, y] = scale(active.pos.lat), k = +pace.value || 5; active.pos = L.latLng(active.pos.lat + north * k / y, active.pos.lng + east * k / x); draw(active); later(active); };
  const arrows = el("div", { className: "arrows" }, ...[["←", 0, -1, "往西"], ["↑", 1, 0, "往北"], ["↓", -1, 0, "往南"], ["→", 0, 1, "往東"]].map(([t, n, e, name]) => button(t, () => nudge(n, e), { title: name, ariaLabel: name })), pace, "公尺");
  const strength = el("input", { type: "range", min: .1, max: 1, step: .05, value: 1, oninput: () => show() });
  const stopBlink = () => { clearInterval(blink); blink = null; flash.setAttribute("aria-pressed", false); };
  const modes = [["sim", "模擬"], ["real", "真實"]].map(([mode, t]) => Object.assign(button(t, () => { stopBlink(); view = mode; show(); }), { mode }));
  const flash = button("交替顯示", () => { if (blink) { stopBlink(); view = "sim"; show(); return; } blink = setInterval(() => { view = view === "sim" ? "real" : "sim"; show(); }, 900); flash.setAttribute("aria-pressed", true); });
  const line = el("input", { type: "checkbox", id: "sim-line", checked: true, onchange: () => items.forEach((m) => draw(m)) });
  const surface = el("select", { onchange: () => { active.surface = surface.value; run(active); } }), draft = el("input", { type: "number", min: 0, max: 100, step: .5, onchange: () => { active.draft = Math.max(0, +draft.value || 0); run(active); } });
  const real = el("img", { alt: "真實 SAR 影像" }), fake = el("img", { alt: "模擬 SAR 影像" }), chips = el("div", { className: "chips" }, el("figure", {}, real, el("figcaption", { textContent: "真實" })), el("figure", {}, fake, el("figcaption", { textContent: "模擬" })));
  const beam = el("p", { className: "beam" }, el("i", { textContent: "➜" }), "雷達波前進方向（兩圖船頭都朝右）");
  const facts = el("p", { className: "note" }), pick = el("select", { onchange: () => select(items.find((m) => m.key === +pick.value)) }); pick.setAttribute("aria-label", "目前調整的模型");
  const body = el("div", {}, el("label", {}, "船頭方向（真北起順時針，度）", slider), el("div", { className: "row" }, number, button("調頭 180°", () => face(active.heading + 180))),
    el("div", { className: "label", textContent: "微調位置" }), arrows, el("div", { className: "label", textContent: "畫面顯示" }), el("div", { className: "row" }, el("div", { className: "group" }, ...modes), flash),
    el("label", {}, "模擬圖濃度", strength), el("label", { className: "check" }, line, " 顯示輪廓"),
    el("details", {}, el("summary", { textContent: "背景與吃水" }), el("label", {}, "背景", surface), el("label", {}, "模型底部沒入水中（公尺）", draft)),
    chips, beam, facts, el("div", { className: "row" }, button("下載對照圖", () => save().catch((e) => say("下載失敗：" + e.message, true))), button("移除模型", () => remove(active))));
  const panel = el("section", { id: "sim-panel", hidden: true }, el("div", { className: "head" }, el("h2", { textContent: "模型比對" }), button("關閉", () => clear(), { title: "移除所有模型並關閉" })), pick, status, body);
  panel.setAttribute("aria-label", "模型比對"); STAGE.append(panel); L.DomEvent.disableClickPropagation(panel); L.DomEvent.disableScrollPropagation(panel);
  function select(m) {
    active = m; panel.hidden = !m; if (!m) { stopBlink(); view = "sim"; say(""); return; }
    pick.replaceChildren(...items.map((x, i) => new Option(`${i + 1}. ${x.name}`, x.key, false, x === m))); body.hidden = false; surface.value = m.surface; draft.value = m.draft; items.forEach((x) => draw(x));
    const r = m.result; chips.hidden = facts.hidden = beam.hidden = !r; if (r) beam.firstChild.style.transform = `rotate(${r.beam}deg)`; if (!r) { say(m.error || "模擬中…", !!m.error); return; }
    if (!m.stale) say(r.geometry.matched ? "" : "附近沒有足夠的背景可對齊亮度，明暗僅供參考。"); real.src = r.real; fake.src = r.simulated; const g = r.geometry, src = m.given.map((x) => x === true ? "" : x === false ? "（推估）" : "（來源未記錄）");
    facts.textContent = `兩圖同比例，涵蓋 ${r.metres[0]} × ${r.metres[1]} 公尺。入射角 ${g.incidence}°，解析度 ${g.range_res} × ${g.azimuth_res} 公尺，最高點疊掩 ${g.layover_m}、陰影 ${g.shadow_m} 公尺。${g.skew_m ? `這一景為斜視拍攝，最高點另有 ${Math.abs(g.skew_m)} 公尺的橫向疊掩，已一併模擬。` : ""}模型 ${m.dims.map((x, i) => "長寬高"[i] + " " + x + src[i]).join("、")} 公尺。模擬亮度未校準，只把背景對齊；相似不代表確認艦型。`;
  }
  async function save() {
    const m = active, r = m?.result; if (!r || m.stale) throw Error("請等模擬完成"); await Promise.all([real.decode(), fake.decode()]); const w = real.naturalWidth, h = real.naturalHeight, c = el("canvas", { width: Math.max(w, 760), height: 2 * h + 130 }), x = c.getContext("2d"); x.fillStyle = "#fff"; x.fillRect(0, 0, c.width, c.height); x.drawImage(real, 0, 28); x.drawImage(fake, 0, h + 60);
    x.fillStyle = "#18242c"; x.font = '16px "Microsoft JhengHei",sans-serif'; x.fillText("真實", 4, 21); x.fillText(`模擬：${m.name}`, 4, h + 52); x.font = '13px "Microsoft JhengHei",sans-serif'; const p = m.pos.wrap();
    [`${current.id}　${current.provider || "ICEYE"} Open Data, ${current.license || "CC BY 4.0"}`, `位置 ${p.lat.toFixed(6)}, ${p.lng.toFixed(6)}　船頭 ${m.heading}°　入射角 ${r.geometry.incidence}°　寬 ${r.metres[0]} 公尺，船頭朝右`, "下圖為模擬，不是實際觀測；亮度未校準，相似不代表確認艦型。"].forEach((t, i) => x.fillText(t, 4, 2 * h + 80 + i * 19));
    const url = URL.createObjectURL(await new Promise((ok) => c.toBlob(ok))); el("a", { href: url, download: `${current.id}_compare.png` }).click(); setTimeout(() => URL.revokeObjectURL(url), 60000);
  }
  api("/api/sim/options").then((o) => (shared = o.public, surface.replaceChildren(...Object.entries(o.surfaces).map(([k, t]) => new Option(t, k))))).catch(() => {});

  // 縮放鈕下方的入口：觸控與鍵盤也能使用，放在畫面中心
  const entrance = L.control({ position: "topleft" });
  entrance.onAdd = () => {
    const box = el("div", { className: "leaflet-bar" }, button("加入模型", () => { const s = map.getSize(), a = map.getContainer().getBoundingClientRect(), b = STAGE.getBoundingClientRect(); choose(map.getCenter(), a.left - b.left + 80, a.top - b.top + 80); }, { id: "sim-add", title: "加到畫面中心；也可以在影像上按滑鼠右鍵，或用手指長按" }));
    L.DomEvent.disableClickPropagation(box); return box;
  };
  map.on("viewchange", () => {
    if (!viewer) { clear(); entrance.remove(); return; }
    if (open()) entrance.addTo(map);
    if (items.length && viewer.grd?.options.style !== last) items.forEach(run); // 對比改變時，模擬圖跟著改
  });
})();
