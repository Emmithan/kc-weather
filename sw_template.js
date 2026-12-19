// Timberwolf Wx service worker (version __APPV__). make_charts.py writes this out as sw.js.
// - The page and its data: always tries the network first, keeps the newest copy for offline use.
// - Icons, chart frames and the chart/map libraries: served from the saved copy, refreshed in the background.
// - Weather services (NWS, Open-Meteo, radar tiles): never touched; the page handles those itself.
const V = 'tw-v__APPV__', CORE = ['./', 'manifest.webmanifest', 'icons/icon-192.png', 'icons/icon-512.png', 'icons/icon.svg', 'icons/badge-96.png', 'icons/wolf-orange-white.png', 'icons/wolf-orange-black.png'];
const LIBS = /^https:\/\/(cdnjs\.cloudflare\.com|unpkg\.com|cdn\.jsdelivr\.net)\//;

self.addEventListener('install', e => {
  e.waitUntil(caches.open(V).then(c => Promise.all(CORE.map(u => c.add(new Request(u, {cache: 'reload'})).catch(() => { })))));
  self.skipWaiting();                                  // a new version takes over right away
});
self.addEventListener('activate', e => {
  e.waitUntil((async () => {
    const keep = new Set([V, 'tw-libs']);
    for (const k of await caches.keys()) if (!keep.has(k)) await caches.delete(k);
    await self.clients.claim();
  })());
});
self.addEventListener('message', e => { if (e.data === 'skipWaiting') self.skipWaiting(); });

const fresh = async (req, key) => {
  const c = await caches.open(V);
  try {
    const r = await fetch(req.url, {cache: 'no-store', credentials: 'same-origin'});   // a navigation request can't be re-sent with options, so go by its address
    if (r.ok) c.put(key || req, r.clone());
    return r;
  } catch (err) {
    const hit = await c.match(key || req, {ignoreSearch: true});
    if (hit) return hit;
    throw err;
  }
};
const saved = async (req, name) => {
  const c = await caches.open(name), hit = await c.match(req);
  const net = fetch(req).then(r => { if (r.ok || r.type === 'opaque') c.put(req, r.clone()); return r; }).catch(() => null);
  return hit || (await net) || Response.error();
};

self.addEventListener('fetch', e => {
  const req = e.request; if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin === location.origin) {
    if (url.pathname.endsWith('/version.json')) return;              // always straight from the server
    if (req.mode === 'navigate' || url.pathname.endsWith('/') || url.pathname.endsWith('.html'))
      return e.respondWith(fresh(req, new URL('./', location).href));
    if (/\.(json|webmanifest)$/.test(url.pathname)) return e.respondWith(fresh(req));
    return e.respondWith(saved(req, V));
  }
  if (LIBS.test(req.url)) return e.respondWith(saved(req, 'tw-libs'));
});

// Phone alerts: show the notification even when the app is closed, and open the app when it's tapped.
self.addEventListener('push', e => {
  let d = {}; try { d = e.data ? e.data.json() : {}; } catch (err) { d = {title: 'Timberwolf Wx', body: e.data ? e.data.text() : ''}; }
  // the banner (current conditions) quietly replaces itself every hour; alerts buzz
  const quiet = !!d.silent;
  e.waitUntil(self.registration.showNotification(d.title || 'Timberwolf Wx', {body: d.body || '', icon: d.icon || 'icons/wolf-orange-white.png', badge: d.badge || 'icons/badge-96.png',
    tag: d.tag || 'tw', renotify: !quiet, silent: quiet, requireInteraction: !!d.urgent, vibrate: quiet ? undefined : d.urgent ? [300, 100, 300, 100, 300] : [150],
    timestamp: d.ts || Date.now(), data: {url: d.url || './'}}));
});
self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = new URL((e.notification.data && e.notification.data.url) || './', self.location).href;
  e.waitUntil((async () => {
    const all = await self.clients.matchAll({type: 'window', includeUncontrolled: true});
    for (const c of all) if (c.url.startsWith(new URL('./', self.location).href)) { await c.focus(); return; }
    await self.clients.openWindow(url);
  })());
});
