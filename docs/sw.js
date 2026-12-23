// Minimal service worker: lets the app be installed and shows the last loaded page if you are offline.
// Only the page itself is handled; results.json and other requests always go straight to the network.
const CACHE = 'pcso-lotto-shell-v1';

self.addEventListener('install', () => self.skipWaiting());

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', event => {
  if (event.request.mode !== 'navigate') return;
  event.respondWith(
    fetch(event.request)
      .then(res => {
        const copy = res.clone();
        caches.open(CACHE).then(c => c.put(self.registration.scope, copy));
        return res;
      })
      .catch(() => caches.match(self.registration.scope).then(r => r || Response.error()))
  );
});
