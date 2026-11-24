// 实时大盘：把 data/market-live.json（tencent 上 world-market-live 常驻采集）画成「今日市场」顶部的实时卡。
// A 股 / 美股任一开盘时出现：每个市场一块（主指数大字 + 分时，其余指数紧凑行 + 迷你分时），
// A 股开盘日再加国家队实时判断（搬自 panel.kangupiao.cn）。全部时间按北京时间。契约见 docs/data-contract.md「实时大盘」。
// 只在最新版次叠加，往期严格不读；这里只放纯函数，轮询在 main.js。
import { esc, fmtNum, chg, num, fmtYi, icon } from "./util.js";

export const MARKET_LIVE_URL = "data/market-live.json";
export const FAST_MS = 30e3;      // 有市场开盘：30 秒
export const SLOW_MS = 5 * 60e3;  // 都没开盘：5 分钟看一眼（等开盘）
const STALE_MS = 10 * 60e3;       // 采集器 10 分钟没更新就当失效，整卡不出

const LIVE_SESSIONS = new Set(["open", "lunch", "pre"]);
const SESSION_ZH = { open: "盘中", lunch: "午间休市", pre: "盘前", closed: "已收盘" };
const NT_LV = { on: "上班了", likely: "像在上班", maybe: "有点动静", off: "没看到", none: "等开盘" };
const NT_GAUGE = [["off", "没看到", "<15%"], ["maybe", "有点动静", "15–40%"], ["likely", "像在上班", "40–70%"], ["on", "上班了", "≥70%"]];
const NT_ORDER = ["off", "maybe", "likely", "on"];
const hhmm = (m) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const NT_SLOTS = [...Array.from({ length: 24 }, (_, i) => hhmm(575 + i * 5)), ...Array.from({ length: 24 }, (_, i) => hhmm(785 + i * 5))];

const bjDay = (ms) => new Date(ms + 8 * 3600e3).toISOString().slice(0, 10);
const clock = (s) => /\d{2}:\d{2}/.exec(String(s || ""))?.[0] || "";

/** 采集器是否新鲜、要不要出卡、下次多久后再拉。doc 为空也返回 { show:false, wait:FAST_MS }。 */
export function marketPlan(doc, nowMs) {
  const asof = Date.parse(doc?.asof || "");
  const fresh = Number.isFinite(asof) && nowMs - asof < STALE_MS;
  const live = fresh && ["cn", "us"].some((k) => LIVE_SESSIONS.has(doc?.[k]?.session));
  const open = fresh && ["cn", "us"].some((k) => doc?.[k]?.session === "open");
  return { show: live, wait: !doc ? FAST_MS : open || live ? FAST_MS : SLOW_MS };
}

// 分时 SVG：x 按开盘后第几分钟铺满全天（A 股 240、美股 390），昨收画虚线基准，线和面按当前涨跌红绿
function spark(points, span, prev, { w = 120, h = 36, area = false } = {}) {
  const pts = (Array.isArray(points) ? points : []).filter((p) => Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[1]));
  if (pts.length < 2 || !span) return `<span class="ml-sp ml-sp-empty" style="--w:${w}px;--h:${h}px"></span>`;
  const vals = pts.map((p) => p[1]).concat(Number.isFinite(prev) ? [prev] : []);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
  const pad = (hi - lo) * 0.08;
  lo -= pad; hi += pad;
  const X = (m) => (m / span) * w;
  const Y = (v) => h - ((v - lo) / (hi - lo)) * h;
  const d = pts.map((p, i) => `${i ? "L" : "M"}${X(p[0]).toFixed(1)} ${Y(p[1]).toFixed(1)}`).join("");
  const last = pts[pts.length - 1][1];
  const cls = Number.isFinite(prev) ? (last > prev ? "up" : last < prev ? "down" : "flat") : "flat";
  const base = Number.isFinite(prev) ? `<line class="ml-base" x1="0" x2="${w}" y1="${Y(prev).toFixed(1)}" y2="${Y(prev).toFixed(1)}"/>` : "";
  const fill = area ? `<path class="ml-area" d="${d}L${X(pts[pts.length - 1][0]).toFixed(1)} ${h}L${X(pts[0][0]).toFixed(1)} ${h}Z"/>` : "";
  const lx = X(pts[pts.length - 1][0]), ly = Y(last);
  // 大图按容器宽度拉伸（preserveAspectRatio=none），端点用 HTML 圆点免得被拉成椭圆；迷你图原尺寸画，直接用 circle
  const svg = `<svg class="ml-sp ${cls}" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" preserveAspectRatio="none" aria-hidden="true">${fill}${base}<path class="ml-line" d="${d}"/>${area ? "" : `<circle class="ml-dot" cx="${lx.toFixed(1)}" cy="${ly.toFixed(1)}" r="2"/>`}</svg>`;
  return area ? `<div class="ml-spw ${cls}">${svg}<i class="ml-hdot" style="left:${((lx / w) * 100).toFixed(2)}%;top:${((ly / h) * 100).toFixed(2)}%"></i></div>` : svg;
}

function statusChip(session) {
  const live = session === "open";
  return `<span class="ml-st st-${esc(session || "closed")}">${live ? `<i class="ml-pulse" aria-hidden="true"></i>` : ""}${SESSION_ZH[session] || "已收盘"}</span>`;
}

function marketBlock(m, title, axis, extra = "") {
  const rows = (m?.indices || []).filter((x) => x && Number.isFinite(num(x.price)));
  if (!rows.length) return "";
  const [hero, ...rest] = rows;
  const hp = num(hero.prev_close);
  return `<section class="ml-mk">
    <header class="ml-mh"><h4>${title}</h4>${statusChip(m.session)}${m.quote_time_bj ? `<span class="ml-at num">${clock(m.quote_time_bj)}</span>` : ""}</header>
    <div class="ml-body">
    <div class="ml-hero">
      <div class="ml-hv"><span class="ml-hn">${esc(hero.name)}</span><b class="num">${fmtNum(num(hero.price), 2)}</b>
        <span class="ml-hc">${chg(num(hero.change_pct) ?? NaN)}${Number.isFinite(num(hero.change)) ? `<span class="num ml-hd ${num(hero.change) >= 0 ? "up" : "down"}">${num(hero.change) > 0 ? "+" : ""}${fmtNum(num(hero.change), 2)}</span>` : ""}</span></div>
      <div class="ml-hs">${spark(hero.spark, m.span, hp, { w: 320, h: 84, area: true })}<div class="ml-ax num">${axis.map((t) => `<span>${t}</span>`).join("")}</div></div>
    </div>
    ${rest.length ? `<ul class="ml-rows">${rest.map((x) => `<li>
      <span class="ml-n">${esc(x.name)}</span>${spark(x.spark, m.span, num(x.prev_close), { w: 72, h: 22 })}
      <span class="ml-p num">${fmtNum(num(x.price), 2)}</span>${chg(num(x.change_pct) ?? NaN)}</li>`).join("")}</ul>` : ""}
    </div>
    ${extra}
  </section>`;
}

// 国家队：结论 + 可能性刻度 + 成交占比倍数 + 5 分钟柱（每根是这 5 分钟宽基 ETF 占比是平常的几倍，≥1× 抬头，涌入时点亮）
function ntBlock(nt) {
  const lv = NT_LV[nt.level] ? nt.level : "none";
  const p = num(nt.p);
  const rel = num(nt.rel), share = num(nt.share), base = num(nt.base);
  const why = rel != null && share != null && base != null
    ? `重点宽基 ETF 占两市成交 <b class="num">${share.toFixed(2)}%</b>，平常这个钟点 <b class="num">${base.toFixed(2)}%</b>，是平常的 <b class="num">${rel.toFixed(2)} 倍</b>`
    : "开盘几分钟后，和平常同一时刻比，才能开始判断";
  const series = (nt.series || []).filter((s) => s && Number.isFinite(num(s.br)));
  const by = new Map(series.map((s) => [String(s.t), s]));
  const maxBr = Math.max(2, ...series.map((s) => num(s.br)));
  // 全天 48 个 5 分钟格（09:35…11:30、13:05…15:00），还没走到的格留空，横轴和分时图一致
  const bars = series.length ? `<div class="nt-bars" role="img" aria-label="每 5 分钟宽基 ETF 成交占比是平常的几倍">${NT_SLOTS.map((t) => {
    const s = by.get(t);
    if (!s) return `<i class="is-empty"></i>`;
    const br = num(s.br);
    return `<i class="${s.spike ? "is-spike" : br >= 1 ? "is-hi" : ""}" style="height:${Math.max(4, (br / maxBr) * 100).toFixed(0)}%" title="${esc(t)} · ${br.toFixed(2)}×"></i>`;
  }).join("")}<span class="nt-one" style="bottom:${((1 / maxBr) * 100).toFixed(0)}%"></span></div>
    <div class="ml-ax num"><span>9:30</span><span>11:30/13:00</span><span>15:00</span></div>
    <p class="nt-leg"><span><i class="is-hi"></i>每 5 分钟占比是平常的几倍</span><span><i class="is-spike"></i>大单涌入</span><span><i class="nt-dash"></i>平常水平</span></p>` : "";
  const at = nt.session === "closed" ? "收盘" : nt.time ? `截至 ${esc(nt.time)}` : "";
  return `<section class="ml-mk ml-nt">
    <header class="ml-mh"><h4>国家队</h4><span class="nt-badge nt-${lv === "none" ? "off" : lv}">${NT_LV[lv]}</span>${at ? `<span class="ml-at num">${at}</span>` : ""}</header>
    <div class="nt-p"><b class="num">${p != null ? Math.round(p * 100) : "—"}<small>%</small></b><span>${nt.session === "closed" ? "全天的可能性" : "到现在为止的可能性"}</span></div>
    <ol class="nt-gauge">${NT_GAUGE.map(([k, t, r]) => `<li class="${p != null && NT_ORDER.indexOf(k) <= NT_ORDER.indexOf(lv) ? "on" : ""}${k === lv ? " cur" : ""}"><i></i><span>${t}</span><em class="num">${r}</em></li>`).join("")}</ol>
    <p class="nt-why">${why}。${num(nt.spikes) ? `大单集中涌入 <b class="num">${num(nt.spikes)}</b> 次${nt.firstSpike ? `，首次 <span class="num">${esc(nt.firstSpike)}</span>` : ""}。` : ""}</p>
    ${bars}
    <a class="nt-src" href="https://panel.kangupiao.cn/" target="_blank" rel="noopener noreferrer">详细判断与依据 · panel.kangupiao.cn${icon("external", 12)}</a>
  </section>`;
}

/** 实时大盘卡；不该出现时返回 ""。 */
export function marketLiveCard(doc, nowMs) {
  if (!marketPlan(doc, nowMs).show) return "";
  const today = bjDay(nowMs);
  const cn = doc.cn || {}, us = doc.us || {};
  // A 股：开盘中 / 午休 / 盘前，或今天已收盘（美股开着时顺带给出今天 A 股收盘）
  const cnOn = LIVE_SESSIONS.has(cn.session) || (cn.session === "closed" && cn.trade_date === today);
  const usOn = LIVE_SESSIONS.has(us.session) || (us.session === "closed" && String(us.quote_time_bj || "").slice(0, 10) === today);
  const turn = num(cn.turnover_bn);
  const cnExtra = turn != null ? `<p class="ml-turn"><span>两市成交额${cn.session === "closed" ? "" : "（截至此刻）"}</span><b class="num">${fmtYi(turn)}</b></p>` : "";
  const nt = doc.nt && doc.nt.date === today && cnOn ? doc.nt : null;
  const blocks = [
    cnOn ? marketBlock(cn, "A 股", ["9:30", "11:30/13:00", "15:00"], cnExtra) : "",
    nt ? ntBlock(nt) : "",
    usOn ? marketBlock(us, "美股", Array.isArray(us.hours_bj) && us.hours_bj.length === 2 ? [us.hours_bj[0], `次日 ${us.hours_bj[1]}`] : []) : "",
  ].filter(Boolean);
  if (!blocks.length) return "";
  const sub = `北京时间 <span class="num">${clock(doc.asof_bj)}</span> 更新 · 开盘中每 30 秒刷新`;
  return `<article class="tile ml" id="mkt-live" aria-live="off">
    <header class="tile-h"><h3>实时大盘</h3><span class="sub">${sub}</span></header>
    <div class="ml-grid n${blocks.length}">${blocks.join("")}</div>
  </article>`;
}
