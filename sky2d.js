// Timberwolf Wx sky view: a side-on 2D playback of the next 48 hours over Gardner (west) and Olathe (east).
// Everything on screen follows the model forecast hour by hour (Open-Meteo hourly data for both towns);
// sleet comes from the site's own sounding-based precip type (OUTLOOK), since Open-Meteo has no sleet category.
(() => {
function makeSky(root, cfg = {}) {
  if (!root) return null;
  const PTS = [{name: 'Gardner', lat: 38.8108, lon: -94.9272}, {name: 'Olathe', lat: 38.8814, lon: -94.8191}];
  const FEEDS = {HRRR: ['ncep_hrrr_conus', 'gfs_hrrr'], GFS: ['ncep_gfs_global', 'gfs_global', 'gfs_seamless'], ECMWF: ['ecmwf_ifs025', 'ecmwf_ifs']};
  const MCOL = {HRRR: '#ffb347', GFS: '#51cf66', ECMWF: '#b197fc'};
  const VARS = ['temperature_2m', 'dew_point_2m', 'apparent_temperature', 'precipitation', 'rain', 'showers', 'snowfall', 'snow_depth',
    'weather_code', 'cloud_cover', 'cloud_cover_low', 'cloud_cover_mid', 'cloud_cover_high', 'wind_speed_10m', 'wind_direction_10m',
    'wind_gusts_10m', 'cape', 'visibility', 'freezing_level_height', 'wind_speed_500hPa', 'wind_direction_500hPa',
    'wind_speed_850hPa', 'wind_direction_850hPa', 'relative_humidity_850hPa', 'relative_humidity_700hPa', 'relative_humidity_500hPa', 'relative_humidity_300hPa'];
  const $ = s => root.querySelector(s);
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v)), lerp = (a, b, k) => a + (b - a) * k;
  const smooth = (a, b, v) => { const k = clamp((v - a) / (b - a), 0, 1); return k * k * (3 - 2 * k); };
  const LSget = k => { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } };
  const LSset = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { } };
  let seed = 7; const rnd = () => { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; };
  const R = Math.random;

  // ---------- DOM ----------
  root.innerHTML = `
    <div class="simbar" style="margin-bottom:8px">
      <span class="muted">Model</span> <span id="skModels"></span>
      <button class="btn" id="skPlay" style="min-width:86px">❚❚ Pause</button>
      <span class="seg" id="skSpeed"><button data-s="0.5">½×</button><button data-s="1" class="on">1×</button><button data-s="2">2×</button><button data-s="4">4×</button></span>
      <button class="btn" id="skNow">⟲ Now</button>
    </div>
    <div id="skWrap" style="position:relative;width:100%;border-radius:12px;overflow:hidden;border:1px solid var(--line);background:#0b1118">
      <canvas id="skCv" style="display:block;width:100%;height:100%"></canvas>
      <div id="skHud" style="position:absolute;left:12px;top:10px;right:12px;pointer-events:none;text-shadow:0 1px 4px rgba(0,0,0,.85)">
        <div id="skTime" style="font-size:20px;font-weight:700"></div><div id="skCond" style="font-size:14px;margin-top:2px"></div></div>
      <div id="skMsg" style="position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#e6edf3;font-size:15px;background:rgba(11,17,24,.75)">Loading the forecast…</div>
    </div>
    <canvas id="skTl" style="display:block;width:100%;height:78px;margin-top:8px;border-radius:10px;border:1px solid var(--line);cursor:pointer;touch-action:none"></canvas>
    <div class="muted" style="font-size:12px;margin-top:6px">Forecast playback, not a live view: clouds, rain, snow, ice, lightning, wind and fog follow the chosen model hour by hour,
      blending from Gardner's forecast on the left to Olathe's on the right. Drag the timeline to jump to any hour.
      Weather data by <a href="https://open-meteo.com/" target="_blank" rel="noopener" style="color:#74c0fc">Open-Meteo.com</a> (CC BY 4.0); sleet from Timberwolf Wx's own sounding analysis.</div>`;
  if (cfg.embedded) { root.querySelector('.simbar').style.display = 'none'; $('#skTl').style.display = 'none'; root.lastElementChild.style.display = 'none'; }
  const cv = $('#skCv'), g = cv.getContext('2d'), tl = $('#skTl'), tg = tl.getContext('2d'), wrap = $('#skWrap');
  const cloudCv = document.createElement('canvas'), cg = cloudCv.getContext('2d');
  const fogCv = document.createElement('canvas');

  // ---------- state ----------
  const S = {model: cfg.model || 'HRRR', D: null, hours: 0, t: 0, playing: true, speed: 1, secPerHour: 2, visible: true, W: 0, H: 0, u: 1, ground: 0};
  let clouds = [], drops = [], splashes = [], bolts = [], flash = 0, stars = [], scene = null, lastTs = 0, carT = 0;

  // ---------- data ----------
  async function fetchModel(mn) {
    const ck = 'tw_sky_' + mn, c = LSget(ck);
    if (c && Date.now() - c.t < 30 * 60e3) return c.d;
    const known = LSget('tw_sky_ids') || {};
    for (const id of [...new Set([known[mn], ...FEEDS[mn]].filter(Boolean))]) {
      try {
        const ctl = new AbortController(), to = setTimeout(() => ctl.abort(), 20000);
        const r = await fetch(`https://api.open-meteo.com/v1/forecast?latitude=${PTS.map(p => p.lat).join(',')}&longitude=${PTS.map(p => p.lon).join(',')}` +
          `&models=${id}&hourly=${VARS.join(',')}&temperature_unit=fahrenheit&wind_speed_unit=mph&precipitation_unit=inch&timezone=America%2FChicago&forecast_days=3`,
          {signal: ctl.signal}).finally(() => clearTimeout(to));
        if (!r.ok) continue;
        let j = await r.json(); if (!Array.isArray(j)) j = [j];
        const d = shape(j); if (!d || d.hours < 6) continue;
        known[mn] = id; LSset('tw_sky_ids', known); LSset(ck, {t: Date.now(), d}); return d;
      } catch (e) { }
    }
    throw new Error(`couldn't get ${mn} from the forecast service`);
  }
  function shape(js) {
    const H0 = js[0].hourly, off = (js[0].utc_offset_seconds || 0) * 1000, units = js[0].hourly_units || {};
    const ms = H0.time.map(t => Date.parse(t + 'Z') - off), now = Date.now();
    let i0 = ms.findIndex(m => m > now - 3600e3); if (i0 < 0) return null;
    const n = Math.min(49, ms.length - i0);
    const toMi = v => v == null ? null : /ft/.test(units.visibility || '') ? v / 5280 : v / 1609.34;
    const toFt = (v, u) => v == null ? null : /ft/.test(u || '') ? v : /cm/.test(u || '') ? v / 30.48 : v * 3.281;
    const pts = js.map(j => { const h = j.hourly, o = {};
      VARS.forEach(k => o[k] = (h[k] || []).slice(i0, i0 + n));
      o.visibility = o.visibility.map(toMi); o.freezing_level_height = o.freezing_level_height.map(v => toFt(v, units.freezing_level_height));
      o.snow_depth = o.snow_depth.map(v => v == null ? null : toFt(v, units.snow_depth) * 12);   // inches
      return o; });
    let hours = 0; for (let i = 0; i < n; i++) if (pts.every(p => p.temperature_2m[i] != null)) hours = i; else break;
    if (hours < 6) return null;
    return {ms: ms.slice(i0, i0 + n), pts, hours, fetched: Date.now()};
  }

  // per-hour derived fields (precip type mix, cloud layers, ground state)
  function derive(D) {
    const out = D.pts.map(p => {
      const n = D.hours + 1, o = {low: [], mid: [], high: [], base: [], rate: [], snowF: [], fzraF: [], sleetF: [], thunder: [], depth: [], ice: [], wet: []};
      let depth = 0, ice = 0, wet = 0, haveDepth = p.snow_depth.some(v => v != null);
      for (let i = 0; i < n; i++) {
        const T = p.temperature_2m[i], Td = p.dew_point_2m[i] ?? T - 5, code = p.weather_code[i] ?? 0, pr = p.precipitation[i] ?? 0, sn = p.snowfall[i] ?? 0;
        const rh = k => p[k][i];
        const fromRh = (v, lo) => v == null ? null : clamp((v - lo) / (100 - lo), 0, 1) * 100;
        let lo = p.cloud_cover_low[i], mi = p.cloud_cover_mid[i], hi = p.cloud_cover_high[i];
        if (lo == null) lo = fromRh(rh('relative_humidity_850hPa'), 75) ?? (p.cloud_cover[i] ?? 0) * 0.6;
        if (mi == null) mi = fromRh(Math.max(rh('relative_humidity_700hPa') ?? 0, rh('relative_humidity_500hPa') ?? 0), 70) ?? (p.cloud_cover[i] ?? 0) * 0.3;
        if (hi == null) hi = fromRh(rh('relative_humidity_300hPa'), 60) ?? 0;
        if (pr > 0.01) lo = Math.max(lo, 70);             // something has to be raining
        o.low.push(lo / 100); o.mid.push(mi / 100); o.high.push(hi / 100);
        o.base.push(clamp(222 * (T - Td), pr > 0.01 ? 800 : 1200, 7000));
        o.rate.push(pr);
        // precip type mix
        let snowF = 0, fzraF = 0, sleetF = 0;
        if ([71, 73, 75, 77, 85, 86].includes(code)) snowF = 1;
        else if ([56, 57, 66, 67].includes(code)) fzraF = 1;
        else if (pr > 0) { const liqSnow = sn / 10; snowF = sn > 0 ? clamp(liqSnow / pr, 0.2, 1) : 0; if (!snowF && T <= 31.5) fzraF = 1; }
        if (code >= 95 && T <= 32) snowF = 1;
        const st = cfg.obs ? ((p.sleet_obs || [])[i] ? 'sleet' : null) : soundingType(D.ms[i]);
        if (pr > 0 && T <= 36 && st && st.includes('sleet')) { sleetF = st === 'sleet' ? 0.8 : 0.45; const k = 1 - sleetF; snowF *= k; fzraF *= k; }
        if (pr > 0 && T <= 33 && st && st.includes('freezing') && !fzraF) { fzraF = 0.6; snowF *= 0.4; }
        o.snowF.push(snowF); o.fzraF.push(fzraF); o.sleetF.push(sleetF);
        o.thunder.push(code >= 95 ? 1 : (p.cape[i] ?? 0) > 800 && (p.showers[i] ?? 0) > 0.02 ? 0.5 : 0);
        // ground: snow depth from the model if it has one, otherwise accumulate and melt
        if (haveDepth && p.snow_depth[i] != null) depth = p.snow_depth[i];
        else { depth += sn * (T <= 33 ? 1 : 0.4); if (T > 32) depth -= (T - 32) * 0.03; depth = Math.max(0, depth); }
        ice += pr * fzraF; if (T > 33) ice -= 0.02 * (T - 33); ice = clamp(ice, 0, 2);
        wet = Math.max(wet * 0.8, clamp(pr * (1 - snowF) * 12, 0, 1)); if (T < 30 && !fzraF) wet *= 0.9;
        o.depth.push(depth); o.ice.push(ice); o.wet.push(wet);
      }
      return o;
    });
    D.der = out;
  }
  function soundingType(ms) {      // nearest 6-hourly sounding precip type from the site's own outlook, if within 3 h
    try { const o = (typeof OUTLOOK !== 'undefined' ? OUTLOOK : {})[S.model]; if (!o) return null;
      let best = null, bd = 3.01 * 3600e3; o.rows.forEach(r => { const d = Math.abs(Date.parse(r.valid_utc) - ms); if (d <= bd && r.sounding_ptype) { bd = d; best = r.sounding_ptype; } });
      return best; } catch (e) { return null; }
  }

  // sampling: continuous values interpolate between hours; precip is the amount for the hour ending at each step
  const at = (arr, t) => { if (!arr || !arr.length) return null; const i = clamp(Math.floor(t), 0, arr.length - 1), j = Math.min(i + 1, arr.length - 1), k = t - Math.floor(t);
    const a = arr[i], b = arr[j]; if (a == null) return b; if (b == null) return a; return a + (b - a) * clamp(k, 0, 1); };
  const atR = (arr, t) => at(arr, t + 0.5);
  const P = (p, k, t) => at(S.D.pts[p][k], t), Dv = (p, k, t) => at(S.D.der[p][k], t), Dr = (p, k, t) => atR(S.D.der[p][k], t);
  const xBlend = x => clamp((x / S.W - 0.25) / 0.5, 0, 1);
  const PX = (k, t, x) => lerp(P(0, k, t) ?? 0, P(1, k, t) ?? 0, xBlend(x));
  const PXn = (k, t, x) => { const a = P(0, k, t), b = P(1, k, t); if (a == null && b == null) return null; return lerp(a ?? b, b ?? a, xBlend(x)); };
  const DX = (k, t, x, r) => lerp((r ? Dr : Dv)(0, k, t) ?? 0, (r ? Dr : Dv)(1, k, t) ?? 0, xBlend(x));
  const mean = (k, t, r) => ((r ? Dr : Dv)(0, k, t) + (r ? Dr : Dv)(1, k, t)) / 2;
  const windU = (spd, dir) => spd == null || dir == null ? 0 : -spd * Math.sin(dir * Math.PI / 180);   // + = blowing toward the east (right)
  const msAt = t => S.D.ms[0] + t * 3600e3;

  // ---------- sun and moon ----------
  const RAD = Math.PI / 180;
  function sunPos(ms, lat = 38.85, lon = -94.87) {
    const d = ms / 864e5 + 2440587.5 - 2451545, gq = (357.529 + 0.98560028 * d) * RAD, q = 280.459 + 0.98564736 * d;
    const L = (q + 1.915 * Math.sin(gq) + 0.02 * Math.sin(2 * gq)) * RAD, e = (23.439 - 3.6e-7 * d) * RAD;
    const ra = Math.atan2(Math.cos(e) * Math.sin(L), Math.cos(L)), dec = Math.asin(Math.sin(e) * Math.sin(L));
    const gmst = ((18.697374558 + 24.06570982441908 * d) % 24 + 24) % 24, H = (gmst * 15 + lon) * RAD - ra, la = lat * RAD;
    const el = Math.asin(Math.sin(la) * Math.sin(dec) + Math.cos(la) * Math.cos(dec) * Math.cos(H));
    let az = Math.atan2(-Math.sin(H), Math.tan(dec) * Math.cos(la) - Math.sin(la) * Math.cos(H)) / RAD; az = (az + 360) % 360;
    return {el: el / RAD, az};
  }
  const moonPhase = ms => (((ms - Date.UTC(2000, 0, 6, 18, 14)) / 864e5 / 29.530588) % 1 + 1) % 1;

  // ---------- sizing and scenery ----------
  function resize() {
    const w = wrap.clientWidth || 800, mob = w < 700, dpr = Math.min(window.devicePixelRatio || 1, mob ? 1.5 : 2);
    const h = Math.round(w * (mob ? 0.78 : 0.5));
    wrap.style.height = h + 'px';
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); g.setTransform(dpr, 0, 0, dpr, 0, 0);
    cloudCv.width = cv.width; cloudCv.height = cv.height; cg.setTransform(dpr, 0, 0, dpr, 0, 0);
    S.W = w; S.H = h; S.u = h / 400; S.ground = h * 0.8;
    $('#skTime').style.fontSize = mob ? '16px' : '20px'; $('#skCond').style.fontSize = mob ? '12px' : '14px';
    const tw = tl.clientWidth || w; tl.width = Math.round(tw * dpr); tl.height = Math.round(78 * dpr); tg.setTransform(dpr, 0, 0, dpr, 0, 0);
    buildScene(); clouds = []; drops = []; splashes = [];
    seed = 99; stars = Array.from({length: 120}, () => ({x: rnd() * w, y: rnd() * S.ground * 0.75, r: rnd() * 1.2 + 0.3, tw: rnd() * 6}));
    if (S.D) { seedClouds(); drawTimeline(); }
  }
  function buildScene() {
    seed = 42; const W = S.W, u = S.u, G = S.ground, b = [];
    const house = x => { const w = (16 + rnd() * 10) * u, h = (10 + rnd() * 5) * u; b.push({x, w, h, roof: (7 + rnd() * 4) * u, kind: 'house', win: [[x + w * 0.3, G - h * 0.55]]}); return w; };
    const block = (x, w, h) => { const win = []; for (let yy = G - h + 6 * u; yy < G - 8 * u; yy += 7 * u) for (let xx = x + 4 * u; xx < x + w - 5 * u; xx += 6 * u) if (rnd() < 0.85) win.push([xx, yy]);
      b.push({x, w, h, kind: 'block', win}); };
    // Gardner (west): houses, a water tower and a grain elevator
    for (let x = W * 0.1; x < W * 0.38; x += (22 + rnd() * 16) * u) house(x);
    b.push({x: W * 0.205, w: 14 * u, h: 44 * u, kind: 'tower', label: 'GARDNER'});
    b.push({x: W * 0.33, w: 18 * u, h: 34 * u, kind: 'elevator'});
    // New Century AirCenter (KIXD) between the towns
    b.push({x: W * 0.43, w: 44 * u, h: 16 * u, kind: 'hangar'});
    // Olathe (east): offices, houses and a water tower
    let x = W * 0.6; while (x < W * 0.94) { if (rnd() < 0.45) { const w = (22 + rnd() * 18) * u; block(x, w, (18 + rnd() * 30) * u); x += w + (4 + rnd() * 6) * u; } else x += house(x) + (5 + rnd() * 6) * u; }
    b.push({x: W * 0.83, w: 14 * u, h: 48 * u, kind: 'tower', label: 'OLATHE'});
    const trees = []; for (let i = 0; i < 26; i++) { const tx = rnd() * W; if (tx > W * 0.42 && tx < W * 0.52) continue; trees.push({x: tx, h: (14 + rnd() * 16) * u, ph: rnd() * 6, far: rnd() < 0.4}); }
    const hills = []; for (let i = 0; i <= 24; i++) hills.push(G - (6 + Math.sin(i * 0.9) * 4 + rnd() * 6) * u);
    const lamps = []; for (let lx = W * 0.07; lx < W; lx += (95 + rnd() * 60) * u) lamps.push(lx);
    const cars = Array.from({length: 7}, (_, i) => ({x: rnd() * W, dir: i % 2 ? 1 : -1, v: (40 + rnd() * 25) * u, c: ['#c92a2a', '#e9ecef', '#1971c2', '#495057', '#f08c00'][i % 5]}));
    scene = {b: b.sort((a, c) => a.h - c.h), trees, hills, lamps, cars};
  }

  // ---------- clouds ----------
  const ALT_MAX = 42000;
  const yAlt = ft => S.ground - S.ground * 0.95 * Math.pow(clamp(ft, 0, ALT_MAX) / ALT_MAX, 0.5);
  function cloudSprite(type, w, h) {
    const c = document.createElement('canvas'), dpr = Math.min(window.devicePixelRatio || 1, 2);
    c.width = Math.max(4, Math.round(w * dpr)); c.height = Math.max(4, Math.round(h * dpr)); const x = c.getContext('2d'); x.scale(dpr, dpr);
    const puff = (cx, cy, r, a = 1) => { r = Math.min(r, cx - 1, w - cx - 1, cy - 1, h - cy + r * 0.3); if (r < 2) return; const gr = x.createRadialGradient(cx, cy, 0, cx, cy, r); gr.addColorStop(0, `rgba(255,255,255,${a})`); gr.addColorStop(0.55, `rgba(255,255,255,${a * 0.85})`); gr.addColorStop(1, 'rgba(255,255,255,0)'); x.fillStyle = gr; x.beginPath(); x.arc(cx, cy, r, 0, 7); x.fill(); };
    if (type === 'cirrus') {
      x.strokeStyle = 'rgba(255,255,255,.55)'; x.lineCap = 'round';
      for (let i = 0; i < 9; i++) { const y0 = h * (0.2 + R() * 0.6), x0 = w * R() * 0.3; x.lineWidth = 1 + R() * 2.5; x.beginPath(); x.moveTo(x0, y0);
        x.bezierCurveTo(x0 + w * 0.3, y0 - h * 0.3 * R(), x0 + w * 0.5, y0 + h * 0.2, Math.min(w - 2, x0 + w * (0.5 + R() * 0.5)), y0 - h * 0.15); x.stroke(); }
      return c;
    }
    if (type === 'cb') {        // cumulonimbus: tower + anvil (anvil stretched to one side, flipped later for wind)
      const tw = w * 0.3, cx = w * 0.42;
      for (let yy = h * 0.95; yy > h * 0.18; yy -= tw * 0.16) puff(cx + (R() - 0.5) * tw * 0.4, yy, tw * (0.42 + R() * 0.18));
      for (let i = 0; i < 14; i++) puff(cx - tw * 0.3 + R() * (w - cx), h * 0.14 + R() * h * 0.06, h * 0.07 + R() * h * 0.05, 0.9);
      for (let i = 0; i < 8; i++) puff(cx + (R() - 0.5) * tw * 1.4, h * 0.82 + R() * h * 0.1, tw * 0.3, 0.9);
    } else {
      const flat = type === 'stratus' ? 0.35 : type === 'alto' ? 0.55 : 0.8, n = type === 'stratus' ? 18 : 10;
      for (let i = 0; i < n; i++) { const px = w * (0.12 + R() * 0.76), r = h * (0.22 + R() * 0.28) * (type === 'stratus' ? 1.2 : 1);
        const py = h * 0.62 - (1 - Math.abs(px / w - 0.5) * 1.6) * h * 0.3 * flat; puff(px, py, r, type === 'alto' ? 0.75 : 1); }
      x.globalCompositeOperation = 'destination-out'; x.fillStyle = 'rgba(0,0,0,1)'; x.fillRect(0, h * 0.86, w, h); x.globalCompositeOperation = 'source-over';
    }
    // shade: bright tops, grey bottoms
    x.globalCompositeOperation = 'source-atop';
    const sh = x.createLinearGradient(0, 0, 0, h); sh.addColorStop(0, 'rgba(255,255,255,0)'); sh.addColorStop(0.5, 'rgba(150,160,175,.15)'); sh.addColorStop(1, 'rgba(95,105,120,.55)');
    x.fillStyle = sh; x.fillRect(0, 0, w, h); return c;
  }
  const LAYERS = {low: {type: 'cumulus', alt: () => 0}, mid: {type: 'alto', alt: () => 9000 + R() * 9000}, high: {type: 'cirrus', alt: () => 26000 + R() * 9000}};
  function newCloud(layer, x, fadeIn) {
    const t = S.t, u = S.u, lowRate = mean('rate', t, true), cape = Math.max(P(0, 'cape', t) ?? 0, P(1, 'cape', t) ?? 0), thunder = mean('thunder', t, true);
    let type = LAYERS[layer].type, w, h, alt;
    if (layer === 'low') {
      const cov = mean('low', t), base = mean('base', t);
      if ((thunder > 0 || (cape > 600 && lowRate > 0.02)) && R() < 0.5) { type = 'cb'; const top = clamp(18000 + cape * 7, 22000, 46000);
        alt = base; h = yAlt(base) - yAlt(top); w = h * (1.1 + R() * 0.5); }
      else { type = cov > 0.8 ? 'stratus' : 'cumulus'; alt = base; w = (type === 'stratus' ? 150 + R() * 140 : 70 + R() * 90) * u; h = (type === 'stratus' ? 34 + R() * 18 : 34 + R() * 30) * u * (lowRate > 0.02 ? 1.5 : 1); }
    } else { alt = LAYERS[layer].alt(); w = (layer === 'high' ? 120 + R() * 140 : 80 + R() * 90) * u; h = (layer === 'high' ? 22 + R() * 14 : 24 + R() * 16) * u; }
    const c = {layer, type, x, alt, w, h, a: fadeIn ? 0 : 1, ta: 1, sprite: cloudSprite(type, w, h), flip: false};
    if (type === 'cb') c.flip = windU(P(1, 'wind_speed_500hPa', t), P(1, 'wind_direction_500hPa', t)) < 0;
    return c;
  }
  const layerCover = (layer, t) => clamp(mean(layer, t), 0, 1);
  const layerWind = (layer, t) => layer === 'low' ? windU(P(1, 'wind_speed_850hPa', t) ?? (P(1, 'wind_speed_10m', t) ?? 0) * 1.5, P(1, 'wind_direction_850hPa', t) ?? P(1, 'wind_direction_10m', t))
    : windU(P(1, 'wind_speed_500hPa', t) ?? 40, P(1, 'wind_direction_500hPa', t) ?? 270) * (layer === 'high' ? 1.3 : 1);
  function covered(layer) { return clouds.filter(c => c.layer === layer).reduce((s, c) => s + c.w * c.ta * (c.type === 'cirrus' ? 0.6 : 0.75), 0) / S.W; }
  function seedClouds() { clouds = []; ['high', 'mid', 'low'].forEach(L => { let guard = 0; while (covered(L) < layerCover(L, S.t) * 1.05 && guard++ < 40) clouds.push(newCloud(L, R() * S.W * 1.1 - S.W * 0.05, false)); }); }
  function updateClouds(dt) {
    const t = S.t;
    ['high', 'mid', 'low'].forEach(L => {
      const want = layerCover(L, t) * 1.05, have = covered(L), wu = layerWind(L, t), mine = clouds.filter(c => c.layer === L && c.ta > 0);
      if (have < want - 0.06) { const big = want - have > 0.25 || Math.abs(wu) < 4;
        clouds.push(newCloud(L, big ? R() * S.W : (wu > 0 ? -S.W * 0.15 : S.W * 1.05), true)); }
      else if (have > want + 0.1 && mine.length) mine[Math.floor(R() * mine.length)].ta = 0;
      // turn fair-weather cumulus into storms (or back) as the forecast changes
      const stormy = mean('thunder', t, true) > 0 || (Math.max(P(0, 'cape', t) ?? 0, P(1, 'cape', t) ?? 0) > 600 && mean('rate', t, true) > 0.02);
      if (L === 'low' && !stormy) clouds.forEach(c => { if (c.type === 'cb') c.ta = 0; });
    });
    clouds.forEach(c => { const wu = layerWind(c.layer, t); c.x += wu * S.W / 700 * dt * (c.layer === 'high' ? 0.6 : 1);
      c.a += (c.ta - c.a) * Math.min(1, dt * 0.8);
      if (c.layer === 'low' && c.type !== 'cb') c.alt += (mean('base', t) - c.alt) * Math.min(1, dt * 0.3); });
    clouds = clouds.filter(c => !(c.ta === 0 && c.a < 0.02) && c.x > -c.w * 1.3 && c.x < S.W + c.w * 1.3);
  }
  function cloudDensity(nb = 48) {       // where is the cloud over the ground? (for placing rain shafts and lightning)
    const bins = new Array(nb).fill(0);
    clouds.forEach(c => { if (c.layer === 'high') return; const wt = c.a * (c.type === 'cb' ? 3 : c.layer === 'low' ? 1 : 0.4);
      const x0 = c.type === 'cb' ? c.x + c.w * (c.flip ? 0.58 - 0.5 : 0.42 - 0.5) - c.w * 0.2 : c.x - c.w * 0.42, x1 = c.type === 'cb' ? x0 + c.w * 0.4 : c.x + c.w * 0.42;
      for (let i = Math.max(0, Math.floor(x0 / S.W * nb)); i <= Math.min(nb - 1, Math.floor(x1 / S.W * nb)); i++) bins[i] += wt; });
    return bins;
  }

  // ---------- precipitation ----------
  const MAXD = 2400;
  function spawnPrecip(dt) {
    const t = S.t, bins = cloudDensity(), tot = bins.reduce((a, b) => a + b, 0) || 1, nb = bins.length;
    const sfcU = windU(lerp(P(0, 'wind_speed_10m', t) ?? 0, P(1, 'wind_speed_10m', t) ?? 0, 0.5), P(1, 'wind_direction_10m', t));
    for (let i = 0; i < nb; i++) {
      const x = (i + 0.5) / nb * S.W, rate = DX('rate', t, x, true); if (rate < 0.002) continue;
      const share = clamp(0.35 / nb + 0.65 * bins[i] / tot, 0, 1);
      const sF = DX('snowF', t, x, true), zF = DX('fzraF', t, x, true), pF = DX('sleetF', t, x, true);
      const n = rate * (sF > 0.5 ? 9000 : 4200) * share * dt, k = Math.floor(n) + (R() < n % 1 ? 1 : 0);
      for (let j = 0; j < Math.min(k, 40) && drops.length < MAXD; j++) {
        const r = R(), type = r < sF ? 'snow' : r < sF + pF ? 'sleet' : r < sF + pF + zF ? 'fzra' : 'rain';
        const baseY = yAlt(DX('base', t, x)) + 6 * S.u;
        drops.push({x: x + (R() - 0.5) * S.W / nb, y: baseY - R() * 10 * S.u, type, vx: sfcU * S.u * (type === 'snow' ? 1.6 : 2.6), ph: R() * 6,
          vy: (type === 'snow' ? 45 + R() * 25 : type === 'sleet' ? 330 + R() * 60 : 520 + R() * 160) * S.u, heavy: rate > 0.25});
      }
    }
  }
  function updatePrecip(dt) {
    const G = S.ground;
    drops.forEach(d => { d.y += d.vy * dt; d.x += d.vx * dt + (d.type === 'snow' ? Math.sin(d.ph += dt * 2.2) * 14 * S.u * dt : 0);
      if (d.y >= G + (d.x % 7) * S.u * 0.6) { d.dead = true;
        if (d.type !== 'snow' && splashes.length < 300 && R() < 0.5) splashes.push({x: d.x, y: G + (d.x % 7) * S.u * 0.6, a: 1, type: d.type, vy: -60 * S.u}); } });
    drops = drops.filter(d => !d.dead && d.x > -20 && d.x < S.W + 20);
    splashes.forEach(s => { s.a -= dt * 4; if (s.type === 'sleet') { s.y += s.vy * dt; s.vy += 600 * S.u * dt; } });
    splashes = splashes.filter(s => s.a > 0);
  }

  // ---------- lightning ----------
  function updateLightning(dt) {
    const th = mean('thunder', S.t, true); flash = Math.max(0, flash - dt * 3.5);
    bolts.forEach(b => b.life -= dt); bolts = bolts.filter(b => b.life > 0);
    if (th <= 0) return;
    const cape = Math.max(P(0, 'cape', S.t) ?? 0, P(1, 'cape', S.t) ?? 0);
    if (R() < dt * (0.35 + th * 0.6 + cape / 2500)) {
      const cbs = clouds.filter(c => c.type === 'cb' && c.a > 0.5), c = cbs.length ? cbs[Math.floor(R() * cbs.length)] : null;
      const x0 = c ? c.x + (c.flip ? 0.08 : -0.08) * c.w + (R() - 0.5) * c.w * 0.25 : R() * S.W, y0 = yAlt(c ? c.alt : mean('base', S.t)) - 4 * S.u;
      const pts = [[x0, y0]], toGround = R() < 0.6; let x = x0, y = y0; const yEnd = toGround ? S.ground : y0 + (40 + R() * 60) * S.u;
      while (y < yEnd) { y += (8 + R() * 14) * S.u; x += (R() - 0.5) * 22 * S.u; pts.push([x, Math.min(y, yEnd)]); }
      const br = []; for (let i = 2; i < pts.length - 2; i++) if (R() < 0.25) { let bx = pts[i][0], by = pts[i][1]; const seg = [[bx, by]]; for (let k = 0; k < 4; k++) { bx += (R() - 0.3) * 18 * S.u; by += (6 + R() * 10) * S.u; seg.push([bx, by]); } br.push(seg); }
      bolts.push({pts, br, life: 0.28}); flash = Math.max(flash, toGround ? 0.55 : 0.3);
    }
  }

  // ---------- drawing ----------
  const mix = (a, b, k) => a.map((v, i) => Math.round(lerp(v, b[i], k)));
  const rgb = (c, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
  function lighting(t) {
    const sun = sunPos(msAt(t)), el = sun.el, day = smooth(-7, 6, el), twi = clamp(1 - Math.abs(el - 1) / 9, 0, 1) * (el > -10 ? 1 : 0);
    const over = clamp(Math.max(mean('low', t), mean('mid', t) * 0.8), 0, 1), wet = clamp(mean('rate', t, true) * 6, 0, 1);
    const gloom = clamp(over * 0.55 + wet * 0.35 + mean('thunder', t, true) * 0.35, 0, 0.9);
    return {sun, el, day, twi, over, gloom, light: clamp(day * (1 - gloom * 0.6), 0.08, 1)};
  }
  function drawSky(Lt) {
    const W = S.W, G = S.ground, d = Lt.day, k = Lt.gloom;
    let top = mix([6, 10, 22], [40, 104, 196], d), hor = mix([16, 26, 46], [150, 196, 235], d);
    if (Lt.twi > 0) { hor = mix(hor, [242, 140, 76], Lt.twi * 0.75 * (1 - k)); top = mix(top, [60, 62, 120], Lt.twi * 0.35); }
    const grey = mix([22, 26, 32], [128, 136, 146], d);
    top = mix(top, grey, k); hor = mix(hor, mix(grey, [170, 176, 184], d * 0.5), k);
    const gr = g.createLinearGradient(0, 0, 0, G); gr.addColorStop(0, rgb(top)); gr.addColorStop(1, rgb(hor)); g.fillStyle = gr; g.fillRect(0, 0, W, G + 2);
    // stars
    const sa = clamp((-Lt.el - 6) / 8, 0, 1) * (1 - Lt.over) * (1 - k);
    if (sa > 0.02) { const now = performance.now() / 1000; stars.forEach(s => { g.fillStyle = `rgba(255,255,255,${sa * (0.55 + 0.45 * Math.sin(now * 1.3 + s.tw))})`; g.fillRect(s.x, s.y, s.r, s.r); }); }
    // sun
    const pos = (el, az) => [W * (0.5 - (az - 180) / 220), G - (el / 72) * G * 0.95];
    if (Lt.el > -2) { const [sx, sy] = pos(Lt.el, Lt.sun.az), r = 14 * S.u, vis = 1 - Lt.over * 0.75;
      const gl = g.createRadialGradient(sx, sy, 0, sx, sy, r * 6); gl.addColorStop(0, `rgba(255,236,170,${0.55 * vis})`); gl.addColorStop(1, 'rgba(255,236,170,0)');
      g.fillStyle = gl; g.beginPath(); g.arc(sx, sy, r * 6, 0, 7); g.fill();
      g.fillStyle = `rgba(255,${Math.round(lerp(170, 244, clamp(Lt.el / 15, 0, 1)))},${Math.round(lerp(90, 200, clamp(Lt.el / 15, 0, 1)))},${vis})`; g.beginPath(); g.arc(sx, sy, r, 0, 7); g.fill(); }
    // moon (rides roughly opposite the sun, offset by its phase)
    const ph = moonPhase(msAt(S.t)), mp = sunPos(msAt(S.t) - ph * 24.84 * 3600e3);
    if (mp.el > -1 && ph > 0.04 && ph < 0.96) { const [mx, my] = pos(mp.el, mp.az), r = 9 * S.u, a = (1 - Lt.over * 0.8) * (1 - Lt.day * 0.6);
      g.save(); g.globalAlpha = a; g.fillStyle = '#e9ecef'; g.beginPath(); g.arc(mx, my, r, 0, 7); g.fill();
      const lit = (1 - Math.cos(2 * Math.PI * ph)) / 2; g.fillStyle = rgb(top, 0.92); g.beginPath();      // shadow side
      if (ph < 0.5) { g.arc(mx, my, r, Math.PI / 2, -Math.PI / 2); g.ellipse(mx, my, r * Math.abs(1 - 2 * lit), r, 0, -Math.PI / 2, Math.PI / 2, lit > 0.5); }
      else { g.arc(mx, my, r, -Math.PI / 2, Math.PI / 2); g.ellipse(mx, my, r * Math.abs(1 - 2 * lit), r, 0, Math.PI / 2, -Math.PI / 2, lit > 0.5); }
      g.fill(); g.restore(); }
  }
  function drawClouds(Lt) {
    const W = S.W, H = S.H; cg.clearRect(0, 0, W, H);
    // a solid overcast deck under heavy low cover, so 100% really looks like 100%
    const deck = clamp((mean('low', S.t) - 0.78) / 0.22, 0, 1);
    if (deck > 0) { const yb = yAlt(mean('base', S.t)), dh = (40 + mean('rate', S.t, true) * 90) * S.u;
      const gr = cg.createLinearGradient(0, yb - dh, 0, yb + 6 * S.u); gr.addColorStop(0, 'rgba(235,238,242,0)'); gr.addColorStop(0.3, `rgba(225,229,235,${deck * 0.55})`); gr.addColorStop(0.6, `rgba(205,210,218,${deck * 0.9})`); gr.addColorStop(1, `rgba(150,158,170,${deck * 0.95})`);
      cg.fillStyle = gr; cg.fillRect(0, yb - dh, W, dh + 6 * S.u); }
    // rain curtains hanging under storm towers and heavy showers
    clouds.forEach(c => { if (c.layer !== 'low' || c.a < 0.3) return; const r = DX('rate', S.t, c.x, true); if (r < 0.08) return;
      const cx = c.type === 'cb' ? c.x + (c.flip ? 0.08 : -0.08) * c.w : c.x, hw = (c.type === 'cb' ? 0.17 : 0.3) * c.w, yb = yAlt(c.alt) - 4 * S.u;
      const a = clamp(r * 1.4, 0.12, 0.6) * c.a, gr = cg.createLinearGradient(0, yb, 0, S.ground);
      gr.addColorStop(0, `rgba(120,130,145,${a})`); gr.addColorStop(1, `rgba(120,130,145,${a * 0.45})`); cg.fillStyle = gr;
      cg.beginPath(); cg.moveTo(cx - hw, yb); cg.lineTo(cx + hw, yb); cg.lineTo(cx + hw * 0.8 + 10 * S.u, S.ground); cg.lineTo(cx - hw * 0.8 + 10 * S.u, S.ground); cg.fill(); });
    const order = {high: 0, mid: 1, low: 2};
    clouds.slice().sort((a, b) => order[a.layer] - order[b.layer]).forEach(c => {
      const y = c.type === 'cb' ? yAlt(c.alt) - c.h * 0.95 : yAlt(c.alt) - c.h * 0.86;
      cg.globalAlpha = clamp(c.a, 0, 1) * (c.layer === 'mid' ? 0.85 : 1);
      if (c.flip) { cg.save(); cg.translate(c.x, 0); cg.scale(-1, 1); cg.drawImage(c.sprite, -c.w / 2, y, c.w, c.h); cg.restore(); }
      else cg.drawImage(c.sprite, c.x - c.w / 2, y, c.w, c.h); });
    cg.globalAlpha = 1;
    // light the clouds for time of day and storminess
    cg.globalCompositeOperation = 'source-atop';
    const night = 1 - Lt.day, storm = clamp(mean('rate', S.t, true) * 4 + mean('thunder', S.t, true) * 0.5, 0, 1);
    if (night > 0.02) { cg.fillStyle = `rgba(14,18,30,${0.78 * night})`; cg.fillRect(0, 0, W, H); }
    if (Lt.twi > 0.05) { cg.fillStyle = `rgba(255,140,90,${0.32 * Lt.twi * Lt.day})`; cg.fillRect(0, 0, W, H); }
    if (storm > 0.02) { cg.fillStyle = `rgba(52,58,70,${0.5 * storm * (0.4 + 0.6 * Lt.day)})`; cg.fillRect(0, 0, W, H); }
    if (flash > 0) { cg.fillStyle = `rgba(230,235,255,${flash * 0.8})`; cg.fillRect(0, 0, W, H); }
    cg.globalCompositeOperation = 'source-over';
    g.drawImage(cloudCv, 0, 0, W, H);
  }
  function seasonGrass() { const m = new Date(msAt(S.t)).getMonth(); return m <= 1 || m === 11 ? [118, 104, 70] : m <= 4 ? [92, 140, 70] : m <= 8 ? [78, 128, 58] : [130, 112, 66]; }
  function drawGround(Lt, dt) {
    const W = S.W, H = S.H, G = S.ground, u = S.u, L = Lt.light, sc = scene;
    // distant hills
    const hillC = mix([18, 24, 32], mix([88, 104, 110], [70, 78, 86], Lt.gloom), L);
    g.fillStyle = rgb(hillC); g.beginPath(); g.moveTo(0, G); sc.hills.forEach((y, i) => g.lineTo(i / (sc.hills.length - 1) * W, y)); g.lineTo(W, G); g.fill();
    // ground with snow, ice and wet shine blended across the scene
    const grass = mix([14, 16, 14], seasonGrass(), L);
    g.fillStyle = rgb(grass); g.fillRect(0, G, W, H - G);
    const band = (fn, y0, h) => { const gr = g.createLinearGradient(0, 0, W, 0); let any = false;
      for (let i = 0; i <= 12; i++) { const c = fn(i / 12 * W); if (c[3] > 0.01) any = true; gr.addColorStop(i / 12, rgb(c, c[3])); }
      if (any) { g.fillStyle = gr; g.fillRect(0, y0, W, h); } };
    band(x => [20, 30, 40, DX('wet', S.t, x) * 0.35], G, H - G);
    const sn = mix([40, 46, 58], [236, 241, 247], L), maxDep = Math.max(DX('depth', S.t, 0), DX('depth', S.t, W));
    if (maxDep > 0.05) { const th = clamp(maxDep, 0, 14) * 1.3 * u + 2 * u; band(x => { const d = DX('depth', S.t, x); return [...sn, d > 0.05 ? clamp(d / 1.2, 0.35, 1) : 0]; }, G - th * 0.35, H - G + th * 0.35); }
    band(x => [190, 225, 255, clamp(DX('ice', S.t, x) * 2.5, 0, 0.45) * (0.4 + 0.6 * L)], G, 3 * u);
    // road (I-35 runs between the towns) with traffic
    const roadY = G + (H - G) * 0.42;
    g.fillStyle = rgb(mix([20, 22, 26], [70, 74, 80], L)); g.fillRect(0, roadY, W, 9 * u);
    const roadSnow = DX('depth', S.t, W / 2); if (roadSnow > 0.3) { g.fillStyle = `rgba(230,235,242,${clamp(roadSnow / 4, 0.15, 0.7) * (0.3 + 0.7 * L)})`; g.fillRect(0, roadY, W, 9 * u); }
    g.strokeStyle = rgb(mix([60, 60, 40], [230, 200, 90], L), 0.7); g.setLineDash([10 * u, 12 * u]); g.lineWidth = 1; g.beginPath(); g.moveTo(0, roadY + 4.5 * u); g.lineTo(W, roadY + 4.5 * u); g.stroke(); g.setLineDash([]);
    const slow = 1 - clamp(roadSnow / 3 + DX('ice', S.t, W / 2) * 2 + clamp(1 - (PXn('visibility', S.t, W / 2) ?? 10) / 1, 0, 1) * 0.5, 0, 0.7), night = 1 - Lt.day;
    sc.cars.forEach(c => { c.x += c.dir * c.v * slow * dt; if (c.x > W + 30) c.x = -30; if (c.x < -30) c.x = W + 30;
      const cy = roadY + (c.dir > 0 ? 5.5 : 0.6) * u, cw = 13 * u;
      g.fillStyle = rgb(mix([20, 20, 24], c.c.match(/\w\w/g).map(h => parseInt(h, 16)), L)); g.fillRect(c.x - cw / 2, cy - 2.6 * u, cw, 3.6 * u); g.fillRect(c.x - cw * 0.28, cy - 4.6 * u, cw * 0.5, 2.2 * u);
      if (night > 0.3) { const fx = c.x + c.dir * cw / 2; g.fillStyle = `rgba(255,244,200,${night})`; g.fillRect(fx - (c.dir > 0 ? 0 : 1.5 * u), cy - 1.8 * u, 1.5 * u, 1.3 * u);
        const beam = g.createLinearGradient(fx, 0, fx + c.dir * 40 * u, 0); beam.addColorStop(0, `rgba(255,240,190,${0.35 * night})`); beam.addColorStop(1, 'rgba(255,240,190,0)');
        g.fillStyle = beam; g.beginPath(); g.moveTo(fx, cy - 1.5 * u); g.lineTo(fx + c.dir * 40 * u, cy - 5 * u); g.lineTo(fx + c.dir * 40 * u, cy + 2.5 * u); g.fill();
        g.fillStyle = `rgba(255,60,60,${night})`; g.fillRect(c.x - c.dir * cw / 2 - (c.dir > 0 ? 1.2 * u : 0), cy - 1.8 * u, 1.2 * u, 1.2 * u); } });
    // buildings
    const bc = mix([12, 15, 22], mix([96, 108, 124], [84, 90, 100], Lt.gloom), L), bc2 = mix([16, 20, 28], [122, 134, 150], L), win = clamp((1 - Lt.day) * 1.2, 0, 1);
    const roofSnow = DX('depth', S.t, W / 2) > 0.2, snowC = rgb(mix([46, 52, 64], [238, 242, 248], L));
    sc.b.forEach(b => {
      const x = b.x, G0 = G, dep = DX('depth', S.t, x);
      g.fillStyle = rgb(b.kind === 'block' ? bc2 : bc);
      if (b.kind === 'house') { g.fillRect(x, G0 - b.h, b.w, b.h); g.beginPath(); g.moveTo(x - 2 * u, G0 - b.h); g.lineTo(x + b.w / 2, G0 - b.h - b.roof); g.lineTo(x + b.w + 2 * u, G0 - b.h); g.fill();
        if (dep > 0.2) { g.strokeStyle = snowC; g.lineWidth = clamp(dep, 1, 6) * 0.7 * u; g.beginPath(); g.moveTo(x - 2 * u, G0 - b.h - 1); g.lineTo(x + b.w / 2, G0 - b.h - b.roof - 1); g.lineTo(x + b.w + 2 * u, G0 - b.h - 1); g.stroke(); } }
      else if (b.kind === 'block') { g.fillRect(x, G0 - b.h, b.w, b.h); if (dep > 0.2 || roofSnow) { g.fillStyle = snowC; g.fillRect(x, G0 - b.h - clamp(dep, 0.5, 6) * 0.6 * u, b.w, clamp(dep, 0.5, 6) * 0.6 * u); } }
      else if (b.kind === 'tower') { const tw = b.w, cx = x + tw / 2; g.fillRect(cx - 1.5 * u, G0 - b.h * 0.7, 3 * u, b.h * 0.7);
        g.strokeStyle = rgb(bc); g.lineWidth = 1.4 * u; g.beginPath(); g.moveTo(cx - tw * 0.45, G0); g.lineTo(cx - tw * 0.25, G0 - b.h * 0.68); g.moveTo(cx + tw * 0.45, G0); g.lineTo(cx + tw * 0.25, G0 - b.h * 0.68); g.stroke();
        g.beginPath(); g.ellipse(cx, G0 - b.h * 0.8, tw * 0.95, b.h * 0.15, 0, 0, 7); g.fill();
        g.fillStyle = rgb(mix([150, 160, 175], [255, 255, 255], L), 0.85); g.font = `700 ${Math.max(6, 4.2 * u)}px system-ui`; g.textAlign = 'center'; g.fillText(b.label, cx, G0 - b.h * 0.78);
        if (win > 0.3) { g.fillStyle = `rgba(255,60,60,${win * (0.5 + 0.5 * Math.sin(performance.now() / 500))})`; g.fillRect(cx - 1, G0 - b.h * 0.97, 2.2, 2.2); } }
      else if (b.kind === 'elevator') { for (let i = 0; i < 3; i++) g.fillRect(x + i * b.w / 3, G0 - b.h, b.w / 3 - 1.5 * u, b.h); g.fillRect(x + b.w * 0.25, G0 - b.h - 10 * u, b.w * 0.3, 10 * u); }
      else if (b.kind === 'hangar') { g.beginPath(); g.moveTo(x, G0); g.lineTo(x, G0 - b.h * 0.6); g.quadraticCurveTo(x + b.w / 2, G0 - b.h * 1.25, x + b.w, G0 - b.h * 0.6); g.lineTo(x + b.w, G0); g.fill();
        g.fillStyle = rgb(mix([150, 160, 175], [255, 255, 255], L), 0.8); g.font = `600 ${Math.max(6, 4 * u)}px system-ui`; g.textAlign = 'center'; g.fillText('KIXD', x + b.w / 2, G0 - b.h * 0.3); }
      if (b.win && win > 0.05) { g.fillStyle = `rgba(255,214,120,${win * 0.85})`; b.win.forEach(([wx, wy], i) => { if ((i * 7 + Math.floor(S.t / 3)) % 5) g.fillRect(wx, wy, 2.6 * u, 2.8 * u); }); }
    });
    // street lights at night
    if (win > 0.2) sc.lamps.forEach(lx => { const gl = g.createRadialGradient(lx, roadY - 12 * u, 0, lx, roadY - 12 * u, 11 * u); gl.addColorStop(0, `rgba(255,205,130,${0.4 * win})`); gl.addColorStop(1, 'rgba(255,200,120,0)'); g.fillStyle = gl; g.fillRect(lx - 11 * u, roadY - 23 * u, 22 * u, 22 * u);
      g.fillStyle = rgb(bc); g.fillRect(lx - 0.6 * u, roadY - 12 * u, 1.2 * u, 12 * u); });
    // trees sway with the wind and gusts
    const now = performance.now() / 1000, sfc = PX('wind_speed_10m', S.t, W / 2) ?? 0, gust = PX('wind_gusts_10m', S.t, W / 2) ?? sfc, uDir = Math.sign(windU(1, P(1, 'wind_direction_10m', S.t) ?? 270)) || 1;
    const bare = seasonGrass()[1] < 110;
    sc.trees.forEach(tr => { const dep = DX('depth', S.t, tr.x), sway = uDir * (sfc * 0.012 + Math.sin(now * (1.2 + gust / 20) + tr.ph) * (0.02 + (gust - sfc) * 0.004 + sfc * 0.002)), base = tr.far ? G - 2 * u : G;
      const h = tr.far ? tr.h * 0.6 : tr.h, top = [tr.x + Math.sin(sway) * h, base - Math.cos(sway) * h];
      g.strokeStyle = rgb(mix([10, 12, 12], [70, 54, 40], L)); g.lineWidth = (tr.far ? 1.4 : 2.2) * u; g.beginPath(); g.moveTo(tr.x, base); g.quadraticCurveTo(tr.x, base - h * 0.5, top[0], top[1]); g.stroke();
      if (bare) { g.lineWidth = 0.9 * u; for (let k = 0; k < 4; k++) { const f = 0.45 + k * 0.14, bx = lerp(tr.x, top[0], f), by = lerp(base, top[1], f); g.beginPath(); g.moveTo(bx, by); g.lineTo(bx + (k % 2 ? 1 : -1) * h * 0.28 + sway * h * 0.4, by - h * 0.18); g.stroke(); } }
      else { g.fillStyle = rgb(mix([8, 14, 10], [52, 104, 52], L)); [[0, 0, 0.36], [-0.22, 0.12, 0.28], [0.22, 0.12, 0.28]].forEach(([ox, oy, r]) => { g.beginPath(); g.arc(top[0] + ox * h, top[1] + oy * h, r * h, 0, 7); g.fill(); }); }
      if (dep > 0.3) { g.fillStyle = snowC; g.beginPath(); g.arc(top[0], top[1] + 1, h * (bare ? 0.08 : 0.22), Math.PI, 0); g.fill(); } });
    // windsock at New Century (points the way the wind blows)
    const wx = W * 0.505, wy = G - 30 * u, ws = PX('wind_speed_10m', S.t, wx) ?? 0, ux = windU(1, P(1, 'wind_direction_10m', S.t) ?? 270), dir = ux >= 0 ? 1 : -1;
    const ext = clamp(ws / 15, 0.1, 1), droop = (1 - ext) * 14 * u, flap = Math.sin(now * (3 + ws / 4)) * 1.5 * u * ext;
    g.strokeStyle = rgb(mix([30, 30, 30], [180, 180, 180], L)); g.lineWidth = 1.3 * u; g.beginPath(); g.moveTo(wx, G); g.lineTo(wx, wy); g.stroke();
    const len = 20 * u; for (let k = 0; k < 4; k++) { const a0 = k / 4, a1 = (k + 1) / 4; g.fillStyle = k % 2 ? rgb(mix([40, 40, 40], [245, 245, 245], L)) : rgb(mix([50, 20, 0], [245, 110, 20], L));
      g.beginPath(); g.moveTo(wx + dir * len * a0 * ext, wy + droop * a0 * a0 + flap * a0 - 3 * u * (1 - a0 * 0.5)); g.lineTo(wx + dir * len * a1 * ext, wy + droop * a1 * a1 + flap * a1 - 3 * u * (1 - a1 * 0.5));
      g.lineTo(wx + dir * len * a1 * ext, wy + droop * a1 * a1 + flap * a1 + 3 * u * (1 - a1 * 0.5)); g.lineTo(wx + dir * len * a0 * ext, wy + droop * a0 * a0 + flap * a0 + 3 * u * (1 - a0 * 0.5)); g.fill(); }
    // blowing snow / leaves when it's gusty
    if (gust > 25 && R() < dt * (gust - 20) * 0.6) drops.push({x: dir > 0 ? -5 : W + 5, y: G - R() * 30 * u, type: DX('depth', S.t, W / 2) > 0.3 ? 'blow' : 'leaf', vx: dir * (gust * 6 + R() * 60) * u, vy: (R() - 0.5) * 20 * u, ph: R() * 6});
    return roadY;
  }
  function drawPrecip(Lt) {
    const u = S.u, L = Lt.light;
    const rainC = rgb(mix([130, 150, 180], [205, 220, 240], L), 0.7), fzC = rgb(mix([120, 160, 200], [170, 225, 255], L), 0.8);
    g.lineCap = 'round';
    [['rain', rainC, 1.2], ['fzra', fzC, 1.3]].forEach(([tp, col, lw]) => { g.strokeStyle = col; g.lineWidth = lw * u * 0.6; g.beginPath();
      drops.forEach(d => { if (d.type !== tp) return; const k = 0.024 * (d.heavy ? 1.6 : 1); g.moveTo(d.x, d.y); g.lineTo(d.x - d.vx * k, d.y - d.vy * k); }); g.stroke(); });
    g.fillStyle = rgb(mix([150, 155, 165], [250, 252, 255], L), 0.92);
    g.beginPath(); drops.forEach(d => { if (d.type === 'snow') { const r = Math.max(1.3, 1.3 * u); g.moveTo(d.x + r, d.y); g.arc(d.x, d.y, r, 0, 7); } }); g.fill();
    g.fillStyle = rgb(mix([150, 160, 175], [235, 240, 250], L));
    drops.forEach(d => { if (d.type === 'sleet') g.fillRect(d.x - 0.8 * u, d.y - 0.8 * u, 1.6 * u, 1.6 * u); });
    drops.forEach(d => { if (d.type === 'blow') { g.fillStyle = `rgba(240,244,250,${0.5 * (0.3 + 0.7 * L)})`; g.fillRect(d.x, d.y, 3 * u, 1 * u); }
      if (d.type === 'leaf') { g.fillStyle = rgb(mix([30, 24, 10], [160, 110, 50], L)); g.fillRect(d.x, d.y, 2 * u, 1.4 * u); } });
    splashes.forEach(s => { if (s.type === 'sleet') { g.fillStyle = `rgba(230,235,245,${s.a})`; g.fillRect(s.x, s.y - 2 * u, 1.4 * u, 1.4 * u); }
      else { g.strokeStyle = s.type === 'fzra' ? `rgba(180,225,255,${s.a})` : `rgba(200,215,235,${s.a * 0.6})`; g.lineWidth = 0.8 * u; g.beginPath(); g.ellipse(s.x, s.y, 3 * u * (1.4 - s.a), 0.9 * u, 0, Math.PI, 0); g.stroke(); } });
    bolts.forEach(b => { const a = clamp(b.life / 0.28, 0, 1) * (0.6 + 0.4 * Math.sin(performance.now() / 18));
      g.strokeStyle = `rgba(210,220,255,${a * 0.35})`; g.lineWidth = 6 * u; g.beginPath(); b.pts.forEach(([x, y], i) => i ? g.lineTo(x, y) : g.moveTo(x, y)); g.stroke();
      g.strokeStyle = `rgba(255,255,255,${a})`; g.lineWidth = 1.6 * u; g.beginPath(); b.pts.forEach(([x, y], i) => i ? g.lineTo(x, y) : g.moveTo(x, y)); g.stroke();
      g.lineWidth = 0.8 * u; b.br.forEach(s => { g.beginPath(); s.forEach(([x, y], i) => i ? g.lineTo(x, y) : g.moveTo(x, y)); g.stroke(); }); });
  }
  function drawFog(Lt) {
    // fog as one smooth layer: thickness and density vary across the scene without strip seams
    const N = 24, c = mix([40, 46, 54], [205, 210, 216], Lt.light), vis = []; let any = false;
    for (let i = 0; i <= N; i++) { const v = PXn('visibility', S.t, i / N * S.W); vis.push(v); if (v != null && v <= 4) any = true; }
    if (any) {
      const dens = vis.map(v => v == null || v > 4 ? 0 : clamp((4 - v) / 3.6, 0, 0.92)), topY = i => S.ground - (40 + (dens[i] / 0.92) * 3.6 * 30) * S.u;
      const top = Math.min(...dens.map((_, i) => topY(i)));
      // build the fog on its own layer (so softening its top edge can't erase the sky), then lay it over the scene
      if (fogCv.width !== cv.width || fogCv.height !== cv.height) { fogCv.width = cv.width; fogCv.height = cv.height; }
      const f = fogCv.getContext('2d'); f.setTransform(cv.width / S.W, 0, 0, cv.height / S.H, 0, 0); f.clearRect(0, 0, S.W, S.H);
      const fx = f.createLinearGradient(0, 0, S.W, 0); dens.forEach((a, i) => fx.addColorStop(i / N, rgb(c, a)));
      f.save(); f.beginPath(); f.moveTo(0, S.H); dens.forEach((_, i) => f.lineTo(i / N * S.W, topY(i))); f.lineTo(S.W, S.H); f.closePath(); f.clip();
      f.fillStyle = fx; f.fillRect(0, top, S.W, S.H - top); f.restore();
      const gy = f.createLinearGradient(0, top, 0, S.ground); gy.addColorStop(0, 'rgba(0,0,0,1)'); gy.addColorStop(0.55, 'rgba(0,0,0,0)');   // soft top edge
      f.globalCompositeOperation = 'destination-out'; f.fillStyle = gy; f.fillRect(0, top, S.W, S.ground - top); f.globalCompositeOperation = 'source-over';
      g.drawImage(fogCv, 0, 0, S.W, S.H);
    }
    if (flash > 0) { g.fillStyle = `rgba(225,232,255,${flash * 0.35})`; g.fillRect(0, 0, S.W, S.H); }
  }
  function drawLabels() {
    const u = S.u; g.textAlign = 'center'; g.font = `700 ${Math.max(11, 7.5 * u)}px system-ui`;
    PTS.forEach((p, i) => { const x = i ? S.W * 0.75 : S.W * 0.25, T = P(i, 'temperature_2m', S.t), y = S.H - 8 * u;
      g.fillStyle = 'rgba(0,0,0,.55)'; const txt = `${p.name} ${T == null ? '–' : Math.round(T) + '°F'}`, w = g.measureText(txt).width + 14;
      g.beginPath(); g.roundRect ? g.roundRect(x - w / 2, y - 9 * u, w, 12 * u, 6) : g.rect(x - w / 2, y - 9 * u, w, 12 * u); g.fill(); g.fillStyle = '#fff'; g.fillText(txt, x, y - 0.5 * u); });
  }

  // ---------- HUD + timeline ----------
  const WMO = {0: 'Clear', 1: 'Mostly clear', 2: 'Partly cloudy', 3: 'Cloudy', 45: 'Fog', 48: 'Freezing fog', 51: 'Light drizzle', 53: 'Drizzle', 55: 'Heavy drizzle',
    56: 'Freezing drizzle', 57: 'Freezing drizzle', 61: 'Light rain', 63: 'Rain', 65: 'Heavy rain', 66: 'Freezing rain', 67: 'Heavy freezing rain', 71: 'Light snow',
    73: 'Snow', 75: 'Heavy snow', 77: 'Snow grains', 80: 'Rain showers', 81: 'Rain showers', 82: 'Heavy downpours', 85: 'Snow showers', 86: 'Heavy snow showers',
    95: 'Thunderstorms', 96: 'Thunderstorms with hail', 99: 'Severe storms with hail'};
  const cmp = d => d == null ? '' : ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'][Math.round(d / 45) % 8];
  const fmtT = ms => new Date(ms).toLocaleString('en-US', {timeZone: 'America/Chicago', weekday: 'short', hour: 'numeric', minute: '2-digit'});
  function hud() {
    const t = S.t, i = 1, code = S.D.pts[i].weather_code[Math.min(Math.round(t + 0.5), S.hours)] ?? 0;
    let cond = WMO[code] || '';
    const sl = Dr(i, 'sleetF', t), fz = Dr(i, 'fzraF', t), rate = Dr(i, 'rate', t);
    if (rate > 0.005 && sl > 0.3) cond = sl > 0.6 ? 'Sleet' : cond + ' and sleet';
    else if (rate > 0.005 && fz > 0.5 && !/[Ff]reezing/.test(cond)) cond = 'Freezing rain';
    const T = P(i, 'temperature_2m', t), F = P(i, 'apparent_temperature', t), ws = P(i, 'wind_speed_10m', t), wg = P(i, 'wind_gusts_10m', t), wd = P(i, 'wind_direction_10m', t);
    const dep = Dv(i, 'depth', t), vis = P(i, 'visibility', t);
    $('#skTime').innerHTML = `${fmtT(msAt(t)).replace(',', '')} <span style="font-size:13px;color:${cfg.obs ? '#e6edf3' : MCOL[S.model]};font-weight:700;margin-left:6px">${cfg.label || S.model}</span>`;
    $('#skCond').textContent = [cond, T == null ? '' : `${Math.round(T)}°F` + (F != null && Math.abs(F - T) >= 2 ? ` (feels ${Math.round(F)}°)` : ''),
      ws == null ? '' : `wind ${cmp(wd)} ${Math.round(ws)} mph` + (wg != null && wg - ws >= 8 ? `, gusts ${Math.round(wg)}` : ''),
      rate > 0.005 ? `${rate.toFixed(2)}" this hour` : '', dep >= 0.5 ? `${dep.toFixed(1)}" on the ground` : '', vis != null && vis < 3 ? `visibility ${vis < 1 ? vis.toFixed(1) : Math.round(vis)} mi` : ''].filter(Boolean).join(' · ') + (cfg.obs ? ' (Olathe airport)' : ' (Olathe)');
  }
  function drawTimeline() {
    const W = tl.clientWidth || S.W, H = 78, n = S.hours, x = h => 6 + (W - 12) * h / n, D = S.D, o = D.pts[1], dv = D.der[1];
    tg.clearRect(0, 0, W, H); tg.fillStyle = '#0f1720'; tg.fillRect(0, 0, W, H); tg.font = '11px system-ui';
    for (let h = 0; h < n; h++) { const el = sunPos(D.ms[0] + (h + 0.5) * 3600e3).el, d = smooth(-6, 6, el); tg.fillStyle = `rgba(${Math.round(lerp(20, 60, d))},${Math.round(lerp(28, 90, d))},${Math.round(lerp(48, 140, d))},.55)`; tg.fillRect(x(h), 0, x(h + 1) - x(h) + 0.5, H - 16); }
    const pmax = Math.max(0.15, ...dv.rate); for (let h = 1; h <= n; h++) { const r = dv.rate[h]; if (r < 0.003) continue;
      tg.fillStyle = dv.sleetF[h] > 0.4 ? '#e599f7' : dv.fzraF[h] > 0.4 ? '#ff6b9e' : dv.snowF[h] > 0.5 ? '#a5d8ff' : '#51cf66'; const bh = (H - 22) * Math.sqrt(r / pmax); tg.fillRect(x(h - 1) + 1, H - 16 - bh, Math.max(1.5, x(h) - x(h - 1) - 1), bh);
      if (dv.thunder[h] >= 1) { tg.fillStyle = '#ffd43b'; tg.fillText('⚡', x(h - 0.5) - 4, 12); } }
    const T = o.temperature_2m.slice(0, n + 1), tmin = Math.min(...T) - 2, tmax = Math.max(...T) + 2, y = v => 6 + (H - 28) * (1 - (v - tmin) / (tmax - tmin));
    if (tmin < 32 && tmax > 32) { tg.strokeStyle = 'rgba(116,192,252,.5)'; tg.setLineDash([3, 3]); tg.beginPath(); tg.moveTo(6, y(32)); tg.lineTo(W - 6, y(32)); tg.stroke(); tg.setLineDash([]); }
    tg.strokeStyle = '#ff6b6b'; tg.lineWidth = 1.8; tg.beginPath(); T.forEach((v, h) => h ? tg.lineTo(x(h), y(v)) : tg.moveTo(x(h), y(v))); tg.stroke();
    tg.fillStyle = '#8ea0b4'; tg.font = '11px system-ui'; tg.textAlign = 'center';
    for (let h = 0; h <= n; h++) { const d = new Date(D.ms[0] + h * 3600e3), hr = +d.toLocaleString('en-US', {timeZone: 'America/Chicago', hour: 'numeric', hour12: false}) % 24;
      if (hr % 6 === 0) { tg.fillStyle = 'rgba(142,160,180,.35)'; tg.fillRect(x(h), H - 16, 1, 4); tg.fillStyle = '#8ea0b4';
        tg.fillText(hr === 0 ? d.toLocaleString('en-US', {timeZone: 'America/Chicago', weekday: 'short'}) : (hr === 12 ? 'noon' : hr > 12 ? hr - 12 + 'p' : hr + 'a'), x(h), H - 3); } }
    tg.textAlign = 'left'; tg.fillStyle = '#ff6b6b'; tg.fillText(`${Math.round(Math.max(...T))}°`, 8, 14); tg.fillStyle = '#74c0fc'; tg.fillText(`${Math.round(Math.min(...T))}°`, 8, H - 20);
    S.tlX = x;
  }
  function drawPlayhead() { if (!S.tlImg) return; tg.putImageData(S.tlImg, 0, 0); const dpr = tl.width / (tl.clientWidth || 1), px = S.tlX(S.t);
    tg.fillStyle = '#ffb347'; tg.fillRect(px - 1, 0, 2.5, 78 - 14); tg.beginPath(); tg.moveTo(px - 5, 0); tg.lineTo(px + 6, 0); tg.lineTo(px + 0.5, 7); tg.fill(); }
  function snapTimeline() { drawTimeline(); S.tlImg = tg.getImageData(0, 0, tl.width, tl.height); tg.setTransform(1, 0, 0, 1, 0, 0); const dpr = tl.width / (tl.clientWidth || 1); tg.setTransform(dpr, 0, 0, dpr, 0, 0); }
  // putImageData ignores the transform, so the playhead is drawn after restoring it
  const _put = tg.putImageData.bind(tg); tg.putImageData = (img, x, y) => { tg.save(); tg.setTransform(1, 0, 0, 1, 0, 0); _put(img, x, y); tg.restore(); };

  // ---------- main loop ----------
  function frame(ts) {
    requestAnimationFrame(frame);
    if (!S.D || !S.visible || document.hidden) { lastTs = ts; return; }
    const dt = clamp((ts - lastTs) / 1000, 0, 0.05); lastTs = ts;
    if (S.playing) { S.t += dt * S.speed / S.secPerHour; if (S.t >= S.hours) S.t = 0; }
    const Lt = lighting(S.t);
    updateClouds(dt); spawnPrecip(dt); updatePrecip(dt); updateLightning(dt);
    drawSky(Lt); drawClouds(Lt); drawGround(Lt, dt); drawPrecip(Lt); drawFog(Lt); drawLabels();
    if (ts - (S.hudT || 0) > 120) { hud(); drawPlayhead(); S.hudT = ts; }
  }

  // ---------- controls ----------
  function modelButtons() { $('#skModels').innerHTML = Object.keys(FEEDS).map(m => `<button class="btn${m === S.model ? ' on' : ''}" data-m="${m}" style="border-color:${MCOL[m]}">${m}</button>`).join('');
    root.querySelectorAll('[data-m]').forEach(b => b.onclick = () => load(b.dataset.m)); }
  async function load(mn) {
    S.model = mn; modelButtons(); const msg = $('#skMsg'); msg.style.display = 'flex'; msg.textContent = `Loading the ${mn} forecast…`;
    try { const D = await fetchModel(mn); if (S.model !== mn) return; if (D.pts.length === 1) D.pts.push(D.pts[0]); derive(D); const keep = S.D ? S.t : 0; S.D = D; S.hours = D.hours; S.t = clamp(keep, 0, S.hours - 0.01);
      resize(); snapTimeline(); hud(); drawPlayhead(); msg.style.display = 'none';
      if (D.hours < 47) { msg.style.display = 'flex'; msg.textContent = `${mn} only reaches ${D.hours} hours ahead right now.`; setTimeout(() => { if (S.model === mn) msg.style.display = 'none'; }, 2200); } }
    catch (e) { msg.style.display = 'flex'; msg.innerHTML = `Couldn't load the forecast (${e.message}). <a href="#" style="color:#74c0fc;margin-left:6px">Try again</a>`;
      msg.querySelector('a').onclick = ev => { ev.preventDefault(); load(mn); }; }
  }
  $('#skPlay').onclick = () => { S.playing = !S.playing; $('#skPlay').textContent = S.playing ? '❚❚ Pause' : '▶ Play'; };
  root.querySelectorAll('#skSpeed button').forEach(b => b.onclick = () => { S.speed = +b.dataset.s; root.querySelectorAll('#skSpeed button').forEach(x => x.classList.toggle('on', x === b)); });
  $('#skNow').onclick = () => { S.t = 0; drawPlayhead(); };
  let drag = false, wasPlaying = true;
  const seek = e => { if (!S.D) return; const r = tl.getBoundingClientRect(), W = r.width; S.t = clamp((e.clientX - r.left - 6) / (W - 12) * S.hours, 0, S.hours - 0.01); hud(); drawPlayhead(); };
  tl.addEventListener('pointerdown', e => { drag = true; wasPlaying = S.playing; S.playing = false; tl.setPointerCapture(e.pointerId); seek(e); });
  tl.addEventListener('pointermove', e => { if (drag) seek(e); });
  tl.addEventListener('pointerup', () => { drag = false; S.playing = wasPlaying; });
  let rt; window.addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(() => { if (root.offsetParent === null) return; resize(); if (S.D) snapTimeline(); }, 150); });
  if ('IntersectionObserver' in window) new IntersectionObserver(es => es.forEach(e => S.visible = e.isIntersecting), {rootMargin: '100px'}).observe(wrap);
  if (!cfg.embedded) window.TW_SKY = S;   // handy for testing
  resize(); requestAnimationFrame(frame);
  if (cfg.embedded) {
    $('#skMsg').textContent = cfg.waiting || 'Loading…';
    return {
      S, setMessage(t) { const m = $('#skMsg'); if (t) { m.style.display = 'flex'; m.innerHTML = t; } else m.style.display = 'none'; },
      setData(D) { if (D.pts.length === 1) D.pts.push(D.pts[0]); derive(D); S.D = D; S.hours = D.hours; S.t = 0; S.playing = false; resize(); snapTimeline(); hud(); $('#skMsg').style.display = 'none'; },
      setT(t) { if (!S.D) return; S.t = clamp(t, 0, S.hours - 0.01); if (performance.now() - (S.hudT || 0) > 120) { hud(); S.hudT = performance.now(); } },
      setModel(m) { S.model = m; cfg.model = m; }, cfg};
  }
  const startLoad = () => load('HRRR');
  if ('IntersectionObserver' in window) { const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); startLoad(); } }, {rootMargin: '600px'}); io.observe(wrap); }
  else startLoad();
}

// the main 48-hour sky view
makeSky(document.getElementById('sky2d'));

// ---------- Forecast vs. reality: replay the last 24 hours ----------
// Top: a model's forecast made about a day ahead (Open-Meteo previous-runs archive).
// Bottom: what really happened, rebuilt from the New Century (KIXD, Gardner side) and Olathe (KOJC) airport reports.
(() => {
  const host = document.getElementById('skyReplay'); if (!host) return;
  const PTS = [{name: 'Gardner', lat: 38.8108, lon: -94.9272, st: 'KIXD'}, {name: 'Olathe', lat: 38.8814, lon: -94.8191, st: 'KOJC'}];
  const FEEDS = {HRRR: ['ncep_hrrr_conus', 'gfs_hrrr'], GFS: ['ncep_gfs_global', 'gfs_global', 'gfs_seamless'], ECMWF: ['ecmwf_ifs025', 'ecmwf_ifs']};
  const MCOL = {HRRR: '#ffb347', GFS: '#51cf66', ECMWF: '#b197fc'};
  const FULL = ['temperature_2m', 'dew_point_2m', 'precipitation', 'rain', 'showers', 'snowfall', 'weather_code', 'cloud_cover', 'cloud_cover_low', 'cloud_cover_mid',
    'cloud_cover_high', 'wind_speed_10m', 'wind_direction_10m', 'wind_gusts_10m', 'cape', 'visibility'];
  const SAFE = ['temperature_2m', 'dew_point_2m', 'precipitation', 'snowfall', 'weather_code', 'cloud_cover', 'wind_speed_10m', 'wind_direction_10m'];
  const ENGINE = ['temperature_2m', 'dew_point_2m', 'apparent_temperature', 'precipitation', 'rain', 'showers', 'snowfall', 'snow_depth', 'weather_code', 'cloud_cover',
    'cloud_cover_low', 'cloud_cover_mid', 'cloud_cover_high', 'wind_speed_10m', 'wind_direction_10m', 'wind_gusts_10m', 'cape', 'visibility', 'freezing_level_height',
    'wind_speed_500hPa', 'wind_direction_500hPa', 'wind_speed_850hPa', 'wind_direction_850hPa', 'relative_humidity_850hPa', 'relative_humidity_700hPa', 'relative_humidity_500hPa', 'relative_humidity_300hPa'];
  const tfetch = (u, o = {}) => { const c = new AbortController(), t = setTimeout(() => c.abort(), 25000); return fetch(u, {...o, signal: c.signal}).finally(() => clearTimeout(t)); };
  host.innerHTML = `
    <div class="simbar" style="margin-bottom:8px"><span class="muted">Forecast from</span> <span data-rpm></span>
      <button class="btn" data-rpplay style="min-width:86px">▶ Play</button>
      <input type="range" data-rpsl min="0" max="23" step="0.05" value="0" style="flex:1;min-width:160px;accent-color:#ffb347">
      <span data-rplbl style="font-weight:700;min-width:120px"></span></div>
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(460px,100%),1fr));gap:12px">
      <div><div style="font-weight:700;margin-bottom:6px" data-rpta></div><div data-rpa></div></div>
      <div><div style="font-weight:700;margin-bottom:6px">✅ What really happened <span class="muted" style="font-weight:400">(airport reports: New Century on the left, Olathe on the right)</span></div><div data-rpb></div></div></div>
    <div data-rpscore style="margin-top:12px"></div>
    <div class="muted" style="font-size:12px;margin-top:6px">Both views play the same 24 hours. The top is what the model expected about a day ahead; the bottom is rebuilt from the
      airport weather reports (temperature, wind, clouds, rain, snow, fog). Forecast archive: <a href="https://open-meteo.com/" target="_blank" rel="noopener" style="color:#74c0fc">Open-Meteo</a>; reports: National Weather Service.</div>`;
  const q = s => host.querySelector(s);
  // each view needs the sky-view markup: borrow it from a fresh engine copy
  const mk = (sel, opts) => { const el = q(sel); return makeSky(el, {embedded: true, ...opts}); };
  let model = (() => { try { return localStorage.getItem('tw_rp_model') || 'HRRR'; } catch (e) { return 'HRRR'; } })(); if (!FEEDS[model]) model = 'HRRR';
  const A = mk('[data-rpa]', {model, label: `${model} forecast`, waiting: 'Loading the forecast archive…'}), B = mk('[data-rpb]', {obs: true, label: 'Observed', waiting: 'Loading airport reports…'});
  if (!A || !B) return;
  // time base: the 24 full hours ending at the last top of the hour
  const end = Math.floor(Date.now() / 3600e3) * 3600e3 - 3600e3, start = end - 24 * 3600e3, base = Array.from({length: 25}, (_, i) => start + i * 3600e3);
  const fmt = ms => new Date(ms).toLocaleString('en-US', {timeZone: 'America/Chicago', weekday: 'short', hour: 'numeric'});
  let t = 0, playing = false, last = 0, obsD = null, fcD = null;

  async function forecast(mn) {
    for (const id of FEEDS[mn]) {
      for (const list of [FULL, SAFE]) {
        try { const r = await tfetch(`https://previous-runs-api.open-meteo.com/v1/forecast?latitude=${PTS.map(p => p.lat).join(',')}&longitude=${PTS.map(p => p.lon).join(',')}&models=${id}` +
            `&hourly=${list.map(v => v + '_previous_day1').join(',')}&past_days=2&forecast_days=1&temperature_unit=fahrenheit&wind_speed_unit=mph&precipitation_unit=inch&timezone=GMT`);
          if (!r.ok) continue; let js = await r.json(); if (!Array.isArray(js)) js = [js];
          const pts = js.map(j => { const h = j.hourly || {}, idx = {}; (h.time || []).forEach((tt, i) => idx[Date.parse(tt + 'Z')] = i); const units = j.hourly_units || {}, o = {};
            ENGINE.forEach(k => { const arr = h[k + '_previous_day1']; o[k] = base.map(ms => arr && idx[ms] != null ? arr[idx[ms]] : null); });
            const vu = units.visibility_previous_day1 || ''; o.visibility = o.visibility.map(v => v == null ? null : /ft/.test(vu) ? v / 5280 : v / 1609.34);
            // no visibility in the archive: fall back to the weather code (fog codes only), otherwise leave it unknown (= no fog)
            if (o.visibility.every(v => v == null)) o.visibility = o.weather_code.map(c => c === 45 || c === 48 ? 0.5 : null);
            return o; });
          if (pts.every(p => p.temperature_2m.filter(v => v != null).length >= 20)) return {ms: base, pts, hours: 24};
        } catch (e) { }
      }
    }
    throw new Error(`no ${mn} forecast archive for yesterday`);
  }
  // airport report -> the sky engine's fields
  function fromObs(o) {
    const v = k => o[k] && o[k].value != null ? o[k].value : null, f = c => c == null ? null : c * 9 / 5 + 32, mph = k => k == null ? null : k * 0.621371;
    const raw = ((o.presentWeather || []).map(w => w.rawString || '').join(' ') + ' ' + (o.textDescription || '')).toUpperCase(), heavy = /\+|HEAVY/.test(raw), light = /(^|\s)-|LIGHT/.test(raw);
    let code = 0, liq = 0, snow = 0, sleet = 0;
    const has = re => re.test(raw);
    if (has(/TS|THUNDER/)) { code = 95; liq = 0.2; }
    else if (has(/FZRA|FZDZ|FREEZING/)) { code = heavy ? 67 : 66; liq = heavy ? 0.1 : 0.04; }
    else if (has(/PL|ICE PELLETS|SLEET/)) { code = 66; liq = 0.04; sleet = 1; }
    else if (has(/SN|SNOW/)) { code = heavy ? 75 : light ? 71 : 73; liq = heavy ? 0.1 : light ? 0.02 : 0.05; snow = liq * 10; }
    else if (has(/RA|RAIN/)) { code = has(/SH/) ? 80 : heavy ? 65 : light ? 61 : 63; liq = heavy ? 0.35 : light ? 0.03 : 0.12; }
    else if (has(/DZ|DRIZZLE/)) { code = 51; liq = 0.01; }
    else if (has(/FG|FOG/)) code = 45;
    const pl = v('precipitationLastHour'); if (pl != null && pl > 0) liq = pl / 25.4;
    const layers = {low: 0, mid: 0, high: 0}, amt = {FEW: 25, SCT: 50, BKN: 80, OVC: 100, VV: 100};
    (o.cloudLayers || []).forEach(l => { const a = amt[l.amount] || 0, b = l.base && l.base.value != null ? l.base.value : 1000;
      const k = b < 2000 ? 'low' : b < 6000 ? 'mid' : 'high'; layers[k] = Math.max(layers[k], a); });
    const vis = v('visibility');
    return {temperature_2m: f(v('temperature')), dew_point_2m: f(v('dewpoint')), wind_speed_10m: mph(v('windSpeed')), wind_direction_10m: v('windDirection'),
      wind_gusts_10m: mph(v('windGust')), visibility: vis == null ? null : vis / 1609.34, weather_code: code || (layers.low >= 80 ? 3 : Math.max(layers.low, layers.mid) >= 50 ? 2 : layers.low + layers.mid > 0 ? 1 : 0),
      precipitation: liq, rain: snow ? 0 : liq, snowfall: snow, sleet_obs: sleet, cloud_cover_low: layers.low, cloud_cover_mid: layers.mid, cloud_cover_high: layers.high,
      cloud_cover: Math.max(layers.low, layers.mid, layers.high), cape: code === 95 ? 1200 : 0};
  }
  async function observed() {
    const pts = await Promise.all(PTS.map(async p => {
      const r = await tfetch(`https://api.weather.gov/stations/${p.st}/observations?start=${new Date(start - 2 * 3600e3).toISOString().slice(0, 19)}Z&limit=200`, {headers: {Accept: 'application/geo+json'}});
      if (!r.ok) throw new Error(`${p.st} reports unavailable`);
      const feats = ((await r.json()).features || []).map(f => f.properties).filter(o => o.temperature && o.temperature.value != null);
      const o = {}; ENGINE.concat(['sleet_obs']).forEach(k => o[k] = []);
      let prev = null;
      base.forEach(ms => { const near = feats.reduce((a, x) => { const d = Math.abs(Date.parse(x.timestamp) - ms); return d < 40 * 60e3 && (!a || d < a.d) ? {x, d} : a; }, null);
        const row = near ? fromObs(near.x) : prev; prev = row;
        ENGINE.concat(['sleet_obs']).forEach(k => o[k].push(row && row[k] != null ? row[k] : null)); });
      if (o.temperature_2m.filter(v => v != null).length < 12) throw new Error(`too few ${p.st} reports`);
      // fill any leading gaps
      ENGINE.forEach(k => { const first = o[k].find(v => v != null); o[k] = o[k].map(v => v ?? first ?? null); });
      return o; }));
    return {ms: base, pts, hours: 24};
  }
  function score() {
    if (!fcD || !obsD) return;
    const F = fcD.pts[1], O = obsD.pts[1], nn = a => a.filter(v => v != null && isFinite(v));
    const hi = a => Math.max(...nn(a)), lo = a => Math.min(...nn(a)), sum = a => nn(a).reduce((x, y) => x + y, 0);
    const wetHrs = p => p.precipitation.filter(v => (v || 0) >= 0.005).length;
    const rows = [['High', hi(F.temperature_2m), hi(O.temperature_2m), '°F', 0, 3], ['Low', lo(F.temperature_2m), lo(O.temperature_2m), '°F', 0, 3],
      ['Strongest gust', hi(F.wind_gusts_10m.length && nn(F.wind_gusts_10m).length ? F.wind_gusts_10m : F.wind_speed_10m), hi(nn(O.wind_gusts_10m).length ? O.wind_gusts_10m : O.wind_speed_10m), ' mph', 0, 8],
      ['Hours with rain or snow', wetHrs(F), wetHrs(O), '', 0, 3], ['Snow', sum(F.snowfall), sum(O.snowfall), '"', 1, 0.75]];
    q('[data-rpscore]').innerHTML = `<div style="overflow-x:auto"><table style="max-width:640px"><tr><th>Olathe, last 24 hours</th><th style="color:${MCOL[model]}">${model} forecast</th><th>What happened</th><th>Miss</th></tr>
      ${rows.map(([n, f, o, u, d, ok]) => { const e = f - o, good = Math.abs(e) <= ok;
        return `<tr><td>${n}</td><td>${isFinite(f) ? f.toFixed(d) + u : '–'}</td><td>${isFinite(o) ? o.toFixed(d) + u : '–'}</td>
          <td style="color:${!isFinite(e) ? '' : good ? '#51cf66' : '#ff922b'}">${!isFinite(e) ? '–' : (Math.abs(e) < 0.05 ? 'spot on' : `${e > 0 ? '+' : ''}${e.toFixed(d)}${u}`)}</td></tr>`; }).join('')}</table></div>
      <div class="muted" style="font-size:12px;margin-top:4px">Snow for "what happened" is estimated from how heavy the airport reported it, since airports don't measure snowfall every hour.</div>`;
  }
  const buttons = () => { q('[data-rpm]').innerHTML = Object.keys(FEEDS).map(m => `<button class="btn${m === model ? ' on' : ''}" data-rpmb="${m}" style="border-color:${MCOL[m]}">${m}</button>`).join('');
    host.querySelectorAll('[data-rpmb]').forEach(b => b.onclick = () => { model = b.dataset.rpmb; try { localStorage.setItem('tw_rp_model', model); } catch (e) { } loadForecast(); }); };
  async function loadForecast() {
    buttons(); q('[data-rpta]').innerHTML = `🔮 What <span style="color:${MCOL[model]}">${model}</span> predicted a day ahead`;
    A.setModel(model); A.cfg.label = `${model} forecast`; A.setMessage(`Loading ${model}'s forecast from yesterday…`);
    try { fcD = await forecast(model); A.setData(fcD); A.setT(t); score(); }
    catch (e) { A.setMessage(`Couldn't load the forecast archive (${e.message}).`); }
  }
  async function loadObs() {
    try { obsD = await observed(); B.setData(obsD); B.setT(t); score(); }
    catch (e) { B.setMessage(`Couldn't load the airport reports (${e.message}).`); }
  }
  const sl = q('[data-rpsl]'), lbl = q('[data-rplbl]'), play = q('[data-rpplay]');
  const show = () => { A.setT(t); B.setT(t); sl.value = t; lbl.textContent = fmt(base[0] + t * 3600e3); };
  sl.oninput = () => { t = +sl.value; playing = false; play.textContent = '▶ Play'; show(); };
  play.onclick = () => { playing = !playing; play.textContent = playing ? '❚❚ Pause' : '▶ Play'; last = performance.now(); };
  const tick = ts => { requestAnimationFrame(tick); if (!playing || document.hidden) { last = ts; return; }
    t += Math.min(0.05, (ts - last) / 1000) / 1.5; last = ts; if (t >= 23.99) t = 0; show(); };
  requestAnimationFrame(tick); show();
  let started = false;
  const go = () => { if (started) return; started = true; loadForecast(); loadObs(); };
  if ('IntersectionObserver' in window) { const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); go(); } }, {rootMargin: '500px'}); io.observe(host); }
  else go();
})();
})();
