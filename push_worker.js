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

const TOPICS = ['warnings', 'watches', 'morning', 'outlook'];
const PUSH_HOSTS = [/(^|\.)fcm\.googleapis\.com$/, /(^|\.)push\.services\.mozilla\.com$/, /(^|\.)push\.apple\.com$/, /(^|\.)notify\.windows\.com$/, /(^|\.)push\.api\.chromium\.org$/];

async function keyFor(endpoint) {
  const h = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(endpoint));
  return 's:' + [...new Uint8Array(h)].map(b => b.toString(16).padStart(2, '0')).join('').slice(0, 40);
}

export default {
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
        const places = (Array.isArray(b.places) ? b.places : ['kc']).map(String).filter(p => /^[\w.,-]{1,40}$/.test(p)).slice(0, 12);
        const meta = {s: {endpoint: s.endpoint, keys: {p256dh: k.p256dh, auth: k.auth}}, t: topics, p: places, at: Date.now()};
        if (JSON.stringify(meta).length > 1000) return json({error: 'too long'}, 400);
        const key = await keyFor(s.endpoint);
        if (!topics.length) { await env.SUBS.delete(key); return json({ok: true, removed: true}); }
        await env.SUBS.put(key, '1', {metadata: meta});
        return json({ok: true});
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
