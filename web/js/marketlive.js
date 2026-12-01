// 大盘走势：把 data/market-live.json（tencent 上 world-market-live 常驻采集）画成「今日市场」顶部的通栏卡。
// 每个市场永远显示「最近一个交易时段」：开盘中是实时，收盘后是全天走势 + 一句确定性概要（早上醒来看隔夜美股收盘、
// 下午收盘后看 A 股收盘）。每个市场一块：主指数大字 + 分时，其余指数紧凑行 + 迷你分时；A 股那天再加国家队判断
// （搬自 panel.kangupiao.cn）。全部时间按北京时间。契约见 docs/data-contract.md「实时大盘」。
// 只在最新版次叠加，往期严格不读；这里只放纯函数，轮询在 main.js。
import { esc, fmtNum, chg, num, fmtYi, icon } from "./util.js";

export const MARKET_LIVE_URL = "data/market-live.json";
export const FAST_MS = 30e3;      // 有市场开盘：30 秒
export const SLOW_MS = 5 * 60e3;  // 都没开盘：5 分钟看一眼（等开盘）
const STALE_MS = 15 * 60e3;       // 采集器空闲 5 分钟一写；15 分钟没更新就当失效，整卡不出

const LIVE_SESSIONS = new Set(["open", "lunch"]);
const SESSION_ZH = { open: "盘中", lunch: "午间休市", pre: "盘前", closed: "收盘" };
const NT_LV = { on: "上班了", likely: "像在上班", maybe: "有点动静", off: "没看到", none: "等开盘" };
const NT_GAUGE = [["off", "没看到", "<15%"], ["maybe", "有点动静", "15–40%"], ["likely", "像在上班", "40–70%"], ["on", "上班了", "≥70%"]];
const NT_ORDER = ["off", "maybe", "likely", "on"];
const hhmm = (m) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const NT_SLOTS = [...Array.from({ length: 24 }, (_, i) => hhmm(575 + i * 5)), ...Array.from({ length: 24 }, (_, i) => hhmm(785 + i * 5))];

const clock = (s) => /\d{2}:\d{2}/.exec(String(s || ""))?.[0] || "";

/** 采集器是否新鲜、要不要出卡、下次多久后再拉。doc 为空也返回 { show:false, wait:FAST_MS }。
 *  新鲜就出卡（收盘后也出，显示全天走势）；有市场在盘中 30 秒一拉，否则 5 分钟。 */
export function marketPlan(doc, nowMs) {
  const asof = Date.parse(doc?.asof || "");
  const fresh = Number.isFinite(asof) && nowMs - asof < STALE_MS;
  const has = fresh && ["cn", "us"].some((k) => (doc?.[k]?.indices || []).length);
  const live = fresh && ["cn", "us"].some((k) => LIVE_SESSIONS.has(doc?.[k]?.session) || doc?.[k]?.session === "pre");
  return { show: has, live, wait: !doc ? FAST_MS : live ? FAST_MS : SLOW_MS };
}

// 实时大盘卡已经覆盖了某个 A 股交易日的哪些内容：A 股复盘卡据此去掉重复的指数 / 成交额 / 国家队
export function cnCover(doc, nowMs, tradeDate) {
  const cn = doc?.cn;
  if (!tradeDate || !marketPlan(doc, nowMs).show || !(cn?.indices || []).length || cn.trade_date !== tradeDate) return null;
  return { idx: true, turn: num(cn.turnover_bn) != null, nt: !!(doc.nt && doc.nt.date === tradeDate) };
}

// ---------- 概要：全部由行情确定性生成，不经 LLM ----------
const move = (pct) => {
  const v = num(pct);
  if (v == null) return "";
  return Math.abs(v) < 0.005 ? "平盘" : `${v > 0 ? "涨" : "跌"}<b class="num">${Math.abs(v).toFixed(2)}%</b>`;
};
// 走势形态：开盘缺口（高开 / 低开 / 平开）+ 全天路径（单边、冲高回落、探底回升、震荡），按分时判断
export function trendShape(points, prev) {
  const pts = (Array.isArray(points) ? points : []).filter((p) => Array.isArray(p) && Number.isFinite(p[1]));
  if (pts.length < 6 || !Number.isFinite(prev) || prev <= 0) return "";
  const open = pts[0][1], close = pts[pts.length - 1][1];
  let hi = pts[0], lo = pts[0];
  for (const p of pts) { if (p[1] > hi[1]) hi = p; if (p[1] < lo[1]) lo = p; }
  const range = hi[1] - lo[1];
  const gapPct = (open / prev - 1) * 100;
  const g = gapPct > 0.2 ? "高开" : gapPct < -0.2 ? "低开" : "平开";
  if ((range / prev) * 100 < 0.5) return `${g}后窄幅震荡`;
  const t0 = pts[0][0], t1 = pts[pts.length - 1][0], n = Math.max(1, t1 - t0);
  const at = (p) => (p[0] - t0) / n;          // 0 = 开盘，1 = 此刻 / 收盘
  const pos = (close - lo[1]) / range;        // 收在全天区间的哪儿：0 最低、1 最高
  if (pos >= 0.8 && at(lo) <= 0.25) return g === "平开" ? "开盘后单边走高" : `${g}高走`;
  if (pos <= 0.2 && at(hi) <= 0.25) return g === "平开" ? "开盘后单边走低" : `${g}低走`;
  if (pos <= 0.5 && at(hi) < 0.85) return `${g}后冲高回落`;
  if (pos >= 0.5 && at(lo) < 0.85) return `${g}后探底回升`;
  return `${g}后震荡`;
}
const SHORT = { sse: "上证", szse: "深成指", chinext: "创业板指", star50: "科创50", csi300: "沪深300", spx: "标普500", ndx: "纳指", dji: "道指" };
function summary(m, market) {
  const rows = (m?.indices || []).filter((x) => x && Number.isFinite(num(x.price)));
  if (!rows.length) return "";
  const [hero, ...rest] = rows;
  const live = LIVE_SESSIONS.has(m.session);
  const parts = [];
  const shape = trendShape(hero.spark, num(hero.prev_close));
  parts.push(`${SHORT[hero.id] || esc(hero.name)}${live ? "现" : "收"}${move(hero.change_pct)}${shape ? `，${shape}` : ""}`);
  const lo = num(hero.low), hi = num(hero.high), pc = num(hero.prev_close);
  if (lo != null && hi != null && pc) parts.push(`${live ? "日内" : "全天"}振幅 <b class="num">${(((hi - lo) / pc) * 100).toFixed(2)}%</b>`);
  let s = parts.join("，") + "。";
  if (rest.length) {
    const signs = rows.map((x) => Math.sign(num(x.change_pct) || 0));
    const tone = market === "us" ? (signs.every((v) => v > 0) ? "三大指数全线上涨" : signs.every((v) => v < 0) ? "三大指数全线下跌" : "三大指数分化") : "";
    s += `${rest.map((x) => `${SHORT[x.id] || esc(x.name)}${move(x.change_pct)}`).join("、")}${tone ? `，${tone}` : ""}。`;
  }
  return `<p class="ml-sum">${s}</p>`;
}
const mdhm = (s) => { const m = /^\d{4}-(\d{2})-(\d{2}) (\d{2}:\d{2})/.exec(String(s || "")); return m ? `${Number(m[1])}/${Number(m[2])} ${m[3]}` : ""; };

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
  return `<span class="ml-st st-${esc(session || "closed")}">${live ? `<i class="ml-pulse" aria-hidden="true"></i>` : ""}${SESSION_ZH[session] || "收盘"}</span>`;
}
// 右上角时间：盘中写此刻；午间休市不写午休心跳戳；收盘 / 盘前写这份数据的收盘时刻（北京时间「11/25 05:00 收盘」）
function blockTime(m) {
  if (m.session === "open") return m.quote_time_bj ? clock(m.quote_time_bj) : "";
  if (m.session === "lunch") return "";
  const c = mdhm(m.close_bj);
  return c ? `${m.session === "pre" ? "上一交易日 " : ""}${c} 收盘` : "";
}

function marketBlock(m, title, axis, extra = "", market = "cn") {
  const rows = (m?.indices || []).filter((x) => x && Number.isFinite(num(x.price)));
  if (!rows.length) return "";
  const [hero, ...rest] = rows;
  const hp = num(hero.prev_close);
  return `<section class="ml-mk">
    <header class="ml-mh"><h4>${title}</h4>${statusChip(m.session)}${blockTime(m) ? `<span class="ml-at num">${blockTime(m)}</span>` : ""}</header>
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
    ${summary(m, market)}
    ${extra}
  </section>`;
}

// 口径常量来自 panel nt/collect.py：SPIKE_BAR=2.5 且 5 分钟成交 >2 亿元算一次大单涌入；模型标签＝ENTRY_NET 净申购 ≥100 亿元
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
    <p class="nt-leg"><span><i class="is-hi"></i>每 5 分钟占比是平常的几倍</span><span><i class="is-spike"></i>大单涌入：某 5 分钟达平常 2.5 倍且成交超 2 亿元</span><span><i class="nt-dash"></i>平常水平</span></p>` : "";
  const at = nt.session === "closed" ? "收盘" : nt.session === "lunch" ? "午间休市" : nt.time ? `截至 ${esc(nt.time)}` : "";
  return `<section class="ml-mk ml-nt">
    <header class="ml-mh"><h4>国家队</h4><span class="nt-badge nt-${lv === "none" ? "off" : lv}">盘面判断：${NT_LV[lv]}</span>${at ? `<span class="ml-at num">${at}</span>` : ""}</header>
    <div class="nt-p"><b class="num">${p != null ? Math.round(p * 100) : "—"}<small>%</small></b><span>${nt.session === "closed" ? "今日进场概率（收盘定稿）" : nt.session === "lunch" ? "今日进场概率（午间休市）" : "截至目前进场概率"}</span></div>
    <ol class="nt-gauge">${NT_GAUGE.map(([k, t, r]) => `<li class="${p != null && NT_ORDER.indexOf(k) <= NT_ORDER.indexOf(lv) ? "on" : ""}${k === lv ? " cur" : ""}"><i></i><span>${t}</span><em class="num">${r}</em></li>`).join("")}</ol>
    <p class="nt-why">${why}。${num(nt.spikes) ? `大单集中涌入 <b class="num">${num(nt.spikes)}</b> 次${nt.firstSpike ? `，首次 <span class="num">${esc(nt.firstSpike)}</span>` : ""}。` : ""}</p>
    ${bars}
    <a class="nt-src" href="https://panel.kangupiao.cn/" target="_blank" rel="noopener noreferrer">可能性＝模型按宽基 ETF 成交异常估计 21 只重点宽基 ETF 当天净申购 ≥100 亿元的概率 · panel.kangupiao.cn${icon("external", 12)}</a>
  </section>`;
}

// 排序：盘中的市场在前；都不在盘中时，最近收盘的在前（早上先看隔夜美股，傍晚先看 A 股）
const recency = (m) => (LIVE_SESSIONS.has(m?.session) ? Infinity : Date.parse(String(m?.close_bj || "").replace(" ", "T") + ":00+08:00") || 0);

/** 大盘走势卡；不该出现时返回 ""。 */
export function marketLiveCard(doc, nowMs) {
  const plan = marketPlan(doc, nowMs);
  if (!plan.show) return "";
  const cn = doc.cn || {}, us = doc.us || {};
  const nt = doc.nt && doc.nt.date && doc.nt.date === cn.trade_date ? doc.nt : null;   // 只配同一交易日的国家队
  const turn = num(cn.turnover_bn);
  // 较前日放量 / 缩量只在收盘后写：盘中是「截至此刻 vs 昨日全天」，不可比
  const delta = nt && nt.session === "closed" && !LIVE_SESSIONS.has(cn.session) ? num(nt.mkt_delta) : null;
  const dTxt = delta != null && Math.abs(delta) >= 1 ? `<span class="ml-td ${delta > 0 ? "up" : "down"}">较前日${delta > 0 ? "放量" : "缩量"} <span class="num">${fmtNum(Math.abs(delta), 0)} 亿</span></span>` : "";
  const cnExtra = turn != null ? `<p class="ml-turn"><span>两市成交额${LIVE_SESSIONS.has(cn.session) ? "（截至此刻）" : ""}</span><span class="ml-tv"><b class="num">${fmtYi(turn)}</b>${dTxt}</span></p>` : "";
  const usAxis = Array.isArray(us.hours_bj) && us.hours_bj.length === 2 ? [us.hours_bj[0], `次日 ${us.hours_bj[1]}`] : [];
  const groups = [
    { m: cn, html: marketBlock(cn, "A 股", ["9:30", "11:30/13:00", "15:00"], cnExtra, "cn") + (nt ? ntBlock(nt) : "") },
    { m: us, html: marketBlock(us, "美股", usAxis, "", "us") },
  ].filter((g) => g.html).sort((a, b) => recency(b.m) - recency(a.m));
  if (!groups.length) return "";
  const n = groups.reduce((k, g) => k + (g.html.match(/<section class="ml-mk/g) || []).length, 0);
  const sub = `北京时间 <span class="num">${clock(doc.asof_bj)}</span> 更新${plan.live ? " · 开盘中每 30 秒刷新" : ""}`;
  return `<article class="tile ml" id="mkt-live" aria-live="off">
    <header class="tile-h"><h3>${plan.live ? "实时大盘" : "大盘走势"}</h3><span class="sub">${sub}</span></header>
    <div class="ml-grid n${n}">${groups.map((g) => g.html).join("")}</div>
  </article>`;
}
