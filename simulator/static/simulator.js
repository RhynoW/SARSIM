import * as T from './vendor/three.module.js';
import { OrbitControls } from './vendor/OrbitControls.js';
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const I = [[1,0,0],[0,1,0],[0,0,1]], TURN = { z:[[0,-1,0],[1,0,0],[0,0,1]], flip:[[-1,0,0],[0,-1,0],[0,0,1]], x:[[1,0,0],[0,0,-1],[0,1,0]], y:[[0,0,1],[0,1,0],[-1,0,0]] };
const mul = (a, b) => a.map(r => b[0].map((_, j) => r.reduce((s, v, k) => s + v * b[k][j], 0) + 0));
let shared = false, list = [], cur = null, turn = I, raw = null, shot = null, kind = 'image', pending = 0;

const say = (text = '', error = false) => { $('#message').textContent = text; $('#message').className = error ? 'error' : ''; };
async function api(url, opt) {
  let r; try { r = await fetch(url, opt); } catch { throw Error('無法連線到本機服務'); }
  if (!r.ok) { let e; try { e = (await r.json()).error; } catch { /* 非 JSON */ } throw Error(e || `服務錯誤（${r.status}）`); }
  return r;
}
const send = (url, data) => api(url, { method:'POST', headers:{ 'Content-Type':'application/json' }, body:JSON.stringify(data) }).then(r => r.json());
const guard = f => async (...a) => { try { await f(...a); } catch (e) { say(e.message, true); } };

// ---- 三維預覽 ----
let scene, camera, renderer, controls, mesh, extras;
function setup() {
  T.Object3D.DEFAULT_UP.set(0, 0, 1); scene = new T.Scene(); scene.background = new T.Color(0xdfe7ea); camera = new T.PerspectiveCamera(35, 1, .01, 100); camera.position.set(1.5, -2, 1.1);
  renderer = new T.WebGLRenderer({ antialias:true }); renderer.setPixelRatio(Math.min(devicePixelRatio, 2)); $('#stage').append(renderer.domElement); controls = new OrbitControls(camera, renderer.domElement); controls.target.set(0, 0, .15); controls.addEventListener('change', draw);
  scene.add(new T.HemisphereLight(0xffffff, 0x8899a0, 2.2)); const sun = new T.DirectionalLight(0xffffff, 1.6); sun.position.set(1, -2, 3); scene.add(sun);
  new ResizeObserver(() => { const b = $('#stage').getBoundingClientRect(); renderer.setSize(b.width, b.height); camera.aspect = b.width / b.height; camera.updateProjectionMatrix(); draw(); }).observe($('#stage'));
}
const draw = () => renderer.render(scene, camera);
function extent() {   // 旋轉後各軸長度（相對值）
  const e = raw.extent; return turn.map(r => r.reduce((s, v, k) => s + Math.abs(v) * e[k], 0));
}
function show() {
  if (!raw) return;
  if (!scene) setup();
  $('#stage .empty').hidden = true; for (const o of [mesh, extras]) if (o) scene.remove(o);
  const p = raw.v, q = new Float32Array(p.length), e = extent(), d = dims(), k = d ? Math.max(...d) : Math.max(...e), s = e.map((x, i) => (d ? d[i] / x : 1) / k), c = raw.center;
  for (let i = 0; i < p.length; i += 3) for (let j = 0; j < 3; j++) q[i + j] = turn[j].reduce((a, v, n) => a + v * (p[i + n] - c[n]), 0) * s[j] + (j === 2 ? e[2] * s[2] / 2 : 0);
  mesh?.geometry.dispose(); const g = new T.BufferGeometry(); g.setAttribute('position', new T.BufferAttribute(q, 3)); g.setAttribute('color', raw.c); g.setIndex(raw.f); g.computeVertexNormals();
  mesh = new T.Mesh(g, new T.MeshStandardMaterial({ vertexColors:true, roughness:.8, side:T.DoubleSide })); scene.add(mesh);
  extras = new T.Group(); const L = e[0] * s[0]; const grid = new T.GridHelper(2.4, 24, 0x90a4ae, 0xb8c6cc); grid.rotation.x = Math.PI / 2; extras.add(grid, new T.ArrowHelper(new T.Vector3(1, 0, 0), new T.Vector3(L / 2 + .04, 0, .01), .3, 0xd62828, .09, .06)); scene.add(extras); draw(); ratio();
}
async function loadMesh(id) {
  const b = await (await api(`/api/sim/models/${id}/mesh.bin`)).arrayBuffer(), [nv, nf] = new Uint32Array(b, 0, 2), v = new Float32Array(b, 8, nv * 3), lo = [9, 9, 9], hi = [-9, -9, -9];
  for (let i = 0; i < v.length; i++) { const j = i % 3; if (v[i] < lo[j]) lo[j] = v[i]; if (v[i] > hi[j]) hi[j] = v[i]; }
  return { v, f:new T.BufferAttribute(new Uint32Array(b, 8 + nv * 12, nf * 3), 1), c:new T.BufferAttribute(new Uint8Array(b, 8 + nv * 12 + nf * 12, nv * 3), 3, true), center:lo.map((x, i) => (x + hi[i]) / 2), extent:lo.map((x, i) => hi[i] - x), n:nf };
}

// ---- 尺寸 ----
const boxes = ['#L', '#W', '#H'].map($);
function dims() { const d = boxes.map(b => +b.value); return d.every(x => x >= .5 && x <= 1000) ? d : null; }
function ratio() {
  const e = extent(), d = dims(), p = $('#ratio'); p.className = 'note'; p.textContent = `${cur.source ? '模型檔的比例' : '由照片推估的比例（未經驗證，可能差很多）'}：長 1：寬 ${(e[1] / e[0]).toFixed(2)}：高 ${(e[2] / e[0]).toFixed(2)}`;
  if (d) { const s = d.map((x, i) => x / e[i]), off = Math.max(...s) / Math.min(...s); if (off > 1.3) { p.className = 'note warn'; p.textContent += `。你輸入的尺寸與此相差 ${Math.round((off - 1) * 100)}%，形狀會被拉伸；請確認方向與數字。`; } }
}
const dirty = () => { $('#radar').disabled = true; show(); };
$$('[data-turn]').forEach(b => b.onclick = () => { turn = mul(TURN[b.dataset.turn], turn); dirty(); });
let given = [false, false, false];      // 哪些邊是使用者提供的；false 為照片推估，null 為舊紀錄沒有記下來源
boxes.forEach((b, i) => b.oninput = () => { given[i] = true; dirty(); });
$('#by-ratio').onclick = () => { const e = extent(), L = +boxes[0].value; if (!(L >= .5)) return say('請先輸入長度', true); say(); for (const i of [1, 2]) { const v = L * e[i] / e[0]; boxes[i].value = +v.toFixed(v >= 10 ? 1 : 2); given[i] = false; } dirty(); if (!dims()) say('推估的寬或高超出 0.5–1000 公尺，請自行修改', true); };
$('#save').onclick = guard(async () => { const d = dims(); if (!d) throw Error('長、寬、高須介於 0.5 與 1000 公尺'); cur = await send(`/api/sim/models/${cur.id}/pose`, { turn, dims:d, given }); say('尺寸已套用'); ready(); $('#step3').open = true; });
function cuts() {   // 去背結果；數字是目前模型與該照片輪廓的吻合度
  $('#cuts').previousElementSibling.textContent = cur.source ? '模型來源' : '去背結果與吻合度';
  if (cur.source) { const e = extent(), d = cur.dims, s = d ? d[1] / d[0] / (e[1] / e[0]) : 1, w = Math.round(Math.abs(s - 1) * 100); $('#cuts').replaceChildren(); $('#cut-note').textContent = `由 ${cur.source.kind.toUpperCase()} 檔「${cur.source.file}」匯入，不是由照片推測。` + (cur.source.removed ? `已移除 ${cur.source.removed} 個與主體分離的零件。` : '') + (cur.source.cell ? `原檔有 ${cur.source.faces.toLocaleString()} 面，已簡化（網格約 ${cur.source.cell} m），更小的細節會消失。${cur.source.thin >= .001 ? `約 ${(cur.source.thin * 100).toFixed(1)}% 的表面，厚度或間隙小於網格，可能併成單片；需要保留時，請先在建模軟體中減少面數再匯入。` : '沒有測到明顯的薄件；極薄的板與重合的面可能測不到，請自行檢查。'}` : '') + (!cur.source.paired ? '' : !cur.source.paired[0] ? '原檔有些邊沒有成對相接，可能是破口、單片的面，或相鄰三角形的接點沒有對齊。' : !cur.source.paired[1] ? '簡化後有些邊不再成對相接，可能出現破口。' : cur.source.cell ? '簡化前後的邊都成對相接，但這不保證是封閉的實體。' : '') + (cur.given[0] === false ? '長度取自檔案記錄的公尺數，請確認是否合理。' : '') + (w ? `為符合設定的長寬，寬度${s < 1 ? '縮小' : '放大'}了 ${w}%。` : '') + (cur.source.origin ? `來源（使用者填寫，未查證）：${cur.source.origin}。` : '原作者與授權未記錄，請勿公開。'); return; }
  const lost = cur.photos - cur.candidates.length, c = cur.candidates.find(x => x.photo === cur.chosen), low = c.match.map((m, i) => m < .8 ? i + 1 : 0).filter(Boolean);
  $('#cuts').replaceChildren(...cur.candidates.map(x => { const k = x.photo, b = document.createElement('button'), t = document.createElement('span'); b.type = 'button'; b.setAttribute('aria-pressed', x.photo === cur.chosen); b.disabled = shared; b.title = `改用依照片 ${k + 1} 建立的模型`; t.textContent = `${Math.round(c.match[k] * 100)}%`; t.className = c.match[k] < .8 ? 'low' : ''; b.append(Object.assign(new Image(), { src:`/api/sim/models/${cur.id}/photo/${k}`, alt:`照片 ${k + 1} 去背` }), t); b.onclick = guard(async () => { if (x.photo === cur.chosen) return; await send(`/api/sim/models/${cur.id}/choose`, { photo:x.photo }); await open(cur.id); }); return b; }));
  $('#cut-note').textContent = (cur.candidates.length > 1 ? `目前採用依照片 ${cur.chosen + 1} 建立的模型，選擇分數最高。點其他照片可改用它的模型。` : '只有一張照片，看不到的那一面是推測的。') + (cur.hull && cur.given[1] === false ? `寬度依「${cur.hull.label}」的典型寬長比 ${cur.hull.ratio.toFixed(3)} 推估（參考船的範圍 ${cur.hull.low.toFixed(2)}–${cur.hull.high.toFixed(2)}），不是由照片量得。` : '') + (low.length ? `照片 ${low.join('、')} 吻合度偏低，可能去背不完整或不是同一個目標。` : '') + (lost > 0 ? `有 ${lost} 張照片建不出立體形狀，只用來比對輪廓。` : '');
  if (cur.candidates.length > 1 && cur.chosen !== cur.candidates.reduce((a, b) => (b.rank ?? b.mean) > (a.rank ?? a.mean) ? b : a).photo) $('#cut-note').textContent = cur.prefer === cur.chosen ? `採用依照片 ${cur.chosen + 1} 建立的模型。這是人工檢視後指定的：其他照片多為側面，輪廓吻合但甲板形狀不對。` : `目前採用依照片 ${cur.chosen + 1} 建立的模型（手動選擇，不是選擇分數最高的）。`;
}
function why() {     // 選擇依據：修正前的平均吻合度扣掉拉伸，與縮圖上的數字（修正後）不同
  const C = cur.candidates, show = C.length > 1 && C.every(c => c.rank != null); $('#why').hidden = !show; if (!show) return;
  const pen = c => .12 * Math.abs(Math.log(c.stretch)), top = C.reduce((a, b) => b.rank > a.rank ? b : a);
  $('#why tbody').replaceChildren(...C.map(c => { const r = document.createElement('tr'); if (c.photo === cur.chosen) r.className = 'on'; r.append(...[`照片 ${c.photo + 1}${c.photo === cur.chosen ? '（採用）' : ''}`, (c.fit ?? c.rank + pen(c)).toFixed(3), `${c.stretch.toFixed(2)} 倍`, c.rank.toFixed(3)].map(t => el('td', t))); return r; }));
  const fit = c => c.fit ?? c.rank + pen(c), best = C.reduce((a, b) => fit(b) > fit(a) ? b : a); $('#why p').textContent = '選擇分數＝平均吻合度－0.12×|ln(拉伸倍率)|，由程式選最高者。吻合度只描述輸入照片的輪廓，不代表三維尺寸的精度。' + (best.photo !== top.photo ? `這次照片 ${best.photo + 1} 的平均吻合度最高，但需要拉伸 ${best.stretch.toFixed(2)} 倍才符合已知的寬度，所以照片 ${top.photo + 1} 的選擇分數較高。` : '');
}
function ready() { const ok = cur?.state === 'ready'; $('#retry').hidden = !ok || shared || !!cur.source; $('#pose').disabled = !ok || shared; $('#radar').disabled = !(ok && cur.dims); $('#obj').hidden = !(ok && cur.dims); if (ok) { $('#obj').href = `/api/sim/models/${cur.id}/model.obj`; $('#model-info').textContent = `${cur.name}｜${raw.n.toLocaleString()} 個三角形${cur.dims ? `｜${cur.dims.map((x, i) => `${'長寬高'[i]} ${x} m（${{ true:'輸入', false:'推估' }[cur.given[i]] ?? '來源未記錄'}）`).join('、')}` : ''}`; } }

// ---- 模型清單 ----
function models() {
  $('#models').replaceChildren(...list.map(m => {
    const li = document.createElement('li'), b = document.createElement('button'), s = document.createElement('small'), x = document.createElement('button'); li.className = m.state; b.type = x.type = 'button'; b.className = 'pick'; b.textContent = m.name; b.setAttribute('aria-current', m.id === cur?.id); s.textContent = m.state === 'ready' ? `${m.source ? `${m.source.kind.toUpperCase()} 檔匯入` : `${m.photos} 張照片`}，${new Date(m.created * 1000).toLocaleString('zh-TW', { dateStyle:'short', timeStyle:'short' })}` : m.text; b.append(s); b.disabled = m.state !== 'ready'; b.onclick = guard(() => open(m.id));
    if (['waiting', 'running'].includes(m.state)) { const p = document.createElement('progress'); p.value = m.done; b.append(p); }
    x.textContent = '刪除'; x.disabled = m.state === 'running'; x.setAttribute('aria-label', `刪除 ${m.name}`); x.onclick = guard(async () => { if (!confirm(`刪除「${m.name}」與它的所有模擬影像？無法復原。`)) return; await api(`/api/sim/models/${m.id}`, { method:'DELETE' }); if (cur?.id === m.id) location.reload(); else await refresh(); }); li.append(b); if (!shared) li.append(x); return li;
  }));
}
// ---- 艦艇庫 ----
const el = (tag, text = '', cls = '') => Object.assign(document.createElement(tag), { textContent:text, className:cls });
let classes = [];
async function fleet() {
  const f = await (await api('/api/sim/fleet')).json(); classes = f.classes; $('#library').hidden = !classes.length; const pickClass = $('#stl-form [name=class]'); if (pickClass.options.length !== classes.length + 1) pickClass.replaceChildren(pickClass.options[0], ...classes.map(c => new Option(c.name, c.id))); const keep = $('#fleet').scrollTop; $('#fleet-count').textContent = `${classes.length} 級 ${classes.reduce((n, c) => n + c.ships.length, 0)} 艘`;
  const busy = c => c.model && c.model.state !== 'ready', role = [...new Set(classes.map(c => c.role))];
  $('#fleet').replaceChildren(...role.flatMap(r => [el('h2', r), ...classes.filter(c => c.role === r).map(c => {
    const row = el('div', '', 'ship'), t = el('div'), b = el('button', busy(c) ? '建立中' : c.model ? '開啟' : c.ready ? '建立' : c.photos.length ? '缺照片' : '無照片'); row.dataset.id = c.id; b.type = 'button'; b.disabled = busy(c) || !c.model && !c.ready; b.setAttribute('aria-label', `${b.textContent} ${c.name}`); if (c.model?.state === 'ready') b.className = 'on';
    b.onclick = guard(async () => { if (c.model) return open(c.model.id); b.disabled = true; cur = null; await api(`/api/sim/fleet/${c.id}`, { method:'POST' }); say(`${c.name}：開始處理`); await refresh(); });
    t.append(el('b', c.name), el('small', `${c.dims.slice(0, 2).join(' × ')} m｜${c.displacement} 噸`), el('small', c.ships.map(s => `${s.hull} ${s.name}${s.status === '現役' ? '' : `（${s.status}）`}`).join('、'))); if (c.model?.source) t.append(el('small', `目前採用匯入的 ${c.model.source.kind.toUpperCase()} 模型`, 'hint')); else if (c.note) t.append(el('small', c.note, 'hint'));
    row.append(c.thumb ? Object.assign(new Image(), { src:c.thumb, alt:'', loading:'lazy' }) : el('i'), t, b); return row;
  })])); $('#fleet').scrollTop = keep; $('#build-all').hidden = !classes.some(c => c.ready && !c.model);
}
$('#build-all').onclick = guard(async () => { const todo = classes.filter(c => c.ready && !c.model); if (!confirm(`要建立 ${todo.length} 個艦級的模型嗎？依序處理，每級約 1 到 4 分鐘，期間會占用 GPU。`)) return; for (const c of todo) await api(`/api/sim/fleet/${c.id}`, { method:'POST' }); say(`已排入 ${todo.length} 個艦級`); await refresh(); });
function credits() {
  const c = cur.credits || []; $('#credits').hidden = !c.length; $('#credits ul').replaceChildren(...c.map((x, k) => { const li = el('li', `照片 ${k + 1}：${x.author}，`), a = el('a', x.license); a.href = x.page; a.target = '_blank'; a.rel = 'noopener'; li.append(a, '（已去背）'); return li; }));
}
async function refresh() {
  clearTimeout(pending); const before = list; list = await (await api('/api/sim/models')).json(); models(); await fleet();
  const done = list.find(m => m.state === 'ready' && before.some(b => b.id === m.id && b.state !== 'ready')), bad = list.find(m => m.state === 'failed' && before.some(b => b.id === m.id && b.state !== 'failed'));
  if (bad) say(bad.text, true); if (cur && done?.id === cur.id) await open(cur.id); if (done && !cur) { await open(done.id); if (cur.text === '完成') say(cur.shots.length ? '完成，已自動產生 SAR 影像' : '模型完成，請設定尺寸'); }
  if (list.some(m => ['waiting', 'running'].includes(m.state))) pending = setTimeout(guard(refresh), 1500);
}
async function open(id) {
  cur = await (await api(`/api/sim/models/${id}`)).json(); raw = await loadMesh(id); $('#note').textContent = cur.note; turn = cur.turn; given = [...cur.given]; boxes.forEach((b, i) => b.value = cur.dims?.[i] ?? cur.known?.[i] ?? ''); show(); ready(); cuts(); why(); credits(); models(); $('#step2').open = true; if (cur.dims) $('#step3').open = true; shot = null; shots(); pick(cur.shots[0]); if (cur.text !== '完成') say(cur.text, true);
}
const input = $('[name=photos]');
input.onchange = () => { $$('#thumbs img').forEach(i => URL.revokeObjectURL(i.src)); $('#thumbs').replaceChildren(...[...input.files].map((f, k) => { const l = document.createElement('label'), s = document.createElement('select'); s.name = 'bow'; s.setAttribute('aria-label', `照片 ${k + 1} 的船頭方向`); s.append(...[['', '船頭：不確定'], ['left', '船頭在左'], ['right', '船頭在右'], ['near', '船頭朝鏡頭'], ['far', '船尾朝鏡頭']].map(([v, t]) => new Option(t, v))); l.append(Object.assign(new Image(), { src:URL.createObjectURL(f), alt:f.name }), s); return l; })); };
$('#retry').onclick = guard(async () => { const id = cur.id; if (!confirm('用同一組照片再建一次？會新增一個模型，原模型保留。約 1 到 4 分鐘，期間會占用 GPU。')) return; await api(`/api/sim/models/${id}/retry`, { method:'POST' }); cur = null; say('重新建立中，完成後會自動開啟'); await refresh(); });
for (const [n, on] of [['dragover', true], ['dragleave', false], ['drop', false]]) $('#drop').addEventListener(n, e => { e.preventDefault(); $('#drop').classList.toggle('over', on); if (n === 'drop' && e.dataTransfer.files.length) { input.files = e.dataTransfer.files; input.onchange(); } });
$('#upload').onsubmit = guard(async e => { e.preventDefault(); const b = $('#upload button'); b.disabled = true; try { cur = null; await api('/api/sim/models', { method:'POST', body:new FormData(e.target) }); e.target.reset(); input.onchange(); say('開始處理，每張照片約需半分鐘到一分鐘'); await refresh(); } finally { b.disabled = false; } });
const box = n => $(`#stl-form [name=${n}]`);     // form.elements.length 是欄位數，不能用來取「長」
box('class').onchange = () => { const c = classes.find(x => x.id === box('class').value); $('#stl-class').hidden = !c; ['length', 'width', 'height'].forEach((k, i) => box(k).value = c?.dims[i] ?? ''); };
$('#stl-form').onsubmit = guard(async e => { e.preventDefault(); const b = $('#stl-form button'); b.disabled = true; try { cur = null; await api('/api/sim/import', { method:'POST', body:new FormData(e.target) }); e.target.reset(); box('class').onchange(); say('開始整理模型，約需半分鐘'); await refresh(); } finally { b.disabled = false; } });

// ---- 成像 ----
const file = (s, k) => `/api/sim/models/${cur.id}/shots/${s.id}/${k}`;
const LOOK = { right:'右視', left:'左視' };
function pick(s) {
  shot = s || null; const on = !!s; $('#sar .empty').hidden = on; for (const q of ['#sar figure', '#arrows', '#files', '.tabs']) $(q).hidden = !on; $('#legend').hidden = !on || kind !== 'parts'; $('#shot-info').textContent = ''; if (!on) return;
  const i = s.info; $('#sar img').src = file(s, kind); $$('#files a').forEach(a => a.href = file(s, a.dataset.file) + '?download'); $$('#shots button').forEach(b => b.setAttribute('aria-current', b.dataset.id === s.id));
  $('#shot-info').textContent = `入射角 ${i.incidence}°｜船頭 ${i.heading}°｜${LOOK[i.look]}｜解析度 ${i.range_res} m｜目標 ${i.dims.join(' × ')} m｜最高點疊掩 ${i.layover_m} m、陰影 ${i.shadow_m} m${i.coarse ? '｜場景較大，射線已放寬，細節較粗' : ''}`;
}
function shots() { $('#shots').replaceChildren(...cur.shots.map(s => { const b = document.createElement('button'), m = Object.assign(new Image(), { src:file(s, 'image'), alt:'', loading:'lazy' }), t = document.createElement('small'); b.type = 'button'; b.dataset.id = s.id; t.textContent = `${s.info.incidence}°／${s.info.heading}°`; b.append(m, t); b.onclick = () => pick(s); return b; })); }
$$('.tabs button').forEach(b => b.onclick = () => { kind = b.dataset.kind; $$('.tabs button').forEach(x => x.setAttribute('aria-pressed', x === b)); pick(shot); });
$$('input[type=range]').forEach(r => (r.oninput = () => r.parentElement.querySelector('output').textContent = r.value + r.dataset.unit)());
$('#shoot').onsubmit = guard(async e => {
  e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)), b = $('#shoot button'); b.disabled = true; say('計算中…');
  try { const s = await send(`/api/sim/models/${cur.id}/shots`, { incidence:+f.incidence, heading:+f.heading, look:f.look, range_res:+f.res, azimuth_res:+f.res, looks:+f.looks, surface:f.surface, material:f.material, draft:+f.draft || 0 }); cur.shots = [s, ...cur.shots].slice(0, 40); shots(); pick(s); say('完成'); } finally { b.disabled = false; }
});

function forVisitors() {     // 公開版：只用已建好的模型成像
  shared = true; document.title = $('h1').textContent = 'SAR 成像模擬';
  for (const x of $$('#step1, #stl, #made, #build-all, #pose .row, #by-ratio, #save')) x.style.display = 'none';
  $('#step2 summary').textContent = '模型資料與照片來源'; $('#step3 summary').textContent = '雷達成像';
  $('#library .note').textContent = '解放軍海軍萬噸以上水面艦艇，以艦級建模，同級各艦共用一個模型。模型由 Wikimedia Commons 的公開照片推測而成，不是測繪資料；開啟模型後可查看各照片的作者與授權。公開版不能上傳照片或修改模型，模擬結果由所有訪客共用。';
}
guard(async () => { const o = await (await api('/api/sim/options')).json(); $('#note').textContent = o.note; if (o.public) forVisitors(); const ex = await (await api('/api/sim/examples')).json(); $('#examples').replaceChildren(...ex.map(x => { const b = document.createElement('button'), s = document.createElement('span'), t = document.createElement('small'); b.type = 'button'; b.className = 'example'; s.textContent = `載入範例：${x.name}`; t.textContent = `${x.photos} 張照片。${x.text}`; s.append(t); b.append(Object.assign(new Image(), { src:`/api/sim/examples/${x.id}/2.png`, alt:'' }), s); b.onclick = guard(async () => { b.disabled = true; try { cur = null; await api(`/api/sim/examples/${x.id}`, { method:'POST' }); say('範例開始處理：自動去背、建模、成像'); await refresh(); } finally { b.disabled = false; } }); return b; }));
  $('#upload [name=hull]').closest('label').hidden = !Object.keys(o.hulls).length;
  $('#upload [name=hull]').append(...Object.entries(o.hulls).map(([v, h]) => new Option(`${h.label}：寬約為長的 ${(h.ratio * 100).toFixed(0)}%`, v)));
  for (const k of ['surface', 'material']) $(`[name=${k}]`).replaceChildren(...Object.entries(o[k + 's']).map(([v, t]) => new Option(t, v))); await refresh(); if (list[0]?.state === 'ready') await open(list[0].id); })();
