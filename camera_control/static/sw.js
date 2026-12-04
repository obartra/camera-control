// Cache only a generic offline notice. Never store footage, API responses or auth.
const CACHE = "camera-offline-v2";
self.addEventListener("install", (event) =>
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.add("/assets/offline.html")),
  ),
);
self.addEventListener("activate", (event) =>
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k.startsWith("camera-offline-") && k !== CACHE)
            .map((k) => caches.delete(k)),
        ),
      ),
  ),
);
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (
    event.request.mode === "navigate" &&
    url.origin === self.location.origin &&
    url.pathname === "/"
  )
    event.respondWith(
      fetch(event.request).catch(() => caches.match("/assets/offline.html")),
    );
});
