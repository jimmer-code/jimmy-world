// 轻量 Service Worker：
// - HTML 导航：NetworkFirst（开启 Navigation Preload；弱网/离线秒退缓存外壳）
// - 内容指纹静态资产（/assets/*）与不可变历史版次（/data/editions/*）：CacheFirst（0ms 离线命中）
// - 动态 JSON（latest / index / market-live / calendar-live）与第三方请求：直通网络，由 HTTP ETag + data-cache.js SWR 接管

const VERSION = "__BUILD_VERSION__";
const SHELL_CACHE = `jworld-shell-${VERSION}`;
const STATIC_CACHE = "jworld-static-v1";
const EDITION_CACHE = "jworld-editions-v1";
const PRECACHE = /*__PRECACHE_URLS__*/ [];
const MAX_EDITIONS = 30;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE)
      .then((cache) => (PRECACHE.length ? cache.addAll(PRECACHE) : undefined))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    if (self.registration.navigationPreload) {
      await self.registration.navigationPreload.enable().catch(() => {});
    }
    const keys = await caches.keys();
    await Promise.all(
      keys
        .filter((k) => k.startsWith("jworld-shell-") && k !== SHELL_CACHE)
        .map((k) => caches.delete(k)),
    );
    await self.clients.claim();
  })());
});

async function cacheFirst(req, cacheName, maxEntries = 0) {
  const cache = await caches.open(cacheName);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok && res.type === "basic") {
    await cache.put(req, res.clone());
    if (maxEntries > 0) {
      const keys = await cache.keys();
      if (keys.length > maxEntries) {
        await Promise.all(keys.slice(0, keys.length - maxEntries).map((k) => cache.delete(k)));
      }
    }
  }
  return res;
}

async function networkFirstNav(event) {
  const cache = await caches.open(SHELL_CACHE);
  try {
    const preloaded = await event.preloadResponse;
    const res = preloaded || await fetch(event.request);
    if (res && res.ok && res.type === "basic") {
      event.waitUntil(cache.put(event.request, res.clone()));
    }
    return res;
  } catch {
    const hit = await cache.match(event.request) || await cache.match("./") || await cache.match("/index.html");
    if (hit) return hit;
    throw new Error("offline");
  }
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  if (request.mode === "navigate") {
    event.respondWith(networkFirstNav(event));
    return;
  }
  if (url.pathname.startsWith("/assets/")) {
    event.respondWith(cacheFirst(request, STATIC_CACHE, 60));
    return;
  }
  if (url.pathname.startsWith("/data/editions/") && url.pathname.endsWith(".json")) {
    event.respondWith(cacheFirst(request, EDITION_CACHE, MAX_EDITIONS));
  }
});
