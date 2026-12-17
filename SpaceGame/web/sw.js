// Keeps the showroom demos on the headset so they still play while the laptop is updating or restarting.
// Only the demos are kept - the game itself always comes fresh from the laptop.
const CACHE = 'spacegame-demos-v1';
const FILES = ['/demo.html', '/three.min.js', '/demos.json'];
self.addEventListener('install', e => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
async function fill() {
  const c = await caches.open(CACHE);
  for (const f of FILES) { try { const r = await fetch(f, { cache: 'no-cache' }); if (r.ok) await c.put(f, r); } catch (e) {} }
}
self.addEventListener('message', e => {
  if (e.data === 'prefetch') e.waitUntil(fill().then(() => self.clients.matchAll().then(cs => cs.forEach(c => c.postMessage('demos-ready')))));
});
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (u.origin !== location.origin || !FILES.includes(u.pathname)) return;
  e.respondWith(caches.open(CACHE).then(async c => {
    const hit = await c.match(u.pathname);
    const net = fetch(e.request).then(r => { if (r.ok) c.put(u.pathname, r.clone()); return r; }).catch(() => null);
    return hit || (await net) || new Response('Offline', { status: 503 });
  }));
});
