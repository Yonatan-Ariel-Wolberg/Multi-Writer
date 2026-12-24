const CACHE_NAME = 'multiwriter-v6';
const CORE_ASSETS = [
  './',
  './index.html',
  './manifest.json',
  './icon.png',
  './fonts/NotoRashiHebrew-Regular.woff',
  './fonts/NotoRashiHebrew-Regular.ttf',
  './fonts/GveretLevin-Regular.woff',
  './fonts/GveretLevin-Regular.ttf',
  './fonts/Solitreo-Regular.woff',
  './fonts/Solitreo-Regular.ttf'
];
const OPTIONAL_ASSETS = [
  './assets/icon-192.png',
  './assets/icon-512.png',
  './docs/assets/icon-192.png',
  './docs/assets/icon-512.png'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) =>
        cache.addAll(CORE_ASSETS).then(() =>
          Promise.all(
            OPTIONAL_ASSETS.map((assetUrl) =>
              cache.add(assetUrl).catch(() => null)
            )
          )
        )
      )
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.map((key) => {
          if (key !== CACHE_NAME) {
            return caches.delete(key);
          }
          return null;
        })
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') {
    return;
  }

  const acceptHeader = event.request.headers.get('accept') || '';
  const isHtmlRequest =
    event.request.mode === 'navigate' ||
    event.request.destination === 'document' ||
    acceptHeader.includes('text/html');

  // Network-first with cache fallback for HTML/navigation requests so online
  // users always get updated Web Studio builds while remaining offline-capable.
  if (isHtmlRequest) {
    event.respondWith(
      fetch(event.request)
        .then((response) => {
          if (response && response.ok) {
            if (response.type === 'basic') {
              const clone = response.clone();
              caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone)).catch(() => {});
            }
            return response;
          }
          return caches.match(event.request).then((cached) => cached || response);
        })
        .catch(() =>
          caches.match(event.request)
            .then((cached) => cached || caches.match('./index.html'))
            .then((cached) => cached || caches.match('./'))
            .then((cached) => cached || new Response('Offline', { status: 503, statusText: 'Offline' }))
        )
    );
    return;
  }

  let isSameOrigin = true;
  try {
    isSameOrigin = new URL(event.request.url).origin === self.location.origin;
  } catch (_) {
    isSameOrigin = false;
  }

  // Optional cross-origin assets (e.g. SRI-pinned KaTeX CDN): serve cached copy
  // when available, cache verified CORS responses online, and degrade cleanly
  // without throwing when air-gapped so the built-in offline math engine takes over.
  if (!isSameOrigin) {
    event.respondWith(
      caches.match(event.request).then((cached) => {
        if (cached) {
          return cached;
        }
        return fetch(event.request)
          .then((response) => {
            if (response && response.ok && (response.type === 'cors' || response.type === 'basic')) {
              const clone = response.clone();
              caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone)).catch(() => {});
            }
            return response;
          })
          .catch(() => new Response('', { status: 503, statusText: 'Offline' }));
      })
    );
    return;
  }

  // Cache-first with network fallback for same-origin static assets (icons, manifest, etc.).
  event.respondWith(
    caches.match(event.request).then((cached) => {
      if (cached) {
        return cached;
      }
      return fetch(event.request)
        .then((response) => {
          if (response && response.ok && response.type === 'basic') {
            const clone = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone)).catch(() => {});
          }
          return response;
        })
        .catch(() => new Response('', { status: 503, statusText: 'Offline' }));
    })
  );
});
