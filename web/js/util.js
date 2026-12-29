// 通用工具：转义、数字与涨跌格式、北京时间、版次标签、埋点。

export const $ = (id) => document.getElementById(id);

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ESC[c]);

export const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);

export function fmt(v, digits) {
  const n = num(v);
  if (n == null) return "—";
  const d = digits ?? (Math.abs(n) >= 1000 ? 2 : Math.abs(n) >= 10 ? 2 : 3);
  return n.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
}

// A 股习惯：红涨绿跌。返回 up / down / flat。
export const dir = (v) => (num(v) == null || Math.abs(v) < 0.005 ? "flat" : v > 0 ? "up" : "down");

export function pct(v, digits = 2) {
  const n = num(v);
  if (n == null) return "—";
  return `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n).toFixed(digits)}%`;
}

export const chg = (v, digits = 2) => `<span class="chg ${dir(v)}">${pct(v, digits)}</span>`;

// 亿元（数据里的 *_bn 单位是亿元）→ 「1.20 万亿」/「7765 亿」
export function yi(bn) {
  const n = num(bn);
  if (n == null) return "—";
  return Math.abs(n) >= 10000 ? `${(n / 10000).toFixed(2)} 万亿` : `${Math.round(n)} 亿`;
}

const BJ = 8 * 3600e3;
const bjParts = (ms) => {
  const d = new Date(ms + BJ);
  return { y: d.getUTCFullYear(), m: d.getUTCMonth() + 1, d: d.getUTCDate(), h: d.getUTCHours(), mi: d.getUTCMinutes(), wd: d.getUTCDay() };
};
const p2 = (n) => String(n).padStart(2, "0");
const toMs = (iso) => (typeof iso === "number" ? iso : Date.parse(iso || ""));

export function bjTime(iso) {
  const ms = toMs(iso);
  if (!Number.isFinite(ms)) return "";
  const p = bjParts(ms);
  return `${p2(p.h)}:${p2(p.mi)}`;
}

export function bjDate(iso, { year = false, weekday = false } = {}) {
  const ms = toMs(iso);
  if (!Number.isFinite(ms)) return "";
  const p = bjParts(ms);
  const wd = weekday ? ` 周${"日一二三四五六"[p.wd]}` : "";
  return `${year ? `${p.y}年` : ""}${p.m}月${p.d}日${wd}`;
}

export const bjDateTime = (iso) => `${bjDate(iso)} ${bjTime(iso)}`;

export function ago(iso, now = Date.now()) {
  const ms = toMs(iso);
  if (!Number.isFinite(ms)) return "";
  const m = Math.round((now - ms) / 60e3);
  if (m < 1) return "刚刚";
  if (m < 60) return `${m} 分钟前`;
  const h = Math.round(m / 60);
  if (h < 36) return `${h} 小时前`;
  return `${Math.round(h / 24)} 天前`;
}

// 版次：新格式 YYYY-MM-DD-HH（北京时间整点，每日 08/12/16/21 四档），兼容历史 -am / -pm。
export function editionSlot(ed) {
  const id = String(ed?.id || "");
  const m = /-(am|pm|\d{2})$/.exec(id);
  let h = null;
  if (m && /\d{2}/.test(m[1])) h = Number(m[1]);
  else if (ed?.generated) h = bjParts(toMs(ed.generated)).h;
  if (m?.[1] === "am" && h == null) h = 8;
  if (m?.[1] === "pm" && h == null) h = 21;
  const name = h == null ? "" : h < 11 ? "早间" : h < 15 ? "午间" : h < 19 ? "午后" : "晚间";
  return { hour: h, name };
}

export function editionLabel(ed) {
  const s = editionSlot(ed);
  const date = ed?.generated ? bjDate(ed.generated) : String(ed?.id || "").slice(5, 10).replace("-", "月") + "日";
  return `${date} ${s.name ? `${s.name}版` : ""}`.trim();
}

export const CAT = {
  conflict: "冲突",
  politics: "政治",
  economy: "经济",
  tech: "科技",
  disaster: "灾害",
  society: "社会",
  science: "科学",
};

export const STATUS = { new: "新", developing: "进展", ongoing: "持续" };
export const STATUS_LONG = { new: "本期新增", developing: "有新进展", ongoing: "持续关注" };

export const trendIcon = (t) => (t === "up" ? "↑" : t === "down" ? "↓" : "");

export function track(name, data) {
  try {
    window.umami?.track(name, data);
  } catch {
    /* 统计不可用时忽略 */
  }
}

export const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

// 长距离滚动结束后再强调目标。较早的浏览器返回 undefined，会在下一微任务强调。
let lastFlash = null, flashTimer;
export async function flashTo(el, { scrollEl = el, block = "center" } = {}) {
  if (!el) return;
  clearTimeout(flashTimer);
  lastFlash?.classList.remove("flash");
  lastFlash = el;
  await scrollEl.scrollIntoView({ behavior: reducedMotion() ? "instant" : "smooth", block });
  if (lastFlash !== el || !el.isConnected) return;
  el.classList.add("flash");
  flashTimer = setTimeout(() => el.classList.remove("flash"), 1800);
}

export function sentence(text, max = 80) {
  const s = String(text || "").trim();
  if (s.length <= max) return s;
  const cut = s.slice(0, max);
  const i = Math.max(cut.lastIndexOf("。"), cut.lastIndexOf("；"), cut.lastIndexOf("，"));
  return (i > max * 0.5 ? cut.slice(0, i) : cut) + "…";
}
