/* Controls tab: the MIDI and Joysticks views. Loaded after the main script and uses its helpers ($, esc, post, label, HUD, store). */
const CVIEWS = [['actions', 'Game actions', 'plane'], ['midi', 'MIDI', 'list'], ['sticks', 'Joysticks', 'crosshair']];
let CV = CVIEWS.some(v => v[0] === store.get('cview')) ? store.get('cview') : 'actions';
let MD = null, MED = null, MLEARN = null, MWIN = null, MSEEN = null;
const setH = (id, html) => { const e = $(id); if (e.dataset.h !== html) { e.dataset.h = html; e.innerHTML = html; } };
function setCView(v) {
  CV = v; store.set('cview', v);
  $('cview').innerHTML = CVIEWS.map(([k, l, ic]) => `<button class="${k === v ? 'on' : ''}" onclick="setCView('${k}')">${HUD.icon(ic)}${l}</button>`).join('');
  $('c-controls').hidden = v !== 'actions'; $('c-midi').hidden = v !== 'midi'; $('c-sticks').hidden = v !== 'sticks';
  if (v === 'midi') { pullMidi(); pullWin(); }
  if (v === 'sticks') { pullOrder(); pullSticks(); }
}

// ---------------------------------------------------------------- MIDI
const KIND = {cc: 'CC', note: 'Note', program: 'Program', bend: 'Pitch wheel'}, AXN = {X: 'X', Y: 'Y', Z: 'Z', RX: 'Rot X', RY: 'Rot Y', RZ: 'Rot Z', SL0: 'Slider 1', SL1: 'Slider 2'};
const srcTxt = s => KIND[s.kind] + (s.kind === 'bend' ? '' : ' ' + s.num) + (s.ch ? ' · ch ' + s.ch : '');
const cap = s => (s.charAt(0).toUpperCase() + s.slice(1)).replace(/\b(atc|vtol|ifcs|hud|esp|ui|scm|foip|hmd)\b/gi, x => x.toUpperCase());
const outTxt = o => o.type === 'action' ? cap(label(o.action)) : o.type === 'button' ? 'vJoy button ' + o.button : 'vJoy axis ' + AXN[o.axis];
const okRes = r => r === 'OK' || r === 'sent to vJoy' || r === 'sending';
let mTimer = 0;
async function pullMidi() {
  clearTimeout(mTimer);
  try { MD = await (await fetch('/api/midi')).json(); drawMidi(); } catch (e) {}
  const open = ACTIVE === 'controls' && CV === 'midi' && !document.hidden;
  clearTimeout(mTimer); mTimer = setTimeout(pullMidi, open ? 300 : MD && MD.maps && MD.maps.length ? 1000 : 5000);
}
async function mop(body) { const r = await post('/api/midi', body).catch(() => ({error: 'request failed'})); if (r.error) ctxToast(cap(r.error)); await pullMidi(); return r; }
function drawMidi() {
  const d = MD; if (!d || d.off) { setH('md-top', '<p class="help">MIDI is switched off (started with --no-midi).</p>'); return; }
  // away from this page, a pedal press still says what happened
  const news = MSEEN === null ? [] : d.recent.filter(r => r.seq > MSEEN && r.hits.some(h => h.result !== 'sending'));
  const wait = d.recent.find(r => (MSEEN === null || r.seq > MSEEN) && r.hits.some(h => h.result === 'sending')); MSEEN = wait ? wait.seq - 1 : d.seq;
  if (!(ACTIVE === 'controls' && CV === 'midi')) for (const r of news) for (const h of r.hits) { const m = d.maps.find(x => x.id === h.id); if (m && m.out.type === 'action') ctxToast(`${m.label || srcTxt(m.src)} → ${label(m.out.action)}: ${h.result}`); }
  if (ACTIVE !== 'controls' || CV !== 'midi') return;
  if (MLEARN) learnStep();
  if (!d.available) setH('md-top', '<p class="help">MIDI support is not installed. Run <b>setup.bat</b> again, then restart the dashboard.</p>');
  else setH('md-top', `<select id="md-dev" onchange="mop({op:'connect',device:this.value})" aria-label="MIDI device"><option value="">no MIDI device</option>${[...new Set([d.device, d.connected, ...d.ports].filter(Boolean))].filter(p => p !== d.device || !d.connected || p === d.connected).map(p => `<option${p === (d.connected || d.device) ? ' selected' : ''}>${esc(p)}</option>`).join('')}</select>
    <span class="mdst ${d.connected ? 'ok' : d.device ? 'warn' : ''}">${d.connected ? 'connected' : d.device ? esc(d.error || 'not plugged in, will connect by itself') : 'choose your pedal or pad'}</span>
    <button class="primary" onclick="editMap()">Add a control</button><button onclick="$('md-file').click()" title="Reads translation_config.json from SC MIDI Translator. The mappings stay vJoy buttons and axes, exactly as they were.">Copy from SC MIDI Translator</button>`);
  const act = d.maps.some(m => m.out.type === 'action'), vj = d.maps.some(m => m.out.type !== 'action'), w = [];
  if (act && !ARMED) w.push(`Controls are disarmed, so pedals mapped to game actions do nothing. <button onclick="toggleArm()">Arm controls</button>`);
  if (vj && !d.vjoy.on) w.push('vJoy is off, so pedals mapped to vJoy do nothing.');
  if (d.twice.length) w.push('One control does two things at once. If the game binds that vJoy button to the same job, a toggle switches on and straight off again.');
  setH('md-warn', w.map(x => `<div class="mdw">${x}</div>`).join(''));
  const last = {}; for (const r of d.recent) for (const h of r.hits) last[h.id] = {r, h};
  setH('md-list', d.maps.length ? `<table class="shtab mdt"><thead><tr><th>Control</th><th>Does</th><th>Last press</th><th></th></tr></thead><tbody>${d.maps.map(m => {
    const l = last[m.id], new_ = l && Date.now() / 1000 - l.r.t < .8;
    return `<tr class="${MED && MED.id === m.id ? 'sel' : ''}${new_ ? ' hit' : ''}"><td><b>${esc(m.label || srcTxt(m.src))}</b><small>${m.label ? srcTxt(m.src) : ''}</small></td><td>${esc(outTxt(m.out))}<small>${[m.out.hold_ms && 'held ' + m.out.hold_ms + ' ms', m.out.type === 'button' && {hold: 'while held', pulse: 'short press', toggle: 'on / off'}[m.out.mode], m.out.type === 'action' && DANGER.has(m.out.action) && 'press twice', d.twice.includes(m.id) && 'shared control'].filter(Boolean).join(' · ')}</small></td><td class="${l ? okRes(l.h.result) ? 'good' : 'badc' : 'dim'}">${l ? esc(l.h.result) : '—'}</td><td class="mdb"><button onclick="editMap('${m.id}')">Change</button><button onclick="delMap('${m.id}')" title="remove">×</button></td></tr>`; }).join('')}</tbody></table>`
    : '<p class="empty">Nothing is mapped. Choose your device, then <b>Add a control</b> and press the pedal you want to use.</p>');
  setH('md-live', d.recent.length ? [...d.recent].reverse().slice(0, 9).map(r => `<div class="mdr"><b>${srcTxt(r)}</b><i><i style="width:${r.val / r.max * 100}%"></i></i><span>${r.val}</span><small>${esc(r.hits.map(h => h.result).join(', ') || (d.maps.some(m => m.src.kind === r.kind && m.src.num === r.num) ? '' : 'not mapped'))}</small></div>`).join('') : '<p class="empty">Press something on your MIDI device to see it here.</p>');
  drawVjoy(d.vjoy);
}
function drawVjoy(v) {
  const w = MWIN && MWIN.windows, st = !v.allowed ? 'off in read-only mode' : !v.on ? 'off' : v.ok ? 'working' : v.error;
  setH('md-vjoy', `<div class="setbtns"><label class="chk"><input type="checkbox" ${v.on ? 'checked' : ''} ${v.allowed ? '' : 'disabled'} onchange="mop({op:'vjoy',on:this.checked}).then(pullWin)"> Use vJoy</label>
    <label title="The number of the device in Configure vJoy">device <select onchange="mop({op:'vjoy',on:${v.on},id:+this.value})">${Array.from({length: 16}, (_, i) => `<option${i + 1 === v.id ? ' selected' : ''}>${i + 1}</option>`).join('')}</select></label><span class="mdst ${v.on ? v.ok ? 'ok' : 'warn' : ''}">${esc(st)}</span></div>
    ${Object.entries(v.axes).map(([k, x]) => `<div class="mdr ax"><b>${AXN[k]}</b><i><i style="width:${x * 100}%"></i></i><span>${Math.round(x * 100)}%</span></div>`).join('')}${v.buttons.length ? `<div class="mdr"><b>Pressed</b>${v.buttons.map(b => `<span class="pill on">${b}</span>`).join('')}</div>` : ''}
    <div class="vjw">${!w ? 'checking Windows…' : `In Windows: <b>${{ok: 'switched on', disabled: 'switched off', missing: 'not installed', fault: 'reports a fault', unknown: 'unknown'}[w]}</b>`}${w === 'ok' ? `<button onclick="vjWin(false)" title="Takes vJoy out of the game's joystick list">Switch off in Windows</button>` : w === 'disabled' || w === 'fault' ? '<button onclick="vjWin(true)">Switch on in Windows</button>' : ''}</div>`);
}
async function pullWin() { try { MWIN = await (await fetch('/api/vjoy')).json(); if (MD && !MD.off) drawMidi(); } catch (e) {} }
async function vjWin(on) {
  if (!confirm(on ? 'Switch the vJoy device on in Windows? Windows will ask for admin approval. The game may number your joysticks differently afterwards.' : 'Switch the vJoy device off in Windows? Windows will ask for admin approval. The game stops seeing it, and may number your joysticks differently.')) return;
  ctxToast('Waiting for Windows…'); const r = await post('/api/midi', {op: on ? 'vjoy_enable' : 'vjoy_disable'});
  ctxToast(r.ok ? 'vJoy is switched ' + (on ? 'on' : 'off') + ' in Windows' : r.error || 'did not work'); pullWin(); pullMidi();
}
async function importOld(inp) {
  const f = inp.files[0]; inp.value = ''; if (!f) return;
  let cfg; try { cfg = JSON.parse(await f.text()); } catch (e) { return ctxToast('That file is not readable'); }
  const r = await mop({op: 'import', config: cfg}); if (r.ok) ctxToast(r.added ? `${r.added} mappings copied. They still go to vJoy` : 'Nothing new in that file');
}
const delMap = id => { const m = MD.maps.find(x => x.id === id); if (m && confirm(`Remove "${m.label || srcTxt(m.src)}"?`)) { if (MED && MED.id === id) closeMap(); mop({op: 'delete', id}); } };

// ---- editor (right-hand panel)
async function editMap(id) {
  const m = id && MD.maps.find(x => x.id === id);
  MED = m ? JSON.parse(JSON.stringify(m)) : {id: '', label: '', src: null, press: 'down', out: {type: 'action', action: '', hold_ms: 0}};
  if (!ACTIONS.length && !editMap.list) { try { editMap.list = await (await fetch('/api/actions?saved=1')).json(); } catch (e) {} }
  drawEdit(); if (!m) learn(true);
}
function closeMap() { if (MLEARN) learn(false); MED = null; $('md-edit').hidden = true; $('md-side').hidden = false; drawMidi(); }
function learn(on) { MLEARN = on ? {from: MD.seq, src: null, vals: [], t: 0, start: Date.now()} : null; mop({op: 'learn', on}); drawEdit(); }
/** Wait for a control, then watch it for a moment: a release, no release, or a sweep tells what sort of control it is. */
function learnStep() {
  const L = MLEARN; if (!MED) return;
  if (!L.src && Date.now() - L.start > 18000) { learn(false); return ctxToast('No MIDI input arrived'); }
  for (const r of MD.recent) { if (r.seq <= L.from) continue; L.from = r.seq; if (!L.src) { L.src = {kind: r.kind, ch: 0, num: r.num}; L.t = Date.now(); } if (r.kind === L.src.kind && r.num === L.src.num) L.vals.push(r.val); }
  if (!L.src || Date.now() - L.t < 1300) return;
  const kinds = new Set(L.vals).size, sweep = L.src.kind === 'bend' || L.src.kind === 'cc' && kinds > 3;
  MED.src = L.src;
  if (sweep) { if (MED.out.type !== 'axis') MED.out = {type: 'axis', axis: 'X', low: 5, high: 5, step: 0, invert: false}; MED.guess = 'This moves smoothly, so it suits a vJoy axis.'; }
  else if (L.src.kind === 'cc') { MED.press = kinds > 1 ? 'down' : 'any'; MED.guess = kinds > 1 ? 'Sends a press and a release.' : 'Sends one message per press.'; }
  else MED.guess = '';
  learn(false);
}
function setOut(t) { MED.out = t === 'action' ? {type: t, action: '', hold_ms: 0} : t === 'button' ? {type: t, button: 1, mode: 'pulse', pulse_ms: 125} : {type: t, axis: 'X', low: 5, high: 5, step: 0, invert: false}; drawEdit(); }
const mset = (k, v) => { MED.out[k] = v; };
function drawEdit() {
  if (!MED) return; $('md-edit').hidden = false; $('md-side').hidden = true;
  const m = MED, o = m.out, num = (k, l, lo, hi, u = '') => `<label class="fl">${l}<span><input type="number" min="${lo}" max="${hi}" value="${o[k]}" oninput="mset('${k}',+this.value)">${u}</span></label>`;
  $('md-edit').innerHTML = `<button class="x" onclick="closeMap()" title="close">×</button><h3>${m.id ? 'Change control' : 'New control'}</h3>
    <div class="mdlearn ${MLEARN ? 'on' : ''}">${MLEARN ? '<b>Tap the pedal or pad once…</b><button onclick="learn(false)">Cancel</button>' : `<b>${m.src ? srcTxt(m.src) : 'No control chosen'}</b><button onclick="learn(true)">${m.src ? 'Choose again' : 'Choose by pressing it'}</button>`}</div>${m.guess && !MLEARN ? `<p class="help">${m.guess}</p>` : ''}
    <label class="fl">Name<input type="text" maxlength="40" value="${esc(m.label)}" placeholder="e.g. Switch A" oninput="MED.label=this.value"></label>
    <div class="mdseg">${[['action', 'Game action'], ['button', 'vJoy button'], ['axis', 'vJoy axis']].map(([k, l]) => `<button class="${o.type === k ? 'on' : ''}" onclick="setOut('${k}')">${l}</button>`).join('')}</div>
    ${o.type === 'action' ? `<input type="text" id="md-q" placeholder="search ${(ACTIONS.length || (editMap.list || []).length) || ''} actions" autocomplete="off" oninput="drawActs()"><div id="md-acts"></div><div id="md-hold"></div>`
      : o.type === 'button' ? `<div class="mdf">${num('button', 'Button', 1, 128)}<label class="fl">Press<select onchange="mset('mode',this.value);drawEdit()">${[['hold', 'while I hold it'], ['pulse', 'one short press'], ['toggle', 'on, then off']].map(([k, l]) => `<option value="${k}"${o.mode === k ? ' selected' : ''}>${l}</option>`).join('')}</select></label>${o.mode === 'pulse' ? num('pulse_ms', 'Length', 20, 5000, ' ms') : ''}</div>`
      : `<div class="mdf"><label class="fl">Axis<select onchange="mset('axis',this.value)">${Object.entries(AXN).map(([k, l]) => `<option value="${k}"${o.axis === k ? ' selected' : ''}>${l}</option>`).join('')}</select></label>${num('low', 'Heel dead zone', 0, 45, ' %')}${num('high', 'Toe dead zone', 0, 45, ' %')}${num('step', 'Ignore changes under', 0, 20)}</div><label class="chk"><input type="checkbox" ${o.invert ? 'checked' : ''} onchange="mset('invert',this.checked)"> reverse direction</label>`}
    ${m.src && m.src.kind === 'cc' && o.type !== 'axis' ? `<label class="fl">This switch<select onchange="MED.press=this.value"><option value="down"${m.press === 'down' ? ' selected' : ''}>springs back (press and release)</option><option value="any"${m.press === 'any' ? ' selected' : ''}>sends one message per press</option></select></label>` : ''}
    <div class="setbtns"><button class="primary" onclick="saveMap()">Save</button><button onclick="closeMap()">Cancel</button><span id="md-err" class="badc"></span></div>`;
  if (o.type === 'action') drawActs();
}
function drawActs() {
  const q = $('md-q').value.toLowerCase().split(/\s+/).filter(Boolean), by = {}, list = ACTIONS.length ? ACTIONS : editMap.list || [], o = MED.out;
  for (const a of list) if (q.every(w => (a.name + ' ' + label(a.name) + ' ' + (CAT[a.category] || '')).toLowerCase().includes(w))) (by[a.category] ||= []).push(a);
  const box = $('md-acts'), top = box.scrollTop;
  box.innerHTML = Object.keys(by).sort().map(c => `<h4>${esc(CAT[c] || c)}</h4>${by[c].map(a => `<button class="${o.action === a.name ? 'on' : ''}" onclick="pickAct('${a.name}')">${esc(cap(label(a.name)))}${a.holdable ? '<small>can be held</small>' : ''}${DANGER.has(a.name) ? '<small class="badc">press twice</small>' : ''}</button>`).join('')}`).join('') || `<p class="empty">${list.length ? 'No action matches.' : 'The action list arrives the first time the game connects.'}</p>`;
  box.scrollTop = top; const on = box.querySelector('.on'); if (on && !drawActs.done) on.scrollIntoView({block: 'nearest'}); drawActs.done = true;
  const a = list.find(x => x.name === o.action);
  $('md-hold').innerHTML = a && a.holdable ? `<label class="fl">Hold for<span><input type="number" min="0" max="10000" step="100" value="${o.hold_ms}" oninput="mset('hold_ms',+this.value)"> ms (0 = tap)</span></label>` : a && DANGER.has(a.name) ? '<p class="help">This one needs a second press within 2 seconds.</p>' : '';
}
function pickAct(n) { MED.out = {type: 'action', action: n, hold_ms: 0}; drawActs(); }
async function saveMap() {
  const {guess, ...map} = MED, r = await post('/api/midi', {op: 'save', map}).catch(() => ({error: 'request failed'}));
  if (r.error) { $('md-err').textContent = cap(r.error); return; }
  closeMap(); pullMidi();
}

// ---------------------------------------------------------------- joysticks
let JO = null, JS = null, JSEL = 0, JWANT = null;
async function pullOrder() { try { JO = await (await fetch('/api/joysticks')).json(); } catch (e) {} if (CV === 'sticks') drawOrder(); }
async function pullSticks(file) { try { JS = await (await fetch('/api/sticks?file=' + encodeURIComponent(file || (JS && JS.file) || ''))).json(); } catch (e) {} drawSticks(); }
function drawOrder() {
  const j = JO; if (!j) return;
  if (j.state !== 'ok') { setH('js-order', '<p class="empty">The game folder was not found. Start the dashboard with --game-dir.</p>'); return; }
  const n = Math.max(j.rows.length, ...j.rows.map(r => Math.max(r.n || 0, r.now || 0))), want = JWANT || Object.fromEntries(j.rows.map(r => [r.guid, r.n || '']));
  const ST_ = {ok: ['good', 'right place'], moved: ['badc', 'moved'], missing: ['badc', 'not plugged in'], new: ['dim', j.set ? 'not in your order' : '']};
  setH('js-order', `<div class="jsh"><b class="${j.set ? j.wrong ? 'badc' : 'good' : 'dim'}">${j.set ? j.wrong ? 'Your joystick order has changed' : 'Joysticks are in your order' : 'No order saved yet'}</b><small>${j.session ? 'last game start ' + new Date(j.session).toLocaleString() : ''}</small></div>
    <table class="shtab"><thead><tr><th>Now</th><th>Joystick</th><th>You want</th><th></th></tr></thead><tbody>${j.rows.map(r => `<tr><td><b>${r.now ? 'js' + r.now : '—'}</b></td><td>${esc(r.name)}</td><td><select onchange="jsWant('${r.guid}',this.value)"><option value="">any</option>${Array.from({length: n}, (_, i) => `<option value="${i + 1}"${+want[r.guid] === i + 1 ? ' selected' : ''}>js${i + 1}</option>`).join('')}</select></td><td class="${ST_[r.state][0]}">${ST_[r.state][1]}</td></tr>`).join('')}</tbody></table>
    <div class="setbtns">${JWANT ? '<button class="primary" onclick="jsSave()">Save this order</button><button onclick="JWANT=null;drawOrder()">Undo</button>' : `<button onclick="jsKeep()" title="Remembers the numbers the game uses now and warns you when they change">Keep the current order</button>`}</div>
    ${j.commands.length ? `<p class="help">To put them back, type this in the game's console (~ key):</p>${j.commands.map(cmdRow).join('')}` : ''}`);
}
const cmdRow = c => `<div class="jscmd"><code>${esc(c)}</code><button onclick="jsCopy(this)">Copy</button></div>`;
const jsCopy = b => navigator.clipboard.writeText(b.previousElementSibling.textContent).then(() => ctxToast('Copied'), () => ctxToast('Copy did not work'));
function jsWant(g_, v) { JWANT = JWANT || Object.fromEntries(JO.rows.map(r => [r.guid, r.n || ''])); JWANT[g_] = v; drawOrder(); }
async function jsPut(rows) { const r = await post('/api/joysticks', {want: rows}); if (r.error) return ctxToast(cap(r.error)); JWANT = null; pullOrder(); }
const jsSave = () => jsPut(JO.rows.filter(r => JWANT[r.guid]).map(r => ({guid: r.guid, name: r.name, n: +JWANT[r.guid]})));
const jsKeep = () => jsPut(JO.rows.filter(r => r.now).map(r => ({guid: r.guid, name: r.name, n: r.now})));
async function jsFix() {
  const r = await post('/api/joysticks', {fix: $('js-fixf').value}).catch(() => ({error: 'request failed'}));
  $('js-fixr').innerHTML = r.error ? `<span class="badc">${esc(cap(r.error))}</span>` : `<p class="help"><b>${esc(r.file)}</b> was made next to the original. To load it, type this in the game's console:</p>${cmdRow(r.command)}`;
}
const inpTxt = i => i.replace(/^button(\d+)$/, 'Button $1').replace(/^hat(\d)_(\w+)$/, 'Hat $1 $2').replace(/^slider(\d)$/, 'Slider $1').replace(/^rot([xyz])$/, (_, a) => a === 'z' ? 'Twist' : 'Rotation ' + a.toUpperCase()).replace(/^[xyz]$/, a => 'Axis ' + a.toUpperCase());
const bindTxt = i => esc(i.label) + (i.taps === '2' ? ' <i>double tap</i>' : '') + (i.combo ? ' <i>combo</i>' : '');
// When an action applies, from the game's own grouping of its bindings
const MAPN = {seat_general: 'Any seat', vehicle_general: 'Any vehicle', vehicle_driver: 'Driving', lights_controller: 'Lights', default: 'Menus and general', player: 'On foot', player_choice: 'Interaction', prone: 'On foot, prone', zero_gravity_eva: 'EVA', player_emotes: 'Emotes', player_input_optical_tracking: 'Head tracking', spaceship_general: 'Ship', spaceship_movement: 'Flying', spaceship_view: 'Ship view', spaceship_targeting_advanced: 'Ship targeting', spaceship_target_hailing: 'Hailing', spaceship_defensive: 'Shields and countermeasures'};
const mapTxt = m => MAPN[m] || cap(m.replace(/^spaceship_/, 'ship ').replace(/_/g, ' '));
const comboTxt = c => c.split('+').map(p => { const m = p.trim().match(/^(js\d+)_(.+)$/); return m ? m[1] + ' ' + inpTxt(m[2]) : p.trim(); }).join(' + ');
function closeInp() { const p = $('js-pop'); if (!p) return; const f = p.contains(document.activeElement); p.remove(); const o = document.querySelector('#js-map .open'); if (o) { o.classList.remove('open'); if (f) o.focus(); } }
function openInp(el) {
  const again = el.classList.contains('open'); closeInp(); if (again) return;
  const d = JS.devices[JSEL], inp = el.dataset.inp, by = new Map();
  for (const x of d.inputs[inp] || []) by.set(x.map, (by.get(x.map) || []).concat(x));
  const also = x => { const s = new Set(); for (const o of JS.devices) for (const [i, xs] of Object.entries(o.inputs)) if ((o !== d || i !== inp) && xs.some(y => y.action === x.action && y.map === x.map && !(x.combo && y.combo === x.combo))) s.add(`js${o.n} ${inpTxt(i)}`); return [...s]; };
  const row = x => { const notes = [x.taps === '2' ? 'double tap' : '', x.combo ? 'pressed as ' + comboTxt(x.combo) : '', also(x).length ? 'also on ' + also(x).join(', ') : ''].filter(Boolean); return `<li title="${esc(x.action)}">${esc(x.label)}${notes.map(n => `<small>${esc(n)}</small>`).join('')}</li>`; };
  const p = document.createElement('div'); p.id = 'js-pop'; p.tabIndex = -1; p.setAttribute('role', 'dialog'); p.setAttribute('aria-label', inpTxt(inp));
  p.innerHTML = `<header><b>${esc(inpTxt(inp))}</b><button onclick="closeInp()" aria-label="Close">×</button></header>${by.size ? [...by].map(([m, xs]) => `<h4>${esc(mapTxt(m))}</h4><ul>${xs.map(row).join('')}</ul>`).join('') : '<p>You have not bound anything here.</p>'}<footer title="The game only writes down bindings you changed. Its built-in defaults are not in this file.">Game defaults are not listed</footer>`;
  const host = $('js-map').parentElement; host.appendChild(p); el.classList.add('open');
  const h = host.getBoundingClientRect(), r = el.getBoundingClientRect(), below = r.bottom + 6 + p.offsetHeight <= innerHeight || r.top - 6 - p.offsetHeight < 60;
  p.style.left = Math.max(6, Math.min(r.left - h.left, h.width - p.offsetWidth - 6)) + 'px';
  p.style.top = (below ? r.bottom - h.top + 4 : r.top - h.top - p.offsetHeight - 4) + 'px';
  p.focus({preventScroll: true});
}
document.addEventListener('click', e => { const el = e.target.closest('#js-map [data-inp]'); if (el) openInp(el); else if (!e.target.closest('#js-pop')) closeInp(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeInp(); else if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('#js-map [data-inp]')) { e.preventDefault(); openInp(e.target); } });
addEventListener('resize', closeInp);
function drawSticks() {
  closeInp();
  const j = JS; if (!j) return;
  if (j.state !== 'ok') { setH('js-map', `<p class="empty">${esc(j.error || 'The game folder was not found.')}</p>`); return; }
  const opts = sel => j.layouts.map(l => `<option value="${esc(l.name)}"${l.name === sel ? ' selected' : ''}>${esc(l.name.replace(/\.xml$/, ''))} · ${l.when}</option>`).join('');
  if (!$('js-fixf').dataset.n || +$('js-fixf').dataset.n !== j.layouts.length) { $('js-fixf').innerHTML = opts(); $('js-fixf').dataset.n = j.layouts.length; }
  JSEL = Math.min(JSEL, Math.max(0, j.devices.length - 1)); const d = j.devices[JSEL];
  const names = i => { const seen = new Set(); return (d.inputs[i] || []).filter(x => !seen.has(x.label) && seen.add(x.label)); };
  const by = i => { const k = i.match(/^button(\d+)$/); return k ? 100 + +k[1] : i.startsWith('hat') ? 50 : 0; }, midi = i => { const b = i.match(/^button(\d+)$/), m = d.vjoy && MD && MD.maps && MD.maps.find(x => b ? x.out.type === 'button' && x.out.button === +b[1] : x.out.type === 'axis' && ({RZ: 'rotz', RX: 'rotx', RY: 'roty', SL0: 'slider1', SL1: 'slider2'}[x.out.axis] || x.out.axis.toLowerCase()) === i); return m ? ` <small>from ${esc(m.label || srcTxt(m.src))}</small>` : ''; };
  const shown = d && d.picture ? new Set(d.picture.boxes.map(b => b.input)) : new Set(), rest = d ? Object.keys(d.inputs).filter(i => !shown.has(i)).sort((a, b) => by(a) - by(b)) : [];
  setH('js-map', `<div class="jsbar"><select onchange="pullSticks(this.value)" aria-label="Layout"><option value="active">In use now</option>${opts(j.file)}</select>${j.devices.map((x, i) => `<button class="${i === JSEL ? 'on' : ''}" onclick="JSEL=${i};drawSticks()">js${x.n} · ${esc(x.name)}</button>`).join('')}</div>
    ${!d ? '<p class="empty">This layout names no joysticks.</p>' : `${d.picture ? `<div class="jspic"><img src="${d.picture.src}" alt="">${d.picture.boxes.map(b => { const it = names(b.input); return `<div class="${it.length ? 'has' : ''}" data-inp="${esc(b.input)}" role="button" tabindex="0" aria-haspopup="dialog" style="left:${b.x}%;top:${b.y}%;width:${b.w}%;height:${b.h}%" title="${esc(inpTxt(b.input) + (it.length ? ': ' + it.map(x => x.label + (x.combo ? ` (${x.combo})` : '')).join(', ') : ': not used'))}"><b>${b.tag}</b><span>${it.length ? bindTxt(it[0]) + (it.length > 1 ? ` <i>+${it.length - 1}</i>` : '') : ''}</span></div>`; }).join('')}</div>` : ''}
    ${rest.length ? `<div class="jslist">${rest.map(i => `<div data-inp="${esc(i)}" role="button" tabindex="0" aria-haspopup="dialog"><b>${esc(inpTxt(i))}</b><span>${names(i).map(bindTxt).join(', ')}${midi(i)}</span></div>`).join('')}</div>` : d.picture ? '' : '<p class="empty">Nothing is bound to this joystick here.</p>'}`}
    ${j.both.length ? `<details><summary>${j.both.length} action${j.both.length > 1 ? 's' : ''} on more than one joystick</summary><div class="jslist">${j.both.map(b => `<div><b>${esc(b.label)}</b><span>${b.on.map(o => { const [n, i] = o.split(' '); return n + ' ' + esc(inpTxt(i)); }).join(' and ')}</span></div>`).join('')}</div></details>` : ''}`);
}
setCView(CV); pullMidi(); pullOrder(); setInterval(pullOrder, 60000);
