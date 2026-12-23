/* VRPossible PWA Service Worker - network-first for static assets; never caches /api/ or media streams. */
const CACHE_NAME = "vrpossible-shell-v3";
const SHELL_ASSETS = [
  "/",
  "/static/css/app.css",
  "/static/icon.png",
  "/static/manifest.json",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // Never intercept API, auth, streams, or range requests
  if (url.pathname.startsWith("/api/") || req.headers.has("range")) return;

  if (url.pathname.startsWith("/static/")) {
    // Network-first with revalidation so container upgrades take effect immediately without clearing site data
    event.respondWith(
      fetch(req, { cache: "no-cache" })
        .then((resp) => {
          if (resp.ok) {
            const copy = resp.clone();
            caches.open(CACHE_NAME).then((c) => c.put(req, copy)).catch(() => {});
          }
          return resp;
        })
        .catch(() => caches.match(req))
    );
  }
});
