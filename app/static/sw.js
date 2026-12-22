const CACHE_NAME = 'omniconv-v7';
const SHARED_CACHE = 'omniconv-shared';
const OFFLINE_PAGE = '/static/offline.html';
const OFFLINE_FILES = [OFFLINE_PAGE, '/static/js/offline.js', '/static/css/offline.css'];

self.addEventListener('install', (event) => {
  self.skipWaiting();
  event.waitUntil(caches.open(CACHE_NAME).then((cache) => cache.addAll(OFFLINE_FILES)));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE_NAME && key !== SHARED_CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

async function takeShared(request) {
  try {
    const form = await request.formData();
    await caches.delete(SHARED_CACHE);
    const cache = await caches.open(SHARED_CACHE);
    const files = form.getAll('files').filter((file) => file instanceof File && file.size);
    await Promise.all(files.map((file, index) => cache.put(`/share/file/${index}`, new Response(file, { headers: { 'X-Name': encodeURIComponent(file.name) } }))));
    const words = ['url', 'text', 'title'].map((name) => form.get(name)).filter(Boolean).join(' ');
    if (words) await cache.put('/share/words', new Response(words));
    return Response.redirect('/share', 303);
  } catch (error) {
    return Response.redirect('/share?failed=1', 303);
  }
}

self.addEventListener('fetch', (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method === 'POST' && url.origin === self.location.origin && url.pathname === '/share') {
    event.respondWith(takeShared(request));
    return;
  }
  if (request.method !== 'GET' || url.origin !== self.location.origin) return;

  if (request.mode === 'navigate') {
    event.respondWith(fetch(request).catch(() => caches.match(OFFLINE_PAGE)));
    return;
  }
  if (!url.pathname.startsWith('/static/') || url.searchParams.has('v')) return;

  event.respondWith(
    fetch(request)
      .then((response) => {
        if (response.ok) {
          const copy = response.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
        }
        return response;
      })
      .catch(() => caches.match(request).then((cached) => cached || Response.error()))
  );
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  event.waitUntil(self.clients.matchAll({ type: 'window' }).then((pages) => (pages[0] ? pages[0].focus() : self.clients.openWindow('/jobs'))));
});
