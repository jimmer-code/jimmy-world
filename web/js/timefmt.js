// 新闻报道时间：统一按北京时间显示，兼容旧版次缺失时间字段。

export const BJ_TIME_ZONE = "Asia/Shanghai";

const BJ = new Intl.DateTimeFormat("en-CA", {
  timeZone: BJ_TIME_ZONE,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

const HTML_ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => HTML_ESC[c]);
const attr = (value) => esc(value).replace(/\n/g, "&#10;");

function asDate(value) {
  if (value instanceof Date) return Number.isFinite(value.getTime()) ? value : null;
  if (typeof value !== "string" && typeof value !== "number") return null;
  const d = new Date(value);
  return Number.isFinite(d.getTime()) ? d : null;
}

function entry(value) {
  const date = asDate(value);
  if (!date) return null;
  const parts = Object.fromEntries(BJ.formatToParts(date).map((x) => [x.type, x.value]));
  return {
    iso: String(value),
    ms: date.getTime(),
    date,
    year: Number(parts.year),
    month: Number(parts.month),
    day: Number(parts.day),
    hh: parts.hour,
    mm: parts.minute,
  };
}

function sameDay(a, b) {
  return a && b && a.year === b.year && a.month === b.month && a.day === b.day;
}

function clockOf(x) {
  return x ? `${x.hh}:${x.mm}` : "";
}

function dateClockOf(x) {
  return x ? `${String(x.month).padStart(2, "0")}/${String(x.day).padStart(2, "0")} ${clockOf(x)}` : "";
}

function longDateClockOf(x) {
  return x ? `${x.month}月${x.day}日 ${clockOf(x)}` : "";
}

export function formatStoryTime(iso, { now = new Date(), forceDate = false } = {}) {
  const x = entry(iso);
  if (!x) return "";
  const today = entry(now);
  return !forceDate && sameDay(x, today) ? clockOf(x) : dateClockOf(x);
}

export function relativeCN(iso, now = new Date()) {
  const x = entry(iso);
  const n = entry(now);
  if (!x || !n) return "";
  const delta = Math.max(0, n.ms - x.ms);
  if (delta < 60e3) return "刚刚";
  if (delta < 3600e3) return `${Math.floor(delta / 60e3)}分钟前`;
  if (delta < 86400e3) return `${Math.floor(delta / 3600e3)}小时前`;
  if (delta < 7 * 86400e3) return `${Math.floor(delta / 86400e3)}天前`;
  return `${Math.floor(delta / (7 * 86400e3))}周前`;
}

function sourceEntries(s) {
  return (Array.isArray(s?.sources) ? s.sources : [])
    .map((x) => entry(x?.published_at))
    .filter(Boolean);
}

export function storyTimes(s) {
  const sources = sourceEntries(s);
  const ownLatest = entry(s?.published_at);
  const ownFirst = entry(s?.first_published_at);
  const latest = ownLatest || sources.reduce((best, x) => (!best || x.ms > best.ms ? x : best), null);
  const first = ownFirst || sources.reduce((best, x) => (!best || x.ms < best.ms ? x : best), null);
  return { first, latest };
}

export const storyLatestAt = (s) => storyTimes(s).latest?.iso || null;
export const storyFirstAt = (s) => storyTimes(s).first?.iso || null;

export function storyCount(s) {
  const n = Number(s?.n);
  if (Number.isFinite(n) && n > 0) return Math.round(n);
  const sources = Array.isArray(s?.sources) ? s.sources.filter(Boolean).length : 0;
  return sources > 0 ? sources : null;
}

export function storyTimeTitle(s, { latestEdition = false, now = new Date() } = {}) {
  const { first, latest } = storyTimes(s);
  const lines = [];
  if (latest) {
    const relative = latestEdition ? relativeCN(latest.iso, now) : "";
    lines.push(`最新报道 北京时间 ${longDateClockOf(latest)}${relative ? `（${relative}）` : ""}`);
  }
  if (first && (!latest || first.ms !== latest.ms)) lines.push(`首次报道 ${longDateClockOf(first)}`);
  const count = storyCount(s);
  if (count != null) lines.push(`共 ${count} 篇报道`);
  return lines.join("\n");
}

export function storyTimeHTML(s, { latestEdition = false, now = new Date(), className = "story-time num" } = {}) {
  const { latest } = storyTimes(s);
  if (!latest) return "";
  const text = formatStoryTime(latest.iso, { now });
  if (!text) return "";
  const title = storyTimeTitle(s, { latestEdition, now });
  return `<time class="${esc(className)}" datetime="${attr(latest.iso)}"${title ? ` title="${attr(title)}"` : ""}>${esc(text)}</time>`;
}

export function sourceTimeHTML(iso, { now = new Date() } = {}) {
  const text = formatStoryTime(iso, { now });
  const x = entry(iso);
  return x && text ? `<time class="story-time src-time num" datetime="${attr(x.iso)}">${esc(text)}</time>` : "";
}

export function storyDetailHTML(s, { now = new Date() } = {}) {
  const { first, latest } = storyTimes(s);
  const only = latest || first;
  if (!only) return "";
  const tag = (x, text) => `<time class="num" datetime="${attr(x.iso)}">${esc(text)}</time>`;
  if (first && latest && first.ms !== latest.ms) {
    const latestText = sameDay(first, latest) ? clockOf(latest) : dateClockOf(latest);
    return `<p class="d-time">北京时间 ${tag(first, dateClockOf(first))} 首次报道 <span aria-hidden="true">·</span> ${tag(latest, latestText)} 最新报道</p>`;
  }
  return `<p class="d-time">北京时间 ${tag(only, dateClockOf(only))} 报道</p>`;
}

export function sortStoriesByLatest(items) {
  return [...(items || [])]
    .map((story, index) => ({ story, index, ms: storyTimes(story).latest?.ms ?? null }))
    .sort((a, b) => {
      if (a.ms == null && b.ms == null) return a.index - b.index;
      if (a.ms == null) return 1;
      if (b.ms == null) return -1;
      return b.ms - a.ms || a.index - b.index;
    })
    .map(({ story }) => story);
}
