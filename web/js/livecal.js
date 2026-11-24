// 日程快轨：把 data/calendar-live.json 叠加到最新版次的 data.calendar 上，并决定轮询节奏。
// 纯函数、不碰 DOM、不 import 别的模块（pipeline/tests 用 node 直接跑）。契约见 docs/data-contract.md「日程快轨」。

export const LIVE_URL = "data/calendar-live.json";
export const LIVE_MAX_AGE_MS = 2 * 3600e3; // 快轨 asof 超过 2 小时视为失效
export const TICK_MS = 60e3;
export const REFRESH_MS = 10 * 60e3; // 没有临近条目时，最新版次也每 10 分钟顺手拉一次
const FETCH_LEAD_MS = 5 * 60e3; // 下一条到点前 5 分钟开始拉
const TICK_LEAD_MS = 60 * 60e3; // 1 小时内有条目才需要本地时钟刷新倒计时
const EARN_WINDOW_MS = 45 * 60e3;

// 快轨提供、覆盖版次的字段；标题 / 公司名保留版次里的中文
const OVERLAY = ["release_at", "time_bj", "status", "actual", "revised", "forecast", "previous",
  "surprise", "surprise_zh", "eps_actual", "surprise_pct", "eps_forecast", "fiscal_quarter"];
const CJK = /[一-鿿]/;

// 条目的发布时刻（毫秒）：release_at 优先，旧版次退回 time_bj（北京时间）
export function releaseMs(row) {
  const t = Date.parse(row?.release_at ?? "");
  if (Number.isFinite(t)) return t;
  const m = /(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})/.exec(String(row?.time_bj ?? ""));
  if (!m) return null;
  const b = Date.parse(`${m[1]}T${m[2]}:00+08:00`);
  return Number.isFinite(b) ? b : null;
}

export function liveFresh(live, nowMs) {
  if (!live || typeof live !== "object" || live.schema !== 1) return false;
  const asof = Date.parse(live.asof ?? "");
  return Number.isFinite(asof) && nowMs - asof <= LIVE_MAX_AGE_MS && asof - nowMs <= 10 * 60e3;
}

function mergeRows(base, extra) {
  const rows = (Array.isArray(base) ? base : []).filter(Boolean);
  const add = (Array.isArray(extra) ? extra : []).filter((x) => x && x.id);
  if (!add.length) return rows;
  const byId = new Map(add.map((x) => [x.id, x]));
  const seen = new Set();
  const out = rows.map((row) => {
    const hit = row.id != null ? byId.get(row.id) : null;
    if (!hit) return row;
    seen.add(row.id);
    const merged = { ...row };
    for (const k of OVERLAY) if (k in hit) merged[k] = hit[k];
    for (const k of ["title", "name"]) {
      if (hit[k] && !CJK.test(String(row[k] ?? "")) && CJK.test(String(hit[k]))) merged[k] = hit[k];
    }
    return merged;
  });
  for (const x of add) if (!seen.has(x.id)) out.push({ ...x });
  return out.sort((a, b) => (releaseMs(a) ?? Infinity) - (releaseMs(b) ?? Infinity));
}

// 最新版次 + 快轨 → 新的 calendar 对象；非最新版次、快轨缺失或失效时原样返回版次数据（往期严格隔离）
export function mergeCalendar(cal, live, { latest, nowMs }) {
  if (!latest || !cal || typeof cal !== "object" || !liveFresh(live, nowMs)) return cal;
  return {
    ...cal,
    live_asof: live.asof,
    economic: mergeRows(cal.economic, live.economic),
    earnings: mergeRows(cal.earnings, live.earnings),
  };
}

// 展示用状态：往期只认 released（其余按老样子显示预期 / 前值，返回 null）；
// 最新版次里到点但仍标 upcoming 的，本地按 pending 显示。旧版次没有 status 一律 null。
export function viewStatus(row, { latest, nowMs }) {
  const st = row?.status;
  if (!st) return null;
  if (!latest) return st === "released" ? "released" : null;
  if (st === "upcoming") {
    const t = releaseMs(row);
    return t != null && t <= nowMs ? "pending" : "upcoming";
  }
  return st === "pending" || st === "released" ? st : null;
}

// 1 小时内的倒计时文案（只在最新版次显示）
export function countdown(row, nowMs) {
  const t = releaseMs(row);
  if (t == null || t <= nowMs || t - nowMs > TICK_LEAD_MS) return "";
  const min = Math.max(1, Math.ceil((t - nowMs) / 60e3));
  return `还有 ${min} 分`;
}

// 财报过了 45 分钟发布窗口仍无实际 EPS：「待同步」，窗口内「待公布」
export function pendingLabel(row, kind, nowMs) {
  if (kind !== "earnings") return "待公布";
  const t = releaseMs(row);
  return t != null && nowMs > t + EARN_WINDOW_MS ? "待同步" : "待公布";
}

// 轮询计划：{ fetch: 现在该不该拉快轨, tick: 要不要 60 秒本地刷新 }
export function pollPlan(cal, { latest, nowMs }) {
  if (!latest || !cal) return { fetch: false, tick: false };
  let fetch = false;
  let tick = false;
  const rows = [...(cal.economic || []).map((r) => [r, "economic"]), ...(cal.earnings || []).map((r) => [r, "earnings"])];
  for (const [row, kind] of rows) {
    if (!row || !row.status) continue;
    const st = viewStatus(row, { latest, nowMs });
    if (st === "released") continue;
    const t = releaseMs(row);
    if (st === "pending") {
      tick = true;
      // 财报过了发布窗口还没实际 EPS（Nasdaq 常滞后一天）：不再每分钟拉，交给 10 分钟兜底刷新
      if (!(kind === "earnings" && t != null && nowMs > t + EARN_WINDOW_MS)) fetch = true;
      continue;
    }
    if (t == null) continue;
    if (t - nowMs <= FETCH_LEAD_MS) fetch = true;
    if (t - nowMs <= TICK_LEAD_MS) tick = true;
  }
  return { fetch, tick: tick || fetch };
}
