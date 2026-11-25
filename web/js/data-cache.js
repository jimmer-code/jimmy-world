// 分层数据请求与客户端 SWR 快照缓存：
// - 不可变资源（countries.json、历史版次 editions/*）：走浏览器 HTTP 强缓存 + 内存去重，绝不重复下载。
// - 动态数据（latest / index / market-live / calendar-live）：永不用 cache:"no-store"（不破坏 ETag 304 与 bfcache），
//   首屏预加载走默认缓存策略以命中 <link rel="preload">，轮询走 cache:"no-cache" 强制 ETag 校验。
// - SWR 快照（Cache API）：回访毫秒级首屏渲染，同时后台静默校对 ETag，仅当版次真正变化时无缝刷新。

const SNAP_CACHE = "jworld-snap-v1";
const SNAP_PREFIX = "/__jworld_snap__/";
const mem = new Map();

export function editionVersion(ed) {
  if (!ed || typeof ed !== "object") return "";
  return `${ed.id || ""}|${ed.generated || ""}`;
}

export function isFreshSnapshot(savedAt, maxAgeMs, now = Date.now()) {
  if (!Number.isFinite(savedAt)) return false;
  if (!Number.isFinite(maxAgeMs) || maxAgeMs <= 0) return true;
  return now - savedAt <= maxAgeMs;
}

export async function fetchJSON(url, { revalidate = false, priority, memoize = false } = {}) {
  if (memoize && mem.has(url)) return mem.get(url);
  const init = {};
  if (revalidate) init.cache = "no-cache";
  if (priority) init.priority = priority;
  const p = fetch(url, init).then((res) => {
    if (!res.ok) throw new Error(`${res.status} ${url}`);
    return res.json();
  });
  if (!memoize) return p;
  mem.set(url, p);
  p.catch(() => { if (mem.get(url) === p) mem.delete(url); });
  return p;
}

// 不可变静态 JSON（countries.json、历史版次）：命中 preload / HTTP immutable 缓存 + 会话内内存复用
export function fetchImmutableJSON(url, { priority } = {}) {
  return fetchJSON(url, { revalidate: false, priority, memoize: true });
}

// 实时/高频数据：保留 ETag 304 能力，首屏可命中 preload（revalidate:false），轮询强制校验（revalidate:true）
export function fetchLiveJSON(url, { revalidate = false, priority } = {}) {
  return fetchJSON(url, { revalidate, priority, memoize: false });
}

export function clearMemoryCache() {
  mem.clear();
}

function snapReq(key) {
  return `${SNAP_PREFIX}${encodeURIComponent(key)}`;
}

export async function readSnapshot(key, { maxAgeMs = 36 * 3600e3 } = {}) {
  if (typeof caches === "undefined") return null;
  try {
    const cache = await caches.open(SNAP_CACHE);
    const res = await cache.match(snapReq(key));
    if (!res) return null;
    const savedAt = Number(res.headers.get("X-Saved-At"));
    const data = await res.json();
    return { data, savedAt, fresh: isFreshSnapshot(savedAt, maxAgeMs) };
  } catch {
    return null;
  }
}

export async function writeSnapshot(key, data) {
  if (typeof caches === "undefined" || data == null) return;
  try {
    const cache = await caches.open(SNAP_CACHE);
    const body = JSON.stringify(data);
    const res = new Response(body, {
      headers: {
        "Content-Type": "application/json; charset=utf-8",
        "X-Saved-At": String(Date.now()),
      },
    });
    await cache.put(snapReq(key), res);
  } catch { /* 存储配额满或隐私模式：静默跳过 */ }
}

// 让出主线程一拍，确保首屏（地球 + 右栏）先完成绘制，再构建首屏以下重区块（兼容非 Chrome 浏览器）
export function yieldToMain() {
  if (typeof globalThis.scheduler?.yield === "function") return globalThis.scheduler.yield();
  return new Promise((resolve) => setTimeout(resolve, 0));
}

export function sortEditions(arr, sortKey) {
  return (Array.isArray(arr) ? arr : []).slice()
    .sort((a, b) => sortKey(b?.id) - sortKey(a?.id) || String(b?.id).localeCompare(String(a?.id)));
}

export function registerSW() {
  if (typeof navigator !== "undefined" && "serviceWorker" in navigator && globalThis.location?.protocol === "https:") {
    globalThis.addEventListener("load", () => { navigator.serviceWorker.register("sw.js").catch(() => {}); }, { once: true });
  }
}

export function trackUmami() {
  let n = 0;
  const tryTrack = () => {
    if (globalThis.umami?.track) globalThis.umami.track();
    else if (++n < 20) setTimeout(tryTrack, 500);
  };
  tryTrack();
}

export async function bootEdition({
  hash, countries, countriesUrl, sortKey, marketUrl, calendarUrl,
  loadEdition, onIndex, onPaint, isStaleView,
}) {
  const countriesP = countries ? Promise.resolve(countries) : fetchImmutableJSON(countriesUrl, { priority: "high" });
  const indexP = fetchLiveJSON("data/index.json", { revalidate: false, priority: "low" })
    .then((arr) => {
      const sorted = sortEditions(arr, sortKey);
      writeSnapshot("index", sorted);
      onIndex?.(sorted);
      return sorted;
    })
    .catch(() => null);

  if (!hash.e) {
    await bootLatest({
      countriesP, marketUrl, calendarUrl, isStaleView,
      onIndexSnap: (arr) => onIndex?.(sortEditions(arr, sortKey), { fromSnap: true }),
      onPaint: (p) => onPaint({ ...p, keepE: false }),
    });
    return;
  }
  const [c, ed] = await Promise.all([countriesP, loadEdition(hash.e, null, { revalidate: false })]);
  const idx = (await indexP) || [];
  const latest = idx[0]?.id;
  onPaint({ countries: c, ed, keepE: ed.id === hash.e && ed.id !== latest, mktSnap: null, calSnap: null, prefetched: null, initial: true });
}

// 首页默认入口并行启动 + SWR 瞬间首屏：
// 1) latest / countries / market-live / calendar-live 在 t=0 同时发出（零串行瀑布）
// 2) 本地有新鲜快照且 countries 就绪时立刻首屏渲染（回访 ~20ms）
// 3) 后台 ETag 校验返回后，仅当版次变化才无缝重绘；断网时静默保留快照
export async function bootLatest({
  countriesP,
  latestUrl = "data/latest.json",
  marketUrl,
  calendarUrl,
  onIndexSnap,
  onPaint,
  isStaleView,
}) {
  const latestP = fetchLiveJSON(latestUrl, { revalidate: false, priority: "high" });
  const mktP = marketUrl ? fetchLiveJSON(marketUrl, { revalidate: false, priority: "low" }).catch(() => null) : Promise.resolve(null);
  const calP = calendarUrl ? fetchLiveJSON(calendarUrl, { revalidate: false, priority: "low" }).catch(() => null) : Promise.resolve(null);
  const [snapEd, snapIdx, snapMkt, snapCal] = await Promise.all([
    readSnapshot("latest"),
    readSnapshot("index"),
    readSnapshot("market-live", { maxAgeMs: 15 * 60e3 }),
    readSnapshot("calendar-live", { maxAgeMs: 2 * 3600e3 }),
  ]);
  if (snapIdx?.data?.length) onIndexSnap?.(snapIdx.data);

  let paintedVersion = "";
  if (snapEd?.fresh && snapEd.data?.id) {
    const countries = await countriesP;
    paintedVersion = editionVersion(snapEd.data);
    onPaint({
      countries,
      ed: snapEd.data,
      mktSnap: snapMkt?.fresh ? snapMkt.data : null,
      calSnap: snapCal?.fresh ? snapCal.data : null,
      prefetched: { mktP, calP },
      initial: true,
    });
  }

  try {
    const [countries, freshEd] = await Promise.all([countriesP, latestP]);
    writeSnapshot("latest", freshEd);
    const nextVersion = editionVersion(freshEd);
    if (!paintedVersion || (!isStaleView?.() && nextVersion !== paintedVersion)) {
      onPaint({
        countries,
        ed: freshEd,
        mktSnap: null,
        calSnap: null,
        prefetched: { mktP, calP },
        initial: !paintedVersion,
      });
    }
  } catch (err) {
    if (!paintedVersion && snapEd?.data?.id) {
      const countries = await countriesP;
      onPaint({ countries, ed: snapEd.data, mktSnap: null, calSnap: null, prefetched: null, initial: true });
      return;
    }
    if (!paintedVersion) throw err;
  }
}
