/* Analiz365 — maç sahnesi. Kütüphanesiz, tek tuval üstünde üç boyutlu canlandırma.
   Arena.match({...})  : maçı ajanların olasılıklarına göre 90 dakika oynatır
   Arena.many({...})   : 1.000 maçı (ya da kuponu) aynı anda oynatır
   Arena.color(id,url) : takımın amblemindeki baskın renk
   Sonuçlar rastgele çekilir; dağılımı sitedeki olasılıklarla aynıdır. Gerçek maçın sonucunu bilmez. */
(function () {
  'use strict';
  const R = Math.random, TAU = Math.PI * 2, clamp = (v, a, b) => Math.max(a, Math.min(b, v)), lerp = (a, b, k) => a + (b - a) * k;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

  // ---------- takim renkleri ----------
  let store = {}; try { store = JSON.parse(localStorage.getItem('tcol') || '{}'); } catch (e) { }
  const mem = {};
  const hsl = (h, s, l) => { const f = n => { const k = (n + h / 30) % 12, a = s * Math.min(l, 1 - l); return Math.round(255 * (l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1)))); }; return '#' + [f(0), f(8), f(4)].map(x => x.toString(16).padStart(2, '0')).join(''); };
  const toHsl = (r, g, b) => { r /= 255; g /= 255; b /= 255; const M = Math.max(r, g, b), m = Math.min(r, g, b), d = M - m, l = (M + m) / 2; if (!d) return [0, 0, l];
    const h = M === r ? ((g - b) / d + 6) % 6 : M === g ? (b - r) / d + 2 : (r - g) / d + 4; return [h * 60, d / (1 - Math.abs(2 * l - 1)), l]; };
  const rgb = c => [1, 3, 5].map(i => parseInt(c.substr(i, 2), 16));
  const guess = id => { let h = 7; for (const c of String(id)) h = (h * 31 + c.charCodeAt(0)) % 3600; return hsl(h / 10, .62, .52); };
  function color(id, url) {
    if (store[id]) return Promise.resolve(store[id]);
    if (mem[id]) return mem[id];
    if (!url || !/espncdn\.com/.test(url)) return mem[id] = Promise.resolve(guess(id));       // digerleri piksel okumaya izin vermiyor
    return mem[id] = new Promise(res => {
      const im = new Image(); im.crossOrigin = 'anonymous';
      const end = c => { if (c) { store[id] = c; try { localStorage.setItem('tcol', JSON.stringify(store)); } catch (e) { } } res(c || guess(id)); };
      im.onerror = () => end(null); setTimeout(() => res(guess(id)), 5000);
      im.onload = () => { try {
        const n = 40, c = document.createElement('canvas'); c.width = c.height = n; const g = c.getContext('2d', { willReadFrequently: true }); g.drawImage(im, 0, 0, n, n);
        const d = g.getImageData(0, 0, n, n).data, B = {};
        for (let i = 0; i < d.length; i += 4) { if (d[i + 3] < 200) continue; const [h, s, l] = toHsl(d[i], d[i + 1], d[i + 2]); if (s < .28 || l < .13 || l > .88) continue;
          const k = Math.round(h / 24) % 15, b = B[k] = B[k] || { w: 0, x: 0, y: 0, s: 0, l: 0 }, w = s; b.w += w; b.x += Math.cos(h * Math.PI / 180) * w; b.y += Math.sin(h * Math.PI / 180) * w; b.s += s * w; b.l += l * w; }
        const b = Object.values(B).sort((a, z) => z.w - a.w)[0];
        if (!b || b.w < 14) return end('#c9d2e6');                                               // siyah beyaz amblem
        end(hsl((Math.atan2(b.y, b.x) * 180 / Math.PI + 360) % 360, clamp(b.s / b.w, .55, .95), clamp(b.l / b.w, .42, .6)));
      } catch (e) { end(null); } };
      im.src = url + (url.includes('?') ? '&' : '?') + 'c=1';                                     // CORS'suz onbellek kopyasiyla karismasin
    });
  }
  const far = (a, b) => { const x = rgb(a), y = rgb(b); return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]); };

  // ---------- olasilik: once sonuc (1/X/2), sonra o sonuca uyan skor ----------
  const pois = l => { let k = 0, p = R(); const e = Math.exp(-l); while (p > e) { k++; p *= R(); } return k; };
  function grid(p) {                                    // skor tablosu: Poisson, sonra sitedeki yuzdelere tek tek oturtulur
    if (p._c) return p._c;
    const f = l => { const L = [Math.exp(-l)]; for (let i = 1; i < 9; i++) L.push(L[i - 1] * l / i); return L; }, H = f(p.lh), A = f(p.la), G = [];
    for (let i = 0; i < 9; i++) for (let j = 0; j < 9; j++) G.push({ h: i, a: j, v: H[i] * A[j] });
    const C = [[x => x.h > x.a, p.p1], [x => x.h === x.a, p.px], [x => x.h < x.a, p.p2]];
    [[1.5, p.o15], [2.5, p.o25], [3.5, p.o35]].forEach(([l, q]) => { if (q > 0 && q < 1) C.push([x => x.h + x.a > l, q], [x => x.h + x.a < l, 1 - q]); });
    if (p.btts > 0 && p.btts < 1) C.push([x => x.h && x.a, p.btts], [x => !(x.h && x.a), 1 - p.btts]);
    for (let n = 0; n < 60; n++) C.forEach(([t, q]) => { const s = G.reduce((a, x) => a + (t(x) ? x.v : 0), 0); if (s > 0) G.forEach(x => { if (t(x)) x.v *= q / s; }); });
    let c = 0; G.forEach(x => { c += x.v; x.c = c; }); G.sum = c;
    Object.defineProperty(p, '_c', { value: G }); return G;
  }
  function sample(p) { const G = grid(p), r = R() * G.sum, x = G.find(y => y.c >= r) || G[0]; return [x.h, x.a, x.h > x.a ? 0 : x.h === x.a ? 1 : 2]; }

  // ---------- ses (varsayilan kapali, tarayicida uretilir) ----------
  let AC = null, crowd = null, snd = false; try { snd = localStorage.getItem('arsnd') === '1'; } catch (e) { }
  function audio() {
    if (!snd) return;
    try {
      if (!AC) { AC = new (window.AudioContext || window.webkitAudioContext)();
        const b = AC.createBuffer(1, AC.sampleRate * 3, AC.sampleRate), d = b.getChannelData(0); let v = 0; for (let i = 0; i < d.length; i++) { v = v * .97 + (R() * 2 - 1) * .1; d[i] = v; }
        const s = AC.createBufferSource(); s.buffer = b; s.loop = true; const f = AC.createBiquadFilter(); f.type = 'bandpass'; f.frequency.value = 620; f.Q.value = .5; crowd = AC.createGain(); crowd.gain.value = 0; s.connect(f).connect(crowd).connect(AC.destination); s.start(); }
      AC.resume();
    } catch (e) { AC = null; }
  }
  const vol = (v, t) => { if (AC && crowd) crowd.gain.setTargetAtTime(snd ? v : 0, AC.currentTime, t || .4); };
  function whistle(n) { if (!snd || !AC) return; for (let i = 0; i < n; i++) { const o = AC.createOscillator(), g = AC.createGain(), t = AC.currentTime + i * .35; o.frequency.value = 2750; g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(.05, t + .03); g.gain.linearRampToValueAtTime(0, t + .26); o.connect(g).connect(AC.destination); o.start(t); o.stop(t + .3); } }

  // ---------- pencere ----------
  let el = null, raf = 0, S = null, pushed = false, prev = null;
  const q = s => el.querySelector(s);
  function shell(o) {
    if (el) stop(); else {
      prev = document.activeElement; el = document.createElement('div'); el.className = 'arena'; el.setAttribute('role', 'dialog'); el.setAttribute('aria-modal', 'true'); document.body.appendChild(el); document.body.classList.add('arenaopen');
      if (!pushed) { history.pushState({ arena: 1 }, ''); pushed = true; }
    }
    const T = o.t, side = (x, c) => `<span class="ar-t ${c}">${x.logo || ''}<b>${esc(x.name)}</b></span>`;
    el.setAttribute('aria-label', o.title || T('ar_play'));
    el.innerHTML = `<canvas aria-hidden="true"></canvas>
      <div class="ar-top">${o.h ? side(o.h, 'h') + `<span class="ar-sc"><b class="num">0 – 0</b><small class="num"></small></span>` + side(o.a, 'a') : `<span class="ar-ttl">${esc(o.title)}</span>`}</div>
      <button type="button" class="ar-x" data-ar="close" aria-label="${esc(T('ar_close'))}">×</button><button type="button" class="ar-s" data-ar="snd" aria-pressed="${snd}" aria-label="${esc(T('ar_snd'))}"></button>
      <div class="ar-goal" aria-hidden="true"></div>
      <div class="ar-btm"><p class="ar-say" aria-live="polite"></p><div class="ar-res"></div><div class="ar-act"></div><p class="ar-note">${esc(T('ar_note'))}</p></div>`;
    icon(); q('.ar-x').focus({ preventScroll: true });
    S = { o, cv: q('canvas') }; S.g = S.cv.getContext('2d'); size();
  }
  const icon = () => { const b = q('.ar-s'); b.setAttribute('aria-pressed', snd); b.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4 10v4h4l5 4V6l-5 4z"/>${snd ? '<path d="M16.500 9a4 4 0 0 1 0 6 M19 6.500a8 8 0 0 1 0 11"/>' : '<path d="M17 10l4 4 M21 10l-4 4"/>'}</svg>`; };
  function size() { if (!S) return; const d = Math.min(window.devicePixelRatio || 1, 2); S.W = el.clientWidth; S.H = el.clientHeight; S.cv.width = S.W * d; S.cv.height = S.H * d; S.g.setTransform(d, 0, 0, d, 0, 0); S.tall = S.W < S.H * 1.05; if (S.layout) S.layout(); }
  function stop() { cancelAnimationFrame(raf); vol(0, .1); }
  function kill() { if (!el) return; stop(); el.remove(); el = null; S = null; document.body.classList.remove('arenaopen'); if (prev && prev.isConnected) prev.focus({ preventScroll: true }); }
  function close() { if (pushed) history.back(); else kill(); }
  window.addEventListener('popstate', () => { if (pushed) { pushed = false; kill(); } });
  window.addEventListener('resize', size);
  document.addEventListener('keydown', e => { if (!el) return; if (e.key === 'Escape') { e.preventDefault(); close(); }
    if (e.key === 'Tab') { const b = [...el.querySelectorAll('button')], i = b.indexOf(document.activeElement); e.preventDefault(); b[(i + (e.shiftKey ? -1 : 1) + b.length) % b.length].focus(); } });
  document.addEventListener('click', e => { const b = e.target.closest('[data-ar]'); if (!b || !el) return; const a = b.dataset.ar, o = S.o;
    if (a === 'close') return close();
    if (a === 'snd') { snd = !snd; try { localStorage.setItem('arsnd', snd ? '1' : '0'); } catch (x) { } icon(); audio(); return vol(S.play ? .5 : 0, .2); }
    if (a === 'again') return match(o); if (a === 'many') return many(o); if (a === 'skip' && S.skip) S.skip(); });
  const acts = L => { q('.ar-act').innerHTML = L.map(([a, l, p]) => `<button type="button" class="btn${p ? '' : ' ghost'}" data-ar="${a}">${esc(l)}</button>`).join(''); };

  // ---------- mac ----------
  const BASE = [[-49, 0], [-34, -22], [-37, -8], [-37, 8], [-34, 22], [-18, -14], [-22, 0], [-18, 14], [2, -21], [6, 0], [2, 21]];
  function match(o) {
    shell(o); const T = o.t, g = S.g; let c1 = o.h.color || '#34e5a8', c2 = o.a.color || '#5b9dff'; if (far(c1, c2) < 110) c2 = far(c1, '#f4f6fb') > 150 ? '#f4f6fb' : '#ffc95c';
    el.style.setProperty('--c1', c1); el.style.setProperty('--c2', c2); S.play = 1;
    const fin = sample(o.p), ev = [], name = s => { const L = (s ? o.a : o.h).players || []; let w = L.reduce((x, p) => x + p.w, 0) * R(); for (const p of L) { w -= p.w; if (w <= 0) return p.n; } return ''; };
    [0, 1].forEach(s => { for (let i = 0; i < fin[s]; i++) ev.push({ m: 3 + R() * 85, s, goal: 1, n: name(s) }); for (let i = 0, n = 1 + pois((s ? o.p.la : o.p.lh) * .9); i < Math.min(n, 4); i++) ev.push({ m: 3 + R() * 84, s, goal: 0, wide: R() < .45, n: name(s) }); });
    ev.sort((a, b) => a.m - b.m); for (let i = 1; i < ev.length; i++) ev[i].m = Math.max(ev[i].m, ev[i - 1].m + 3.2);
    const over = ev.length ? ev[ev.length - 1].m - 89.500 : 0; if (over > 0) ev.forEach(e => { e.m = Math.max(1, e.m - over); });
    const P = []; [0, 1].forEach(t => BASE.forEach((b, i) => { const d = t ? -1 : 1; P.push({ t, i, d, x: b[0] * d, y: b[1] * d, r: R() * TAU, sp: 0, run: null }); }));
    const ball = { x: 0, y: 0, z: 0, an: null, tr: [] }, sc = [0, 0], conf = []; let owner = P[9], tmr = .8, clk = 0, ne = 0, ph = 'play', pt = 0, last = 0, t = 0, half = false, ended = false, cheer = 0, foc = { x: 0, y: 0 };
    const cam = { x: 0, y: -70, z: 40, tx: 0, ty: 0, tz: 0 };
    const say = x => { q('.ar-say').textContent = x; }, F = (k, v) => T(k).replace(/\{(\w)\}/g, (_, z) => v[z]);
    const score = () => { q('.ar-sc b').textContent = sc[0] + ' – ' + sc[1]; };
    const kick = (x, y, z, dur, arc, cb) => { ball.an = { fx: ball.x, fy: ball.y, fz: ball.z, x, y, z, dur, arc, k: 0, cb }; owner = null; };
    const passTo = (p, cb) => { const d = Math.hypot(p.x - ball.x, p.y - ball.y); p.run = p.run || { x: p.x + p.d * 3, y: p.y }; kick(p.run.x, p.run.y, 0, clamp(d / 34, .28, .95), d > 24 ? 5 : .4, () => { owner = p; p.run = null; if (cb) cb(); }); };
    const near = (side, f) => P.filter(p => p.t === side && p.i && (!f || f(p))).sort((a, b) => Math.hypot(a.x - ball.x, a.y - ball.y) - Math.hypot(b.x - ball.x, b.y - ball.y))[0];
    function attack(e) {
      ph = 'attack'; const d = e.s ? -1 : 1, st = P[(e.s ? 11 : 0) + 8 + Math.floor(R() * 3)], wing = P[(e.s ? 11 : 0) + 5 + Math.floor(R() * 3)];
      st.run = { x: d * (34 + R() * 7), y: (R() - .5) * 15 }; wing.run = { x: d * (20 + R() * 8), y: (R() < .5 ? -1 : 1) * (12 + R() * 10) };
      say(F('ar_att', { t: (e.s ? o.a : o.h).name }));
      const shot = () => { const gy = (R() < .5 ? -1 : 1) * (e.goal ? 1.6 + R() * 1.5 : e.wide ? 5 + R() * 3 : .5 + R() * 2), gz = .3 + R() * 1.7, k = P[e.s ? 0 : 11]; k.dive = { y: e.goal ? -gy * .6 : gy, t: 1.1 }; vol(.9, .15);
        kick(d * (e.goal ? 54 : e.wide ? 58 : 50.500), gy, e.wide ? 2.6 : gz, .42, .6, () => { if (e.goal) return goal(e, d); say(F(e.wide ? 'ar_wide' : 'ar_save', { n: e.n || (e.s ? o.a : o.h).name, t: (e.s ? o.h : o.a).name })); ph = 'wait'; pt = .7; vol(.5, .5); S.after = () => { ball.z = 0; owner = k; tmr = .5; ph = 'play'; }; }); };
      ball.an = null; owner = near(e.s); ball.z = 0; tmr = 9;
      setTimeoutG(.25, () => passTo(wing, () => setTimeoutG(.35, () => passTo(st, () => setTimeoutG(.18, shot)))));
    }
    const Q = []; function setTimeoutG(s, f) { Q.push({ s, f }); }
    function goal(e, d) {
      sc[e.s]++; score(); cheer = 1; ph = 'goal'; pt = still() ? 1.2 : 3; foc = { x: d * 47, y: 0 }; vol(1.6, .08);
      const c = e.s ? c2 : c1; if (!still()) for (let i = 0; i < 170; i++) conf.push({ x: d * 53, y: (R() - .5) * 18, z: R() * 3, vx: -d * R() * 13, vy: (R() - .5) * 22, vz: 8 + R() * 17, c: i % 3 ? c : '#fff', r: R() * TAU, l: 2.6 + R() });
      const G = q('.ar-goal'); G.innerHTML = `<b>${esc(T('ar_goal'))}</b><span>${esc(e.n ? e.n + ' · ' : '')}${esc((e.s ? o.a : o.h).name)} · ${Math.floor(clk)}'</span>`; G.style.setProperty('--gc', c); G.classList.remove('on'); void G.offsetWidth; G.classList.add('on');
      say(F('ar_gsay', { m: Math.floor(clk), n: e.n || (e.s ? o.a : o.h).name, s: sc.join('–') }));
      P.forEach(p => { p.run = p.t === e.s && p.i ? { x: d * (40 + R() * 6), y: 20 + R() * 7 } : null; });
      S.after = () => { G.classList.remove('on'); ball.x = ball.y = ball.z = 0; ball.tr = []; owner = P[(e.s ? 0 : 11) + 9]; owner.x = owner.y = 0; tmr = .7; P.forEach(p => { p.run = null; }); cheer = 0; ph = 'play'; vol(.5, .5); };
    }
    function finish() {
      if (ended) return; ended = true; ph = 'end'; clk = 90; whistle(3); vol(.25, 1); q('.ar-goal').classList.remove('on'); q('.ar-sc small').textContent = T('ar_ft');
      const ok = o.pick && o.pick.test(sc[0], sc[1]); say(F('ar_end', { h: o.h.name, a: o.a.name, s: sc.join(' – ') }));
      q('.ar-res').innerHTML = o.pick ? `<span class="ar-pk ${ok ? 'ok' : 'no'}">${esc(o.pick.label)} ${ok ? '✓ ' + esc(T('ar_hit')) : '✗ ' + esc(T('ar_miss'))}</span>` : '';
      acts([['again', T('ar_again')], ['many', T('ar_many'), 1]]);
    }
    S.skip = () => { for (; ne < ev.length; ne++) if (ev[ne].goal) sc[ev[ne].s]++; Q.length = 0; score(); finish(); };
    // tribun: egimli dort yuz ustunde sabit seyirci noktalari
    const seats = [], stand = [{ a: [-58, 42], b: [58, 42], n: [0, 1] }, { a: [-58, -42], b: [58, -42], n: [0, -1] }, { a: [-60, -40], b: [-60, 40], n: [-1, 0] }, { a: [60, -40], b: [60, 40], n: [1, 0] }];
    stand.forEach((s, i) => { s.p = []; for (let k = 0; k < (i < 2 ? 760 : 480); k++) { const u = R(), v = Math.floor(R() * 13) / 13; s.p.push({ x: lerp(s.a[0], s.b[0], u) + s.n[0] * v * 24, y: lerp(s.a[1], s.b[1], u) + s.n[1] * v * 24, z: 2 + v * 19, c: R() < .34 ? (s.n[0] > 0 || (s.n[0] === 0 && u > .5) ? c2 : c1) : R() < .5 ? '#8790a8' : '#4d566d', r: R() * TAU }); } });

    // kamera ve izdusum
    let cx, fw, rt, up, FL;
    const view = () => { const d = [cam.tx - cam.x, cam.ty - cam.y, cam.tz - cam.z], l = Math.hypot(...d); fw = d.map(v => v / l); const r = [fw[1], -fw[0], 0], rl = Math.hypot(r[0], r[1]); rt = r.map(v => v / rl); up = [rt[1] * fw[2] - rt[2] * fw[1], rt[2] * fw[0] - rt[0] * fw[2], rt[0] * fw[1] - rt[1] * fw[0]]; FL = S.tall ? S.W * 1.12 : S.W * .86; cx = S.H * (S.tall ? .43 : .44); };
    const cs = (x, y, z) => { const a = x - cam.x, b = y - cam.y, c = z - cam.z; return [a * rt[0] + b * rt[1], a * up[0] + b * up[1] + c * up[2], a * fw[0] + b * fw[1] + c * fw[2]]; };
    const pr = (x, y, z) => { const c = cs(x, y, z); if (c[2] < 1) return null; const s = FL / c[2]; return [S.W / 2 + c[0] * s, cx - c[1] * s, s, c[2]]; };
    const poly = (L, fill) => { const c = L.map(p => cs(p[0], p[1], p[2] || 0)), o2 = []; for (let i = 0; i < c.length; i++) { const a = c[i], b = c[(i + 1) % c.length], ia = a[2] > 1, ib = b[2] > 1; if (ia) o2.push(a); if (ia !== ib) { const k = (1 - a[2]) / (b[2] - a[2]); o2.push([lerp(a[0], b[0], k), lerp(a[1], b[1], k), 1]); } }
      if (o2.length < 3) return; g.beginPath(); o2.forEach((p, i) => { const s = FL / p[2], X = S.W / 2 + p[0] * s, Y = cx - p[1] * s; i ? g.lineTo(X, Y) : g.moveTo(X, Y); }); g.closePath(); g.fillStyle = fill; g.fill(); };
    const line = (L, w) => { g.beginPath(); let pen = false; for (let i = 0; i < L.length - 1; i++) { let a = cs(...L[i]), b = cs(...L[i + 1]); if (a[2] < 1 && b[2] < 1) { pen = false; continue; } const cut = (u, v) => { const k = (1 - u[2]) / (v[2] - u[2]); return [lerp(u[0], v[0], k), lerp(u[1], v[1], k), 1]; }; if (a[2] < 1) { a = cut(a, b); pen = false; } if (b[2] < 1) b = cut(b, a);
        const p = v => [S.W / 2 + v[0] * FL / v[2], cx - v[1] * FL / v[2]]; if (!pen) g.moveTo(...p(a)); g.lineTo(...p(b)); pen = true; } g.lineWidth = w || 1.500; g.stroke(); };
    const arc = (x, y, r, a, b) => { const L = []; for (let i = 0; i <= 28; i++) { const k = lerp(a, b, i / 28); L.push([x + Math.cos(k) * r, y + Math.sin(k) * r, 0]); } return L; };
    const rect = (x0, y0, x1, y1) => [[x0, y0, 0], [x1, y0, 0], [x1, y1, 0], [x0, y1, 0], [x0, y0, 0]];
    const LINES = [rect(-52.500, -34, 52.500, 34), [[0, -34, 0], [0, 34, 0]], arc(0, 0, 9.150, 0, TAU), rect(-52.500, -20.200, -36, 20.200), rect(52.500, -20.200, 36, 20.200), rect(-52.500, -9.200, -47, 9.200), rect(52.500, -9.200, 47, 9.200), arc(-41.500, 0, 9.150, -.92, .92), arc(41.500, 0, 9.150, Math.PI - .92, Math.PI + .92)];

    function person(p) {
      const s0 = pr(p.x, p.y, 0); if (!s0) return; const [X, Y, s] = s0, k = s * 1.45, c = p.i ? (p.t ? c2 : c1) : (p.t ? '#ffb020' : '#c6ff4a'), sw = Math.sin(p.r) * Math.min(1, p.sp / 5), jump = ph === 'goal' && p.run && cheer ? Math.abs(Math.sin(t * 7 + p.i)) * .5 * k : 0;
      if (X < -40 || X > S.W + 40) return; const y = Y - jump, lean = p.dv ? p.dv * k * .8 : 0;
      g.strokeStyle = 'rgba(8,12,20,.9)'; g.lineWidth = Math.max(1, k * .17); g.lineCap = 'round'; g.beginPath(); g.moveTo(X - k * .1 + lean * .5, y - k * .75); g.lineTo(X - k * .16 + sw * k * .3, y); g.moveTo(X + k * .1 + lean * .5, y - k * .75); g.lineTo(X + k * .16 - sw * k * .3, y); g.stroke();
      g.strokeStyle = c; g.lineWidth = Math.max(2, k * .5); g.beginPath(); g.moveTo(X + lean * .6, y - k * .92); g.lineTo(X + lean, y - k * 1.300); g.stroke();
      g.lineWidth = Math.max(1, k * .15); g.beginPath(); g.moveTo(X + lean - k * .24, y - k * 1.380); g.lineTo(X + lean - k * .38 - sw * k * .2, y - k * (cheer && p.run ? 1.900 : .95)); g.moveTo(X + lean + k * .24, y - k * 1.380); g.lineTo(X + lean + k * .38 - sw * k * .2, y - k * (cheer && p.run ? 1.900 : .95)); g.stroke();
      g.fillStyle = p.skin = p.skin || ['#e9b899', '#c98d68', '#8a5a3c', '#5e3d2a'][Math.floor(R() * 4)]; g.beginPath(); g.arc(X + lean * 1.200, y - k * 1.720, Math.max(1.200, k * .2), 0, TAU); g.fill();
      if (p === owner && s > 4) { g.strokeStyle = 'rgba(255,255,255,.75)'; g.lineWidth = 1.500; g.beginPath(); g.ellipse(X, Y, k * .55, k * .2, 0, 0, TAU); g.stroke(); }
    }
    function net(d) { const x = d * 52.500, b = d * 54.800, w = 3.660, h = 2.440; g.strokeStyle = 'rgba(255,255,255,.22)'; for (let i = 0; i <= 8; i++) { const y = lerp(-w, w, i / 8); line([[x, y, h], [b, y, h * .8], [b, y, 0]], 1); } for (let i = 0; i < 4; i++) { const z = h * .8 * i / 4; line([[x, -w, z], [b, -w, z], [b, w, z], [x, w, z]], 1); } g.strokeStyle = '#fff'; line([[x, -w, 0], [x, -w, h], [x, w, h], [x, w, 0]], 3); }

    function draw() {
      const W = S.W, H = S.H; view();
      const sky = g.createLinearGradient(0, 0, 0, H * .6); sky.addColorStop(0, '#050812'); sky.addColorStop(1, '#152038'); g.fillStyle = sky; g.fillRect(0, 0, W, H);
      poly([[-90, -70], [90, -70], [90, 70], [-90, 70]], '#0a1118');
      stand.map(s => ({ s, d: (cam.x - s.a[0]) * s.n[0] + (cam.y - s.a[1]) * s.n[1] })).filter(z => z.d < 0).sort((a, b) => a.d - b.d).forEach(({ s }) => {
        const n = s.n, e = 24; poly([[...s.a, 1.500], [...s.b, 1.500], [s.b[0] + n[0] * e, s.b[1] + n[1] * e, 22], [s.a[0] + n[0] * e, s.a[1] + n[1] * e, 22]], '#10182a');
        s.p.forEach(p => { const v = pr(p.x, p.y, p.z + (cheer ? Math.abs(Math.sin(t * 9 + p.r)) * 1.300 : Math.sin(t * 1.500 + p.r) * .12)); if (!v || v[0] < 0 || v[0] > W) return; const z = Math.max(1.500, v[2] * .62); g.fillStyle = p.c; g.globalAlpha = .75; if (z < 4) g.fillRect(v[0] - z / 2, v[1] - z / 2, z, z * 1.200); else { g.beginPath(); g.arc(v[0], v[1], Math.min(z, 9) / 2, 0, TAU); g.fill(); g.fillRect(v[0] - Math.min(z, 9) * .7, v[1] + Math.min(z, 9) * .55, Math.min(z, 9) * 1.400, Math.min(z, 9)); } });
        g.globalAlpha = 1; if (R() < (cheer ? .5 : .06)) { const p = s.p[Math.floor(R() * s.p.length)], v = pr(p.x, p.y, p.z); if (v) { const q2 = g.createRadialGradient(v[0], v[1], 0, v[0], v[1], 16); q2.addColorStop(0, 'rgba(255,255,255,.9)'); q2.addColorStop(1, 'rgba(255,255,255,0)'); g.fillStyle = q2; g.fillRect(v[0] - 16, v[1] - 16, 32, 32); } }
        poly([[...s.a, 0], [...s.b, 0], [...s.b, 1.500], [...s.a, 1.500]], n[0] ? (n[0] > 0 ? c2 : c1) : '#1b2740');
      });
      for (const [x, y] of [[-72, 60], [72, 60], [-72, -60], [72, -60]]) { const v = pr(x, y, 44); if (!v) continue; const r = Math.min(150, v[2] * 20), a = g.createRadialGradient(v[0], v[1], 0, v[0], v[1], r); a.addColorStop(0, 'rgba(235,244,255,.95)'); a.addColorStop(.1, 'rgba(210,230,255,.3)'); a.addColorStop(1, 'rgba(160,200,255,0)'); g.fillStyle = a; g.fillRect(v[0] - r, v[1] - r, r * 2, r * 2); }
      for (let i = 0; i < 14; i++) poly([[-56 + i * 8, -37], [-48 + i * 8, -37], [-48 + i * 8, 37], [-56 + i * 8, 37]], i % 2 ? '#17693f' : '#1c7a4a');
      g.strokeStyle = 'rgba(255,255,255,.78)'; g.lineJoin = 'round'; LINES.forEach(l => line(l));
      const glow = g.createRadialGradient(W / 2, cx, 0, W / 2, cx, Math.max(W, H) * .7); glow.addColorStop(0, 'rgba(255,255,255,.07)'); glow.addColorStop(1, 'rgba(2,5,12,.55)'); g.fillStyle = glow; g.fillRect(0, 0, W, H);
      const gd = [-1, 1].map(d => ({ d, z: (pr(d * 53, 0, 0) || [0, 0, 0, 0])[3] })).sort((a, b) => b.z - a.z); net(gd[0].d);
      g.fillStyle = 'rgba(0,0,0,.32)'; P.forEach(p => { const v = pr(p.x, p.y, 0); if (v) { g.beginPath(); g.ellipse(v[0] + v[2] * .5, v[1], v[2] * .95, v[2] * .3, 0, 0, TAU); g.fill(); } });
      const bs = pr(ball.x, ball.y, 0); if (bs) { g.beginPath(); g.ellipse(bs[0], bs[1], bs[2] * .5, bs[2] * .2, 0, 0, TAU); g.fill(); }
      const A = P.map(p => ({ p, z: (pr(p.x, p.y, 0) || [0, 0, 0, -1])[3] })); A.push({ b: 1, z: (bs || [0, 0, 0, -1])[3] - .3 });
      A.sort((a, b) => b.z - a.z).forEach(x => { if (x.p) return person(x.p);
        if (ball.tr.length > 1 && ball.an) for (let i = 1; i < ball.tr.length; i++) { const a = pr(...ball.tr[i - 1]), b = pr(...ball.tr[i]); if (!a || !b) continue; g.strokeStyle = `rgba(255,255,255,${i / ball.tr.length * .55})`; g.lineWidth = Math.max(1, b[2] * .4 * i / ball.tr.length); g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.stroke(); }
        const v = pr(ball.x, ball.y, ball.z + .4); if (v) { g.fillStyle = '#fff'; g.beginPath(); g.arc(v[0], v[1], Math.max(2.200, v[2] * .46), 0, TAU); g.fill(); g.fillStyle = '#1a2233'; g.beginPath(); g.arc(v[0] + Math.cos(t * 12) * v[2] * .15, v[1] + Math.sin(t * 12) * v[2] * .15, v[2] * .14, 0, TAU); g.fill(); } });
      net(gd[1].d);
      conf.forEach(c => { const v = pr(c.x, c.y, c.z); if (!v) return; g.save(); g.translate(v[0], v[1]); g.rotate(c.r); g.fillStyle = c.c; g.globalAlpha = clamp(c.l, 0, 1); const z = clamp(v[2] * .5, 3, 13); g.fillRect(-z / 2, -z / 4, z, z / 2 * Math.abs(Math.cos(c.r * 2)) + 1); g.restore(); });
    }

    function step(dt) {
      t += dt; for (let i = Q.length - 1; i >= 0; i--) { Q[i].s -= dt; if (Q[i].s <= 0) { const f = Q[i].f; Q.splice(i, 1); f(); } }
      if (ph === 'play' || ph === 'attack') { clk = Math.min(90, clk + dt * 90 / 34 * (ph === 'attack' ? .35 : 1)); q('.ar-sc small').textContent = Math.floor(clk) + "'"; if (!half && clk >= 45) { half = true; whistle(2); say(F('ar_ht', { s: sc.join(' – ') })); } }
      if (ph === 'play' && ne < ev.length && clk >= ev[ne].m) attack(ev[ne++]); else if (ph === 'play' && clk >= 90) finish();
      if (ph === 'goal' || ph === 'wait') { pt -= dt; if (pt <= 0) S.after(); }
      if (ball.an) { const a = ball.an; a.k = Math.min(1, a.k + dt / a.dur); ball.x = lerp(a.fx, a.x, a.k); ball.y = lerp(a.fy, a.y, a.k); ball.z = lerp(a.fz, a.z, a.k) + Math.sin(a.k * Math.PI) * a.arc; if (a.k >= 1) { ball.an = null; a.cb(); } }
      else if (owner) { ball.x = lerp(ball.x, owner.x + owner.d * 1.100, Math.min(1, dt * 12)); ball.y = lerp(ball.y, owner.y - .3, Math.min(1, dt * 12)); ball.z = 0; if (ph === 'play' || ph === 'end') { tmr -= dt; if (tmr <= 0) { tmr = .3 + R() * .6; const sh = o.p.lh / (o.p.lh + o.p.la), keep = .7 + .18 * (owner.t ? 1 - sh : sh);
        if (R() < keep) { const L = P.filter(p => p.t === owner.t && p !== owner && p.i).map(p => ({ p, w: Math.max(.05, 1 + (p.x - owner.x) * p.d / 18) * Math.exp(-Math.hypot(p.x - owner.x, p.y - owner.y) / 20) })); let w = L.reduce((a, x) => a + x.w, 0) * R(), pk = L[0].p; for (const x of L) { w -= x.w; if (w <= 0) { pk = x.p; break; } } passTo(pk); } else { const n = near(1 - owner.t); if (n) passTo(n); } } } }
      ball.tr.push([ball.x, ball.y, ball.z + .4]); if (ball.tr.length > 13) ball.tr.shift();
      const press = owner && ph !== 'goal' && near(1 - owner.t);
      P.forEach(p => { let x, y, v = 8.500; const b = BASE[p.i];
        if (p.run) { x = p.run.x; y = p.run.y; v = ph === 'attack' ? 19 : 12; } else if (!p.i) { x = b[0] * p.d; y = clamp(ball.y * .12, -3, 3); if (p.dive) { p.dive.t -= dt; y = p.dive.y; v = 9; p.dv = Math.sign(p.dive.y - p.y) * (p.dive.t > .3 ? 1 : 0) * (S.tall ? -p.d : 0); if (p.dive.t <= 0) { p.dive = null; p.dv = 0; } } }
        else if (p === owner && ph !== 'end') { x = p.x + p.d * 6; y = p.y + Math.sin(t + p.i) * 3; v = 6.500; } else if (p === press) { x = ball.x; y = ball.y; v = 8; }
        else { x = b[0] * p.d + ball.x * .52 + Math.sin(t * .7 + p.i * 2 + p.t) * 2.500; y = b[1] * p.d + ball.y * .28 + Math.cos(t * .6 + p.i * 3) * 2.500; }
        x = clamp(x, -51.500, 51.500); y = clamp(y, -33, 33); const dx = x - p.x, dy = y - p.y, d = Math.hypot(dx, dy), m = Math.min(d, v * dt * (d > 14 ? 1.500 : 1)); if (d > .05) { p.x += dx / d * m; p.y += dy / d * m; } p.sp = lerp(p.sp, m / Math.max(dt, .001), .2); p.r += p.sp * dt * 1.500; });
      for (let i = conf.length - 1; i >= 0; i--) { const c = conf[i]; c.vz -= 15 * dt; c.vx *= .985; c.vy *= .985; c.vz = Math.max(c.vz, -4); c.x += c.vx * dt; c.y += c.vy * dt; c.z = Math.max(0, c.z + c.vz * dt); c.r += dt * 6; c.l -= dt; if (c.l <= 0) conf.splice(i, 1); }
      const G = ph === 'goal', bx = G ? foc.x : ball.x, by = G ? foc.y : ball.y, sp = Math.min(1, dt * (G ? 2.200 : 1.700)), sh = ph === 'attack' ? Math.sign(ball.x || 1) : 0, sway = Math.sin(t * .5) * 4;
      const to = S.tall ? (G ? [bx - Math.sign(bx) * 24, Math.sin(t * .8) * 12, 9, bx, by, 1.500] : [bx - 40, by * .35 + sway * .5, 25, bx + 7, by * .5, 0]) : (G ? [bx - Math.sign(bx) * 17 + sway, -21, 9, bx, by + 1, 1.500] : [bx * .62 + sway * .6, -56 + sh * sh * 9, 27 - sh * sh * 5, bx * .78 + sh * 4, by * .3 + 1, 0]);
      ['x', 'y', 'z', 'tx', 'ty', 'tz'].forEach((k, i) => { cam[k] = lerp(cam[k], to[i], sp); });
    }
    S.dbg = () => ({ ph, clk, sc: sc.slice(), fin, ev: ev.length });
    S.fast = n => { for (let i = 0; i < n && !ended; i++) step(1 / 30); draw(); };
    if (S.tall) Object.assign(cam, { x: -90, y: 0, z: 60 }); else Object.assign(cam, { x: 0, y: -100, z: 62 });
    audio(); vol(.5, 1.500); whistle(1); say(F('ar_ko', { h: o.h.name, a: o.a.name })); score(); acts([['skip', T('ar_skip')]]);
    let fr = 0, cost = 0;                                                                  // yavas telefonda seyirci seyreltilir
    const loop = n => { if (!S || S.o !== o) return; const dt = last ? Math.min(.05, (n - last) / 1000) : .016; last = n; const a0 = performance.now(); step(dt); draw(); cost += performance.now() - a0; if (++fr === 45) { S.ms = cost / fr; if (S.ms > 10) stand.forEach(s => { s.p.length = Math.ceil(s.p.length * .4); }); fr = 0; cost = 0; } raf = requestAnimationFrame(loop); };
    raf = requestAnimationFrame(loop);
  }

  // ---------- 1.000 oynatis: her nokta bir mac (ya da bir kupon) ----------
  function many(o) {
    const cp = o.coupon; shell(o); const T = o.t, g = S.g, N = 1000, D = [], cnt = cp ? [0, 0] : [0, 0, 0], sk = {}; let hit = 0;
    let c1 = cp ? '#34e5a8' : o.h.color || '#34e5a8', c2 = cp ? '#ff5d6c' : o.a.color || '#5b9dff'; if (far(c1, c2) < 110) c2 = '#f4f6fb'; const C = cp ? [c1, c2] : [c1, '#7e88a0', c2];
    for (let i = 0; i < N; i++) { if (cp) { const w = cp.every(p => R() < p) ? 0 : 1; D.push({ w }); } else { const s = sample(o.p); sk[s[0] + '-' + s[1]] = (sk[s[0] + '-' + s[1]] || 0) + 1; if (o.pick && o.pick.test(s[0], s[1])) hit++; D.push({ w: s[2] }); } }
    D.forEach((d, i) => { d.n = cnt[d.w]++; d.t = .35 + i / N * 2.6 + R() * .25; d.a = R() * TAU; d.v = .3 + R() * .7; });
    const names = cp ? [T('ar_cwon'), T('ar_clost')] : [o.h.name, T('ar_draw'), o.a.name]; if (!cp) { q('.ar-sc b').textContent = '1.000'; q('.ar-sc small').textContent = T('ar_times'); }
    let B; S.layout = () => { const k = names.length, top = S.H * .3, bot = S.H * (S.H < 560 ? .6 : .66), gap = 14, w = Math.min(230, (Math.min(S.W, 860) - 32 - gap * (k - 1)) / k), h = bot - top, mx = Math.max(...cnt, 1); let r = 12; while (r > 1.500 && Math.ceil(mx / Math.floor(w / r)) * r > h) r -= .1; B = { w, gap, bot, r, per: Math.floor(w / r), x0: (S.W - (w * k + gap * (k - 1))) / 2 }; };
    S.layout(); let t0 = 0, done = false; const quick = still();
    function finish() { if (done) return; done = true;
      const top = Object.entries(sk).sort((a, b) => b[1] - a[1]).slice(0, 5), F = (k, v) => T(k).replace(/\{(\w)\}/g, (_, z) => v[z]);
      q('.ar-say').textContent = cp ? F('ar_csay', { n: cnt[0], m: cnt[1] }) : o.pick ? F('ar_msay', { l: o.pick.label, n: hit }) : '';
      q('.ar-res').innerHTML = top.map(([s, n], i) => `<span class="ar-pk${i ? '' : ' ok'}"><b class="num">${s}</b> <small class="num">${n}×</small></span>`).join('');
      acts(cp ? [['many', T('ar_again')], ['close', T('ar_close'), 1]] : [['many', T('ar_again')], ['again', T('ar_play1'), 1]]); }
    const loop = n => { if (!S || S.o !== o) return; if (!t0) t0 = n; const t = quick ? 9 : (n - t0) / 1000, W = S.W, H = S.H, seen = names.map(() => 0);
      const bg = g.createRadialGradient(W / 2, H * .2, 0, W / 2, H * .2, Math.max(W, H)); bg.addColorStop(0, '#16203a'); bg.addColorStop(1, '#05070d'); g.fillStyle = bg; g.fillRect(0, 0, W, H);
      const sx = W / 2, sy = H * .22;
      D.forEach(d => { const k = clamp((t - d.t) / .75, 0, 1), tx = B.x0 + d.w * (B.w + B.gap) + (d.n % B.per + .5) * (B.w / B.per), ty = B.bot - (Math.floor(d.n / B.per) + .5) * B.r; let x, y;
        if (!k) { const a = d.a + t * d.v * 2, r = (14 + d.v * Math.min(W, 420) * .16) * Math.min(1, t * 2.500); x = sx + Math.cos(a) * r; y = sy + Math.sin(a) * r * .42; } else { seen[d.w] += k === 1 ? 1 : 0; const e = 1 - Math.pow(1 - k, 3), a = d.a + d.t * d.v * 2, r = 14 + d.v * Math.min(W, 420) * .16; x = lerp(sx + Math.cos(a) * r, tx, e); y = lerp(sy + Math.sin(a) * r * .42, ty, k * k); }
        g.fillStyle = k ? C[d.w] : '#dfe7fa'; g.globalAlpha = k ? 1 : .8; g.beginPath(); g.arc(x, y, Math.max(1.100, B.r * .42), 0, TAU); g.fill(); });
      g.globalAlpha = 1; g.textAlign = 'center'; const ff = getComputedStyle(document.body).fontFamily;
      names.forEach((nm, i) => { const x = B.x0 + i * (B.w + B.gap) + B.w / 2; g.strokeStyle = 'rgba(255,255,255,.25)'; g.lineWidth = 1; g.beginPath(); g.moveTo(x - B.w / 2, B.bot + 5); g.lineTo(x + B.w / 2, B.bot + 5); g.stroke();
        g.fillStyle = '#fff'; g.font = `700 ${Math.min(34, B.w * .27)}px ${ff}`; g.fillText(String(seen[i]), x, B.bot + 38); g.fillStyle = '#aeb8d0'; let f = 14; g.font = `600 ${f}px ${ff}`; while (f > 9 && g.measureText(nm).width > B.w) { f -= .5; g.font = `600 ${f}px ${ff}`; } g.fillText(nm, x, B.bot + 58); });
      if (t > 4.100) finish(); raf = requestAnimationFrame(loop); };
    S.dbg = () => ({ cnt, hit, done }); acts([]); raf = requestAnimationFrame(loop);
  }

  window.Arena = { far, match, many, color, close, sample, _s: () => S };
})();
