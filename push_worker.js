// Timberwolf Wx push mailbox: a Cloudflare Worker (free tier).
// Paste this whole file into the Worker editor. It needs:
//   * a KV namespace bound as  SUBS
//   * a secret named           PUSH_TOKEN      (from push_secrets.txt; lets the GitHub cloud read the list)
//   * (optional) a variable    ALLOWED_ORIGINS (default: https://emmithan.github.io)
//
// It only stores anonymous push addresses that browsers create (no names or emails), plus which alerts each device chose.
//   POST /subscribe     {sub, topics, places}   from the website
//   POST /unsubscribe   {endpoint}              from the website
//   GET  /list          (token)                 for the GitHub cloud: every subscription
//   POST /remove        (token) {endpoints}     for the GitHub cloud: drop dead subscriptions
//   GET|PUT /state      (token)                 for the GitHub cloud: which alerts were already sent
//   GET  /watch         (public)                when the every-minute lookout last ran and last found something
//
// Every-minute lookout (Settings > Triggers > Cron Triggers: "* * * * *"): checks NWS for new warnings, watches and
// advisories in Olathe & Gardner and, only when there's something new, starts the GitHub "Timberwolf alerts" workflow,
// which sends the notifications. Needs one more secret:  GH_TOKEN  (a GitHub token that can run Actions on the repo).

const TOPICS = ['warnings', 'watches', 'morning', 'outlook', 'banner'];
const PUSH_HOSTS = [/(^|\.)fcm\.googleapis\.com$/, /(^|\.)push\.services\.mozilla\.com$/, /(^|\.)push\.apple\.com$/, /(^|\.)notify\.windows\.com$/, /(^|\.)push\.api\.chromium\.org$/];

const KC_POINTS = [[38.8814, -94.8191], [38.8108, -94.9272]];   // Olathe, Gardner
const ALERT_RE = /(Warning|Watch|Advisory|Emergency)$/;
const NWS_H = {'User-Agent': 'TimberwolfWx (github.com/Emmithan/timberwolf-wx)', 'Accept': 'application/geo+json'};
const PLACE_RE = /^(kc|[\p{L}\p{N} .'’-]{1,24}\|-?\d{1,2}\.\d{1,3},-?\d{1,3}\.\d{1,3})$/u;
const ZONE_RE = /^[A-Z]{2}[CZ]\d{3}$/;
const pointsOf = place => place === 'kc' ? KC_POINTS : [place.split('|')[1].split(',').map(Number)];

// NWS warning zones (forecast zone + county) covering a spot; looked up once per spot and remembered
async function zonesFor(env, la, lo) {
  const key = `pz:${la.toFixed(2)},${lo.toFixed(2)}`, c = await env.SUBS.get(key); if (c) return JSON.parse(c);
  const r = await fetch(`https://api.weather.gov/points/${la.toFixed(4)},${lo.toFixed(4)}`, {headers: NWS_H}); if (!r.ok) return [];
  const p = (await r.json()).properties || {}, z = [p.forecastZone, p.county, p.fireWeatherZone].filter(u => typeof u === 'string').map(u => u.split('/').pop()).filter(x => ZONE_RE.test(x));
  if (z.length) await env.SUBS.put(key, JSON.stringify(z)); return z;
}
async function addZones(env, places) {
  const idx = JSON.parse((await env.SUBS.get('zones')) || '{}'); let added = false;
  for (const pl of places) for (const [la, lo] of pointsOf(pl)) for (const z of await zonesFor(env, la, lo)) if (!idx[z]) { idx[z] = Date.now(); added = true; }
  if (added) await env.SUBS.put('zones', JSON.stringify(idx));
  return idx;
}

async function watch(env, now) {
  let idx = JSON.parse((await env.SUBS.get('zones')) || '{}');
  if (!Object.keys(idx).length) idx = await addZones(env, ['kc']);
  const zones = new Set(Object.keys(idx)), states = [...new Set([...zones].map(z => z.slice(0, 2)))], found = new Set();
  for (let i = 0; i < states.length; i += 10) {                 // one NWS request covers up to 10 states
    const r = await fetch(`https://api.weather.gov/alerts/active?status=actual&area=${states.slice(i, i + 10).join(',')}`, {headers: NWS_H});
    if (!r.ok) continue;
    const j = await r.json();
    for (const f of j.features || []) { const p = f.properties || {}, ugc = (p.geocode || {}).UGC || [];
      if (p.messageType !== 'Cancel' && ALERT_RE.test(p.event || '') && ugc.some(z => zones.has(z))) found.add(p.id); }
  }
  const seen = JSON.parse((await env.SUBS.get('watch')) || '{"ids":{}}'), fresh = [...found].filter(id => !seen.ids[id]);
  const beat = now.getUTCMinutes() % 30 === 0;                // a heartbeat twice an hour, so /watch shows it's alive (KV writes are limited)
  if (fresh.length && env.GH_TOKEN) {
    const repo = env.GH_REPO || 'Emmithan/timberwolf-wx';
    const r = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/timberwolf_alerts.yml/dispatches`, {method: 'POST',
      headers: {'Authorization': `Bearer ${env.GH_TOKEN}`, 'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'TimberwolfWx-push', 'Content-Type': 'application/json'},
      body: JSON.stringify({ref: 'main', inputs: {mode: 'alerts'}})});
    if (r.status !== 204) { seen.error = `GitHub said ${r.status} at ${now.toISOString()}`; await env.SUBS.put('watch', JSON.stringify(seen)); return; }   // try again next minute
    const t = now.getTime(); fresh.forEach(id => seen.ids[id] = t);
    for (const [id, at] of Object.entries(seen.ids)) if (t - at > 3 * 864e5) delete seen.ids[id];
    seen.sent = now.toISOString(); delete seen.error;
  }
  if ((fresh.length && env.GH_TOKEN) || beat) { seen.checked = now.toISOString(); seen.active = found.size; await env.SUBS.put('watch', JSON.stringify(seen)); }
}

async function keyFor(endpoint) {
  const h = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(endpoint));
  return 's:' + [...new Uint8Array(h)].map(b => b.toString(16).padStart(2, '0')).join('').slice(0, 40);
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(watch(env, new Date(event.scheduledTime)));
  },
  async fetch(req, env) {
    const url = new URL(req.url), origin = req.headers.get('Origin') || '';
    const allowed = (env.ALLOWED_ORIGINS || 'https://emmithan.github.io').split(',').map(s => s.trim());
    const cors = {'Access-Control-Allow-Origin': allowed.includes(origin) ? origin : allowed[0], 'Access-Control-Allow-Methods': 'GET, POST, PUT, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type', 'Vary': 'Origin'};
    const json = (o, status = 200) => new Response(JSON.stringify(o), {status, headers: {...cors, 'Content-Type': 'application/json'}});
    if (req.method === 'OPTIONS') return new Response(null, {headers: cors});
    const authed = env.PUSH_TOKEN && req.headers.get('Authorization') === `Bearer ${env.PUSH_TOKEN}`;
    const body = async () => { const t = await req.text(); if (t.length > 4000) throw new Error('too big'); return JSON.parse(t || '{}'); };
    try {
      if (url.pathname === '/subscribe' && req.method === 'POST') {
        if (!allowed.includes(origin)) return json({error: 'origin'}, 403);
        const b = await body(), s = b.sub || {}, k = s.keys || {};
        let host = ''; try { const u = new URL(s.endpoint); host = u.protocol === 'https:' ? u.hostname : ''; } catch (e) { }
        if (!host || !PUSH_HOSTS.some(r => r.test(host))) return json({error: 'not a browser push address'}, 400);
        if (typeof k.p256dh !== 'string' || typeof k.auth !== 'string' || k.p256dh.length > 120 || k.auth.length > 40) return json({error: 'bad keys'}, 400);
        const topics = (Array.isArray(b.topics) ? b.topics : []).filter(t => TOPICS.includes(t));
        const places = [...new Set((Array.isArray(b.places) ? b.places : ['kc']).map(String).filter(p => PLACE_RE.test(p)))].slice(0, 6);
        const pri = typeof b.pri === 'string' && (/^(olathe|gardner)$/.test(b.pri) || (b.pri !== 'kc' && PLACE_RE.test(b.pri))) ? b.pri : 'olathe';   // banner location
        const ico = b.ico === 'black' ? 'black' : 'white';                                              // which orange wolf icon
        const meta = {s: {endpoint: s.endpoint, keys: {p256dh: k.p256dh, auth: k.auth}}, t: topics, p: places, pri, ico, at: Date.now()};
        if (JSON.stringify(meta).length > 1000) return json({error: 'too long'}, 400);
        const key = await keyFor(s.endpoint);
        if (!topics.length) { await env.SUBS.delete(key); return json({ok: true, removed: true}); }
        await env.SUBS.put(key, '1', {metadata: meta});
        try { await addZones(env, places); } catch (e) { }           // so the lookout watches these places too
        return json({ok: true});
      }
      if (url.pathname === '/watch' && req.method === 'GET') {
        const w = JSON.parse((await env.SUBS.get('watch')) || '{}');
        return json({lookout: env.GH_TOKEN ? 'on' : 'GH_TOKEN secret missing', last_heartbeat: w.checked || null, active_alerts: w.active ?? null, last_sent: w.sent || null, error: w.error || null});
      }
      if (url.pathname === '/unsubscribe' && req.method === 'POST') {
        const b = await body(); if (typeof b.endpoint !== 'string') return json({error: 'endpoint'}, 400);
        await env.SUBS.delete(await keyFor(b.endpoint)); return json({ok: true});
      }
      if (!authed) return json({error: 'not allowed'}, 401);
      if (url.pathname === '/list' && req.method === 'GET') {
        const out = []; let cursor;
        do { const r = await env.SUBS.list({prefix: 's:', cursor}); r.keys.forEach(x => x.metadata && out.push(x.metadata)); cursor = r.list_complete ? null : r.cursor; } while (cursor);
        return json({subs: out});
      }
      if (url.pathname === '/remove' && req.method === 'POST') {
        const b = await body(); const eps = (b.endpoints || []).slice(0, 200);
        for (const e of eps) await env.SUBS.delete(await keyFor(e));
        return json({ok: true, removed: eps.length});
      }
      if (url.pathname === '/state') {
        if (req.method === 'GET') return json(JSON.parse((await env.SUBS.get('state')) || '{}'));
        if (req.method === 'PUT') { const t = await req.text(); if (t.length > 20000) return json({error: 'too big'}, 400); JSON.parse(t); await env.SUBS.put('state', t); return json({ok: true}); }
      }
      return json({error: 'not found'}, 404);
    } catch (e) {
      return json({error: String(e.message || e)}, 400);
    }
  },
};
