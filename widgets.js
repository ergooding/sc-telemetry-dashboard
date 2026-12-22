/* Sci-fi ship-status widgets: SVG gauges, compass tape, shield schematic and a status-icon set.
 * Pure functions returning HTML/SVG strings. `c` is a context object supplied by the dashboard:
 *   { g(path), has(prefix), SP (stock specs or null), en(v), num(v,d), esc(s), dur(s), dist(m) }
 */
const HUD = (() => {
  const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
  const polar = (cx, cy, r, deg) => { const a = (deg - 90) * Math.PI / 180; return [cx + r * Math.cos(a), cy + r * Math.sin(a)]; };
  const arcD = (cx, cy, r, a0, a1) => {
    const [x0, y0] = polar(cx, cy, r, a0), [x1, y1] = polar(cx, cy, r, a1);
    return `M${x0.toFixed(1)} ${y0.toFixed(1)}A${r} ${r} 0 ${Math.abs(a1 - a0) > 180 ? 1 : 0} 1 ${x1.toFixed(1)} ${y1.toFixed(1)}`;
  };
  const tone = (v, warn = .3, crit = .15, invert = false) =>
    v == null ? 'off' : invert ? (v >= crit ? 'bad' : v >= warn ? 'warn' : 'cy') : (v <= crit ? 'bad' : v <= warn ? 'warn' : 'cy');
  const compact = n => n == null ? '—' : Math.abs(n) < 1e3 ? Math.round(n).toString() : Math.abs(n) < 1e6 ? (n / 1e3).toFixed(1) + 'k' : Math.abs(n) < 1e9 ? (n / 1e6).toFixed(2) + 'M' : (n / 1e9).toFixed(2) + 'B';
  const stripEnum = (v, pre) => (typeof v === 'string' ? v.replace(pre, '') : '');

  // ------------------------------------------------------------------ gauges
  /** 240° segmented arc gauge. v in 0..1 (or null = no data). */
  function arc({v, label, text, sub, size = 150, segs = 36, warn = .3, crit = .15, invert = false, markers = [], force}) {
    const cx = 80, cy = 84, r = 62, start = -120, sweep = 240, gap = 1;
    const t = force || tone(v, warn, crit, invert);
    let s = `<svg class="arc" viewBox="0 0 160 150" width="${size}" height="${size * 150 / 160}">`;
    for (let i = 0; i <= 10; i++) { const a = start + i * sweep / 10, [x0, y0] = polar(cx, cy, r + 8, a), [x1, y1] = polar(cx, cy, r + (i % 5 ? 11 : 14), a); s += `<path class="tick" d="M${x0.toFixed(1)} ${y0.toFixed(1)}L${x1.toFixed(1)} ${y1.toFixed(1)}"/>`; }
    for (let i = 0; i < segs; i++) {
      const a0 = start + i * sweep / segs + gap / 2, a1 = start + (i + 1) * sweep / segs - gap / 2;
      const lit = v != null && (i + .5) / segs <= v;
      s += `<path class="seg${lit ? ' on ' + t : ''}" d="${arcD(cx, cy, r, a0, a1)}"/>`;
    }
    for (const m of markers) {
      const a = start + clamp(m.at) * sweep, [x0, y0] = polar(cx, cy, r + 6, a), [x1, y1] = polar(cx, cy, r - 8, a);
      s += `<path class="mark" d="M${x0.toFixed(1)} ${y0.toFixed(1)}L${x1.toFixed(1)} ${y1.toFixed(1)}"/>`;
    }
    s += `<text class="big ${v == null ? 'off' : t}" x="80" y="88">${text ?? '—'}</text>`;
    if (sub) s += `<text class="sub" x="80" y="104">${sub}</text>`;
    if (label) s += `<text class="lbl" x="80" y="140">${label}</text>`;
    return s + '</svg>';
  }

  /** Horizontal segmented bar. */
  function bar({v, segs = 24, w = 220, h = 12, warn = .3, crit = .15, invert = false, force, peak}) {
    const t = force || tone(v, warn, crit, invert), sw = w / segs;
    let s = `<svg class="sbar" viewBox="0 0 ${w} ${h}" width="100%" height="${h}" preserveAspectRatio="none">`;
    for (let i = 0; i < segs; i++) s += `<rect class="bseg${v != null && (i + .5) / segs <= v ? ' on ' + t : ''}" x="${(i * sw + .6).toFixed(1)}" y="0" width="${(sw - 1.2).toFixed(1)}" height="${h}"/>`;
    if (peak != null) s += `<rect class="bpeak" x="${(clamp(peak) * w - 1).toFixed(1)}" y="-1" width="2" height="${h + 2}"/>`;
    return s + '</svg>';
  }

  /** Heading without the 359 -> 0 jump, so a turn through north animates the short way round. */
  let HU = null;
  function unwrap(h) { if (h == null) return HU = null; HU = HU == null ? h : HU + ((h - HU) % 360 + 540) % 360 - 180; return HU; }

  /** Scrolling heading tape: the marks are drawn once and the strip slides. */
  let TAPEH = null;
  function compass(h) {
    const W = 340, H = 50, cx = W / 2, k = W / 100;
    let s = `<svg class="tape" viewBox="0 0 ${W} ${H}" width="100%">`;
    if (h != null) {
      const jump = TAPEH == null || Math.abs(h - TAPEH) > 180; TAPEH = h;   // passing north: the strip restarts, without sliding all the way back
      s += `<g class="slide" style="transform:translateX(${(cx - h * k).toFixed(1)}px)${jump ? ';transition:none' : ''}">`;
      for (let d = -60; d <= 420; d += 5) {
        const x = (d * k).toFixed(1), dd = (d + 360) % 360;
        s += `<path class="tick" d="M${x} ${dd % 15 === 0 ? 14 : 20}V28"/>`;
        if (dd % 30 === 0) s += `<text class="${dd % 90 === 0 ? 'card-pt' : 'tnum'}" x="${x}" y="42">${{0: 'N', 90: 'E', 180: 'S', 270: 'W'}[dd] || dd}</text>`;
      }
      s += '</g>';
    }
    s += `<path class="caret" d="M${cx - 6} 2h12l-6 9z"/><text class="hdg" x="${cx}" y="${H - 1}" style="display:none"></text></svg>`;
    return s;
  }

  // ------------------------------------------------------------------ shield / ship schematic
  const HULL = 'M100 24 L117 68 L151 94 L180 140 L152 134 L128 124 L118 152 L100 160 L82 152 L72 124 L48 134 L20 140 L49 94 L83 68 Z';
  function shieldShip({faces, hull, size = 240, powered = true, tip = ''}) {
    const cx = 110, cy = 108, r = 88;
    const fmax = Math.max(...faces), fmin = Math.min(...faces), weak = faces.length > 1 && fmax - fmin > .1 ? faces.indexOf(fmin) : -1;
    let s = `<svg class="ship" viewBox="0 0 220 236" width="${size}" height="${size * 236 / 220}"${tip ? ` data-tip="${tip}"` : ''}>`;
    const n = faces.length;
    const sectors = n === 4 ? [[-45, 45, 'FRONT'], [135, 225, 'BACK'], [225, 315, 'LEFT'], [45, 135, 'RIGHT']]
      : n === 2 ? [[-90, 90, 'FRONT'], [90, 270, 'BACK']] : n === 1 ? [[-180, 180, 'SHIELD']] : [];
    sectors.forEach(([a0, a1, nm], i) => {
      const f = faces[i], t = tone(f, .5, .25), segs = n === 1 ? 24 : 7;
      for (let k = 0; k < segs; k++) {
        const b0 = a0 + (a1 - a0) * k / segs + .8, b1 = a0 + (a1 - a0) * (k + 1) / segs - .8;
        s += `<path class="seg wide${i === weak ? ' weakf' : ''}${f != null && (k + .5) / segs <= f ? ' on ' + t : ''}${powered ? '' : ' dead'}" d="${arcD(cx, cy, r, b0, b1)}"/>`;
      }
      const m = (a0 + a1) / 2, [lx, ly] = polar(cx, cy, r + 15, n === 1 ? 180 : m);
      s += `<text class="fpct ${t}${i === weak ? ' weakf' : ''}" x="${lx.toFixed(0)}" y="${(ly + 3).toFixed(0)}">${f == null ? '' : Math.round(f * 100)}</text>`;
    });
    if (!n) s += `<circle class="noshield" cx="${cx}" cy="${cy}" r="${r}"/>`;
    const ht = tone(hull, .6, .3);
    s += `<g transform="translate(10 8)"><path class="hullshape ${ht}" d="${HULL}"/><path class="hullline" d="M100 40V150M82 100H118"/>` +
      `<circle class="eng ${powered ? 'on' : ''}" cx="86" cy="158" r="3"/><circle class="eng ${powered ? 'on' : ''}" cx="114" cy="158" r="3"/></g>`;
    s += `<text class="lbl" x="110" y="228">HULL ${hull == null ? '—' : (hull * 100).toFixed(1) + '%'}</text></svg>`;
    return s;
  }

  // ------------------------------------------------------------------ icons (48x48, stroke = currentColor)
  const slash = '<path class="slash" d="M8 40L40 8"/>';
  const ICON = {
    gear: ({t = 1, anim}) => `<g class="${anim ? 'pulse' : ''}"><path d="M6 12h36l-5 9H11z"/>` +
      [15, 33].map(x => `<path d="M${x} 21V${21 + 17 * t}"/>${t > .25 ? `<circle cx="${x}" cy="${21 + 17 * t + 3.5}" r="3.5"/>` : ''}`).join('') +
      (t > .9 ? '<path d="M3 45h42" stroke-dasharray="3 3" opacity=".5"/>' : '') + '</g>',
    vtol: ({a = 0, anim}) => `<path d="M20 22h8v14h-8z"/><path d="M4 29h16M28 29h16" opacity=".5"/>` +
      [14, 34].map(x => `<g class="${anim ? 'tilt' : ''}" style="transform-origin:${x}px 29px;transform:rotate(${a}deg)"><rect x="${x - 8}" y="25" width="16" height="8" rx="2.5"/></g>`).join('') +
      (a >= 80 ? [14, 34].map(x => `<path class="flame" d="M${x - 3} 40l3 6 3-6"/>`).join('') : ''),
    landed: ({on}) => on
      ? '<path d="M10 24h28l-4 9H14z"/><path d="M3 39h42"/><path d="M17 33v6M31 33v6"/>'
      : '<path d="M10 10h28l-4 9H14z"/><path d="M3 43h42" stroke-dasharray="2 4" opacity=".6"/><path d="M24 25v10M19 30l5-5 5 5" opacity=".8"/>',
    door: ({open, locked}) => (open
      ? '<path d="M10 6h22v34H10z" opacity=".55"/><path d="M32 6l8 4v26l-8 4z"/>'
      : '<path d="M10 6h24v34H10z"/><rect x="13" y="9" width="18" height="28" fill="currentColor" fill-opacity=".18" stroke="none"/><circle cx="28" cy="24" r="1.6" fill="currentColor"/>') +
      `<g transform="translate(30 30)"><rect x="2" y="7" width="12" height="9" rx="1.5" fill="#05090e"/><path d="${locked ? 'M5 7V4.5a3 3 0 0 1 6 0V7' : 'M5 7V4.5a3 3 0 0 1 6 0'}" ${locked ? '' : 'transform="rotate(-25 11 7)"'}/></g>`,
    lights: ({on}) => `<path d="M16 30a10 10 0 1 1 16 0c-3 3-3 5-3 7H19c0-2 0-4-3-7z" ${on ? 'fill="currentColor" fill-opacity=".25"' : ''}/><path d="M19 41h10M21 45h6"/>` +
      (on ? '<path d="M24 2v4M7 10l3 3M41 10l-3 3M3 22h4M41 22h4"/>' : ''),
    nav: () => '<circle cx="24" cy="24" r="16"/><path d="M24 8v6M24 34v6M8 24h6M34 24h6"/><path d="M24 14l5 12-5-3-5 3z" fill="currentColor" fill-opacity=".35"/>',
    scm: () => '<circle cx="24" cy="24" r="11"/><path d="M24 4v10M24 34v10M4 24h10M34 24h10"/><circle cx="24" cy="24" r="2" fill="currentColor"/>',
    stealth: () => '<path d="M5 24q19-17 38 0q-19 17-38 0z"/><circle cx="24" cy="24" r="5" fill="currentColor" fill-opacity=".3"/>',
    qd: ({s}) => {
      let o = '<circle cx="24" cy="24" r="4" fill="currentColor"/>';
      if (s === 'ALIGNING') o += '<circle class="spin" cx="24" cy="24" r="12" stroke-dasharray="5 4"/><circle cx="24" cy="24" r="19" opacity=".4"/>';
      else if (s === 'TRAVELING') o += '<circle cx="24" cy="24" r="12" opacity=".5"/><path class="flow" d="M3 14h14M31 34h14M5 24h8M35 24h8M8 33h10M30 15h10"/>';
      else if (s === 'COOLDOWN') o += '<circle cx="24" cy="24" r="13"/><path d="M24 14v10l6 4"/>';
      else o += '<circle cx="24" cy="24" r="12"/><circle cx="24" cy="24" r="19" opacity=".4"/>';
      return o + (s === 'OFF' ? slash : '');
    },
    heart: () => '<path d="M24 41C10 31 6 23 6 16a9 9 0 0 1 18-2 9 9 0 0 1 18 2c0 7-4 15-18 25z" fill="currentColor" fill-opacity=".15"/><path d="M10 24h9l3-6 4 11 3-5h9" opacity=".9"/>',
    lungs: () => '<path d="M24 8v20M24 20c-4-3-6-3-9 0-4 5-6 12-5 17 4 1 9-1 14-6zM24 20c4-3 6-3 9 0 4 5 6 12 5 17-4 1-9-1-14-6z"/>',
    thermo: () => '<path d="M20 28V10a4 4 0 0 1 8 0v18a8 8 0 1 1-8 0z"/><circle cx="24" cy="35" r="3" fill="currentColor"/><path d="M24 14v17"/>',
    food: () => '<path d="M14 6v14a4 4 0 0 0 4 4v18M22 6v14a4 4 0 0 1-4 4M18 6v10M34 6c-5 4-5 12-1 18v18"/>',
    drop: () => '<path d="M24 5C16 16 11 22 11 29a13 13 0 0 0 26 0c0-7-5-13-13-24z" fill="currentColor" fill-opacity=".15"/><path d="M18 31a6 6 0 0 0 6 6" opacity=".8"/>',
    atmo: () => '<circle cx="24" cy="24" r="16"/><path d="M8 24h32M24 8c-8 9-8 23 0 32M24 8c8 9 8 23 0 32" opacity=".6"/>',
    grav: () => '<circle cx="24" cy="24" r="4" fill="currentColor"/><path d="M24 5v10M24 33v10M5 24h10M33 24h10M11 11l7 7M30 30l7 7M37 11l-7 7M18 30l-7 7" opacity=".7"/>',
    rad: () => '<circle cx="24" cy="24" r="3" fill="currentColor"/><path d="M24 21l-7-12a16 16 0 0 1 14 0zM27 24l7 12A16 16 0 0 1 20 36zM21 24L14 36A16 16 0 0 1 10 14z" fill="currentColor" fill-opacity=".25"/>',
    // power groups
    powerplants: () => '<path d="M24 5l15 9v18l-15 9-15-9V14z"/><path d="M26 13l-7 12h6l-2 9 8-13h-6z" fill="currentColor" fill-opacity=".3"/>',
    engines: () => '<path d="M8 15h15l9-7v32l-9-7H8z"/><path d="M37 17h8M37 24h10M37 31h8"/>',
    weapons: () => '<circle cx="24" cy="24" r="11"/><path d="M24 3v9M24 36v9M3 24h9M36 24h9"/><circle cx="24" cy="24" r="2.5" fill="currentColor"/>',
    coolers: () => '<path d="M24 5v38M7.5 14.5l33 19M7.5 33.5l33-19"/><path d="M19 8l5 4 5-4M19 40l5-4 5 4"/>',
    life_support: () => '<circle cx="24" cy="24" r="17"/><path d="M24 14v20M14 24h20"/>',
    gravity_generators: () => '<path d="M24 5v24M15 21l9 10 9-10"/><path d="M9 37h30M14 43h20"/>',
    sensors: () => '<circle cx="24" cy="26" r="16"/><circle cx="24" cy="26" r="8" opacity=".5"/><path d="M24 26L37 13"/><circle cx="33" cy="30" r="1.6" fill="currentColor"/>',
    shield_generators: () => '<path d="M24 5l15 5v13c0 9-6 15-15 20C15 38 9 32 9 23V10z"/><path d="M26 14l-7 11h6l-2 8 8-12h-6z" fill="currentColor" fill-opacity=".3"/>',
    shield_emitters: () => '<path d="M24 5l15 5v13c0 9-6 15-15 20C15 38 9 32 9 23V10z"/><path d="M16 20q8-6 16 0M16 27q8-6 16 0" opacity=".85"/>',
  };
  const svg = (name, args = {}, off = false) => `<svg class="ico" viewBox="0 0 48 48">${ICON[name](args)}${off ? slash : ''}</svg>`;
  const tile = (t, icon, label, sub, act = '') => `<div class="tile ${t}"${act}>${icon}<b>${label}</b><small>${sub || ''}</small></div>`;

  // ------------------------------------------------------------------ composed panels
  const none = m => `<div class="empty">${m}</div>`;
  const I = 'vehicle.state.flight.instruments.', V = 'vehicle.state.';

  function statusTiles(c) {
    const { g, en } = c, t = [];
    const dep = (v, ok) => /DEPLOYING|RETRACTING/.test(v || '') ? ['warn', true, .5] : (/DEPLOYED/.test(v || '') ? [ok, false, 1] : ['cy', false, 0]);
    const gear = g(V + 'flight.state.gear');
    if (gear != null) { const [tn, anim, tt] = dep(gear, 'ok'); t.push(tile(tn, svg('gear', {t: tt, anim}), 'GEAR', en(gear), c.act('gear', gear))); }
    const vt = g(V + 'flight.state.vtol');
    if (vt != null) { const [tn, anim, tt] = dep(vt, 'warn'); t.push(tile(tn, svg('vtol', {a: tt * 90, anim}), 'VTOL', en(vt), c.act('vtol', vt))); }
    const tr = g(V + 'flight.state.transformation');
    if (tr != null) { const [tn, anim, tt] = dep(tr, 'warn'); t.push(tile(tn, svg('vtol', {a: tt * 90, anim}), 'TRANSFORM', en(tr), c.act('transform', tr))); }
    const landed = g(V + 'flight.state.is_landed');
    if (landed != null) t.push(tile(landed ? 'ok' : 'cy', svg('landed', {on: landed}), landed ? 'LANDED' : 'AIRBORNE', landed ? 'on surface' : 'in flight'));
    const os = g(V + 'doors.open_state');
    if (os != null) {
      const open = /OPENED/.test(os), locked = /LOCKED/.test(g(V + 'doors.lock_state') || '') && !/UNLOCKED/.test(g(V + 'doors.lock_state') || '');
      t.push(tile(open ? 'warn' : 'cy', svg('door', {open, locked}), 'DOORS', `${open ? 'OPEN' : 'CLOSED'} · ${locked ? 'LOCKED' : 'UNLOCKED'}`, c.act('doors', open)));
    }
    const li = g(V + 'lights_enabled');
    if (li != null) t.push(tile(li ? 'warn' : 'off', svg('lights', {on: li}), 'LIGHTS', li ? 'ON' : 'OFF', c.act('lights', li)));
    const mm = g(V + 'master_mode.mode');
    if (mm != null) {
      const k = /NAV/.test(mm) ? 'nav' : /STEALTH/.test(mm) ? 'stealth' : 'scm', sp = g(V + 'master_mode.spooled') === false;
      t.push(tile(sp ? 'warn' : 'cy', `<svg class="ico ${sp ? 'pulse' : ''}" viewBox="0 0 48 48">${ICON[k]()}</svg>`, 'MODE', stripEnum(mm, 'VEHICLE_MASTER_MODE_') + (sp ? ' · spooling' : ''), c.act('mode', /NAV/.test(mm))));
    }
    const q = g(V + 'quantum_travel.state');
    if (q != null && !c.compact) {
      const s = stripEnum(q, 'QUANTUM_TRAVEL_STATE_');
      t.push(tile({OFF: 'off', IDLE: 'cy', ALIGNING: 'warn', TRAVELING: 'ok', COOLDOWN: 'warn'}[s] || 'off', svg('qd', {s}), 'QUANTUM', s, c.act('quantum', s)));
    }
    if (c.SESX && c.SESX.ses.fly > 30) { const f = c.SESX.ses.fly, h = Math.floor(f / 3600), m = Math.floor(f % 3600 / 60); t.push(`<div class="tile cy" data-tip="ses" ondblclick="sesReset()">${icon('clock')}<b>SESSION</b><small>${h ? h + 'h' + String(m).padStart(2, '0') : m + 'm'}${c.SESX.ses.hits ? ' · ' + c.SESX.ses.hits + ' hits' : ''}</small></div>`); }
    if (c.noContract) t.push(tile('off', icon('list'), 'CONTRACT', 'none tracked'));
    return `<div class="tiles">${t.join('')}</div>`;
  }

  function ship(c) {
    const { g, SP, num, esc } = c;
    if (!c.has('vehicle.')) return none('Not controlling a vehicle');
    const st = SP && SP.state === 'ok' ? SP.stats : null;
    const sp = g(I + 'speed') || 0, kmh = sp * 3.6, scale = (st && st.speed_max) || 1300;
    const qt = /TRAVELING/.test(g(V + 'quantum_travel.state') || '');
    const markers = st && st.speed_scm ? [{at: st.speed_scm / scale}] : [];
    const T = c.QT, qs = T && !T.ended && T.v != null;
    const qmax = Math.max((T && T.vMax) || 0, ((c.QREF && c.QREF.speed) || 0) * 1e6) * 1.05 || 3e8;
    const speed = qs ? arc({v: clamp(T.v / qmax), text: (T.v / 1e6).toFixed(0), sub: 'Mm/s', label: 'QUANTUM SPEED', size: 178, segs: 44, force: 'ok', markers: c.QREF && c.QREF.speed ? [{at: c.QREF.speed * 1e6 / qmax}] : []})
      : arc({v: clamp(sp / scale), text: compact(kmh), sub: 'km/h', label: 'SPEED', size: 178, segs: 44, force: qt ? 'ok' : (sp / scale > 1 ? 'warn' : 'cy'), markers});
    const alt = g(I + 'altitude'), rad = g(I + 'radar_altitude'), vsi = g(I + 'vertical_speed_indicator');
    const h2 = c.h2 === undefined ? g(I + 'hydrogen_fuel') : c.h2, qf = g(I + 'quantum_fuel');
    const boost = g(I + 'boost.reserves'), gm = g(I + 'g_meter.current'), gp = g(I + 'g_meter.max');
    const faces = []; for (let i = 0; g(V + `shields.faces[${i}]`) != null; i++) faces.push(g(V + `shields.faces[${i}]`));
    const pwr = g(V + 'power.shield_generators') !== false;
    const ro = (l, v, u) => `<div class="ro"><span>${l}</span><b>${v}</b><i>${u || ''}</i></div>`;
    return `<div class="hud">
      <div class="hcol">
        <div class="hudname"><b>${esc(g(V + 'name', '?'))}</b><span>${esc(g(V + 'manufacturer', ''))}</span></div>
        <div class="center">${speed}</div>
        ${st && st.speed_scm ? `<div class="subline">SCM ${num(st.speed_scm)} m/s · MAX ${num(st.speed_max)} m/s <span>(stock)</span></div>` : ''}
      </div>
      <div class="hcol center">${shieldShip({faces, hull: g(V + 'health'), size: 205, powered: pwr, tip: 'shd'})}
        <div class="subline">${faces.length ? 'SHIELDS' : 'NO SHIELD CONTROLLER'}${g(V + 'shields.level') != null ? ' · ' + Math.round(g(V + 'shields.level') * 100) + '%' : ''}${st && st.shield_hp && g(V + 'shields.level') != null ? ' · ≈ ' + num(g(V + 'shields.level') * st.shield_hp) + ' / ' + num(st.shield_hp) + ' HP' : ''}</div>${SP && SP.state === 'ok' && SP.armor ? `<div class="subline">ARMOUR ${compact(SP.armor.armor_hp)} HP${DMGT.map(([k, l]) => SP.armor.takes && SP.armor.takes[k] != null && Math.abs(SP.armor.takes[k] - 1) > .01 ? ' · ' + l.slice(0, 4).toLowerCase() + ' ' + (SP.armor.takes[k] < 1 ? '−' : '+') + Math.abs(Math.round((1 - SP.armor.takes[k]) * 100)) + '%' : '').join('')}${SP.armor.deflect && Object.keys(SP.armor.deflect).length ? ` <span title="Per-shot deflection rating published by the wiki (physical / energy). It is the closest figure to an alpha-damage threshold; the exact in-game effect is not documented in the data.">· deflect ${Object.entries(SP.armor.deflect).map(([k, v]) => k.slice(0, 4) + ' ' + v).join(' · ')}</span>` : ''}</div>` : ''}${annun(c)}</div>
      <div class="hcol rcol">
        <div class="rtop">
          <div class="pair">${arc({v: h2, text: h2 == null ? '—' : Math.round(h2 * 100), sub: '%', label: h2 == null ? 'H₂ · ENGINES OFF' : 'H₂ FUEL' + (c.SESX && c.SESX.eta.h2 ? ' · ~' + c.SESX.mins(c.SESX.eta.h2.secs) : ''), size: 92, segs: 24})}${qf != null ? arc({v: qf, text: Math.round(qf * 100), sub: '%', label: 'QT FUEL' + (c.SESX && c.SESX.eta.qf ? ' · ~' + c.SESX.mins(c.SESX.eta.qf.secs) : c.range != null ? ' · ' + c.rgTxt(c.range) : ''), size: 92, segs: 24}) : arc({v: null, label: 'QT FUEL', size: 92, segs: 24, text: 'N/A'})}</div>
          <div class="rbars">
            <div class="barrow"><span>BOOST${g(I + 'boost.engaged') ? ' <b class="warnc">ENGAGED</b>' : ''}${g(I + 'boost.critical') ? ' <b class="badc">CRITICAL</b>' : ''}</span><span>${boost == null ? '—' : Math.round(boost * 100) + '%'}</span></div>
            ${bar({v: boost, force: g(I + 'boost.engaged') ? 'warn' : undefined, h: 9})}
            <div class="barrow"><span>G-FORCE</span><span>${num(gm, 1)} <small>peak ${num(gp, 1)}</small></span></div>
            ${bar({v: gm == null ? null : clamp(gm / 12), invert: true, warn: .5, crit: .8, peak: gp == null ? null : clamp(gp / 12), h: 9})}
          </div>
        </div>
        ${compass(g(I + 'heading'))}
        <div class="ros"><div class="ro"><span>HDG</span><b>${g(I + 'heading') == null ? '—' : String(Math.round(g(I + 'heading')) % 360).padStart(3, '0') + '°'}</b></div>${ro('ALT', alt == null || alt > 1e6 ? 'SPACE' : num(alt), alt == null || alt > 1e6 ? '' : 'm')}${ro('RADAR', rad == null || rad >= 1e6 ? '—' : num(rad), rad == null || rad >= 1e6 ? '' : 'm')}${ro('VSI', num(vsi, 1), 'm/s')}</div>
      </div></div><div class="tilerow">${statusTiles(c)}${c.noContract ? '' : `<div class="ctr">${c.contract || ''}</div>`}</div>${qtstrip(c)}`;
  }

  /** Quantum strip inside the ship card: drive state, trip progress and the speed curve for the current/last trip. */
  function qtstrip(c) {
    const { g, esc, dur, dist } = c, Q = V + 'quantum_travel.', T = c.QT, R = c.QREF;
    const st = stripEnum(g(Q + 'state') || '', 'QUANTUM_TRAVEL_STATE_');
    if (!st && !T) return '';
    const tone = {OFF: 'off', IDLE: 'cy', ALIGNING: 'warn', TRAVELING: 'ok', COOLDOWN: 'warn'}[st] || 'off';
    const spool = g(Q + 'spool_ratio'), cal = g(Q + 'calibration_ratio');
    const live = T && !T.ended, mm = v => (v / 1e6).toFixed(1);
    const dest = g(Q + 'destination.display_name') || (T && T.dest), to = c.tripTo ? c.tripTo(T) : T && T.dest ? {name: T.dest} : null, short = live && c.range != null && T.rem > c.range * 1.1;
    const prog = T && T.total ? clamp(1 - (live ? T.rem : (T.rem ?? 0)) / T.total) : null;
    const info = T ? `<div class="qt-kv"><div><span>${live ? 'TRAVELING TO' : 'LAST TRIP'}</span><b${to && to.guess ? ' title="The game sent no destination. This is where your tracked contract pointed when the jump began."' : ''}>${to ? (to.guess ? '<small>likely</small> ' : '') + esc(to.name) : '—'}</b></div>
        <div><span>${live ? 'ETA' : 'DURATION'}</span><b>${live ? (T.eta != null ? dur(T.eta) : '—') : dur(T.elapsed)}</b></div>
        <div><span>${live ? 'REMAINING' : 'DISTANCE'}</span><b${short ? ` class="badc" title="Your quantum fuel is good for ${c.rgTxt(c.range)}"` : ''}>${live ? dist(T.rem) : dist(T.total)}</b></div>
        <div><span>SPEED ${live ? 'NOW' : 'PEAK'}</span><b>${live ? (T.v != null ? mm(T.v) : '—') : mm(T.vMax)} Mm/s</b></div></div>
        ${prog != null ? `<div class="qt-prog">${bar({v: live ? prog : 1, segs: 40, h: 8, force: live ? 'ok' : 'cy'})}<small>${Math.round((live ? prog : 1) * 100)}% of ${dist(T.total)}</small></div>` : ''}`
      : `<div class="qt-kv"><div><span>DESTINATION</span><b>${esc(dest || 'none set')}</b></div></div>`;
    return `<div class="qts${T ? '' : ' idle'}"><div class="qt-l">${tile(tone, svg('qd', {s: st}), 'QUANTUM', st || '—', c.stripAct ? c.act('quantum', st) : '')}
      <div class="qt-g">${arc({v: spool, text: Math.round((spool || 0) * 100), sub: '%', label: 'SPOOL', size: 78, segs: 20, force: 'cy'})}${arc({v: cal, text: Math.round((cal || 0) * 100), sub: '%', label: 'CALIB', size: 78, segs: 20, force: 'cy'})}</div></div>
      <div class="qt-m">${info}</div><div class="qt-c">${qtcurve(T, R, live)}</div></div>`;
  }

  /** Speed-vs-time curve for the trip. Dotted line = stock drive speed (wiki), extent = elapsed + ETA while travelling. */
  function qtcurve(T, R, live) {
    if (!T || T.samples.length < 2) return '<div class="empty">Speed curve appears once you are travelling.</div>';
    const W = 420, H = 120, L = 34, B = 18, Tp = 8, pw = W - L - 6, ph = H - B - Tp;
    const xmax = Math.max(T.elapsed + (live && T.eta ? T.eta : 0), 10), ref = R && R.speed ? R.speed * 1e6 : 0, ymax = Math.max(T.vMax, ref) * 1.1 || 1;
    const X = t => L + t / xmax * pw, Y = v => Tp + ph - v / ymax * ph;
    const pts = [{t: 0, v: T.samples[0].v}, ...T.samples].map(p => `${X(p.t).toFixed(1)},${Y(p.v).toFixed(1)}`);
    const last = T.samples[T.samples.length - 1];
    let svg = `<svg class="qcurve" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" width="100%" height="${H}">`;
    for (let i = 0; i <= 4; i++) { const y = Tp + ph * i / 4; svg += `<path class="qgrid" d="M${L} ${y}H${W - 6}"/><text class="qax" x="${L - 4}" y="${y + 3}" text-anchor="end">${mm(ymax * (1 - i / 4))}</text>`; }
    svg += `<text class="qax" x="${L}" y="${H - 4}">0 s</text><text class="qax" x="${W - 6}" y="${H - 4}" text-anchor="end">${live && T.eta ? 'ETA ' + dur(T.elapsed + T.eta) : dur(T.elapsed)}</text>`;
    if (ref) svg += `<path class="qref" d="M${L} ${Y(ref)}H${W - 6}"/><text class="qax" x="${W - 8}" y="${Y(ref) - 3}" text-anchor="end">${esc2(R.name)} stock ${mm(ref)}</text>`;
    svg += `<path class="qarea" d="M${X(0).toFixed(1)},${Tp + ph} L${pts.join(' L')} L${X(last.t).toFixed(1)},${Tp + ph}Z"/><path class="qline" d="M${pts.join(' L')}"/>`;
    if (live) svg += `<circle class="qdot" cx="${X(last.t).toFixed(1)}" cy="${Y(last.v).toFixed(1)}" r="3.5"/>`;
    return svg + '</svg><small class="qcap">speed (Mm/s) vs time · derived from distance remaining</small>';
  }
  function mm(v) { return (v / 1e6).toFixed(1); }

  /** Why there is no flight / power data yet. The game sends it only from the pilot seat, a few seconds after sitting down. */
  function powerWait(g) {
    if (g('game.state') !== 'GAME_STATE_IN_GAME') return 'Not in game';
    const seated = g('actor.state.locomotion') === 'ACTOR_LOCOMOTION_STATE_SEATED';
    const pilot = g('actor.state.crew_role') === 'ACTOR_CREW_ROLE_PILOT' || /seat_pilot/i.test(g('actor.state.seat_name') || '');
    return seated && pilot ? 'Waiting for ship data…' : 'Take the pilot seat to see flight and power';
  }

  function power(c) {
    const { g } = c;
    if (!c.has(V + 'power.') && !c.has(V + 'annunciators.')) return none(powerWait(g));
    const P = V + 'power.', names = [['powerplants', 'POWERPLANT'], ['engines', 'ENGINES'], ['weapons', 'WEAPONS'], ['coolers', 'COOLERS'], ['life_support', 'LIFE SUPPORT'], ['gravity_generators', 'GRAVITY'], ['sensors', 'SENSORS'], ['shield_generators', 'SHIELD GEN'], ['shield_emitters', 'SHIELD EMIT']];
    const tiles = names.map(([k, l]) => { const on = g(P + k); if (on == null) return ''; const ac = c.act(k, on, `${l}: ${on ? 'online' : 'OFFLINE'}`); return `<div class="pw ${on ? 'cy' : 'bad'}"${ac || ` title="${l}: ${on ? 'online' : 'OFFLINE'}"`}>${svg(k, {}, !on)}<span>${l}</span></div>`; }).join('');
    return `<div class="pws" title="Pip allocation is not exposed by the API, only on/off per group">${tiles}</div>`;
  }

  /** Annunciator lamps (PWR, WPN, THR, SHLD, COOL, QDRV, RADR, PROX, HIT, MISL) as a compact strip for the ship status. */
  function annun(c) {
    const { g } = c;
    if (!c.has(V + 'annunciators.')) return '';
    const A = V + 'annunciators.', an = [['pwr', 'PWR'], ['wpn', 'WPN'], ['thr', 'THR'], ['shld', 'SHLD'], ['cool', 'COOL'], ['qdrv', 'QDRV'], ['radr', 'RADR'], ['prox', 'PROX'], ['hit', 'HIT'], ['misl', 'MISL']];
    const lamps = an.map(([k, l]) => { const s = stripEnum(g(A + k), 'ANNUNCIATOR_STATE_'); const hb = k === 'hit' && c.SESX && c.SESX.hits ? `<em class="hitb${c.SESX.hitRecent ? ' hot' : ''}" data-tip="hit">×${c.SESX.hits}</em>` : ''; return `<div class="lamp ${s}" title="${l}: ${s || 'n/a'}"><i></i>${l}${hb}</div>`; }).join('');
    return `<div class="lamps mini hero-lamps">${lamps}</div>`;
  }

  function shields(c) {
    const { g } = c;
    if (!c.has('vehicle.')) return none('No data');
    const faces = []; for (let i = 0; g(V + `shields.faces[${i}]`) != null; i++) faces.push(g(V + `shields.faces[${i}]`));
    const lvl = g(V + 'shields.level');
    const hp = c.SP && c.SP.state === 'ok' ? c.SP.stats.shield_hp : null;
    return `<div class="center">${shieldShip({faces, hull: g(V + 'health'), size: 270, powered: g(V + 'power.shield_generators') !== false})}</div>` +
      (lvl == null ? none('No shield controller') : `<div class="subline">LEVEL ${Math.round(lvl * 100)}%${hp ? ` · ≈ ${c.num(lvl * hp)} / ${c.num(hp)} HP <span>(stock max)</span>` : ''}</div>`);
  }

  function quantum(c) {
    const { g, en, dur, dist, esc } = c, Q = V + 'quantum_travel.';
    const st = g(Q + 'state');
    if (st == null) return none('No quantum drive data');
    const s = stripEnum(st, 'QUANTUM_TRAVEL_STATE_'), dest = g(Q + 'destination.display_name'), eta = g(Q + 'eta_seconds'), rem = g(Q + 'remaining_distance_m');
    return `<div class="qrow">${tile({OFF: 'off', IDLE: 'cy', ALIGNING: 'warn', TRAVELING: 'ok', COOLDOWN: 'warn'}[s] || 'off', svg('qd', {s}), 'QUANTUM', s)}
      ${arc({v: g(Q + 'spool_ratio'), text: Math.round((g(Q + 'spool_ratio') || 0) * 100), sub: '%', label: 'SPOOL', size: 100, segs: 28, force: 'cy'})}
      ${arc({v: g(Q + 'calibration_ratio'), text: Math.round((g(Q + 'calibration_ratio') || 0) * 100), sub: '%', label: 'CALIBRATION', size: 100, segs: 28, force: 'cy'})}</div>
      <div class="qinfo">${dest ? `<div><span>DESTINATION</span><b>${esc(dest)}</b></div>` : ''}${eta != null ? `<div><span>ETA</span><b>${dur(eta)}</b></div>` : ''}${rem != null ? `<div><span>REMAINING</span><b>${dist(rem)}</b></div>` : ''}</div>`;
  }

  function vitals(c) {
    const { g, num } = c, Vt = 'actor.vitals.';
    if (!c.has(Vt)) return none('No data');
    const ring = (k, l) => { const cu = g(Vt + k + '.current'), mx = g(Vt + k + '.max'); if (cu == null) return ''; const f = mx ? cu / mx : 0; return arc({v: f, text: Math.round(f * 100), sub: '%', label: l, size: 108, segs: 24, warn: .4, crit: .2}); };
    const E = 'actor.environment.', row = (k, v) => `<div><span>${k}</span><b>${v}</b></div>`;
    return `<div class="rings">${ring('health', 'HEALTH')}${ring('oxygen', 'OXYGEN')}${ring('hunger', 'HUNGER')}${ring('thirst', 'THIRST')}</div>
      <div class="qinfo">${row('BODY TEMP', num(g(Vt + 'body_temperature.current'), 1) + ' °C')}${row('HEART RATE', num(g(Vt + 'heart_rate')) + ' bpm')}${row('GRAVITY', num(g(Vt + 'gravity'), 2) + ' G')}${row('PRESSURE', num(g(Vt + 'pressure'), 2) + ' atm')}
      ${g(E + 'external_temperature') != null ? row('EXTERNAL', num(g(E + 'external_temperature'), 1) + ' °C') : ''}${g(E + 'ambient_radiation_rate') != null ? row('RADIATION', num(g(E + 'ambient_radiation_rate'), 3)) : ''}
      ${g(E + 'breathable_atmosphere') != null ? row('BREATHABLE', g(E + 'breathable_atmosphere') ? '<span class="good">YES</span>' : '<span class="badc">NO</span>') : ''}</div>`;
  }

  /** Local situation: rotating compass rose + location hierarchy + route strip. */
  function locale(c) {
    const { g, esc, dur, dist } = c, L = 'actor.state.location.';
    const h = g(I + 'heading');
    const hier = []; for (let i = 0; g(L + `hierarchy[${i}].display_name`) != null; i++) hier.push(g(L + `hierarchy[${i}].display_name`));
    const jur = g(L + 'jurisdiction.display_name'), arm = g(L + 'armistice_zone');
    if (c.bar) {
      const A = 'actor.state.', seat = g(A + 'seat_name') || '', m = seat.match(/Seat_([A-Za-z]+)/);
      const chip = (k, v, tip) => v ? `<span class="lchip"${tip ? ` title="${esc(tip)}"` : ''}><i>${k}</i>${v}</span>` : '';
      const Qs = stripEnum(g(V + 'quantum_travel.state') || '', 'QUANTUM_TRAVEL_STATE_'), to = g(V + 'quantum_travel.destination.display_name');
      return `<div class="lbar">${chip('at', hier.length ? esc(hier.join(' › ')) : 'unknown')}${chip('law', jur ? esc(jur) : '')}${arm ? '<span class="bdg ok">ARMISTICE</span>' : arm === false ? '<span class="bdg warn">NO ARMISTICE</span>' : ''}${chip('you', esc(c.en(g(A + 'locomotion')).toLowerCase()))}${chip('role', seat ? esc(c.en(g(A + 'crew_role')).toLowerCase()) : '')}${chip('mode', g(A + 'operator_mode') ? esc(c.en(g(A + 'operator_mode')).toLowerCase()) : '')}${chip('seat', seat ? esc(m ? m[1].toLowerCase() : seat.replace(/_\d+$/, '')) : '', seat)}${to && /ALIGNING|TRAVELING|COOLDOWN/.test(Qs) ? chip('to', esc(to)) : ''}</div>`;
    }
    // compass rose: ring rotates so current heading is at the top
    const cx = 100, cy = 100, r = 74, rot = h == null ? 0 : -unwrap(h);
    let rose = `<g class="slide" style="transform-origin:${cx}px ${cy}px;transform:rotate(${rot.toFixed(1)}deg)">`;
    for (let d = 0; d < 360; d += 5) {
      const [x0, y0] = polar(cx, cy, r, d), [x1, y1] = polar(cx, cy, r + (d % 30 === 0 ? 10 : d % 10 === 0 ? 6 : 3), d);
      rose += `<path class="tick" d="M${x0.toFixed(1)} ${y0.toFixed(1)}L${x1.toFixed(1)} ${y1.toFixed(1)}"/>`;
    }
    for (const [d, t] of [[0, 'N'], [90, 'E'], [180, 'S'], [270, 'W']]) {
      const [x, y] = polar(cx, cy, r - 12, d);
      rose += `<text class="card-pt slide" x="${x.toFixed(1)}" y="${(y + 4).toFixed(1)}" style="transform-origin:${x.toFixed(1)}px ${y.toFixed(1)}px;transform:rotate(${(-rot).toFixed(1)}deg)">${t}</text>`;
    }
    rose += '</g>';
    const svg = `<svg class="rose" viewBox="0 0 200 200" width="150" height="150">
      <circle class="noshield" cx="${cx}" cy="${cy}" r="${r - 26}"/>${rose}
      <path class="caret" d="M100 8l7 14h-14z"/>
      <path class="hullshape ok" d="M100 82l10 24-10-5-10 5z" style="stroke-width:1.5"/>
      <text class="hdg" x="100" y="136">${h == null ? '—' : String(Math.round(h) % 360).padStart(3, '0') + '°'}</text>
      <text class="lbl" x="100" y="150" style="font-size:8px">HEADING</text></svg>`;
    const rings = hier.length ? `<div class="nest">${hier.map((n, i) => `<div style="margin-left:${i * 14}px" class="${i === hier.length - 1 ? 'here' : ''}"><i></i>${esc(n)}</div>`).join('')}</div>` : '<div class="empty">Location unknown</div>';
    const Q = V + 'quantum_travel.', qs = stripEnum(g(Q + 'state') || '', 'QUANTUM_TRAVEL_STATE_'), dest = g(Q + 'destination.display_name');
    const route = dest && /ALIGNING|TRAVELING|COOLDOWN/.test(qs)
      ? `<div class="route"><span>${esc(hier.length ? hier[hier.length - 1] : 'HERE')}</span><i class="${qs === 'TRAVELING' ? 'flow' : ''}"></i><b>${esc(dest)}</b>
         <small>${qs}${g(Q + 'eta_seconds') != null ? ' · ETA ' + dur(g(Q + 'eta_seconds')) : ''}${g(Q + 'remaining_distance_m') != null ? ' · ' + dist(g(Q + 'remaining_distance_m')) + ' left' : ''}</small></div>` : '';
    const badges = `<div class="badges">${jur ? `<span class="bdg cy">${esc(jur)}</span>` : ''}${arm ? '<span class="bdg ok">ARMISTICE</span>' : arm === false ? '<span class="bdg warn">NO ARMISTICE</span>' : ''}</div>`;
    const A = 'actor.state.', row = (k, v) => v ? `<div><span>${k}</span><b>${v}</b></div>` : '';
    const extra = `<div class="qinfo">${row('LOCOMOTION', esc(c.en(g(A + 'locomotion')).toLowerCase()))}${row('ROLE', g(A + 'seat_name') ? esc(c.en(g(A + 'crew_role')).toLowerCase()) : '')}${row('OPERATOR MODE', g(A + 'operator_mode') ? esc(c.en(g(A + 'operator_mode')).toLowerCase()) : '')}${row('SEAT', esc(g(A + 'seat_name') || ''))}</div>`;
    return `<div class="locale${h == null ? ' nohdg' : ''}">${h == null ? '' : `<div class="center">${svg}<div class="subline">heading reference unverified</div></div>`}
      <div>${rings}${badges}${extra}${route}</div></div>`;
  }


  /** On-foot operator panel: suit readout, vitals dials, ECG, environment hazard tiles. */
  function onfoot(c) {
    const { g, num, esc } = c, Vt = 'actor.vitals.', E = 'actor.environment.';
    if (!c.has(Vt)) return none('No player character data');
    const f = k => { const cu = g(Vt + k + '.current'), mx = g(Vt + k + '.max'); return cu == null || !mx ? null : clamp(cu / mx); };
    const hp = f('health'), ox = f('oxygen'), hu = f('hunger'), th = f('thirst');
    const dial = (v, label, name) => arc({v, text: v == null ? '—' : Math.round(v * 100), sub: '%', label, size: 150, segs: 28, warn: .4, crit: .2});
    const bpm = g(Vt + 'heart_rate'), dur = bpm ? (60 / bpm).toFixed(2) : 1;
    const ecg = `<svg class="ecg" viewBox="0 0 200 40" width="100%" height="40" preserveAspectRatio="none"><path class="ecgline" style="animation-duration:${dur}s" d="M0 22h30l5-3 5 3h10l4 4 5-20 5 30 4-14h12l6-4 6 4h25l5-3 5 3h30l5-3 5 3h14"/></svg>`;
    const grav = g(Vt + 'gravity'), pres = g(Vt + 'pressure'), tmp = g(E + 'external_temperature'), rad = g(E + 'ambient_radiation_rate'), br = g(E + 'breathable_atmosphere');
    let tiles2 = '';
    const tiles = [
      br != null && tile(br ? 'ok' : 'bad', svg('atmo'), 'ATMOSPHERE', br ? 'BREATHABLE' : 'NOT BREATHABLE'),
      pres != null && tile(pres < .3 ? 'bad' : pres > 3 ? 'warn' : 'cy', svg('atmo'), 'PRESSURE', num(pres, 2) + ' atm'),
      tmp != null && tile(tmp < -20 || tmp > 50 ? 'bad' : tmp < 0 || tmp > 38 ? 'warn' : 'cy', svg('thermo'), 'EXTERNAL', num(tmp, 1) + ' °C'),
      grav != null && tile(grav < .1 ? 'warn' : 'cy', svg('grav'), 'GRAVITY', grav < .1 ? 'ZERO-G' : num(grav, 2) + ' G'),
      rad != null && tile(rad > 0 ? 'warn' : 'cy', svg('rad'), 'RADIATION', rad > 0 ? num(rad, 3) : 'NONE'),
      g(Vt + 'body_temperature.current') != null && tile('cy', svg('thermo'), 'BODY', num(g(Vt + 'body_temperature.current'), 1) + ' °C'),
    ].filter(Boolean).join('');
    const SX_ = c.SESX || {eta: {}}, eh = SX_.eta.hu, et = SX_.eta.th, lab = (l, v, e) => `<span>${l}</span><span>${v == null ? '—' : Math.round(v * 100) + '%'}${e && v < .5 ? ` <small>~${SX_.mins(e.secs)} to critical</small>` : ''}</span>`;
    const safe = br === true && pres != null && pres >= .5 && pres <= 2 && tmp != null && tmp >= -10 && tmp <= 45 && !(rad > 0);
    const known = br != null && pres != null && tmp != null;
    if (known) tiles2 = tile(safe ? 'ok' : 'warn', icon('helmet'), 'HELMET', safe ? 'SAFE TO REMOVE' : 'KEEP ON');
    const cs = g('actor.state.crime_stat') || 0;
    return `<div class="foot">
      <div class="fl"><div class="hudname"><b class="pii">${esc(g('actor.state.player_name') || 'Operator')}</b><span>${esc(en(g('actor.state.locomotion')).toLowerCase())}</span></div>
        <div class="rings">${dial(hp, 'HEALTH')}${dial(ox, 'OXYGEN')}</div>
        <div class="barrow"><span>HEART RATE</span><span>${bpm == null ? '—' : Math.round(bpm) + ' bpm'}</span></div>${ecg}</div>
      <div class="fr">
        <div class="barrow">${lab('HUNGER', hu, eh)}</div>${bar({v: hu, warn: .4, crit: .2})}
        <div class="barrow">${lab('THIRST', th, et)}</div>${bar({v: th, warn: .4, crit: .2})}
        <div class="ros" style="grid-template-columns:1fr 1fr 1fr;margin-top:10px">
          <div class="ro"><span>UEC</span><b class="pii">${num(g('actor.state.uec_balance'))}</b></div>
          <div class="ro"><span>CRIMESTAT</span><b class="${cs ? 'badc' : 'good'}">${cs}</b></div>
          <div class="ro"><span>INTOX</span><b>${g(Vt + 'intoxication_level') ?? '—'}</b></div></div>
      </div></div>
      <div class="tiles">${tiles2}${tiles}</div>`;
  }

  
  // ------------------------------------------------------------------ shared icon library (48x48, stroked)
  const ICONS = {
    shield: '<path d="M24 5 8 11v12c0 10 7 17 16 21 9-4 16-11 16-21V11z"/>',
    bolt: '<path d="M27 4 10 27h12l-3 17 19-25H26z"/>',
    snow: '<path d="M24 4v40M7 14l34 20M7 34 41 14M18 8l6 5 6-5M18 40l6-5 6 5"/>',
    qd: '<circle cx="24" cy="24" r="6"/><path d="M24 6a18 18 0 0 1 18 18M24 42A18 18 0 0 1 6 24M24 14a10 10 0 0 1 10 10"/>',
    radar: '<circle cx="24" cy="24" r="18"/><circle cx="24" cy="24" r="9"/><path d="M24 24 38 12"/>',
    cannon: '<path d="M4 20h26v8H4zM30 22h12v4H30M42 18v12M8 20v-4h10v4M8 28v4h10v-4"/>',
    repeater: '<path d="M4 15h24v4H4zM4 22h24v4H4zM4 29h24v4H4zM28 17h10M28 24h14M28 31h10"/>',
    gatling: '<circle cx="18" cy="24" r="12"/><circle cx="18" cy="24" r="2"/><circle cx="18" cy="15" r="2"/><circle cx="26" cy="20" r="2"/><circle cx="26" cy="28" r="2"/><circle cx="18" cy="33" r="2"/><circle cx="10" cy="28" r="2"/><circle cx="10" cy="20" r="2"/><path d="M30 22h14v4H30"/>',
    scatter: '<path d="M4 20h18v8H4zM22 24 44 10M22 24h22M22 24l22 14"/>',
    missile: '<path d="M6 24h26l8-5v10l-8-5M12 18l-4-6M12 30l-4 6M32 24h-8"/>',
    decoy: '<circle cx="24" cy="24" r="5"/><path d="M24 6v8M24 34v8M6 24h8M34 24h8M11 11l6 6M31 31l6 6M37 11l-6 6M17 31l-6 6"/>',
    noise: '<path d="M4 24h6l3-10 5 20 5-28 5 24 4-12h12"/>',
    torso: '<path d="M16 6 6 12l4 8 6-3v25h16V17l6 3 4-8-10-6c-1 4-4 6-8 6s-7-2-8-6z"/>',
    helmet: '<path d="M8 30a16 16 0 0 1 32 0v8H8zM8 32h32M17 32v-8h14v8"/>',
    arms: '<path d="M12 42V24l-4-8 5-2 3 7V8h4v14V6h4v16V8h4v16l4-6 3 2-5 16v10z"/>',
    legs: '<path d="M13 5h22l2 38H27l-3-22-3 22H11z"/>',
    pack: '<path d="M14 15a10 10 0 0 1 20 0v27H14zM14 27h20M20 35h8"/>',
    pistol: '<path d="M4 15h31v8H21l-2 11h-8l2-11H4zM35 17h9"/>',
    scope: '<path d="M4 24h40M10 17h9v14h-9zM29 17h9v14h-9z"/>',
    ammo: '<path d="M15 6h18v36H15zM15 14h18M15 22h18"/>',
    food: '<path d="M10 24h28l-3 15H13zM8 24h32M15 24c0-9 18-9 18 0"/>',
    drink: '<path d="M13 7h22l-3 35H16zM15 20h18"/>',
    medic: '<path d="M19 6h10v13h13v10H29v13H19V29H6V19h13z"/>',
    box: '<path d="M5 14l19-8 19 8v22l-19 8-19-8zM5 14l19 8 19-8M24 22v22"/>',
    wrench: '<path d="M31 6a10 10 0 0 0-9 14L6 36l6 6 16-16a10 10 0 0 0 14-9l-7 6-6-2-2-6z"/>',
    bulb: '<path d="M24 5a12 12 0 0 0-6 22v7h12v-7a12 12 0 0 0-6-22zM19 40h10M21 44h6"/>',
    person: '<circle cx="24" cy="14" r="7"/><path d="M10 43c0-10 6-15 14-15s14 5 14 15z"/>',
    smile: '<circle cx="24" cy="24" r="18"/><path d="M16 29c2 5 14 5 16 0M17 18v2M31 18v2"/>',
    vr: '<path d="M5 16h38v16H31l-3-5h-8l-3 5H5z"/>',
    seat: '<path d="M14 5h12l2 23h12v8H14zM14 36v8M36 36v8"/>',
    dock: '<circle cx="24" cy="10" r="4"/><path d="M24 14v29M12 28c0 8 6 12 12 12s12-4 12-12M16 22h16"/>',
    ship: '<path d="M24 4l8 20 10 8v6l-12-4-6 10-6-10-12 4v-6l10-8z"/>',
    pick: '<path d="M9 14c9-9 21-9 30 0M24 10v35"/>',
    plane: '<path d="M43 5 5 20l15 6 6 15z"/>',
    comms: '<path d="M5 9h38v23H20l-10 8v-8H5z"/>',
    crosshair: '<circle cx="24" cy="24" r="14"/><path d="M24 4v12M24 32v12M4 24h12M32 24h12"/>',
    magnify: '<circle cx="20" cy="20" r="12"/><path d="M29 29l14 14"/>',
    salvage: '<path d="M7 37l13-13 6 6-13 13zM22 20l8-8 8 8-8 8z"/>',
    gear: '<circle cx="24" cy="24" r="6"/><path d="M24 4v7M24 37v7M4 24h7M37 24h7M10 10l5 5M33 33l5 5M38 10l-5 5M15 33l-5 5"/>',
    rack: '<path d="M6 12h36v24H6zM6 24h36M16 12v24M26 12v24M36 12v24"/>',
    info: '<circle cx="24" cy="24" r="18"/><path d="M24 22v13M24 14v2"/>',
    key: '<circle cx="15" cy="24" r="9"/><path d="M24 24h19M36 24v8M42 24v6"/>',
    lock: '<path d="M10 22h28v20H10zM16 22v-6a8 8 0 0 1 16 0v6"/>',
    link: '<path d="M20 28a8 8 0 0 0 11 0l8-8a8 8 0 0 0-11-11l-3 3M28 20a8 8 0 0 0-11 0l-8 8a8 8 0 0 0 11 11l3-3"/>',
    list: '<path d="M16 12h26M16 24h26M16 36h26M6 12h4M6 24h4M6 36h4"/>',
    flag: '<path d="M10 44V6M10 8h26l-5 8 5 8H10"/>',
    clock: '<circle cx="24" cy="24" r="18"/><path d="M24 12v13l8 5"/>',
    star: '<path d="M24 5l6 13 14 2-10 10 3 14-13-7-13 7 3-14L4 20l14-2z"/>',
    pin: '<path d="M24 44S10 30 10 20a14 14 0 0 1 28 0c0 10-14 24-14 24z"/><circle cx="24" cy="20" r="5"/>',
    cash: '<path d="M5 12h38v24H5z"/><circle cx="24" cy="24" r="6"/><path d="M11 18v0M37 30v0"/>',
    heart: '<path d="M24 41S6 30 6 17a9 9 0 0 1 18-2 9 9 0 0 1 18 2c0 13-18 24-18 24z"/>',
    flame: '<path d="M24 4c2 9 11 12 11 23a11 11 0 0 1-22 0c0-6 4-9 4-15 4 2 6 6 6 8 2-4 1-10 1-16z"/>',
    lungs: '<path d="M22 6v16c0 8-4 16-10 16-4 0-6-3-6-8 0-8 6-20 12-24zM26 6v16c0 8 4 16 10 16 4 0 6-3 6-8 0-8-6-20-12-24z"/>'
  };
  const icon = (n, cls = '') => `<svg class="ico ${cls}" viewBox="0 0 48 48">${ICONS[n] || ICONS.box}</svg>`;

  // ------------------------------------------------------------------ component card
  const CSTATS = {
    Shield: [['Shield HP', 'hp', v => compact(v)], ['Regen /s', 'regen', v => compact(v)], ['Down delay', 'delay', v => v.toFixed(1) + ' s', 1], ['Dmg delay', 'dmg_delay', v => v.toFixed(1) + ' s', 1]],
    PowerPlant: [['Power output', 'segs', v => v + ' seg']],
    Cooler: [['Cooling', 'segs', v => v + ' seg']],
    QuantumDrive: [['Speed', 'speed', v => v.toFixed(1) + ' Mm/s'], ['Spool-up', 'spool', v => v.toFixed(1) + ' s', 1], ['Cooldown', 'cooldown', v => v.toFixed(1) + ' s', 1], ['Fuel use', 'fuel_gm', v => (v * 1000).toFixed(3) + '/Tm', 1]],
    Radar: [['Aim assist range', 'aim', v => Math.round(v).toLocaleString('en-US') + ' m'], ['Health', 'hp', v => compact(v)], ['Distortion tol.', 'dist', v => compact(v)], ['Least power', 'pmin', v => +v.toFixed(1) + ' seg', 1], ['EM at least power', 'em_min', v => compact(v), 1],
      ['IR', 'ir', v => v.toFixed(2)], ['EM', 'em', v => v.toFixed(2)], ['Cross-sec.', 'cs', v => v.toFixed(2)], ['Cooldown', 'cooldown', v => v.toFixed(1) + ' s', 1]]
  };
  const KICON = {
    Shield: '<path d="M12 2 4 5v6c0 5 3.4 8.6 8 11 4.6-2.4 8-6 8-11V5z"/>', PowerPlant: '<path d="M13 2 5 13h6l-1 9 9-12h-6z"/>',
    Cooler: '<path d="M12 2v20M3.3 7l17.4 10M3.3 17 20.7 7M9 4l3 2 3-2M9 20l3-2 3 2"/>', QuantumDrive: '<circle cx="12" cy="12" r="3"/><path d="M12 3a9 9 0 0 1 9 9M12 21a9 9 0 0 1-9-9M12 7a5 5 0 0 1 5 5"/>',
    Radar: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4.5"/><path d="M12 12 19 7"/>'
  };
  function gradePips(g) {
    const n = {A: 4, B: 3, C: 2, D: 1}[g] || 0;
    return `<span class="gpips" title="Grade ${esc2(g || '?')}">${[1, 2, 3, 4].map(i => `<i class="${i <= n ? 'on' : ''}"></i>`).join('')}<b>${esc2(g || '?')}</b></span>`;
  }
  const esc2 = x => String(x ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  /** Component readout: header, grade pips, one segmented bar per stat scaled against same-size peers (white tick = the stock part). */
  function component(it, peers = [], stock = null) {
    if (!it) return '';
    const kind = it.kind, defs = CSTATS[kind] || [];
    const range = k => { const vs = peers.map(p => p.s && p.s[k]).filter(v => v != null); return vs.length ? [Math.min(...vs), Math.max(...vs)] : null; };
    const norm = (v, k, inv) => { const r = range(k); if (v == null || !r) return null; if (r[1] === r[0]) return 1; const n = (v - r[0]) / (r[1] - r[0]); return inv ? 1 - n : n; };
    const cells = defs.map(([label, k, fmt, inv]) => {
      const v = it.s && it.s[k]; if (v == null) return '';
      const n = norm(v, k, inv), sv = stock && stock.s ? norm(stock.s[k], k, inv) : null;
      return `<div class="cst"><small>${label}</small><b>${fmt(v)}</b>${bar({v: n, segs: 16, h: 8, warn: .5, crit: .2, peak: sv})}</div>`;
    }).join('');
    const extra = [['Power draw', it.power != null ? it.power + ' seg' : null, it.power, 'power', 1], ['Mass', it.mass ? Math.round(it.mass) + ' kg' : null, it.mass, 'mass', 1]]
      .filter(r => r[1]).map(([l, t, v, k, inv]) => { const vs = peers.map(p => p[k]).filter(x => x != null), lo = Math.min(...vs), hi = Math.max(...vs); const n = hi === lo ? 1 : 1 - (v - lo) / (hi - lo); return `<div class="cst"><small>${l}</small><b>${t}</b>${bar({v: n, segs: 16, h: 8, warn: .5, crit: .2})}</div>`; }).join('');
    const sig = [it.em != null && it.em ? ['EM signature', compact(it.em)] : null, it.ir ? ['IR signature', compact(it.ir)] : null, it.maker ? ['Maker', esc2(it.maker)] : null,
      it.price ? ['Lowest price', compact(it.price) + ' aUEC'] : null, it.sold_at && it.sold_at.length ? ['Sold at', esc2(it.sold_at.join(', '))] : null].filter(Boolean);
    return `<div class="ccard"><div class="chead"><svg viewBox="0 0 24 24" width="30" height="30" class="cico">${KICON[kind] || ''}</svg>
      <div><b>${esc2(it.name)}</b><small>S${it.size} ${esc2(kind.replace(/([a-z])([A-Z])/g, '$1 $2'))}</small></div>
      <span class="cls c-${esc2((it.class || 'x').toLowerCase())}">${esc2(it.class || '?')}</span>${gradePips(it.grade)}</div>
      <div class="cgrid">${cells}${extra}</div>
      <div class="cmeta">${sig.map(([k, v]) => `<span>${k}</span><b>${v}</b>`).join('')}</div>
      ${peers.length > 1 ? `<div class="cnote">bars compare against ${peers.length} size-${it.size} ${esc2(kind.replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase())}s${stock ? '; white tick = fitted part' : ''}</div>` : ''}</div>`;
  }


  // ------------------------------------------------------------------ armour (stock figures from the wiki; telemetry only reports hull health)
  const DMGT = [['physical', 'Physical', 'ammo'], ['energy', 'Energy', 'bolt'], ['distortion', 'Distortion', 'noise'], ['thermal', 'Thermal', 'flame']];
  /** One tile per damage type: how much gets through the armour (lower is better) and how much the shield blocks at best. */
  /** part: undefined = everything, 'armor' = armour only, 'sig' = one tile per signature */
  function armorTiles(ar, part) {
    if (!ar) return '';
    const tl = DMGT.map(([k, label, ic]) => {
      const t = ar.takes && ar.takes[k], sb = ar.shield_blocks && ar.shield_blocks[k];
      if (t == null) return '';
      const pct = Math.round((1 - t) * 100), tone = t < .95 ? 'ok' : t > 1.05 ? 'warn' : 'cy';
      return `<div class="tile ${tone} pt" title="${label}: armour lets ${Math.round(t * 100)}% through${sb ? '; shield absorbs up to ' + Math.round(sb[1] * 100) + '%' : ''}">${icon(ic)}<b>${pct === 0 ? '0%' : (pct > 0 ? '−' : '+') + Math.abs(pct) + '%'}</b><small>${label}</small>${sb && sb[1] ? `<em class="dl">shield ${Math.round(sb[1] * 100)}%</em>` : ''}</div>`;
    }).join('');
    const sg = ar.signal || {}, sig = [['ir', 'IR'], ['em', 'EM'], ['cs', 'Cross-sec.']].filter(([k]) => sg[k] != null)
      .map(([k, l]) => `<span class="${sg[k] < .95 ? 'good' : sg[k] > 1.05 ? 'warnc' : ''}"><i>${l}</i> ×${(+sg[k]).toFixed(2)}</span>`).join('');
    if (part === 'sig') return [['ir', 'IR'], ['em', 'EM'], ['cs', 'cross-sec.']].filter(([k]) => sg[k] != null).map(([k, l]) => `<div class="tile ${sg[k] < .95 ? 'ok' : sg[k] > 1.05 ? 'warn' : 'cy'} pt" title="How visible the armour makes the ship on radar (${l}). Below 1 is stealthier.">${icon('radar')}<b>×${(+sg[k]).toFixed(2)}</b><small>${l}</small></div>`).join('');
    if (part === 'armor') {
      const one = (k, l) => ar.deflect && ar.deflect[k] ? `<div class="tile cy pt" title="A shot has to do more than this much ${l} damage on its own to get through full-health armour.">${icon('cannon')}<b>${ar.deflect[k]}</b><small>defl. ${l}</small></div>` : '';
      return `<div class="tiles small armor"><div class="tile cy pt">${icon('shield')}<b>${compact(ar.armor_hp)}</b><small>armour hp</small></div><div class="tile cy pt">${icon('ship')}<b>${compact(ar.hull_hp)}</b><small>hull hp</small></div>${one('physical', 'phys.')}${one('energy', 'energy')}${tl}</div>`;
    }
    const df = ar.deflect && Object.keys(ar.deflect).length ? `<div class="tile cy pt" title="Per-shot deflection rating from the wiki. The closest figure to alpha resistance; its exact in-game effect is not documented in the data.">${icon('cannon')}<b>${Object.values(ar.deflect).join(' / ')}</b><small>alpha deflect ${Object.keys(ar.deflect).map(k => k.slice(0, 4)).join(' / ')}</small></div>` : '';
    return `<div class="tiles small armor"><div class="tile cy pt">${icon('shield')}<b>${compact(ar.armor_hp)}</b><small>armour hp</small></div><div class="tile cy pt">${icon('ship')}<b>${compact(ar.hull_hp)}</b><small>hull hp</small></div>${df}${tl}${sig ? `<div class="tile cy pt sigs" title="How visible the armour makes the ship on radar. Below 1 is stealthier.">${icon('radar')}<b>${sig}</b><small>signatures</small></div>` : ''}</div>`;
  }

  // ------------------------------------------------------------------ compare two parts (a = the one being considered, b = what it is measured against)
  const WSTATS = [['Burst DPS', 'dps', v => compact(v)], ['Sustained (60 s)', 'sustained', v => compact(v)], ['Alpha / shot', 'alpha', v => v.toFixed(1)], ['Fire rate', 'rpm', v => compact(v) + ' rpm'],
    ['Range', 'range', v => compact(v) + ' m'], ['Projectile speed', 'speed', v => compact(v) + ' m/s'], ['Ammo capacity', 'ammo', v => compact(v)]];
  function compare(a, b, o = {}) {
    if (!a || !b) return '';
    const comp = !!CSTATS[a.kind] && a.kind === b.kind;
    const defs = (comp ? CSTATS[a.kind].map(([l, k, f, inv]) => [l, it => it.s && it.s[k], f, inv]) : WSTATS.map(([l, k, f]) => [l, it => it[k], f]))
      .concat(comp ? [['Power draw', it => it.power, v => v + ' seg', 1], ['Mass', it => it.mass || null, v => Math.round(v) + ' kg', 1]] : [])
      .concat([['Price', it => it.price, v => compact(v) + ' aUEC', 1]]);
    let better = 0, worse = 0;
    const rows = defs.map(([label, get, fmt, inv]) => {
      const x = get(a), y = get(b); if (x == null && y == null) return '';
      if (x == null || y == null) return `<div class="cmprow"><small>${label}</small><div class="cmpb"><span>${x == null ? '—' : fmt(x)}</span></div><div class="cmpb"><span>${y == null ? '—' : fmt(y)}</span></div><em class="same">n/a</em></div>`;
      const hi = Math.max(x || 0, y || 0) || 1, d = (x || 0) - (y || 0), pct = y ? d / y * 100 : null, good = inv ? d < 0 : d > 0, same = Math.abs(d) < 1e-9 || (pct != null && Math.abs(pct) < .05);
      if (!same) good ? better++ : worse++;
      const cls = same ? 'same' : good ? 'good' : 'badc', tone = same ? 'cy' : good ? 'ok' : 'bad';
      return `<div class="cmprow"><small>${label}</small>
        <div class="cmpb"><span>${x == null ? '—' : fmt(x)}</span>${bar({v: x == null ? 0 : x / hi, segs: 20, h: 7, force: tone})}</div>
        <div class="cmpb"><span>${y == null ? '—' : fmt(y)}</span>${bar({v: y == null ? 0 : y / hi, segs: 20, h: 7, force: 'cy'})}</div>
        <em class="${cls}">${same ? '=' : (d > 0 ? '+' : '−') + (pct != null ? Math.abs(pct).toFixed(Math.abs(pct) < 10 ? 1 : 0) + '%' : fmt(Math.abs(d)))}</em></div>`;
    }).join('');
    const head = (it, tag, pickHtml) => `<div class="cmph"><small>${tag}</small>${pickHtml || `<b>${esc2(it.name)}</b>`}<span>S${it.size} · ${it.class ? esc2(it.class) + ' · ' : ''}${it.grade ? 'Grade ' + esc2(it.grade) : esc2(it.maker || '')}</span></div>`;
    return `<div class="cmp"><div class="cmphead"><div class="cmpl"></div>${head(a, o.aTag || 'CONSIDERING', o.aPick)}${head(b, o.bTag || 'EQUIPPED', o.bPick)}<div></div></div>${rows}
      <div class="cmpsum">${icon(o.icon || 'gear')}<b class="good">${better} better</b> · <b class="badc">${worse} worse</b>${o.note ? ' · ' + esc2(o.note) : ''}</div></div>`;
  }
  return {icon, ICONS, component, compare, armorTiles, onfoot, locale, arc, bar, compass, shieldShip, svg, tile, ship, power, shields, quantum, vitals};
})();
