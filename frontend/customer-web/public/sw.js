/*
 * USM Mart service worker — PWA layer.
 *
 * Deliberately conservative:
 *  - NEVER caches /api/, the encrypted gateway, or cross-origin requests.
 *  - Encrypted page/asset URLs bypass this worker entirely; their tokens must
 *    not be replaced by a cached legacy shell or legacy asset URL.
 *  - Legacy navigations are network-first; immutable/static assets are
 *    cache-first: /assets/ (Vite hashed), /icons/, /manifest.json, and product
 *    images (/media/) with revalidate.
 *  - Dev-safe: Vite's /src/ modules and HMR websocket are untouched.
 */
const VERSION = "v4-encrypted-urls";
const STATIC_CACHE = `ums-static-${VERSION}`;
const PAGE_CACHE = `ums-pages-${VERSION}`;
const CURRENT_CACHES = [STATIC_CACHE, PAGE_CACHE];

// Do not precache root-relative files: a secure SPA shell rewrites those to
// /__secure_assets/<app>/..., and the worker does not know the current app or
// page token at install time. Legacy assets are cached when actually fetched.
const NEVER_CACHE = [
  "/api/",
  "/_secure/",
  "/_pages/",
  "/__secure_assets/",
  "/console/",
  "/admin/",
  "/sw.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => !CURRENT_CACHES.includes(key))
            .map((key) => caches.delete(key)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

function isNeverCache(url) {
  return NEVER_CACHE.some((path) => url.pathname.startsWith(path));
}

function isEncryptedGateway(url) {
  return (
    url.pathname.startsWith("/_secure/") ||
    url.pathname.startsWith("/_pages/") ||
    url.pathname.startsWith("/__secure_assets/")
  );
}

function isStaticAsset(url) {
  return (
    url.pathname.startsWith("/assets/") ||
    url.pathname.startsWith("/icons/") ||
    url.pathname === "/manifest.json" ||
    url.pathname.endsWith(".webmanifest")
  );
}

function isMedia(url) {
  return url.pathname.startsWith("/media/");
}

async function networkFirstNavigation(request) {
  const cache = await caches.open(PAGE_CACHE);
  try {
    const fresh = await fetch(request);
    if (fresh && fresh.ok) {
      cache.put(request, fresh.clone());
    }
    return fresh;
  } catch (err) {
    const cached = await cache.match(request);
    if (cached) return cached;
    // Do not fall back to a legacy root shell: it can contain plaintext asset
    // and route URLs after encrypted mode has been enabled.
    throw err;
  }
}

async function cacheFirst(request) {
  const cache = await caches.open(STATIC_CACHE);
  const cached = await cache.match(request);
  if (cached) return cached;
  const fresh = await fetch(request);
  if (fresh && fresh.ok) {
    cache.put(request, fresh.clone());
  }
  return fresh;
}

async function staleWhileRevalidate(request) {
  const cache = await caches.open(STATIC_CACHE);
  const cached = await cache.match(request);
  const network = fetch(request)
    .then((fresh) => {
      if (fresh && fresh.ok) {
        cache.put(request, fresh.clone());
      }
      return fresh;
    })
    .catch(() => undefined);
  if (cached) {
    // Kick off the revalidation; answer from cache immediately.
    network.catch(() => {});
    return cached;
  }
  const fresh = await network;
  if (fresh) return fresh;
  throw new Error("offline and not cached");
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return; // MSG91 widget, fonts CDN, etc.
  // Secure tokens are opaque, single-purpose transport URLs. Always let the
  // network/Django gateway handle them instead of caching or rewriting them.
  if (isEncryptedGateway(url) || isNeverCache(url)) return;

  if (request.mode === "navigate") {
    event.respondWith(networkFirstNavigation(request));
    return;
  }
  if (isStaticAsset(url)) {
    event.respondWith(cacheFirst(request));
    return;
  }
  if (isMedia(url)) {
    event.respondWith(staleWhileRevalidate(request));
    return;
  }
  // Everything else (dev modules, API GETs already excluded, unknown) →
  // straight to the network, no interception.
});
