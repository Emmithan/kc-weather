// ---------- App: version, forced updates, offline mode, install, share cards ----------
const APPV = __APPV__, APPNOTES = __APPNOTES__;
(() => {
  const $ = id => document.getElementById(id);
  const esc = v => String(v ?? '').replace(/[&<>"']/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));
  const topBar = (id, css, html) => { let b = $(id); if (!html) { if (b) b.remove(); return; }
    if (!b) { b = document.createElement('div'); b.id = id; const s = $('stormBar'); document.body.insertBefore(b, s ? s.nextSibling : document.body.firstChild); }
    b.style.cssText = css; b.innerHTML = html; return b; };
  // version tag + what's new
  const tag = $('verTag');
  if (tag) { tag.textContent = APPV ? `v${APPV}` : 'dev';
    tag.onclick = e => { e.preventDefault(); let p = $('verPop'); if (p) { p.remove(); return; }
      p = document.createElement('div'); p.id = 'verPop';
      p.style.cssText = 'position:absolute;z-index:2100;background:#16212d;border:1px solid var(--line);border-radius:12px;padding:12px 14px;max-width:360px;box-shadow:0 8px 30px #000a;font-size:14px;line-height:1.5';
      p.innerHTML = `<b>What's new in Timberwolf Wx</b>${APPNOTES.length ? APPNOTES.slice(0, 8).map(n => `<div style="margin-top:6px"><b>v${n.v}</b> <span class="muted">${esc(n.date)}</span><br>${esc(n.msg)}</div>`).join('') : '<div class="muted" style="margin-top:6px">No notes yet.</div>'}`;
      document.body.appendChild(p); const r = tag.getBoundingClientRect();
      p.style.top = `${r.bottom + window.scrollY + 6}px`; p.style.left = `${Math.max(8, Math.min(r.left + window.scrollX - 150, document.documentElement.clientWidth - 370))}px`;
      setTimeout(() => document.addEventListener('click', function off(ev) { if (!p.contains(ev.target)) { p.remove(); document.removeEventListener('click', off); } }), 0); }; }
  const web = location.protocol === 'https:' || location.hostname === 'localhost';
  // offline service worker
  let reg = null;
  if (web && 'serviceWorker' in navigator) navigator.serviceWorker.register('sw.js', {updateViaCache: 'none'}).then(r => { reg = r; }).catch(() => { });
  // forced updates: when a newer version is published, open copies reload onto it
  const tries = () => { try { return JSON.parse(sessionStorage.getItem('tw_upd') || '{}'); } catch (e) { return {}; } };
  async function checkVersion() {
    if (!web || !APPV || !navigator.onLine) return;
    let v; try { const r = await fetch(`version.json?t=${Date.now()}`, {cache: 'no-store'}); if (!r.ok) return; v = (await r.json()).version; } catch (e) { return; }
    if (!(v > APPV)) return;
    const t = tries(); if (t.v === v && (t.n >= 3 || Date.now() - t.at < 60e3)) return;   // the new page may take a minute to reach every server
    try { sessionStorage.setItem('tw_upd', JSON.stringify({v, n: t.v === v ? t.n + 1 : 1, at: Date.now()})); } catch (e) { }
    topBar('updBar', 'position:fixed;inset:0;z-index:3000;background:#0f1720ee;color:#e6edf3;display:flex;align-items:center;justify-content:center;font-size:18px;text-align:center;padding:20px',
      `<div><img src="icons/icon-192.png" alt="" style="width:72px;height:72px;border-radius:16px;opacity:.9"><div style="margin-top:12px"><b>Updating Timberwolf Wx to v${v}…</b></div></div>`);
    try { if (reg) await reg.update(); } catch (e) { }
    try { for (const k of await caches.keys()) if (k !== 'tw-libs') await caches.delete(k); } catch (e) { }
    const u = new URL(location.href); u.searchParams.set('v', v); location.replace(u.href);
  }
  if (web) { checkVersion(); setInterval(checkVersion, 5 * 60e3);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) checkVersion(); });
    window.addEventListener('online', checkVersion);
    // tidy the ?v= left by an update
    if (new URLSearchParams(location.search).has('v')) { const u = new URL(location.href); u.searchParams.delete('v'); history.replaceState(null, '', u.href); } }
  // offline banner
  const offline = () => topBar('offBar', 'position:sticky;top:0;z-index:1999;background:#495057;color:#fff;padding:8px 70px 8px 16px;font-size:14px',
    navigator.onLine ? '' : `📴 <b>You're offline.</b> Showing the forecast saved ${document.body.dataset.updated ? 'at ' + document.body.dataset.updated : 'earlier'}. Radar, live warnings and other cities need a connection.`);
  window.addEventListener('offline', offline); window.addEventListener('online', offline); offline();
  // install
  const ib = $('installBtn'); let deferred = null;
  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone;
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  if (ib && !standalone) {
    window.addEventListener('beforeinstallprompt', e => { e.preventDefault(); deferred = e; ib.style.display = ''; });
    window.addEventListener('appinstalled', () => { ib.style.display = 'none'; deferred = null; });
    if (ios && web) ib.style.display = '';
    ib.onclick = async () => {
      if (deferred) { deferred.prompt(); try { await deferred.userChoice; } catch (e) { } deferred = null; ib.style.display = 'none'; return; }
      topBar('iosTip', 'position:fixed;left:12px;right:12px;bottom:16px;z-index:2100;background:#16212d;border:1px solid #ffb347;border-radius:14px;padding:14px 16px;font-size:15px;line-height:1.5;box-shadow:0 8px 30px #000c',
        `<b>Install Timberwolf Wx</b><br>${ios ? 'In <b>Safari</b>, tap the <b>Share</b> button <span style="font-size:18px">⎋</span> (the square with an arrow), then <b>Add to Home Screen</b>.' : 'Open your browser menu (⋮) and choose <b>Install app</b> or <b>Add to Home screen</b>.'}
        <div style="text-align:right;margin-top:8px"><button class="btn" id="iosTipX">Got it</button></div>`);
      $('iosTipX').onclick = () => topBar('iosTip'); };
  }
})();

// Share card: a picture of the 7-day forecast (plus any storm warning) to send to people
async function shareCard({place, periods, tz}) {
  const days = []; (periods || []).forEach(q => { const last = days[days.length - 1];
    if (q.is_day) days.push({name: q.name.replace('This Afternoon', 'Today'), hi: q.temp_f, short: q.short, pop: q.pop, day: true});
    else if (last && last.lo == null && last.day) { last.lo = q.temp_f; if (q.pop > (last.pop || 0)) last.pop = q.pop; }
    else days.push({name: q.name, lo: q.temp_f, short: q.short, pop: q.pop, day: false}); });
  const D = days.slice(0, 7); if (!D.length) return alert('No forecast to share yet.');
  const W = 1080, rowH = 128, storm = window.twStormNow && window.twStormNow.places.includes(place) ? window.twStormNow : null;
  const H = 300 + (storm ? 130 : 0) + D.length * rowH + 110, cv = document.createElement('canvas'); cv.width = W; cv.height = H;
  const g = cv.getContext('2d'), F = (w, s) => `${w} ${s}px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`;
  const bg = g.createLinearGradient(0, 0, 0, H); bg.addColorStop(0, '#16212d'); bg.addColorStop(1, '#0b1118'); g.fillStyle = bg; g.fillRect(0, 0, W, H);
  const logo = await new Promise(ok => { const im = new Image(); im.onload = () => ok(im); im.onerror = () => ok(null); im.src = 'icons/icon-192.png'; });
  if (logo) { g.save(); g.beginPath(); g.roundRect ? g.roundRect(60, 56, 120, 120, 26) : g.rect(60, 56, 120, 120); g.clip(); g.drawImage(logo, 60, 56, 120, 120); g.restore(); }
  g.fillStyle = '#e6edf3'; g.font = F(800, 58); g.fillText('Timberwolf Wx', 210, 112);
  g.fillStyle = '#8ea0b4'; g.font = F(500, 34); g.fillText(`7-day forecast · ${place}`, 210, 160);
  g.font = F(400, 26); g.fillText(new Date().toLocaleString('en-US', {timeZone: tz, weekday: 'long', month: 'long', day: 'numeric', hour: 'numeric', minute: '2-digit'}), 60, 236);
  let y = 270;
  if (storm) { g.fillStyle = storm.color; g.beginPath(); g.roundRect ? g.roundRect(48, y, W - 96, 106, 18) : g.rect(48, y, W - 96, 106); g.fill();
    g.fillStyle = '#fff'; g.font = F(800, 40); g.fillText(`${storm.icon} ${storm.event.toUpperCase()}`, 76, y + 50);
    g.font = F(500, 28); g.fillText(storm.until ? `Until ${storm.until}. Check the latest before you go anywhere.` : 'Check the latest before you go anywhere.', 76, y + 88); y += 130; }
  D.forEach((d, i) => { const ry = y + i * rowH;
    if (i % 2 === 0) { g.fillStyle = '#ffffff08'; g.fillRect(40, ry, W - 80, rowH); }
    g.fillStyle = '#e6edf3'; g.font = F(700, 38); g.fillText(d.name.length > 14 ? d.name.slice(0, 13) + '…' : d.name, 70, ry + 58);
    g.fillStyle = '#8ea0b4'; g.font = F(400, 26); let sh = d.short || ''; while (g.measureText(sh).width > 400 && sh.length > 4) sh = sh.slice(0, -2); if (sh !== (d.short || '')) sh += '…';
    g.fillText(sh, 70, ry + 98);
    g.font = F(400, 68); g.fillText(typeof icon === 'function' ? icon(d.short || '', d.day) : '', 520, ry + 88);
    if (d.pop) { g.fillStyle = '#74c0fc'; g.font = F(600, 30); g.fillText(`💧${d.pop}%`, 640, ry + 76); }
    g.textAlign = 'right'; g.font = F(800, 52);
    if (d.hi != null) { g.fillStyle = '#ff8787'; g.fillText(`${d.hi}°`, d.lo != null ? 900 : 1010, ry + 82); }
    if (d.lo != null) { g.fillStyle = '#74c0fc'; g.fillText(`${d.lo}°`, 1010, ry + 82); }
    g.textAlign = 'left'; });
  const url = (location.protocol.startsWith('http') ? location.origin + location.pathname : 'emmithan.github.io/timberwolf-wx/').replace(/^https?:\/\//, '').replace(/index\.html$/, '');
  g.fillStyle = '#ffb347'; g.font = F(700, 30); g.fillText(url, 60, H - 50);
  g.fillStyle = '#8ea0b4'; g.font = F(400, 24); g.textAlign = 'right'; g.fillText('Forecast: National Weather Service', W - 60, H - 50); g.textAlign = 'left';
  const blob = await new Promise(ok => cv.toBlob(ok, 'image/png')); const name = `timberwolf-${place.replace(/[^\w]+/g, '-').toLowerCase()}-forecast.png`;
  const file = new File([blob], name, {type: 'image/png'});
  try { if (navigator.canShare && navigator.canShare({files: [file]})) { await navigator.share({files: [file], title: `Timberwolf Wx: ${place}`, text: `7-day forecast for ${place}`}); return; } }
  catch (e) { if (e.name === 'AbortError') return; }
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
}
