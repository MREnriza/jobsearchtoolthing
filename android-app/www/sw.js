/* Offline cache for the Job Tracker PWA shell (app code + shipped assets).
 * Bump CACHE whenever www/ changes so installed PWAs drop the old cache
 * on activation. Personal data lives in localStorage, never here, and
 * cross-origin requests (AI/posting fetches) are never intercepted. */
const CACHE = "job-tracker-android-v2";
const ASSETS = [
  "./",
  "./index.html",
  "./styles.css",
  "./app.js",
  "./core.js",
  "./docx.js",
  "./countries.js",
  "./sync_core.js",
  "./sync_api.js",
  "./sync.js",
  "./manifest.webmanifest",
  "./icons/icon-192.png",
  "./icons/icon-512.png",
  "./icons/icon-maskable-512.png",
  "./assets/companies.csv",
  "./assets/prompt.txt",
  "./assets/template.docx",
  "./vendor/pdf.min.mjs",
  "./vendor/pdf.worker.min.mjs",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(ASSETS))
      .then(() => self.skipWaiting())
      .catch(() => { /* offline first load: cache what we can on next fetch */ })
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return; // AI/job fetches: network only
  event.respondWith(
    caches.match(req).then((hit) => {
      const network = fetch(req).then((resp) => {
        if (resp.ok) {
          const copy = resp.clone();
          caches.open(CACHE).then((cache) => cache.put(req, copy)).catch(() => {});
        }
        return resp;
      }).catch(() => hit);
      return hit || network;
    })
  );
});
