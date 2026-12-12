const CACHE = "med-v2";
const FILES = ["/", "/manifest.json", "/icon.svg"];
self.addEventListener("install", e => e.waitUntil(caches.open(CACHE).then(c => c.addAll(FILES))));
self.addEventListener("fetch", e => {
  if (e.request.url.includes("/api/")) return;       // API always live
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
