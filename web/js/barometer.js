// 行情脉搏条（总述下方一行）、右栏「市场」页签、「市场焦点」双栏大卡（A 股复盘、今晚美股日程）和「全球数据」Bento：
// 市场、汇率、国债、海上咽喉、地震与灾害。每块数据缺失就整块不出；新字段（markets / ashare / calendar / cny_rates / lag_days / name_zh…）
// 有就用，没有就前端推算。涨跌一律红涨绿跌配 ▲▼。
import {
  esc, fmtNum, chg, chgCls, sparkPath, cnyRates, lagDays, dateMD, CUR_ZH,
  cpName, cpPct, CP_CORE, quakePlace, disasterZh, fmtClock, fmtDay, num, fmtYi, editionKind, icon,
} from "./util.js";

const YZH = { US: "美国", DE: "德国", JP: "日本" };
const HIGH10 = { US: 4.5, DE: 3.0, JP: 2.0 };
const tenor = (y, t) => y?.curve?.find((p) => p[0] === t)?.[2];

export function yieldState(k, y) {
  const y2 = tenor(y, "2Y");
  const y10 = tenor(y, "10Y");
  if (y2 != null && y10 != null && y2 > y10) return { zh: "倒挂", cls: "inv" };
  if (y10 != null && HIGH10[k] != null && y10 >= HIGH10[k]) return { zh: "偏高", cls: "hi" };
  return { zh: "正常", cls: "ok" };
}

function curveSvg(curve, w, h, cls = "") {
  const pts = (curve || []).filter((p) => Number.isFinite(p?.[1]) && Number.isFinite(p?.[2]));
  if (pts.length < 2) return "";
  const vs = pts.map((p) => p[2]);
  const lo = Math.min(...vs) - 0.08;
  const hi = Math.max(...vs) + 0.08;
  const pad = 5;
  const X = (t) => pad + (Math.log(t + 1) / Math.log(31)) * (w - pad * 2);
  const Y = (val) => h - pad - ((val - lo) / (hi - lo || 1)) * (h - pad * 2);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${X(p[1]).toFixed(1)},${Y(p[2]).toFixed(1)}`).join("");
  const area = `${d}L${X(pts[pts.length - 1][1]).toFixed(1)},${h}L${X(pts[0][1]).toFixed(1)},${h}Z`;
  const dots = pts.filter((p) => ["2Y", "10Y", "30Y"].includes(p[0]))
    .map((p) => `<circle cx="${X(p[1]).toFixed(1)}" cy="${Y(p[2]).toFixed(1)}" r="2.4"/>`).join("");
  return `<svg class="curve ${cls}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><path class="c-area" d="${area}"/><path class="c-line" d="${d}"/>${dots}</svg>`;
}

const yieldEntries = (ed) => Object.entries(ed?.data?.yields || {}).filter(([k, val]) => YZH[k] && val?.curve?.length);

// 地球「金融」专题里浮动的三张国债小卡
export function yieldMini(ed) {
  return yieldEntries(ed).map(([k, val]) => {
    const s = yieldState(k, val);
    return `<div class="ymini"><div class="ym-h"><b>${YZH[k]}国债</b><span class="ystate ${s.cls}">${s.zh}</span></div>
      ${curveSvg(val.curve, 132, 34, s.cls)}
      <div class="ym-v"><span>10年期</span><b class="num">${fmtNum(tenor(val, "10Y"), 2)}%</b></div></div>`;
  }).join("");
}

// 在 markets 列表里按 id 或中文名找一项行情
function findMk(list, ids, re) {
  return (list || []).find((x) => ids.includes(String(x.id).toLowerCase()) || re.test(String(x.name || "")));
}

/* ---------- A 股 ---------- */
const ASH_IDX = [["sse", "上证指数"], ["szse", "深证成指"], ["chinext", "创业板指"], ["star50", "科创50"], ["csi300", "沪深300"]];
const ASH_ALIAS = { 上证指数: "sse", 深证成指: "szse", 深成指: "szse", 创业板指: "chinext", 科创50: "star50", 沪深300: "csi300" };
const ashIndex = (list, id) => (Array.isArray(list) ? list : [])
  .find((x) => x && (x.id === id || ASH_ALIAS[x.name] === id) && num(x.price) != null);
const ashOf = (ed) => (ed?.data?.ashare && typeof ed.data.ashare === "object" ? ed.data.ashare : null);
const calOf = (ed) => (ed?.data?.calendar && typeof ed.data.calendar === "object" ? ed.data.calendar : null);

// 版次所在的北京日期（YYYY-MM-DD）：用来判断日程是不是本版当天
const edDate = (ed) => /^(\d{4}-\d{2}-\d{2})/.exec(String(ed?.id ?? ""))?.[1] || "";

// 成交额较前日增减：红增绿减，配 ▲▼
function deltaYi(val) {
  const n = num(val);
  if (n == null) return "";
  const cls = chgCls(n);
  const ar = cls === "up" ? "▲" : cls === "down" ? "▼" : "";
  return `<span class="chg ${cls}">${ar ? `<i>${ar}</i>` : ""}${fmtYi(Math.abs(n))}</span>`;
}

function ashPill(a, ed) {
  const d = dateMD(a.trade_date, "zh");
  if (a.session === "intraday") return `${d} ${fmtClock(a.asof)} 盘中`.trim();
  // 开盘前抓到的是上一交易日收盘；trade_date 不早于本版日期时不写日期，免得误导
  if (a.session === "prev_close" && (!a.trade_date || a.trade_date >= edDate(ed))) return "上一交易日收盘";
  return d ? `${d} 收盘` : "";
}
function ashTitle(a, ed) {
  const pm = editionKind(ed) === "pm";
  return a.session === "intraday" ? "A 股盘中速览" : pm && a.session !== "prev_close" ? "A 股收盘复盘" : "昨日 A 股快照";
}

function breadthBlock(b, { compact = false } = {}) {
  if (!b || typeof b !== "object") return "";
  const up = num(b.up) ?? 0;
  const down = num(b.down) ?? 0;
  const flat = num(b.flat) ?? 0;
  if (up + down + flat <= 0) return "";
  const lu = num(b.limit_up);
  const ld = num(b.limit_down);
  const k = (cls, label, val) => `<span class="${cls}"><em>${label}</em><b class="num">${fmtNum(val, 0)}</b></span>`;
  return `<div class="breadth${compact ? " is-compact" : ""}">
    <div class="bb" role="img" aria-label="上涨 ${up} 家，平盘 ${flat} 家，下跌 ${down} 家">${up ? `<i class="up" style="flex-grow:${up}"></i>` : ""}${flat ? `<i class="flat" style="flex-grow:${flat}"></i>` : ""}${down ? `<i class="down" style="flex-grow:${down}"></i>` : ""}</div>
    <div class="bb-k">${k("bk-up", "上涨", up)}${flat ? k("bk-flat", "平盘", flat) : ""}${k("bk-down", "下跌", down)}${!compact && lu != null ? k("bk-lu", "涨停", lu) : ""}${!compact && ld != null ? k("bk-ld", "跌停", ld) : ""}</div>
  </div>`;
}

// Apple 股市式行：名称 · 价格 · 实心涨跌胶囊
const stockRow = (name, price, pct, sub = "") => `<li class="stock">
  <span class="sk-n">${esc(name)}${sub ? `<small>${esc(sub)}</small>` : ""}</span>
  <span class="sk-p num">${price}</span>${chg(num(pct) ?? NaN)}</li>`;

function industryList(list, title, cls) {
  const rows = (Array.isArray(list) ? list : []).filter((x) => x && x.name).slice(0, 5);
  if (!rows.length) return "";
  return `<section class="ind ${cls}"><h4>${title}</h4><ol>${rows.map((x) => `<li>
    <span class="in-n">${esc(x.name)}</span>${chg(num(x.change_pct) ?? NaN)}
    ${x.lead_stock ? `<span class="in-s"><span>${esc(x.lead_stock)}</span>${num(x.lead_pct) != null ? chg(num(x.lead_pct)) : ""}</span>` : ""}
  </li>`).join("")}</ol></section>`;
}

function ashareCard(ed) {
  const a = ashOf(ed);
  if (!a) return "";
  const pm = editionKind(ed) === "pm";
  const idx = ASH_IDX.map(([id, zh]) => [zh, ashIndex(a.indices, id)]).filter(([, x]) => x);
  const turn = fmtYi(a.turnover_bn);
  const delta = deltaYi(a.turnover_delta_bn);
  const breadth = breadthBlock(a.breadth);
  const ind = industryList(a.leaders, "领涨行业", "ind-up") + industryList(a.laggards, "领跌行业", "ind-down");
  const pol = (Array.isArray(a.policy_highlights) ? a.policy_highlights : []).filter((x) => x && x.title).slice(0, 4);
  if (!idx.length && !turn && !breadth && !ind && !pol.length) return "";
  const note = ed.data_notes?.ashare;
  const pill = ashPill(a, ed);
  return `<article class="tile brief" id="baro-ashare">
    <header class="tile-h"><h3>${ashTitle(a, ed)}</h3>${pill ? `<span class="pill num">${esc(pill)}</span>` : ""}</header>
    ${note ? `<p class="tile-note">${esc(note)}</p>` : ""}
    <div class="ash-top">
      ${idx.length ? `<ul class="stocks">${idx.map(([zh, x]) => stockRow(zh, fmtNum(num(x.price), 2), x.change_pct)).join("")}</ul>` : ""}
      ${turn || breadth ? `<div class="ash-stats">
        ${turn ? `<div class="ash-turn"><span class="ash-k">两市成交额</span><b class="num">${turn}</b>${delta ? `<span class="ash-d">较前日${delta}</span>` : ""}</div>` : ""}
        ${breadth}
      </div>` : ""}
    </div>
    ${ind ? `<div class="ash-ind">${ind}</div>` : ""}
    ${pol.length ? `<section class="ash-pol"><h4>${pm ? "今日政策与资金要点" : "政策与资金要点"}</h4><ul>${pol.map((x) =>
      `<li><b>${esc(x.title)}</b>${x.impact ? `<p>${esc(x.impact)}</p>` : ""}</li>`).join("")}</ul></section>` : ""}
  </article>`;
}

/* ---------- 今晚美股 / 全球日程 ---------- */
// "2026-11-24 21:30" → 时间列：时刻；不是本版当天就在下面补日期
function calTime(val, today) {
  const m = /(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})/.exec(String(val ?? ""));
  if (!m) return `<span class="cal-t"></span>`;
  return `<span class="cal-t"><b class="num">${m[2]}</b>${m[1] !== today ? `<small>${dateMD(m[1], "zh")}</small>` : ""}</span>`;
}
function calRight(pairs) {
  const xs = pairs.filter(([, val]) => val != null && String(val).trim() !== "");
  return xs.length ? `<span class="cal-r">${xs.map(([k, val]) => `<span><em>${k}</em><b class="num">${esc(val)}</b></span>`).join("")}</span>` : "";
}
const calRow = (inner, url) => (url
  ? `<li><a class="cal-row is-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${inner}</a></li>`
  : `<li><div class="cal-row">${inner}</div></li>`);
const calGroup = (title, rows) => (rows.length
  ? `<section class="cal-g"><h4>${title}<span class="cal-n num">${rows.length}</span></h4><ul>${rows.join("")}</ul></section>` : "");

function calItems(ed) {
  const c = calOf(ed);
  if (!c) return null;
  const list = (k) => (Array.isArray(c[k]) ? c[k] : []).filter(Boolean);
  const eco = list("economic").filter((x) => x.title || x.title_en).map((x) => {
    const country = x.country_zh || x.country || "";
    let t = String(x.title || x.title_en).trim();
    if (country && t.startsWith(country) && t.length > country.length) t = t.slice(country.length).trim();
    return { ...x, country, t, en: x.title_en && x.title_en !== x.title ? x.title_en : "", hi: String(x.impact || "").toLowerCase() === "high" };
  });
  const fed = list("fed_speakers").filter((x) => x.speaker || x.topic);
  const earn = list("earnings").filter((x) => x.symbol).map((x) => {
    const cap = num(x.market_cap_b);
    return { ...x, capT: cap == null || cap <= 0 ? "" : cap >= 1000 ? `$${(cap / 1000).toFixed(2)}T` : `$${cap.toFixed(0)}B`, co: x.name && x.name !== x.symbol ? x.name : "" };
  });
  return { c, eco, fed, earn };
}

function calendarCard(ed) {
  const it = calItems(ed);
  if (!it) return "";
  const today = edDate(ed);
  const eco = it.eco.map((x) => calRow(`${calTime(x.time_bj, today)}
      <span class="cal-m"><span class="cal-h">${x.country ? `<em>${esc(x.country)}</em>` : ""}<b>${esc(x.t)}</b></span>${x.hi || x.en
        ? `<span class="cal-s">${x.hi ? `<i class="tag hi">高影响</i>` : ""}${x.en ? `<span>${esc(x.en)}</span>` : ""}</span>` : ""}</span>
      ${calRight([["预期", x.forecast], ["前值", x.previous]])}`));
  const fed = it.fed.map((x) => calRow(`${calTime(x.time_bj, today)}
      <span class="cal-m"><span class="cal-h"><b>${esc(x.speaker || "美联储")}</b></span>${x.topic
        ? `<span class="cal-s"><span>${esc(x.topic)}</span></span>` : ""}</span>
      ${x.url ? `<span class="cal-r"><span class="cal-link">原文${icon("external", 13)}</span></span>` : ""}`, x.url));
  const earn = it.earn.map((x) => calRow(`<span class="cal-t">${x.date ? `<b class="num">${dateMD(x.date)}</b><small>美东日期</small>` : ""}</span>
      <span class="cal-m"><span class="cal-h"><b class="num">${esc(x.symbol)}</b>${x.co ? `<span class="cal-co">${esc(x.co)}</span>` : ""}</span>${x.session_zh
        ? `<span class="cal-s"><i class="tag">${esc(x.session_zh)}</i></span>` : ""}</span>
      ${calRight([["市值", x.capT], ["预期 EPS", x.eps_forecast]])}`));
  const body = calGroup("宏观经济数据", eco) + calGroup("美联储官员讲话与 FOMC", fed) + calGroup("重点美股财报", earn);
  if (!body) return "";
  const pm = editionKind(ed) === "pm";
  const note = ed.data_notes?.calendar;
  return `<article class="tile brief" id="baro-calendar">
    <header class="tile-h"><h3>${pm ? "今晚美股要关注什么" : "今日全球与市场日程"}</h3>${it.c.window_label ? `<span class="pill">${esc(it.c.window_label)}</span>` : ""}<span class="sub">北京时间</span></header>
    ${note ? `<p class="tile-note">${esc(note)}</p>` : ""}
    <div class="cal">${body}</div>
  </article>`;
}

export function renderBriefing(ed) {
  return ashareCard(ed) + calendarCard(ed);
}

/* ---------- 右栏「市场」页签：首屏直达 ---------- */
export function marketTab(ed, { hasBriefing = false } = {}) {
  const a = ashOf(ed);
  const m = ed?.data?.markets && typeof ed.data.markets === "object" ? ed.data.markets : null;
  const parts = [];
  if (a) {
    const idx = ASH_IDX.map(([id, zh]) => [zh, ashIndex(a.indices, id)]).filter(([, x]) => x);
    const turn = fmtYi(a.turnover_bn);
    const delta = deltaYi(a.turnover_delta_bn);
    if (idx.length || turn) {
      const pill = ashPill(a, ed);
      parts.push(`<section class="mt-sec">
        <header class="mt-h"><h3>${ashTitle(a, ed)}</h3>${pill ? `<span class="pill num">${esc(pill)}</span>` : ""}</header>
        ${idx.length ? `<ul class="stocks">${idx.map(([zh, x]) => stockRow(zh, fmtNum(num(x.price), 2), x.change_pct)).join("")}</ul>` : ""}
        ${turn ? `<div class="mt-turn"><span>两市成交额</span><b class="num">${turn}</b>${delta ? `<span class="ash-d">较前日${delta}</span>` : ""}</div>` : ""}
        ${breadthBlock(a.breadth, { compact: true })}
      </section>`);
    }
  }
  const it = calItems(ed);
  if (it) {
    const today = edDate(ed);
    const rank = (x) => (x.hi ? 0 : String(x.impact || "").toLowerCase() === "medium" ? 1 : 2);
    const eco = [...it.eco].sort((x, y) => String(x.time_bj).localeCompare(String(y.time_bj)) || rank(x) - rank(y)).slice(0, 4);
    const rows = [
      ...eco.map((x) => `<li class="mt-ev">${calTime(x.time_bj, today)}<span class="mt-evt"><b>${esc(x.t)}</b>${x.forecast ? `<small>预期 <span class="num">${esc(x.forecast)}</span></small>` : ""}</span>${x.hi ? `<i class="tag hi">高影响</i>` : ""}</li>`),
      ...it.fed.slice(0, 2).map((x) => `<li class="mt-ev">${calTime(x.time_bj, today)}<span class="mt-evt"><b>${esc(x.speaker || "美联储")}</b>${x.topic ? `<small>${esc(x.topic)}</small>` : ""}</span></li>`),
    ];
    const earn = it.earn.slice(0, 4);
    if (rows.length || earn.length) {
      const pm = editionKind(ed) === "pm";
      parts.push(`<section class="mt-sec">
        <header class="mt-h"><h3>${pm ? "今晚美股" : "今日日程"}</h3><span class="sub">北京时间</span></header>
        ${rows.length ? `<ul class="mt-evs">${rows.join("")}</ul>` : ""}
        ${earn.length ? `<div class="mt-earn"><span class="mt-k">财报</span>${earn.map((x) => `<span class="mt-tk"><b class="num">${esc(x.symbol)}</b>${x.session_zh ? `<small>${esc(x.session_zh)}</small>` : ""}</span>`).join("")}</div>` : ""}
      </section>`);
    }
  }
  // 旧版次没有 A 股和日程：退回全球市场
  if (!parts.length && m) {
    const pick = [
      findMk(m.indices, ["spx", "sp500", "gspc"], /标普/), findMk(m.indices, ["ndx", "ixic", "nasdaq"], /纳斯达克|纳指/),
      findMk(m.indices, ["hsi"], /恒生/), findMk(m.indices, ["sse", "shcomp", "000001"], /上证/), findMk(m.indices, ["n225"], /日经/),
      findMk(m.commodities, ["brent"], /布伦特/), findMk(m.commodities, ["gold", "xau"], /黄金/),
    ].filter(Boolean);
    if (pick.length) {
      parts.push(`<section class="mt-sec"><header class="mt-h"><h3>全球市场</h3>${m.asof ? `<span class="pill num">${fmtDay(m.asof)} ${fmtClock(m.asof)}</span>` : ""}</header>
        <ul class="stocks">${pick.map((x) => stockRow(x.name || x.id, fmtNum(num(x.price)), x.change_pct)).join("")}</ul></section>`);
    }
  }
  // 更早的版次连 markets 都没有：用人民币汇率和十年期国债撑起这一页
  if (!parts.length) {
    const fx = ed?.data?.fx;
    const cny = (cnyRates(fx) || []).filter((x) => ["USD", "EUR", "JPY100", "HKD"].includes(x.k));
    if (cny.length) {
      const span = fx?.from && fx?.to ? `${dateMD(fx.from)}–${dateMD(fx.to)}` : "";
      parts.push(`<section class="mt-sec"><header class="mt-h"><h3>人民币汇率</h3>${span ? `<span class="pill num">${esc(span)}</span>` : ""}</header>
        <ul class="stocks">${cny.map((x) => stockRow(x.name, fmtNum(x.v, 4), x.chg)).join("")}</ul></section>`);
    }
    const ys = yieldEntries(ed).filter(([, val]) => tenor(val, "10Y") != null);
    if (ys.length) {
      parts.push(`<section class="mt-sec"><header class="mt-h"><h3>十年期国债</h3></header>
        <ul class="stocks">${ys.map(([k, val]) => { const s = yieldState(k, val); return `<li class="stock"><span class="sk-n">${YZH[k]}</span><span class="sk-p num">${fmtNum(tenor(val, "10Y"), 2)}%</span><span class="ystate ${s.cls}">${s.zh}</span></li>`; }).join("")}</ul></section>`);
    }
  }
  if (!parts.length) return "";
  const target = hasBriefing ? ["sec-briefing", "查看完整复盘"] : ["sec-baro", "查看全球数据"];
  return `${parts.join("")}<button type="button" class="rail-more is-accent" data-jump="${target[0]}"><span>${target[1]}</span>${icon("arrowDown", 16)}</button>`;
}

/* ---------- 脉搏条 ---------- */
// 晚报：上证、两市成交额打头；早报：隔夜美股在前，A 股快照放最后。上证只出现一次。
export function renderPulse(ed, geo) {
  const d = ed?.data || {};
  const m = d.markets && typeof d.markets === "object" ? d.markets : null;
  const pm = editionKind(ed) === "pm";
  const items = [];
  const add = (label, value, delta, jump, sub = "") => items.push({ label, value, delta: num(delta), jump, sub });
  const cny = cnyRates(d.fx);
  const usd = cny?.find((x) => x.k === "USD");
  const us10 = tenor(d.yields?.US, "10Y");

  const ash = ashOf(ed);
  const sse = ash ? ashIndex(ash.indices, "sse") : null;
  const cn = [];
  if (sse) cn.push(["上证指数", fmtNum(num(sse.price), 2), sse.change_pct, "baro-ashare"]);
  else {
    const x = m && findMk(m.indices, ["sse", "shcomp", "000001", "ssec"], /上证/);
    if (x) cn.push(["上证指数", fmtNum(num(x.price), 2), x.change_pct, "baro-markets"]);
  }
  const turn = fmtYi(ash?.turnover_bn, { short: true });
  if (turn) cn.push(["两市成交额", turn, null, "baro-ashare"]);

  if (pm) cn.forEach((x) => add(...x));
  if (m) {
    const spx = findMk(m.indices, ["spx", "sp500", "gspc"], /标普/);
    const ndx = findMk(m.indices, ["ndx", "ixic", "nasdaq"], /纳斯达克|纳指/);
    const hsi = findMk(m.indices, ["hsi"], /恒生/);
    const second = pm ? hsi || ndx : ndx || hsi;
    const brent = findMk(m.commodities, ["brent"], /布伦特/);
    const gold = findMk(m.commodities, ["gold", "xau"], /黄金/);
    if (spx) add(spx.name || "标普500", fmtNum(num(spx.price), 0), spx.change_pct, "baro-markets");
    if (second) add(second === ndx ? "纳指" : "恒生指数", fmtNum(num(second.price), 0), second.change_pct, "baro-markets");
    if (brent) add("原油", fmtNum(num(brent.price), 2), brent.change_pct, "baro-markets");
    if (gold) add("黄金", fmtNum(num(gold.price), 0), gold.change_pct, "baro-markets");
  }
  if (usd) add("美元/人民币", fmtNum(usd.v, 4), usd.chg, "baro-fx");
  if (us10 != null) add("美债10年期", `${fmtNum(us10, 2)}%`, null, "baro-yields");
  if (!m) {
    const hz = (d.chokepoints || []).find((c) => c.name === "Strait of Hormuz");
    if (hz) add("霍尔木兹海峡", `${fmtNum(hz.week, 1)} 艘/天`, cpPct(hz), "baro-ships");
    const q = [...(d.quakes || [])].sort((a, b) => b.mag - a.mag)[0];
    if (q) add("最大地震", `${q.mag.toFixed(1)} 级`, null, "baro-quakes", quakePlace(q, geo));
  }
  if (!pm) cn.forEach((x) => add(...x));

  return items.map((x) => `<button type="button" class="pl" data-jump="${x.jump}">
    <span class="pl-k">${esc(x.label)}</span><span class="pl-v num">${esc(x.value)}</span>
    ${x.delta != null ? chg(x.delta, Math.abs(x.delta) >= 10 ? 0 : 2) : x.sub ? `<span class="pl-s">${esc(x.sub)}</span>` : ""}
  </button>`).join("");
}

/* ---------- 全球数据 Bento ---------- */
function tile(id, title, chip, body, { cls = "", note = "", sub = "" } = {}) {
  return `<article class="tile ${cls}" id="${id}">
    <header class="tile-h"><h3>${title}</h3>${chip ? `<span class="pill num">${chip}</span>` : ""}${sub ? `<span class="sub">${esc(sub)}</span>` : ""}</header>
    ${note ? `<p class="tile-note">${esc(note)}</p>` : ""}
    ${body}
  </article>`;
}

function marketsTile(m, note) {
  if (!m || typeof m !== "object") return "";
  const q = (x, unit) => stockRow(x.name || x.id, fmtNum(x.price), x.change_pct, unit || "");
  const groups = [];
  if (m.indices?.length) groups.push(["全球股市", m.indices.map((x) => q(x))]);
  if (m.commodities?.length) groups.push(["能源与金属", m.commodities.map((x) => q(x, x.unit))]);
  const usd = [];
  if (m.dxy && Number.isFinite(m.dxy.price)) usd.push(q({ name: m.dxy.name || "美元指数", ...m.dxy }));
  for (const c of m.crypto || []) usd.push(q(c, c.unit));
  if (usd.length) groups.push(["美元与加密货币", usd]);
  if (!groups.length) return "";
  const asof = m.asof ? `${fmtDay(m.asof)} ${fmtClock(m.asof)}` : "";
  return tile("baro-markets", "市场与商品", asof, `<div class="mk-groups">${groups.map(([t, rows]) =>
    `<section><h4>${t}</h4><ul class="stocks">${rows.join("")}</ul></section>`).join("")}</div>`, { cls: "t-markets", note });
}

function fxTile(fx, note) {
  if (!fx) return "";
  const cny = cnyRates(fx);
  const rows = Object.entries(fx.change || {}).filter(([c, val]) => CUR_ZH[c] && Number.isFinite(val))
    .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
  if (!cny && !rows.length) return "";
  const max = Math.max(...rows.map(([, val]) => Math.abs(val)), 0.5);
  const bars = rows.map(([c, val], i) => {
    const wd = Math.max((Math.abs(val) / max) * 50, 0.6);
    return `<li class="fxb${i >= 8 ? " extra" : ""}${c === "CNY" ? " cny" : ""}"><span class="fx-n">${CUR_ZH[c]}</span>
      <span class="track"><i class="${chgCls(val)}" style="${val >= 0 ? "left:50%" : `left:${(50 - wd).toFixed(1)}%`};width:${wd.toFixed(1)}%"></i></span>
      ${chg(val)}</li>`;
  }).join("");
  const range = fx.from && fx.to ? `${dateMD(fx.from)}–${dateMD(fx.to)}` : "";
  return tile("baro-fx", "汇率", range, `
    ${cny ? `<ul class="cny">${cny.map((x) => `<li><span class="cny-k">${x.k === "JPY100" ? "100 日元" : `1 ${esc(x.name)}`}</span>
      <span class="cny-v num">${fmtNum(x.v, 4)}<small>元</small></span>${x.chg != null ? chg(x.chg) : ""}</li>`).join("")}</ul>` : ""}
    ${rows.length ? `<div class="fx-axis" aria-hidden="true"><em>▼ 对美元贬值</em><em>对美元升值 ▲</em></div><ul class="fxbars">${bars}</ul>
      ${rows.length > 8 ? `<button type="button" class="btn-tint more-btn" data-expand>展开全部 ${rows.length} 种货币</button>` : ""}` : ""}`, { cls: "t-fx", note });
}

function yieldsTile(ed, note) {
  const ys = yieldEntries(ed);
  if (!ys.length) return "";
  return tile("baro-yields", "国债收益率", "", `<ul class="ylist">${ys.map(([k, val]) => {
    const s = yieldState(k, val);
    return `<li class="yrow"><div class="yr-h"><b>${YZH[k]}国债</b><span class="ystate ${s.cls}">${s.zh}</span><span class="num yr-d">${dateMD(val.date)}</span></div>
      ${curveSvg(val.curve, 240, 48, s.cls)}
      <div class="yr-v">${["2Y", "10Y", "30Y"].map((t) => {
        const x = tenor(val, t);
        return x == null ? "" : `<span><small>${t.replace("Y", "年")}</small><b class="num">${fmtNum(x, 2)}%</b></span>`;
      }).join("")}</div></li>`;
  }).join("")}</ul>`, { cls: "t-yields", note });
}

function shipsTile(ed, note) {
  const cps = (ed.data?.chokepoints || []).filter((c) => Number.isFinite(c.week));
  if (!cps.length) return "";
  const asof = cps.map((c) => c.asof).filter(Boolean).sort().pop();
  const lag = lagDays({ asof, lag_days: cps.find((c) => Number.isInteger(c.lag_days))?.lag_days }, ed.generated);
  const chip = asof ? `截至 ${dateMD(asof, "zh")}` : "";
  const tier = (c) => (CP_CORE.has(c.name) ? 0 : Math.abs(cpPct(c) ?? 0) >= 15 ? 1 : 2);
  const sorted = [...cps].sort((a, b) => tier(a) - tier(b) || Math.abs(cpPct(b) ?? 0) - Math.abs(cpPct(a) ?? 0));
  const core = sorted.filter((c) => tier(c) < 2).length;
  return tile("baro-ships", "海上咽喉", chip, `<ul class="cps">${sorted.map((c) => {
    const p = cpPct(c);
    const sp = (c.spark || []).slice(-42);
    return `<li class="${tier(c) >= 2 ? "extra" : ""}"><button type="button" class="cprow" data-cp="${esc(c.name)}">
      <span class="cp-n">${esc(cpName(c))}</span>
      <svg class="spark ${chgCls(p ?? 0)}" viewBox="0 0 96 24" preserveAspectRatio="none" aria-hidden="true"><path d="${sparkPath(sp, 96, 24)}"/></svg>
      <span class="cp-v num">${fmtNum(c.week, 1)}<small>艘/天</small></span>
      ${chg(p, 0)}
    </button></li>`;
  }).join("")}</ul>${sorted.length > core ? `<button type="button" class="btn-tint more-btn" data-expand>展开全部 ${sorted.length} 条通道</button>` : ""}`, { cls: "t-ships", note, sub: lag ? `数据滞后 ${lag} 天` : "" });
}

function quakesTile(ed, geo, note) {
  const qs = [...(ed.data?.quakes || [])].map((q, i) => ({ q, i })).filter(({ q }) => Number.isFinite(q?.mag)).sort((a, b) => b.q.mag - a.q.mag);
  const ds = (ed.data?.disasters || []).map((d, i) => ({ d, i, z: disasterZh(d, geo) })).sort((a, b) => b.z.rank - a.z.rank);
  if (!qs.length && !ds.length) return "";
  return tile("baro-quakes", "地震与灾害", "", `
    ${ds.length ? `<ul class="dzs">${ds.map(({ d, i, z }) => `<li><button type="button" class="dzrow" data-dz="${i}">
      <span class="lvtag lv-${esc(String(d.level || "green").toLowerCase())}">${esc(z.level || "预警")}</span>
      <span class="dz-n">${esc(z.name)}</span><span class="dz-t">${esc(z.type)}</span></button></li>`).join("")}</ul>` : ""}
    ${qs.length ? `<ul class="qks">${qs.map(({ q, i }, n) => `<li class="${n >= 6 ? "extra" : ""}"><button type="button" class="qkrow${q.mag >= 5.5 ? " strong" : ""}" data-qk="${i}">
      <span class="qk-m num">${q.mag.toFixed(1)}</span>
      <span class="qk-p">${esc(quakePlace(q, geo))}</span>
      <span class="qk-t num">${fmtDay(q.time)} ${fmtClock(q.time)}</span></button></li>`).join("")}</ul>
      ${qs.length > 6 ? `<button type="button" class="btn-tint more-btn" data-expand>展开全部 ${qs.length} 次地震</button>` : ""}` : ""}`, { cls: "t-quakes", note });
}

export function renderBarometer(ed, geo) {
  const n = ed?.data_notes || {};
  const d = ed?.data || {};
  return [
    marketsTile(d.markets, n.markets),
    fxTile(d.fx, n.fx),
    shipsTile(ed, n.chokepoints),
    yieldsTile(ed, n.yields),
    quakesTile(ed, geo, n.quakes),
  ].filter(Boolean).join("");
}
