// Service Worker：
// - 页面导航 NetworkFirst（开启 Navigation Preload，离线退回缓存外壳）
// - 内容指纹资产 /assets/* 与不可变历史版次 /data/editions/* CacheFirst
// - latest / index / market-live / calendar-live 直通网络，由 HTTP ETag 304 负责

const VERSION = "__BUILD_VERSION__";
const SHELL = `jw-shell-${VERSION}`;
const STATIC = "jw-static-v2";
const EDITIONS = "jw-editions-v2";
const PRECACHE = /*__PRECACHE_URLS__*/ [];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(SHELL).then((c) => c.addAll(PRECACHE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    await self.registration.navigationPreload?.enable().catch(() => {});
    const keep = new Set([SHELL, STATIC, EDITIONS]);
    await Promise.all((await caches.keys()).filter((k) => !keep.has(k)).map((k) => caches.delete(k)));
    await self.clients.claim();
  })());
});

async function cacheFirst(req, name, max) {
  const cache = await caches.open(name);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok && res.type === "basic") {
    await cache.put(req, res.clone());
    const keys = await cache.keys();
    if (keys.length > max) await Promise.all(keys.slice(0, keys.length - max).map((k) => cache.delete(k)));
  }
  return res;
}

async function networkFirst(event) {
  const cache = await caches.open(SHELL);
  try {
    const res = (await event.preloadResponse) || (await fetch(event.request));
    if (res.ok && res.type === "basic") event.waitUntil(cache.put("./", res.clone()));
    return res;
  } catch {
    const hit = await cache.match("./");
    if (hit) return hit;
    throw new Error("offline");
  }
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (req.mode === "navigate") return event.respondWith(networkFirst(event));
  if (url.pathname.startsWith("/assets/")) return event.respondWith(cacheFirst(req, STATIC, 60));
  if (url.pathname.startsWith("/data/editions/")) return event.respondWith(cacheFirst(req, EDITIONS, 40));
});
