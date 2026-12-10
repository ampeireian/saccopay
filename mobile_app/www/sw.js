/* SaccoPay mobile SW — caches the shell for offline first-launch. */
const VERSION = "saccopay-mobile-v1";
const CACHE = VERSION + "-shell";

const SHELL = [
  "./index.html",
  "./set-pin.html",
  "./dashboard.html",
  "./savings.html",
  "./loans.html",
  "./profile.html",
  "./license-expired.html",
  "./css/app.css",
  "./js/api.js",
  "./js/db.js",
  "./js/auth.js",
  "./js/app.js",
  "./js/offline.js",
];

self.addEventListener("install", (e) => {
  e.waitUntil(
    caches.open(CACHE).then(async (c) => {
      await Promise.all(
        SHELL.map((u) => c.add(u).catch(() => {}))
      );
      return self.skipWaiting();
    })
  );
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    (async () => {
      const keys = await caches.keys();
      await Promise.all(
        keys.filter((k) => !k.startsWith(VERSION)).map((k) => caches.delete(k))
      );
      await self.clients.claim();
    })()
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  // Never cache API calls.
  if (url.pathname.startsWith("/api/")) return;

  event.respondWith(
    caches.match(req).then((cached) => {
      if (cached) return cached;
      return fetch(req).then((resp) => {
        if (resp && resp.ok && resp.type === "basic") {
          const copy = resp.clone();
          caches.open(CACHE).then((c) => c.put(req, copy));
        }
        return resp;
      }).catch(() => {
        // Offline fallback for navigations.
        if (req.mode === "navigate") return caches.match("./index.html");
        return new Response("", { status: 504 });
      });
    })
  );
});