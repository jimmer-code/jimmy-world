// 行情脉搏条（总述下方一行）、右栏「市场」页签、「市场焦点」双栏大卡（A 股复盘、今晚美股日程）和「全球数据」Bento：
// 市场、汇率、国债、海上咽喉、地震与灾害。每块数据缺失就整块不出；新字段（markets / ashare / calendar / cny_rates / lag_days / name_zh…）
// 有就用，没有就前端推算。涨跌一律红涨绿跌配 ▲▼。
import { esc, fmtNum, chg, sparkPath, usdRates, lagDays, dateMD, cnyRows, pairRows, bjDateStr,
  cpName, cpPct, CP_CORE, quakePlace, disasterZh, fmtClock, fmtDay, num, fmtYi, editionKind, icon,
} from "./util.js"; import { viewStatus, countdown, pendingLabel, releaseMs } from "./livecal.js";
import { fedCard, fedRailBlock } from "./fedwatch.js"; import { usMacroCard } from "./usmacro.js";

// 海上咽喉同样红涨绿跌：通行量较前 4 周增加红、减少绿，四舍五入为 0% 时中性
const shipTier = (p) => (p == null || !Number.isFinite(p) || Math.abs(p) < 0.5 ? "flat" : p > 0 ? "up" : "down");
const shipPct = (p) => `<span class="cp-pct num ${shipTier(p)}">${p != null && Number.isFinite(p) ? `${p > 0 ? "+" : ""}${p.toFixed(0)}%` : "—"}</span>`;

const YZH = { CN: "中国", US: "美国", JP: "日本", DE: "德国" }; const HIGH10 = { CN: 3.0, US: 4.5, DE: 3.0, JP: 2.0 };
const YORDER = Object.keys(YZH); const tenor = (y, t) => y?.curve?.find((p) => p[0] === t)?.[2];

export function yieldState(k, y) { const y2 = tenor(y, "2Y");
  const y10 = tenor(y, "10Y"); if (y2 != null && y10 != null && y2 > y10) return { zh: "倒挂", cls: "inv" };
  if (y10 != null && HIGH10[k] != null && y10 >= HIGH10[k]) return { zh: "偏高", cls: "hi" }; return { zh: "正常", cls: "ok" };
}

// 四国收益率曲线画在同一张图里：横轴按期限取对数（3 个月到 30 年），刻度对着真实期限；纵轴是收益率 %
const YT = [[0.25, "3月"], [1, "1年"], [2, "2年"], [5, "5年"], [10, "10年"], [30, "30年"]];
function yieldChart(ys) { const W = 320, H = 184, L = 30, R = 46, T = 10, B = 22;
  const series = ys.map(([k, val]) => [k, (val.curve || []).filter((p) => Number.isFinite(p?.[1]) && Number.isFinite(p?.[2]) && p[1] > 0)])
    .filter(([, pts]) => pts.length >= 2); if (!series.length) return "";
  const vs = series.flatMap(([, pts]) => pts.map((p) => p[2])); const step = Math.max(...vs) - Math.min(...vs) > 3 ? 2 : 1;
  const lo = Math.floor((Math.min(...vs) - 0.15) / step) * step; const hi = Math.ceil((Math.max(...vs) + 0.15) / step) * step;
  const l0 = Math.log(0.25); const X = (t) => L + ((Math.log(t) - l0) / (Math.log(30) - l0)) * (W - L - R);
  const Y = (v) => T + (1 - (v - lo) / (hi - lo || 1)) * (H - T - B); const grid = [];
  for (let v = lo; v <= hi + 1e-9; v += step) grid.push(`<line class="yc-g" x1="${L}" x2="${W - R}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}"/><text class="yc-yl" x="${L - 6}" y="${(Y(v) + 3.5).toFixed(1)}">${v}%</text>`);
  const ticks = YT.map(([t, zh]) => `<line class="yc-tk" x1="${X(t).toFixed(1)}" x2="${X(t).toFixed(1)}" y1="${T}" y2="${H - B}"/><text class="yc-xl" x="${X(t).toFixed(1)}" y="${H - 6}">${zh}</text>`);
  // 右端国家名：按高度排开，至少隔 13
  const ends = series.map(([k, pts]) => ({ k, y: Y(pts[pts.length - 1][2]), x: X(pts[pts.length - 1][1]) })).sort((a, b) => a.y - b.y); for (let i = 1; i < ends.length; i++) ends[i].ly = Math.max(ends[i].y, (ends[i - 1].ly ?? ends[i - 1].y) + 13);
  ends.forEach((e) => { e.ly ??= e.y; });
  const lines = series.map(([k, pts]) => {
    const d = pts.map((p, i) => `${i ? "L" : "M"}${X(p[1]).toFixed(1)},${Y(p[2]).toFixed(1)}`).join(""); const e = ends.find((x) => x.k === k);
    return `<g class="yc-s y-${k}"><path d="${d}"/>${pts.filter((p) => p[0] === "10Y").map((p) => `<circle cx="${X(p[1]).toFixed(1)}" cy="${Y(p[2]).toFixed(1)}" r="3"/>`).join("")} <text x="${(W - R + 6).toFixed(1)}" y="${(e.ly + 4).toFixed(1)}">${YZH[k]}</text></g>`;
  });
  return `<svg class="ychart" viewBox="0 0 ${W} ${H}" role="img" aria-label="中美日德国债收益率曲线">${grid.join("")}${ticks.join("")}${lines.join("")}</svg>`;
}

const yieldEntries = (ed) => Object.entries(ed?.data?.yields || {}).filter(([k, val]) => YZH[k] && val?.curve?.length)
  .sort((a, b) => YORDER.indexOf(a[0]) - YORDER.indexOf(b[0]));

// 在 markets 列表里按 id 或中文名找一项行情
function findMk(list, ids, re) { return (list || []).find((x) => ids.includes(String(x.id).toLowerCase()) || re.test(String(x.name || "")));
}
// 全球指数 / 商品的固定寻找规则：右栏、脉搏条与兜底页签共用
const MK = { spx: [["spx", "sp500", "gspc"], /标普/], ndx: [["ndx", "ixic", "nasdaq"], /纳斯达克|纳指/],
  dji: [["dji", "djia", "dow"], /道琼斯|道指/], hsi: [["hsi"], /恒生/],
  sse: [["sse", "shcomp", "000001", "ssec"], /上证/], n225: [["n225"], /日经/],
  brent: [["brent"], /布伦特/], gold_cny: [["gold_cny"], /上海黄金|沪金99/], gold: [["gold", "xau"], /黄金/],
}; export const mk = (list, key) => findMk(list, MK[key][0], MK[key][1]);

/* ---------- A 股 ---------- */
const ASH_IDX = [["sse", "上证指数"], ["szse", "深证成指"], ["chinext", "创业板指"], ["star50", "科创50"], ["csi300", "沪深300"]]; const ASH_ALIAS = { 上证指数: "sse", 深证成指: "szse", 深成指: "szse", 创业板指: "chinext", 科创50: "star50", 沪深300: "csi300" };
const ashIndex = (list, id) => (Array.isArray(list) ? list : [])
  .find((x) => x && (x.id === id || ASH_ALIAS[x.name] === id) && num(x.price) != null); const ashOf = (ed) => (ed?.data?.ashare && typeof ed.data.ashare === "object" ? ed.data.ashare : null);
const calOf = (ed) => (ed?.data?.calendar && typeof ed.data.calendar === "object" ? ed.data.calendar : null);
// A 股卡与右栏「市场」页签共用：指数行、成交额、量能变化（cover 表示实时大盘卡已展示过的部分跳过）
function ashareStats(a, cover = null) {
  return { idx: cover?.idx ? [] : ASH_IDX.map(([id, zh]) => [zh, ashIndex(a.indices, id)]).filter(([, x]) => x),
    turn: cover?.turn ? "" : fmtYi(a.turnover_bn),
    delta: turnDelta(a.turnover_delta_bn),
  };
}

// 版次所在的北京日期（YYYY-MM-DD）：用来判断日程是不是本版当天
const edDate = (ed) => /^(\d{4}-\d{2}-\d{2})/.exec(String(ed?.id ?? ""))?.[1] || "";

// 成交额较前日：「放量 1,024 亿」红 / 「缩量 …」绿；turnover_delta_bn 为 null 时不写（契约：缺失绝不填 0）
function turnDelta(val) { const n = num(val);
  if (n == null) return "";
  if (Math.abs(n) < 0.5) return `<span class="ash-d">较前日持平</span>`; const amt = Math.abs(n);
  const t = amt >= 10000 ? `${(amt / 10000).toFixed(2)} 万亿` : `${fmtNum(amt, 0)} 亿`; const up = n > 0;
  return `<span class="ash-d">较前日 <b class="turn-${up ? "up" : "down"}">${up ? "放量" : "缩量"} ${t}</b></span>`;
}

function ashPill(a, ed) { const d = dateMD(a.trade_date, "zh");
  if (a.session === "intraday") return `${d} ${fmtClock(a.asof)} 盘中`.trim();
  // 开盘前抓到的是上一交易日收盘；trade_date 不早于本版日期时不写日期，免得误导
  if (a.session === "prev_close" && (!a.trade_date || a.trade_date >= edDate(ed))) return "上一交易日收盘";
  return d ? `${d} 收盘` : "";
}
function ashTitle(a, ed) { const pm = editionKind(ed) === "pm";
  return a.session === "intraday" ? "A 股盘中速览" : pm && a.session !== "prev_close" ? "A 股收盘复盘" : "昨日 A 股快照";
}

function breadthBlock(b, { compact = false } = {}) { if (!b || typeof b !== "object") return "";
  const up = num(b.up) ?? 0; const down = num(b.down) ?? 0;
  const flat = num(b.flat) ?? 0; if (up + down + flat <= 0) return "";
  const lu = num(b.limit_up); const ld = num(b.limit_down);
  const k = (cls, label, val) => `<span class="${cls}"><em>${label}</em><b class="num">${fmtNum(val, 0)}</b></span>`;
  return `<div class="breadth${compact ? " is-compact" : ""}"> <div class="bb" role="img" aria-label="上涨 ${up} 家，${flat ? `平盘 ${flat} 家，` : ""}下跌 ${down} 家">${up ? `<i class="up" style="flex-grow:${up}"></i>` : ""}${flat ? `<i class="flat" style="flex-grow:${flat}"></i>` : ""}${down ? `<i class="down" style="flex-grow:${down}"></i>` : ""}</div> <div class="bb-k">${k("bk-up", "上涨", up)}${flat ? k("bk-flat", "平盘", flat) : ""}${k("bk-down", "下跌", down)}${!compact && lu != null ? k("bk-lu", "涨停", lu) : ""}${!compact && ld != null ? k("bk-ld", "跌停", ld) : ""}</div> </div>`;
}

// Apple 股市式行：名称 · 价格 · 实心涨跌胶囊
const stockRow = (name, price, pct, sub = "") => `<li class="stock"> <span class="sk-n">${esc(name)}${sub ? `<small>${esc(sub)}</small>` : ""}</span> <span class="sk-p num">${price}</span>${chg(num(pct) ?? NaN)}</li>`;

// 行情口径，全站以北京时间为准：有 bj_time 时写「M/D HH:MM 盘中 / 收盘」（美股 11/24 收盘＝北京 11/25 05:00）；
// 旧数据退回 trade_date「M/D 盘中 / 收盘」；没有 session 时只写日期（且只在不是本版当天时写），不武断写「收盘」
export function mkSub(x, today) { const bj = /^\d{4}-(\d{2})-(\d{2}) (\d{2}:\d{2})$/.exec(String(x?.bj_time || ""));
  if (bj && (x.session === "intraday" || x.session === "close")) return `${Number(bj[1])}/${Number(bj[2])} ${bj[3]} ${x.session === "intraday" ? "盘中" : "收盘"}`; const md = x?.trade_date ? dateMD(x.trade_date) : "";
  if (!md) return "";
  if (x.session === "intraday") return `${md} 盘中`;
  if (x.session === "close") return `${md} 收盘`; return md;   // 有 trade_date 就始终标日期：历史版次和当天行情都要有清楚口径
}

// 商品与美元指数的报价口径：「美元/桶 · ICE期货 · 12/1 18:00」「新浪DINIW · 12/1 18:00 · 昨收 104.43」，旧版次缺字段就省略。
// 段内空格换成不换行空格，配合 CSS keep-all 只在「·」处折行
const bjShort = (v) => { const m = /^\d{4}-(\d{2})-(\d{2}) (\d{2}:\d{2})$/.exec(String(v || "")); return m ? `${Number(m[1])}/${Number(m[2])} ${m[3]}` : ""; };
const dots = (...parts) => parts.filter(Boolean).map((x) => x.replace(/ /g, "\u00a0")).join(" · ");
const cmdSub = (x) => dots(x.unit, `${x.venue || ""}${x.instrument || ""}`, bjShort(x.bj_time));
const dxySub = (x) => { const prev = num(x?.prev_close);
  return dots(String(x?.source || "").replace(/\s+/g, ""), bjShort(x?.bj_time), prev != null ? `昨收 ${fmtNum(prev, 2)}` : "");
};

// dropUpLead：领跌行业只展示真实领跌股——lead_stock 为 null 只写行业名与跌幅，lead_pct > 0 的个股一律不出
const indRows = (list) => (Array.isArray(list) ? list : []).filter((x) => x && x.name).slice(0, 5); const showLead = (x, dropUpLead) => x.lead_stock && !(dropUpLead && (num(x.lead_pct) ?? 0) > 0);
// pad：两栏只要有一栏带领涨股小字，没有小字的行也占一行空位，左右两栏逐行对齐
function industryList(list, title, cls, { dropUpLead = false, pad = false } = {}) { const rows = indRows(list);
  if (!rows.length) return "";
  return `<section class="ind ${cls}"><h4>${title}<span class="sub">板块当日涨跌</span></h4><ol>${rows.map((x) => `<li>
    <span class="in-n">${esc(x.name)}</span>${chg(num(x.change_pct) ?? NaN)}
    ${showLead(x, dropUpLead) ? `<span class="in-s"><span>${esc(x.lead_stock)}</span>${num(x.lead_pct) != null ? chg(num(x.lead_pct)) : ""}</span>`
      : pad ? `<span class="in-s" aria-hidden="true">&nbsp;</span>` : ""}
  </li>`).join("")}</ol></section>`;
}

// 国家队（ETF 护盘）状态徽章：on/likely 强调色、maybe 中性、off 柔和灰；来源 panel.kangupiao.cn
function ntBadge(a) { const nt = a?.national_team;
  if (!nt || !nt.title) return ""; const lv = ["on", "likely", "maybe", "off"].includes(nt.level) ? nt.level : "off";
  return `<div class="ash-nt"><span class="nt-badge nt-${lv}">国家队：${esc(nt.title)}</span><span class="nt-src">宽基 ETF 护盘监测 · ${esc(nt.source || "panel.kangupiao.cn")}</span></div>`;
}

// cover：实时大盘卡已展示同一交易日的 { idx, turn, nt }，这里就不再重复，卡名改「A 股复盘」，只留盘面结构与要点
export function ashareCard(ed, cover = null) { const a = ashOf(ed);
  if (!a) return ""; const pm = editionKind(ed) === "pm";
  const { idx, turn, delta } = ashareStats(a, cover); const breadth = breadthBlock(a.breadth);
  const nt = cover?.nt ? "" : ntBadge(a); const pad = indRows(a.leaders).some((x) => showLead(x, false)) || indRows(a.laggards).some((x) => showLead(x, true));
  const lagRows = indRows(a.laggards); const lagTitle = lagRows.length && lagRows.every((x) => (num(x.change_pct) ?? 0) > 0) ? "涨幅靠后" : "领跌行业";
  const ind = industryList(a.leaders, "领涨行业", "ind-up", { pad }) + industryList(a.laggards, lagTitle, "ind-down", { dropUpLead: true, pad }); const pol = (Array.isArray(a.policy_highlights) ? a.policy_highlights : []).filter((x) => x && x.title).slice(0, 4);
  if (!idx.length && !turn && !breadth && !ind && !pol.length && !nt) return ""; const pill = ashPill(a, ed);
  const indHtml = ind ? `<div class="ash-ind">${ind}</div>` : "";
  const polHtml = pol.length ? `<section class="ash-pol"><h4>${pm ? "今日政策与资金要点" : "政策与资金要点"}</h4><ul>${pol.map((x) =>
      `<li><b>${esc(x.title)}</b>${x.impact ? `<p>${esc(x.impact)}</p>` : ""}</li>`).join("")}</ul></section>` : "";
  const lower = indHtml || polHtml ? `<div class="ash-lower">${indHtml}${polHtml}</div>` : "";
  return `<article class="tile brief" id="baro-ashare"> <header class="tile-h"><h3>${cover ? "A 股复盘" : ashTitle(a, ed)}</h3>${pill ? `<span class="pill num">${esc(pill)}</span>` : ""}</header> <div class="ash-top${idx.length ? "" : " is-solo"}"> ${idx.length ? `<ul class="stocks">${idx.map(([zh, x]) => stockRow(zh, fmtNum(num(x.price), 2), x.change_pct)).join("")}</ul>` : ""} ${turn || breadth || nt ? `<div class="ash-stats">
        ${turn ? `<div class="ash-turn"><span class="ash-k">两市成交额</span><b class="ash-v"><span class="num">${turn.split(" ")[0]}</span><small>${turn.split(" ")[1] || ""}</small></b>${delta}</div>` : ""}
        ${nt}
        ${breadth}
      </div>` : ""} </div> ${lower} </article>`;
}

/* ---------- 今晚美股 / 全球日程 ---------- */
// "2026-11-24 21:30" → 时间列：时刻；不是本版当天就在下面补日期
function calTime(val, today) { const m = /(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})/.exec(String(val ?? ""));
  if (!m) return `<span class="cal-t"></span>`;
  return `<span class="cal-t"><b class="num">${m[2]}</b>${m[1] !== today ? `<small>${dateMD(m[1], "zh")}</small>` : ""}</span>`;
}
// "2026-11-24 21:00" → {d, hh, hm}；财报 time_bj 专用
const parseBj = (v) => { const m = /(\d{4}-\d{2}-\d{2})[ T](\d{2}):(\d{2})/.exec(String(v ?? ""));
  return m ? { d: m[1], hh: Number(m[2]), hm: `${m[2]}:${m[3]}` } : null;
};
const nextDay = (ds) => { const t = Date.parse(`${ds}T00:00:00Z`); return Number.isFinite(t) ? new Date(t + 86400e3).toISOString().slice(0, 10) : ""; };
// 财报时间标签：本版当天 17 点后「今晚」、次日上午「明早」，更远的写日期
function relDay(dateStr, today, hh) { if (!dateStr) return "";
  if (dateStr === today) return hh >= 17 ? "今晚" : hh >= 12 ? "今天" : hh >= 5 ? "今早" : "凌晨"; if (dateStr === nextDay(today)) return hh < 12 ? "明早" : "明天";
  return dateMD(dateStr, "zh") || "";
}
function calRight(pairs) { const xs = pairs.filter(([, val]) => val != null && String(val).trim() !== "");
  return xs.length ? `<span class="cal-r">${xs.map(([k, val, cls]) => `<span${cls ? ` class="${cls}"` : ""}><em>${k}</em><b class="num">${esc(val)}</b></span>`).join("")}</span>` : "";
}
// 三态徽章（契约见 docs/ux.md「日程三态与快轨」）：已公布写数值方向（中性强调色，不分红绿）、待公布、1 小时内倒计时
function calBadge(x, kind, live) { const st = viewStatus(x, live);
  if (st === "released") { if (!x.surprise_zh) return "";
    const pct = kind === "earnings" ? num(x.surprise_pct) : null;
    return `<i class="tag sp">${esc(x.surprise_zh)}${pct != null ? ` <span class="num">${pct > 0 ? "+" : ""}${pct.toFixed(1)}%</span>` : ""}</i>`;
  }
  if (st === "pending") return `<i class="tag wait">${pendingLabel(x, kind, live.nowMs)}</i>`;
  if (st === "upcoming" && live.latest) { const cd = countdown(x, live.nowMs);
    return cd ? `<i class="tag soon num">${cd}</i>` : "";
  }
  return "";
}
const LIVE_OFF = { latest: false, nowMs: 0 }; const calRow = (inner, url, done = false) => (url
  ? `<li><a class="cal-row is-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${inner}</a></li>`
  : `<li><div class="cal-row${done ? " is-done" : ""}">${inner}</div></li>`); const calGroup = (title, rows) => (rows.length
  ? `<section class="cal-g"><h4>${title}<span class="cal-n num">${rows.length}</span></h4><ul>${rows.join("")}</ul></section>` : "");
const calMain = (head, sub = "") => `<span class="cal-m">${head}${sub ? `<span class="cal-s">${sub}</span>` : ""}</span>`;

// 重点财报已精简到 ≤5 家（千亿美元巨头 + 核心关注名单）；超长历史版次才折叠
const EARN_SHOW = 5; const EARN_CORE = new Set([
  "NVDA", "AAPL", "MSFT", "GOOGL", "GOOG", "AMZN", "META", "TSLA",
  "AMD", "AVGO", "TSM", "ASML", "MU", "ARM", "INTC",
  "NFLX", "ORCL", "CRM", "PLTR", "COIN", "JPM", "GS", "BRK-B",
  "BABA", "PDD", "JD", "BIDU", "NTES", "TCOM", "BILI", "NIO", "XPEV", "LI",
]); const FED_NOISE_RE = /supervision|banking regulation|regulatory|community|payment|welcoming remarks|opening remarks|fair lending|basel|capital requirement|award|ceremony|financial literacy|银行业监管|金融监管|社区|支付系统|开幕致辞|欢迎致辞|颁奖/i;
const FED_CORE_RE = /fomc|powell|monetary policy|economic outlook|inflation|interest rate|press conference|minutes|鲍威尔|货币政策|利率|通胀|经济前景/i;

function earnGroup(rows, open = false) { if (rows.length <= EARN_SHOW) return calGroup("重点美股财报", rows);
  const rest = rows.slice(EARN_SHOW);
  return `<section class="cal-g"><h4>重点美股财报<span class="cal-n num">${rows.length}</span></h4><ul>${rows.slice(0, EARN_SHOW).join("")}</ul> <details class="cal-more"${open ? " open" : ""}><summary><span class="cal-more-l">其余 <span class="num">${rest.length}</span> 家</span><span class="cal-less-l">收起</span>${icon("chevD", 14)}</summary><ul>${rest.join("")}</ul></details></section>`;
}

function calItems(ed) { const c = calOf(ed);
  if (!c) return null; const list = (k) => (Array.isArray(c[k]) ? c[k] : []).filter(Boolean);
  const ecoAll = list("economic").filter((x) => x.title || x.title_en).map((x) => { const country = x.country_zh || x.country || "";
    let t = String(x.title || x.title_en).trim(); if (country && t.startsWith(country) && t.length > country.length) t = t.slice(country.length).trim();
    return { ...x, country, t, en: x.title_en && x.title_en !== x.title ? x.title_en : "", hi: String(x.impact || "").toLowerCase() === "high" };
  });
  // 有高影响数据时只展示高影响（最多 6 条），避免被同时间段的中影响细分项刷屏；完全无高影响时才兜底 2 条
  const ecoHi = ecoAll.filter((x) => x.hi); const eco = (ecoHi.length ? ecoHi.slice(0, 6) : ecoAll.slice(0, 2));
  const fed = list("fed_speakers").filter((x) => { if (!x.speaker && !x.topic) return false;
    const core = `${x.topic || ""} ${x.title_en || ""}`; if (FED_CORE_RE.test(core)) return true;
    return !FED_NOISE_RE.test(`${x.speaker || ""} ${core}`);
  }).slice(0, 3);
  const earn = list("earnings").filter((x) => { if (!x.symbol) return false;
    const sym = String(x.symbol).toUpperCase(); const cap = num(x.market_cap_b);
    return EARN_CORE.has(sym) || cap == null || cap >= 100;
  }).slice(0, 5).map((x) => { const cap = num(x.market_cap_b);
    return { ...x, capT: cap == null || cap <= 0 ? "" : cap >= 1000 ? `$${(cap / 1000).toFixed(2)}T` : `$${cap.toFixed(0)}B`, co: x.name && x.name !== x.symbol ? x.name : "" };
  }); return { c, eco, fed, earn };
}

// 晚报才叫「今晚美股」，且得真有美股相关条目（美国数据 / 美联储 / 美股财报）；只剩亚洲已公布数据时不冠这个名
const usFocus = (it) => it.earn.length > 0 || it.fed.length > 0 || it.eco.some((x) => x.country === "美国" || x.country === "US");
export const hasPmUsCalendar = (ed) => { const it = calItems(ed); return !!it && editionKind(ed) === "pm" && usFocus(it); };
export function briefingLayoutMode({ hasAshare, calCount, isWide } = {}) {
  return Boolean(isWide && hasAshare && calCount >= 4) ? "paired" : "stacked";
}

export function calendarCard(ed, live = LIVE_OFF) { const it = calItems(ed);
  if (!it) return ""; const today = edDate(ed);
  const eco = it.eco.map((x) => { const rel = viewStatus(x, live) === "released";
    const badge = calBadge(x, "economic", live);
    const head = `<span class="cal-h">${x.country ? `<em>${esc(x.country)}</em>` : ""}<b>${esc(x.t)}</b></span>`;
    const sub = x.hi || x.en || badge ? `${badge}${x.hi ? `<i class="tag hi">高影响</i>` : ""}${x.en ? `<span>${esc(x.en)}</span>` : ""}` : "";
    return calRow(`${calTime(x.time_bj, today)}${calMain(head, sub)} ${calRight([...(rel ? [["实际", x.actual, "act"]] : []), ["预期", x.forecast], ["前值", x.previous]])}`, null, rel);
  });
  const fed = it.fed.map((x) => {
    const head = `<span class="cal-h"><b>${esc(x.speaker || "美联储")}</b></span>`;
    const sub = x.topic ? `<span>${esc(x.topic)}</span>` : "";
    return calRow(`${calTime(x.time_bj, today)}${calMain(head, sub)} ${x.url ? `<span class="cal-r"><span class="cal-link">原文${icon("external", 13)}</span></span>` : ""}`, x.url);
  });
  // 财报：全部按北京时间（time_bj →「今晚 21:00 盘前 / 明早 05:00 盘后」），公司名用中文 name，旧版次退回 symbol
  const earn = it.earn.map((x) => { const t = parseBj(x.time_bj);
    const timeCell = t
      ? `<span class="cal-t"><b class="num">${t.hm}</b><small>${relDay(t.d, today, t.hh)}</small></span>`
      : `<span class="cal-t">${x.date ? `<b class="num">${dateMD(x.date)}</b><small>美东</small>` : ""}</span>`; const nm = x.name || x.symbol;
    const rel = viewStatus(x, live) === "released"; const badge = calBadge(x, "earnings", live);
    const head = `<span class="cal-h"><b class="${x.name ? "" : "num"}">${esc(nm)}</b>${x.name && x.symbol ? `<span class="cal-co num">${esc(x.symbol)}</span>` : ""}</span>`;
    const sub = x.session_zh || badge ? `${badge}${x.session_zh ? `<i class="tag">${esc(x.session_zh)}</i>` : ""}` : "";
    return calRow(`${timeCell}${calMain(head, sub)} ${calRight(rel ? [["实际 EPS", x.eps_actual, "act"], ["预期 EPS", x.eps_forecast]] : [["市值", x.capT], ["预期 EPS", x.eps_forecast]])}`, null, rel);
  }); const body = calGroup("宏观经济数据", eco) + calGroup("美联储官员讲话与 FOMC", fed) + earnGroup(earn, live.earnOpen);
  if (!body) return ""; const pm = editionKind(ed) === "pm" && usFocus(it); const rowCount = eco.length + fed.length + earn.length;
  return `<article class="tile brief" id="baro-calendar" data-cal-count="${rowCount}"> <header class="tile-h"><span class="tl-pill cal-tl-pill">未来 · 待公布</span><h3>${pm ? "今晚美股要关注什么" : "今日全球与市场日程"}</h3>${pm && it.c.window_label ? `<span class="pill">${esc(it.c.window_label)}</span>` : ""}<span class="sub">${it.c.live_asof ? `北京时间 · <span class="num">${fmtClock(it.c.live_asof)}</span> 刷新` : "北京时间"}</span></header> <div class="cal">${body}</div> </article>`;
}

// 日程卡与「美国经济速览」同栏上下排（.brief-col），与左边 A 股复盘等高、最后一张卡吃掉剩余高度
export function renderBriefing(ed, live = LIVE_OFF, cover = null) { const col = calendarCard(ed, live) + usMacroCard(ed);
  return ashareCard(ed, cover) + (col ? `<div class="brief-col">${col}</div>` : "") + fedCard(ed, live);
}

export function libraryNav(ed, { threads = 0, stories = 0, has = () => true } = {}) { const d = ed?.data || {};
  const us10 = tenor(d.yields?.US, "10Y"); const meet = d.fed_rates?.next_meeting?.date; const cps = (d.chokepoints || []).filter((c) => Number.isFinite(c.week)).length;
  const items = [["stage", "地图专题", "要闻 · 航运 · 股市"], ["sec-threads", "事件主线", threads ? `${threads} 条` : ""],
    ["baro-fed", "美联储与点阵图", meet ? `${dateMD(meet)} 议息` : ""], ["baro-yields", "国债收益率", us10 != null ? `美债10年 ${fmtNum(us10, 2)}%` : ""],
    ["baro-ships", "海上咽喉", cps ? `${cps} 处` : ""], ["sec-all", "全部要闻", stories ? `${stories} 件` : ""]].filter(([id]) => has(id));
  return items.map(([id, zh, stat]) => `<button type="button" class="lib-p" data-jump="${id}"><b>${zh}</b>${stat ? `<span class="num">${esc(stat)}</span>` : ""}${icon("chevR", 14)}</button>`).join("");
}

/* ---------- 右栏「市场」页签：首屏直达 ---------- */
// 右栏「市场」页签的卡片外壳（标题 / 胶囊 / 副标题由调用方传）
const mtSec = (title, body, { pill = "", sub = "", cls = "" } = {}) =>
  `<section class="mt-sec${cls ? ` ${cls}` : ""}"><header class="mt-h"><h3>${title}</h3>${pill}${sub}</header>${body}</section>`;

export function marketTab(ed, { hasBriefing = false, live = LIVE_OFF } = {}) { const a = ashOf(ed);
  const m = ed?.data?.markets && typeof ed.data.markets === "object" ? ed.data.markets : null; const parts = [];
  if (a) { const { idx, turn, delta } = ashareStats(a);
    if (idx.length || turn) { const pill = ashPill(a, ed);
      const body = `${idx.length ? `<ul class="stocks">${idx.map(([zh, x]) => stockRow(zh, fmtNum(num(x.price), 2), x.change_pct)).join("")}</ul>` : ""} ${turn ? `<div class="mt-turn"><span>两市成交额</span><b class="num">${turn}</b>${delta}</div>` : ""} ${breadthBlock(a.breadth, { compact: true })}`;
      parts.push(mtSec(ashTitle(a, ed), body, { pill: pill ? `<span class="pill num">${esc(pill)}</span>` : "" }));
    }
  }
  const fedRail = fedRailBlock(ed, live);
  if (fedRail) parts.push(`<section class="mt-sec fed-mt">${fedRail}</section>`); const it = calItems(ed);
  if (it) { const today = edDate(ed);
    const rank = (x) => (x.hi ? 0 : String(x.impact || "").toLowerCase() === "medium" ? 1 : 2); const byTime = (x, y) => String(x.time_bj).localeCompare(String(y.time_bj)) || rank(x) - rank(y);
    // 先取未公布 / 待公布里最近的，不够再补最近已公布的（高影响优先），最后按时间排
    const open = it.eco.filter((x) => viewStatus(x, live) !== "released").sort(byTime); const done = it.eco.filter((x) => viewStatus(x, live) === "released")
      .sort((x, y) => rank(x) - rank(y) || String(y.time_bj).localeCompare(String(x.time_bj))); const eco = [...open.slice(0, 4), ...done.slice(0, Math.max(0, 4 - open.length))].sort(byTime);
    const ecoSub = (x) => (viewStatus(x, live) === "released" && x.actual
      ? `<small>实际 <b class="num">${esc(x.actual)}</b>${x.forecast ? ` · 预期 <span class="num">${esc(x.forecast)}</span>` : ""}</small>`
      : x.forecast ? `<small>预期 <span class="num">${esc(x.forecast)}</span></small>` : ""); const rows = [
      ...eco.map((x) => `<li class="mt-ev">${calTime(x.time_bj, today)}<span class="mt-evt"><b>${esc(x.t)}</b>${ecoSub(x)}</span>${calBadge(x, "economic", live) || (x.hi ? `<i class="tag hi">高影响</i>` : "")}</li>`),
      ...it.fed.slice(0, 2).map((x) => `<li class="mt-ev">${calTime(x.time_bj, today)}<span class="mt-evt"><b>${esc(x.speaker || "美联储")}</b>${x.topic ? `<small>${esc(x.topic)}</small>` : ""}</span></li>`),
    ];
    // 3 小时内刚公布、未到、发布窗口内待公布的按时间排前；其次更早公布的；最后是过了窗口还没同步实际 EPS 的
    const earnRank = (x) => { const st = viewStatus(x, live);
      const t = releaseMs(x); if (st === "released") return t != null && live.nowMs - t <= 3 * 3600e3 ? 0 : 1;
      return st === "pending" && pendingLabel(x, "earnings", live.nowMs) === "待同步" ? 2 : 0;
    }; const earn = it.earn.map((x, i) => [x, i]).sort(([x, i], [y, j]) => earnRank(x) - earnRank(y) || i - j)
      .map(([x]) => x).slice(0, 4);
    if (rows.length || earn.length) { const pm = editionKind(ed) === "pm" && usFocus(it);
      const earnHtml = earn.length ? `<div class="mt-earn"><span class="mt-k">财报</span>${earn.map((x) => { const st = viewStatus(x, live); const sub = st === "released" && x.eps_actual ? `<small class="num">EPS ${esc(x.eps_actual)}</small>${x.surprise_zh ? `<i class="tag sp">${esc(x.surprise_zh)}</i>` : ""}` : st === "pending" ? `<small>${pendingLabel(x, "earnings", live.nowMs)}</small>` : x.session_zh ? `<small>${esc(x.session_zh)}</small>` : ""; return `<span class="mt-tk"><b${x.name ? "" : ` class="num"`}>${esc(x.name || x.symbol)}</b>${sub}</span>`; }).join("")}</div>` : "";
      parts.push(mtSec(pm ? "今晚美股" : "今日日程", `${rows.length ? `<ul class="mt-evs">${rows.join("")}</ul>` : ""}${earnHtml}`, { sub: `<span class="sub">北京时间</span>` }));
    }
  }
  // 旧版次没有 A 股和日程：退回全球市场
  if (!parts.length && m) { const pick = [mk(m.indices, "spx"), mk(m.indices, "ndx"), mk(m.indices, "dji"), mk(m.indices, "hsi"), mk(m.indices, "sse"), mk(m.indices, "n225"), mk(m.commodities, "brent"), mk(m.commodities, "gold")].filter(Boolean);
    if (pick.length) {
      parts.push(mtSec("全球市场", `<ul class="stocks">${pick.map((x) => stockRow(x.name || x.id, fmtNum(num(x.price)), x.change_pct)).join("")}</ul>`,
        { pill: m.asof ? `<span class="pill num">${fmtDay(m.asof)} ${fmtClock(m.asof)}</span>` : "" }));
    }
  }
  // 更早的版次连 markets 都没有：用美元汇率和十年期国债撑起这一页
  if (!parts.length) { const fx = ed?.data?.fx;
    const usd = (usdRates(fx) || []).filter((x) => ["CNY", "JPY", "EUR", "HKD"].includes(x.code));
    if (usd.length) {
      const span = fx?.from && fx?.to ? `${dateMD(fx.from)}–${dateMD(fx.to)}` : "";
      parts.push(mtSec("1 美元可以换", `<ul class="stocks">${usd.map((x) => stockRow(x.name, fmtNum(x.rate, x.rate >= 100 ? 2 : 4), x.chg)).join("")}</ul>`,
        { pill: span ? `<span class="pill num">${esc(span)}</span>` : "" }));
    }
    const ys = yieldEntries(ed).filter(([, val]) => tenor(val, "10Y") != null);
    if (ys.length) {
      parts.push(mtSec("十年期国债", `<ul class="stocks">${ys.map(([k, val]) => { const s = yieldState(k, val); return `<li class="stock"><span class="sk-n">${YZH[k]}</span><span class="sk-p num">${fmtNum(tenor(val, "10Y"), 2)}%</span><span class="ystate ${s.cls}">${s.zh}</span></li>`; }).join("")}</ul>`));
    }
  }
  if (!parts.length) return ""; const target = hasBriefing ? ["sec-briefing", "查看完整复盘"] : ["sec-baro", "查看全球数据"];
  return `${parts.join("")}<button type="button" class="rail-more is-accent" data-jump="${target[0]}"><span>${target[1]}</span>${icon("arrowDown", 16)}</button>`;
}

/* ---------- 脉搏条 ---------- */
// pm 档先上证、两市成交额；am 档先隔夜美股；然后汇率、美债10年期、霍尔木兹海峡、最大地震。
// 股指按 session 标「M/D 盘中 / 收盘」（盘中实时不能写成收盘）；商品、汇率、美债与旧版次也始终标日期 / 北京时间。
const bjMDClock = (iso) => { const day = dateMD(bjDateStr(iso));
  return day ? `${day} ${fmtClock(iso)}`.trim() : "";
}; const asofSub = (iso) => bjMDClock(iso) || dateMD(String(iso || "").slice(0, 10));
const ashIndexSub = (ash, x) => { const d = x?.trade_date || ash?.trade_date;
  const md = d ? dateMD(d) : ""; if (!md) return "";
  if (ash?.session === "intraday") return `${md}${ash?.asof ? ` ${fmtClock(ash.asof)}` : ""} 盘中`;
  return `${md} 收盘`;
};

export function renderPulse(ed, geo) { const d = ed?.data || {};
  const m = d.markets && typeof d.markets === "object" ? d.markets : null; const pm = editionKind(ed) === "pm";
  const today = bjDateStr(ed?.generated); const items = [];
  const add = (label, value, delta, jump, sub = "", kind = "") => items.push({ label, value, delta: num(delta), jump, sub, kind }); const usd = usdRates(d.fx)?.find((x) => x.code === "CNY");
  const us10 = tenor(d.yields?.US, "10Y");

  const ash = ashOf(ed); const sse = ash ? ashIndex(ash.indices, "sse") : null;
  const cn = []; if (sse) cn.push(["上证指数", fmtNum(num(sse.price), 2), sse.change_pct, "baro-ashare", ashIndexSub(ash, sse)]);
  else { const x = m && mk(m.indices, "sse");
    if (x) cn.push(["上证指数", fmtNum(num(x.price), 2), x.change_pct, "baro-markets", mkSub(x, today)]);
  }
  const turn = fmtYi(ash?.turnover_bn, { short: true }); if (turn) cn.push(["两市成交额", turn, null, "baro-ashare"]);

  const us = [];
  if (m) { const tsub = (x) => mkSub(x, today);
    const csub = (x) => tsub(x) || asofSub(m.asof); const rows = [["indices", "spx", "标普500", 0], ["indices", "ndx", "纳指", 0], ["indices", "hsi", "恒生指数", 0], ["commodities", "brent", "原油", 2]];
    for (const [src, key, label, d] of rows) { const x = mk(m[src], key);
      if (x) us.push([key === "spx" ? x.name || label : label, fmtNum(num(x.price), d), x.change_pct, "baro-markets", src === "indices" ? tsub(x) : csub(x)]);
    }
    const goldCny = mk(m.commodities, "gold_cny"), gold = mk(m.commodities, "gold");
    if (goldCny) us.push(["黄金", `${fmtNum(num(goldCny.price))} 元/克`, goldCny.change_pct, "baro-markets", csub(goldCny)]);
    else if (gold) us.push(["黄金", `${fmtNum(num(gold.price), 0)} 美元/盎司`, gold.change_pct, "baro-markets", csub(gold)]);
  }

  const tail = []; if (usd) tail.push(["美元/人民币", fmtNum(usd.rate, 4), usd.chg, "baro-fx", asofSub(d.fx?.asof) || dateMD(usd.date || d.fx?.to || "")]);
  if (us10 != null) tail.push(["美债10年期", `${fmtNum(us10, 2)}%`, null, "baro-yields", dateMD(d.yields?.US?.date || "")]); const hz = (d.chokepoints || []).find((c) => c.name === "Strait of Hormuz");
  if (hz) tail.push(["霍尔木兹海峡", `${fmtNum(hz.week, 1)} 艘/天`, cpPct(hz), "baro-ships", "", "ship"]); const q = [...(d.quakes || [])].sort((a, b) => b.mag - a.mag)[0];
  if (q) tail.push(["最大地震", `${q.mag.toFixed(1)} 级`, null, "baro-quakes", quakePlace(q, geo)]);

  (pm ? [...cn, ...us, ...tail] : [...us, ...tail, ...cn]).forEach((x) => add(...x));

  return items.map((x) => `<button type="button" class="pl" data-jump="${x.jump}"> <span class="pl-k">${esc(x.label)}</span><span class="pl-v num">${esc(x.value)}</span> ${x.kind === "ship" ? shipPct(x.delta) : x.delta != null ? chg(x.delta, Math.abs(x.delta) >= 10 ? 0 : 2) : ""}${x.sub ? `<span class="pl-s">${esc(x.sub)}</span>` : ""} </button>`).join("");
}

/* ---------- 全球数据 Bento ---------- */
function tile(id, title, chip, body, { cls = "", sub = "", tools = "" } = {}) {
  return `<article class="tile ${cls}" id="${id}"> <header class="tile-h"><h3>${title}</h3>${tools}${chip ? `<span class="pill num">${chip}</span>` : ""}${sub ? `<span class="sub">${esc(sub)}</span>` : ""}</header> ${body} </article>`;
}

// 「市场与商品」卡里全球股指的展示顺序：美股三只排前，其他按抓取顺序
const IDX_RANK = ["spx", "ndx", "dji", "sse", "hsi", "n225", "dax"]; const idxRank = (x) => { const i = IDX_RANK.indexOf(String(x?.id || "").toLowerCase()); return i < 0 ? IDX_RANK.length : i; };

function marketsTile(m, today = "", { hasFx = false } = {}) { if (!m || typeof m !== "object") return "";
  const q = (x, unit) => stockRow(x.name || x.id, fmtNum(x.price), x.change_pct, unit || ""); const groups = [];
  if (m.indices?.length) groups.push(["全球股市", [...m.indices].sort((a, b) => idxRank(a) - idxRank(b)).map((x) => q(x, mkSub(x, today)))]);
  const precious = (x) => /gold|xau|silver|xag/i.test(String(x?.id || "")) || /黄金|沪金|白银/i.test(String(x?.name || ""));
  const commodities = (m.commodities || []).filter(Boolean); const metals = commodities.filter(precious), energy = commodities.filter((x) => !precious(x));
  const dxyRow = () => stockRow(m.dxy.name || "美元指数", fmtNum(num(m.dxy.price), 2), m.dxy.change_pct, dxySub(m.dxy));
  const dxyInMarkets = !hasFx && m.dxy && Number.isFinite(num(m.dxy.price));
  if (metals.length) {
    if (energy.length) groups.push(["能源与大宗", energy.map((x) => q(x, cmdSub(x)))]);
    const tail = [...metals.map((x) => q(x, cmdSub(x)))];
    for (const c of m.crypto || []) tail.push(q(c, c.unit));
    if (dxyInMarkets) tail.push(dxyRow());
    if (tail.length) groups.push(["贵金属与加密", tail]);
  } else {
    if (energy.length) groups.push(["能源与金属", energy.map((x) => q(x, cmdSub(x)))]);
    const usd = []; if (dxyInMarkets) usd.push(dxyRow());
    for (const c of m.crypto || []) usd.push(q(c, c.unit)); if (usd.length) groups.push(["美元与加密货币", usd]);
  }
  if (!groups.length) return "";
  const asof = m.asof ? `${fmtDay(m.asof)} ${fmtClock(m.asof)}` : "";
  return tile("baro-markets", "市场与商品", asof, `<div class="mk-groups">${groups.map(([t, rows]) => `<section><h4>${t}</h4><ul class="stocks">${rows.join("")}</ul></section>`).join("")}</div>`, { cls: "t-markets" });
}

// 汇率：默认人民币视角（fx.cny 当日数据；旧版次用 cny_rates / rate 换算兜底）。
// 卡头「人民币 / 美元基准」分段切到国际报价（fx.pairs / 旧版 usdRates），选择记 localStorage("jworld.fx")。
export const FX_KEY = "jworld.fx"; const fxBasis = () => { try { return localStorage.getItem(FX_KEY) === "usd" ? "usd" : "cny"; } catch { return "cny"; } };

function fxTile(fx, markets) { if (!fx || typeof fx !== "object") return "";
  const cny = cnyRows(fx), pair = pairRows(fx); if (!cny && !pair) return "";
  let basis = fxBasis(); let view = basis === "usd" ? pair : cny;
  if (!view) { basis = basis === "usd" ? "cny" : "usd"; view = basis === "usd" ? pair : cny; }
  const both = cny && pair; const dxy = markets?.dxy && Number.isFinite(num(markets.dxy.price)) ? markets.dxy : null; const dsub = dxy ? dxySub(dxy) : "";
  const chip = fx.asof ? `${fmtDay(fx.asof)} ${fmtClock(fx.asof)}` : fx.from && fx.to ? `${dateMD(fx.from)}–${dateMD(fx.to)}` : "";
  const row = (k, v, unit, c) => `<li><span class="cny-k">${k}</span><span class="cny-v num">${v}${unit ? `<small>${esc(unit)}</small>` : ""}</span>${chg(c)}</li>`; const dec = (x) => (Math.abs(x.rate) >= 1000 ? 0 : x.rate >= 100 ? 2 : x.rate >= 10 ? 3 : 4);
  const cnyView = basis === "cny"; const head = cnyView
    ? (view.daily ? "1 个外币值多少元（人民币视角）" : "1 个外币值多少元（一周）")
    : (view.pairs ? "国际惯例报价" : "1 美元可以换"); const foot = cnyView
    ? `涨跌是外币相对人民币${view.daily ? "今天" : "近一周"}的变化：▲ 外币升值，人民币贬值`
    : `涨跌是${view.pairs ? "该报价" : "美元相对该货币"}${view.daily ? "今天" : "近一周"}的变化${view.pairs ? "" : "：▲ 美元变贵，▼ 美元变便宜"}`;
  return tile("baro-fx", "汇率", chip, ` ${dxy ? `<ul class="cny dxy">${row(`美元指数${dsub ? `<small>${esc(dsub)}</small>` : ""}`, fmtNum(num(dxy.price), 2), "", num(dxy.change_pct))}</ul>` : ""} <p class="fx-base">${esc(head)}</p> <ul class="cny">${view.rows.map((x) => row(esc(x.label), fmtNum(x.rate, dec(x)), x.unit, x.chg)).join("")}</ul> <p class="fx-foot">${esc(foot)}</p>`, {
    cls: "t-fx",
    tools: both ? `<span class="seg seg-sm fx-seg" role="group" aria-label="汇率基准"> <button type="button" data-fx="cny" aria-pressed="${cnyView}">人民币</button> <button type="button" data-fx="usd" aria-pressed="${!cnyView}">美元基准</button></span>` : "",
  });
}

function yieldsTile(ed) { const ys = yieldEntries(ed);
  if (!ys.length) return "";
  const cell = (x) => (x == null ? `<td class="num">—</td>` : `<td class="num">${fmtNum(x, 2)}</td>`); const yc = ed?.data?.derived_facts?.us_yield_curve;
  const us = ed?.data?.yields?.US, cn = ed?.data?.yields?.CN; const us2 = tenor(us, "2Y"), us10 = tenor(us, "10Y"), cn10 = tenor(cn, "10Y");
  const s210 = num(yc?.spread_2s10s_bp) ?? (us2 != null && us10 != null ? Math.round((us10 - us2) * 100) : null); const sCnUs = num(yc?.cn_us_10y_bp) ?? (cn10 != null && us10 != null ? Math.round((cn10 - us10) * 100) : null);
  const bp = (v) => `${v > 0 ? "+" : ""}${Math.round(v)}bp`;
  const chip = s210 != null ? `美2–10Y ${bp(s210)}` : "";
  const sub = sCnUs != null ? `中美10Y ${bp(sCnUs)}` : ""; const dayMs = (v) => Date.parse(`${String(v || "").slice(0, 10)}T00:00:00Z`);
  const newest = Math.max(...ys.map(([, val]) => dayMs(val.date)).filter(Number.isFinite)); const lags = ys.map(([k, val]) => [k, Math.round((newest - dayMs(val.date)) / 86400e3)])
    .filter(([, n]) => n >= 2).map(([k, n]) => `${YZH[k]}较最新曲线晚 ${n} 天`);
  return tile("baro-yields", "国债收益率", chip, `<div class="yl-body">${yieldChart(ys)} <table class="ytab"> <thead><tr><th>国家</th><th>2年</th><th>10年</th><th>30年</th><th></th></tr></thead> <tbody>${ys.map(([k, val]) => { const s = yieldState(k, val); return `<tr class="y-${k}"><th><i class="ydot"></i>${YZH[k]}<small class="num">${dateMD(val.date)}</small></th>${cell(tenor(val, "2Y"))}${cell(tenor(val, "10Y"))}${cell(tenor(val, "30Y"))}<td><span class="ystate ${s.cls}">${s.zh}</span></td></tr>`; }).join("")}</tbody> </table></div> <p class="fx-foot">单位 %，圆点是 10 年期；官方收盘收益率曲线（与盘中二级市场报价不同），日期为各国最近工作日${lags.length ? `；${lags.join("、")}` : ""}</p>`, { cls: "t-yields", sub });
}

function shipsTile(ed) { const cps = (ed.data?.chokepoints || []).filter((c) => Number.isFinite(c.week));
  if (!cps.length) return ""; const asof = cps.map((c) => c.asof).filter(Boolean).sort().pop();
  const lag = lagDays({ asof, lag_days: cps.find((c) => Number.isInteger(c.lag_days))?.lag_days }, ed.generated);
  const chip = asof ? `截至 ${dateMD(asof, "zh")}` : ""; const tier = (c) => (CP_CORE.has(c.name) ? 0 : Math.abs(cpPct(c) ?? 0) >= 15 ? 1 : 2);
  const sorted = [...cps].sort((a, b) => tier(a) - tier(b) || Math.abs(cpPct(b) ?? 0) - Math.abs(cpPct(a) ?? 0)); const core = sorted.filter((c) => tier(c) < 2).length;
  // 红涨绿跌：增加红、减少绿
  return tile("baro-ships", "海上咽喉", chip, `<div class="cps-h"><span>通道</span><span class="cph-s">近6周</span><span class="num">近7日均</span><span>vs 前4周</span></div><ul class="cps">${sorted.map((c) => { const p = cpPct(c); const t = shipTier(p); const sp = (c.spark || []).slice(-42); return `<li class="${tier(c) >= 2 ? "extra" : ""}" data-tier="${tier(c)}"><button type="button" class="cprow" data-cp="${esc(c.name)}">
      <span class="cp-n">${esc(cpName(c))}</span>
      <svg class="spark ${t}" viewBox="0 0 96 24" preserveAspectRatio="none" aria-hidden="true"><path d="${sparkPath(sp, 96, 24)}"/></svg>
      <span class="cp-v num">${fmtNum(c.week, 1)}<small>艘/天</small></span>
      ${shipPct(p)}
    </button></li>`; }).join("")}</ul>${sorted.length > core ? `<button type="button" class="btn-tint more-btn" data-expand>展开全部 ${sorted.length} 条通道</button>` : ""}`, { cls: "t-ships", sub: lag ? `数据滞后 ${lag} 天 · IMF 卫星统计例行滞后 7–10 天` : "" });
}

function quakesTile(ed, geo) {
  // 视觉顺序按严重程度：橙 / 红色预警 → 5.5 级以上强震 → 有地名的绿色关注 → 其余地震（多了折叠）。
  // 没有国家 / 海域、只有机器编号的绿色关注项直接不显示
  const qs = [...(ed.data?.quakes || [])].map((q, i) => ({ q, i })).filter(({ q }) => Number.isFinite(q?.mag)).sort((a, b) => b.q.mag - a.q.mag); const ds = (ed.data?.disasters || []).map((d, i) => ({ d, i, z: disasterZh(d, geo) }))
    .filter(({ z }) => z.rank >= 2 || z.placed)
    .sort((a, b) => b.z.rank - a.z.rank); if (!qs.length && !ds.length) return "";
  const alerts = ds.filter(({ z }) => z.rank >= 2), watch = ds.filter(({ z }) => z.rank < 2); const strong = qs.filter(({ q }) => q.mag >= 5.5), minor = qs.filter(({ q }) => q.mag < 5.5);
  const showMinor = minor.length - 4 >= 3 ? 4 : minor.length;
  const chip = qs.length ? `最强 ${qs[0].q.mag.toFixed(1)} 级` : "";
  const sub = alerts.length ? `${alerts.length} 项高危预警` : qs.length ? `共 ${qs.length} 次地震` : "";
  const dzList = (rows) => rows.length ? `<ul class="dzs">${rows.map(({ d, i, z }) => `<li><button type="button" class="dzrow" data-dz="${i}">
      <span class="lvtag lv-${esc(String(d.level || "green").toLowerCase())}">${esc(z.level || "预警")}</span>
      <span class="dz-n">${esc(z.name)}</span><span class="dz-t">${esc(z.type)}</span></button></li>`).join("")}</ul>` : "";
  const qkList = (rows, show = rows.length) => rows.length ? `<ul class="qks">${rows.map(({ q, i }, n) => `<li class="${n >= show ? "extra" : ""}"><button type="button" class="qkrow${q.mag >= 5.5 ? " strong" : ""}" data-qk="${i}">
      <span class="qk-m num">${q.mag.toFixed(1)}</span>
      <span class="qk-p">${esc(quakePlace(q, geo))}</span>
      <span class="qk-t num">${fmtDay(q.time)} ${fmtClock(q.time)}</span></button></li>`).join("")}</ul>` : "";
  return tile("baro-quakes", "地震与灾害", chip, ` ${dzList(alerts)}${qkList(strong)}${dzList(watch)}${qkList(minor, showMinor)} ${minor.length - showMinor >= 3 ? `<button type="button" class="btn-tint more-btn" data-expand>展开全部 ${qs.length} 次地震</button>` : ""}`, { cls: "t-quakes", sub });
}

// 海上咽喉与同排的卡同一高度：先只留 6 条量出整行高度，空位按「主干道 → 异常 → 其余」顺序补满；
// 卡片独占一行（窄屏）时没有空白可补，保持默认（主干道 + 偏离 ≥15% 的通道）。展开全部后不再调整
export function fitShips() { const t = document.getElementById("baro-ships");
  if (!t || t.classList.contains("open") || !t.offsetWidth) return; const rows = [...t.querySelectorAll(".cps > li")];
  const btn = t.querySelector("[data-expand]"); const show = (n) => { rows.forEach((li, i) => li.classList.toggle("extra", i >= n)); if (btn) btn.hidden = n >= rows.length; };
  if (t.offsetWidth > t.parentElement.clientWidth * 0.9) { show(rows.filter((li) => li.dataset.tier !== "2").length); return; }
  const core = Math.min(6, rows.length); show(core);
  const last = (btn && !btn.hidden ? btn : t.querySelector(".cps")).getBoundingClientRect().bottom; const free = t.getBoundingClientRect().bottom - parseFloat(getComputedStyle(t).paddingBottom) - last;
  const rowH = rows[0]?.getBoundingClientRect().height || 40; show(Math.min(rows.length, core + Math.max(0, Math.floor(free / rowH))));
}

// 全球数据区宽度变了（窗口缩放、手机切到「数据」页）或字体到位后，重排海上咽喉条数
export function watchShipsFit(el) { let w = -1;
  new ResizeObserver(([e]) => { const nw = Math.round(e.contentRect.width); if (nw !== w) { w = nw; requestAnimationFrame(fitShips); } }).observe(el); document.fonts?.ready.then(() => fitShips());
}

export function renderBarometer(ed, geo) { const d = ed?.data || {};
  const fxHtml = fxTile(d.fx, d.markets);
  const hasFxDxy = Boolean(fxHtml && d.markets?.dxy && Number.isFinite(num(d.markets.dxy.price)));
  return [
    marketsTile(d.markets, bjDateStr(ed?.generated), { hasFx: hasFxDxy }),
    fxHtml,
    shipsTile(ed),
    yieldsTile(ed),
    quakesTile(ed, geo),
  ].filter(Boolean).join("");
}
