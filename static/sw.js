/* ==========================================================================
   SaccoPay Service Worker
   - Assets: cache-first (icons, CSS, JS, fonts)
   - /me/* HTML: network-first with 3s timeout → cache fallback → offline.html
   - /api/* GET: network-first with 3s timeout → cache fallback
   - Everything else (admin, POST, etc.): pass-through (network only)
   - Version bump forces cache rebuild.
   ========================================================================== */

const VERSION = "saccopay-v1";
const STATIC_CACHE = `${VERSION}-static`;
const RUNTIME_CACHE = `${VERSION}-runtime`;

// App shell — cached on install. Keep this list small (fast install).
const PRECACHE_ASSETS = [
  "/static/css/tokens.css",
  "/static/css/app.css",
  "/static/js/app.js",
  "/static/js/pwa.js",
  "/static/manifest.json",
  "/static/img/icon-192.png",
  "/static/img/icon-512.png",
  "/static/img/icon-maskable-512.png",
  "/static/img/favicon.svg",
  "/me/license-expired/",
];

// Also cache the offline page so we can always show it when a navigation fails.
const OFFLINE_URL = "/static/offline.html";

// Routes we NEVER cache.
const NEVER_CACHE_PATHS = [
  "/saccos/",
  "/accounts/login/",
  "/accounts/logout/",
  "/accounts/password-change/",
  "/admin/",
  "/api/v1/login/",
  "/api/v1/token/refresh/",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(STATIC_CACHE).then(async (cache) => {
      // Add each asset individually so one 404 doesn't sink the whole install.
      await Promise.all(
        PRECACHE_ASSETS.map((url) =>
          cache.add(url).catch((err) => console.warn("[SW] precache miss:", url, err))
        )
      );
      // Also cache the offline HTML.
      await cache.add(OFFLINE_URL).catch(() => {});
      return self.skipWaiting();
    })
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const keys = await caches.keys();
      await Promise.all(
        keys
          .filter((k) => !k.startsWith(VERSION))
          .map((k) => caches.delete(k))
      );
      await self.clients.claim();
    })()
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;

  // Only handle GET. Let POST/PUT/PATCH/DELETE go straight to network.
  if (req.method !== "GET") return;

  const url = new URL(req.url);

  // Cross-origin — let the browser decide (fonts, Chart.js CDN).
  if (url.origin !== self.location.origin) return;

  // Never cache specified paths.
  if (NEVER_CACHE_PATHS.some((p) => url.pathname.startsWith(p))) return;

  // Static assets — cache-first.
  if (
    url.pathname.startsWith("/static/") ||
    url.pathname.endsWith(".css") ||
    url.pathname.endsWith(".js") ||
    url.pathname.endsWith(".png") ||
    url.pathname.endsWith(".svg") ||
    url.pathname.endsWith(".woff2")
  ) {
    event.respondWith(cacheFirst(req));
    return;
  }

  // API GET — network-first with 3s timeout.
  if (url.pathname.startsWith("/api/")) {
    event.respondWith(networkFirstWithTimeout(req, 3000, RUNTIME_CACHE));
    return;
  }

  // Member portal pages (/me/*) — network-first with offline fallback.
  if (url.pathname.startsWith("/me/") || url.pathname === "/me" || url.pathname === "/me/") {
    event.respondWith(memberPageStrategy(req));
    return;
  }

  // Everything else — let the browser fetch normally.
});

// ---------------------------------------------------------------------------
// Strategies
// ---------------------------------------------------------------------------
async function cacheFirst(req) {
  const cached = await caches.match(req);
  if (cached) return cached;
  try {
    const resp = await fetch(req);
    if (resp && resp.ok) {
      const cache = await caches.open(STATIC_CACHE);
      cache.put(req, resp.clone());
    }
    return resp;
  } catch (err) {
    return new Response("", { status: 504 });
  }
}

async function networkFirstWithTimeout(req, timeoutMs, cacheName) {
  const cache = await caches.open(cacheName);
  const fetchPromise = fetch(req)
    .then((resp) => {
      if (resp && resp.ok) cache.put(req, resp.clone());
      return resp;
    })
    .catch(() => null);

  const timeoutPromise = new Promise((resolve) =>
    setTimeout(() => resolve("__timeout__"), timeoutMs)
  );

  const winner = await Promise.race([fetchPromise, timeoutPromise]);
  if (winner && winner !== "__timeout__") return winner;

  const cached = await cache.match(req);
  if (cached) return cached;
  // Race didn't finish — wait for the real fetch.
  const real = await fetchPromise;
  if (real) return real;
  return new Response(JSON.stringify({ detail: "Offline" }), {
    status: 503,
    headers: { "Content-Type": "application/json" },
  });
}

async function memberPageStrategy(req) {
  const cache = await caches.open(RUNTIME_CACHE);
  try {
    const resp = await withTimeout(fetch(req), 3000);
    if (resp && resp.ok && resp.type === "basic") {
      cache.put(req, resp.clone());
    }
    return resp;
  } catch (err) {
    const cached = await cache.match(req);
    if (cached) return cached;
    // Fall back to the offline shell.
    const offline = await caches.match(OFFLINE_URL);
    if (offline) return offline;
    return new Response(
      "<h1>Offline</h1><p>Please reconnect and try again.</p>",
      { status: 503, headers: { "Content-Type": "text/html" } }
    );
  }
}

function withTimeout(promise, ms) {
  return Promise.race([
    promise,
    new Promise((_, reject) =>
      setTimeout(() => reject(new Error("timeout")), ms)
    ),
  ]);
}

// ---------------------------------------------------------------------------
// Messages from the page (optional but useful).
// ---------------------------------------------------------------------------
self.addEventListener("message", (event) => {
  if (event.data === "SKIP_WAITING") self.skipWaiting();
  if (event.data === "CLEAR_RUNTIME") {
    caches.delete(RUNTIME_CACHE);
  }
});