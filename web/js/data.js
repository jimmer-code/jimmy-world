// 数据层：版次加载（最新 / 往期 / 索引）与双快轨轮询（market-live、calendar-live）。
// 快轨只在查看最新版次时运行；轮询用 cache:"no-cache" 走 ETag 304，页面隐藏时暂停，回到前台立即补拉一次。

const mem = new Map();

export async function getJSON(url, { revalidate = false, memo = false } = {}) {
  if (memo && mem.has(url)) return mem.get(url);
  const p = fetch(url, revalidate ? { cache: "no-cache" } : {}).then((r) => {
    if (!r.ok) throw new Error(`${r.status} ${url}`);
    return r.json();
  });
  if (memo) {
    mem.set(url, p);
    p.catch(() => mem.delete(url));
  }
  return p;
}

export const loadLatest = (revalidate = false) => getJSON("data/latest.json", { revalidate });
export const loadIndex = () => getJSON("data/index.json", { revalidate: true });
export const loadEdition = (id) => getJSON(`data/editions/${encodeURIComponent(id)}.json`, { memo: true });

const LIVE_SESSIONS = new Set(["open", "lunch", "pre"]);
const STALE_MS = 20 * 60e3;

// market-live：任一市场盘中 / 午休 / 盘前 30 秒一拉，其余 5 分钟
export function marketWait(doc, now = Date.now()) {
  const fresh = doc && now - Date.parse(doc.asof || "") < STALE_MS;
  const live = fresh && ["cn", "us"].some((k) => LIVE_SESSIONS.has(doc?.[k]?.session));
  return live ? 30e3 : 5 * 60e3;
}

// calendar-live：有待公布（pending）或 10 分钟内到点的条目 60 秒一拉，否则 10 分钟
export function calendarWait(doc, now = Date.now()) {
  const items = [...(doc?.economic || []), ...(doc?.earnings || [])];
  const soon = items.some((i) => i.status === "pending" || (i.status === "upcoming" && Date.parse(i.release_at) - now < 10 * 60e3));
  const next = Date.parse(doc?.next_release_at || "");
  return soon || (Number.isFinite(next) && next - now < 10 * 60e3) ? 60e3 : 10 * 60e3;
}

export function createPoller(url, waitFn, onData) {
  let timer = 0, on = false, busy = false, doc = null;
  async function tick() {
    clearTimeout(timer);
    if (!on) return;
    if (document.hidden) return; // 回到前台时由 visibilitychange 续上
    if (!busy) {
      busy = true;
      try {
        const next = await getJSON(url, { revalidate: true });
        if (on) { doc = next; onData(next); }
      } catch {
        /* 快轨缺失或失败：静默保留版次数据 */
      }
      busy = false;
    }
    if (on) timer = setTimeout(tick, waitFn(doc));
  }
  document.addEventListener("visibilitychange", () => { if (on && !document.hidden) tick(); });
  return {
    start() { if (on) return; on = true; tick(); },
    stop() { on = false; clearTimeout(timer); doc = null; },
    get doc() { return on ? doc : null; },
  };
}
