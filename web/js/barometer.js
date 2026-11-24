// 全球脉搏条（总述下方一行）和「全球数据」：市场、汇率、国债、海上咽喉、地震与灾害。
// 每块数据缺失就整块不出；新字段（markets / cny_rates / lag_days / name_zh…）有就用，没有就前端推算。
import {
  esc, fmtNum, chg, chgCls, sparkPath, cnyRates, lagDays, dateMD, CUR_ZH,
  cpName, cpPct, CP_CORE, quakePlace, disasterZh, fmtClock, fmtDay,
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
  const pad = 6;
  const X = (t) => pad + (Math.log(t + 1) / Math.log(31)) * (w - pad * 2);
  const Y = (v) => h - pad - ((v - lo) / (hi - lo || 1)) * (h - pad * 2);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${X(p[1]).toFixed(1)},${Y(p[2]).toFixed(1)}`).join("");
  const dots = pts.filter((p) => ["2Y", "10Y", "30Y"].includes(p[0]))
    .map((p) => `<circle cx="${X(p[1]).toFixed(1)}" cy="${Y(p[2]).toFixed(1)}" r="2.4"/>`).join("");
  return `<svg class="curve ${cls}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><path d="${d}"/>${dots}</svg>`;
}

const yieldEntries = (ed) => Object.entries(ed?.data?.yields || {}).filter(([k, v]) => YZH[k] && v?.curve?.length);

// 地图「汇债」模式里的三张小卡
export function yieldMini(ed) {
  return yieldEntries(ed).map(([k, v]) => {
    const s = yieldState(k, v);
    return `<div class="ymini float"><div class="ym-h"><b>${YZH[k]}国债</b><span class="ystate ${s.cls}">${s.zh}</span></div>
      ${curveSvg(v.curve, 120, 38, s.cls)}
      <div class="ym-v mono">10年期 ${fmtNum(tenor(v, "10Y"), 2)}%</div></div>`;
  }).join("");
}

/* ---------- 脉搏条 ---------- */
function findMk(list, ids, re) {
  return (list || []).find((x) => ids.includes(String(x.id).toLowerCase()) || re.test(String(x.name || "")));
}

export function renderPulse(ed, geo) {
  const d = ed?.data || {};
  const m = d.markets;
  const items = [];
  const add = (label, value, delta, jump) => items.push({ label, value, delta, jump });
  const cny = cnyRates(d.fx);
  const usd = cny?.find((x) => x.k === "USD");
  const us10 = tenor(d.yields?.US, "10Y");
  if (m && typeof m === "object") {
    const brent = findMk(m.commodities, ["brent"], /布伦特/);
    const gold = findMk(m.commodities, ["gold", "xau"], /黄金/);
    const spx = findMk(m.indices, ["spx", "sp500", "gspc"], /标普/);
    const cn = findMk(m.indices, ["sse", "shcomp", "000001", "ssec"], /上证/) || findMk(m.indices, ["hsi"], /恒生/);
    if (brent) add("原油", fmtNum(brent.price, 2), brent.change_pct, "baro-markets");
    if (gold) add("黄金", fmtNum(gold.price, 0), gold.change_pct, "baro-markets");
    if (spx) add(spx.name || "标普500", fmtNum(spx.price, 0), spx.change_pct, "baro-markets");
    if (cn) add(cn.name || "上证", fmtNum(cn.price, 0), cn.change_pct, "baro-markets");
    if (usd) add("美元/人民币", fmtNum(usd.v, 4), usd.chg, "baro-fx");
    if (us10 != null) add("美债10年期", `${fmtNum(us10, 2)}%`, null, "baro-yields");
  } else {
    if (usd) add("美元/人民币", fmtNum(usd.v, 4), usd.chg, "baro-fx");
    if (us10 != null) add("美债10年期", `${fmtNum(us10, 2)}%`, null, "baro-yields");
    const hz = (d.chokepoints || []).find((c) => c.name === "Strait of Hormuz");
    if (hz) add("霍尔木兹海峡", `${fmtNum(hz.week, 1)} 艘/天`, cpPct(hz), "baro-ships");
    const q = [...(d.quakes || [])].sort((a, b) => b.mag - a.mag)[0];
    if (q) { add("最大地震", `${q.mag.toFixed(1)} 级`, null, "baro-quakes"); items[items.length - 1].sub = quakePlace(q, geo); }
  }
  return items.map((x) => `<button type="button" class="pl" data-jump="${x.jump}">
    <span class="pl-k">${esc(x.label)}</span><span class="pl-v mono">${esc(x.value)}</span>
    ${x.delta != null ? chg(x.delta, Math.abs(x.delta) >= 10 ? 0 : 2) : x.sub ? `<span class="pl-s">${esc(x.sub)}</span>` : ""}
  </button>`).join("");
}

/* ---------- 全球数据 ---------- */
function card(id, title, chip, body, { wide = false, note = "", sub = "" } = {}) {
  return `<article class="bcard${wide ? " wide" : ""}" id="${id}">
    <header class="bc-h"><h3>${title}</h3>${chip ? `<span class="pill mono">${chip}</span>` : ""}${sub ? `<span class="sub">${esc(sub)}</span>` : ""}</header>
    ${note ? `<p class="bc-note">${esc(note)}</p>` : ""}
    ${body}
  </article>`;
}

function marketsCard(m, note) {
  if (!m || typeof m !== "object") return "";
  const q = (x, unit) => `<li class="quote"><span class="q-n">${esc(x.name || x.id)}</span>
    <span class="q-p mono">${fmtNum(x.price)}${unit ? `<small>${esc(unit)}</small>` : ""}</span>${chg(x.change_pct)}</li>`;
  const groups = [];
  if (m.commodities?.length) groups.push(["能源与金属", m.commodities.map((x) => q(x, x.unit))]);
  if (m.indices?.length) groups.push(["全球股市", m.indices.map((x) => q(x))]);
  const usd = [];
  if (m.dxy && Number.isFinite(m.dxy.price)) usd.push(q({ name: m.dxy.name || "美元指数", ...m.dxy }));
  for (const c of m.crypto || []) usd.push(q(c, c.unit));
  if (usd.length) groups.push(["美元与加密货币", usd]);
  if (!groups.length) return "";
  const asof = m.asof ? `${fmtDay(m.asof)} ${fmtClock(m.asof)}` : "";
  return card("baro-markets", "市场与商品", asof, `<div class="mk-groups">${groups.map(([t, rows]) =>
    `<section><h4>${t}</h4><ul class="quotes">${rows.join("")}</ul></section>`).join("")}</div>`, { wide: true, note });
}

function fxCard(fx, note) {
  if (!fx) return "";
  const cny = cnyRates(fx);
  const rows = Object.entries(fx.change || {}).filter(([c, v]) => CUR_ZH[c] && Number.isFinite(v))
    .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
  if (!cny && !rows.length) return "";
  const max = Math.max(...rows.map(([, v]) => Math.abs(v)), 0.5);
  const bars = rows.map(([c, v], i) => {
    const w = Math.max((Math.abs(v) / max) * 50, 0.6);
    return `<li class="fxb${i >= 10 ? " extra" : ""}${c === "CNY" ? " cny" : ""}"><span class="fx-n">${CUR_ZH[c]}</span>
      <span class="track"><i class="${chgCls(v)}" style="${v >= 0 ? "left:50%" : `left:${(50 - w).toFixed(1)}%`};width:${w.toFixed(1)}%"></i></span>
      ${chg(v)}</li>`;
  }).join("");
  const range = fx.from && fx.to ? `${dateMD(fx.from)}–${dateMD(fx.to)}` : "";
  return card("baro-fx", "汇率", range, `
    ${cny ? `<ul class="cny">${cny.map((x) => `<li><span class="cny-k">${x.k === "JPY100" ? "100 日元" : `1 ${esc(x.name)}`}</span>
      <span class="cny-v mono">${fmtNum(x.v, 4)}<small>元</small></span>${x.chg != null ? chg(x.chg) : ""}</li>`).join("")}</ul>` : ""}
    ${rows.length ? `<div class="fx-axis" aria-hidden="true"><span><em>▼ 对美元贬值</em><em>对美元升值 ▲</em></span></div><ul class="fxbars">${bars}</ul>
      ${rows.length > 10 ? `<button type="button" class="more-btn btn" data-expand>展开全部 ${rows.length} 种货币</button>` : ""}` : ""}`, { note });
}

function yieldsCard(ed, note) {
  const ys = yieldEntries(ed);
  if (!ys.length) return "";
  return card("baro-yields", "国债收益率", "", `<div class="ycards">${ys.map(([k, v]) => {
    const s = yieldState(k, v);
    return `<div class="ycard"><div class="yc-h"><b>${YZH[k]}国债</b><span class="ystate ${s.cls}">${s.zh}</span><span class="mono yc-d">${dateMD(v.date)}</span></div>
      ${curveSvg(v.curve, 220, 64, s.cls)}
      <div class="yc-v mono">${["2Y", "10Y", "30Y"].map((t) => {
        const val = tenor(v, t);
        return val == null ? "" : `<span><small>${t.replace("Y", "年")}</small>${fmtNum(val, 2)}</span>`;
      }).join("")}</div></div>`;
  }).join("")}</div>`, { note });
}

function shipsCard(ed, note) {
  const cps = (ed.data?.chokepoints || []).filter((c) => Number.isFinite(c.week));
  if (!cps.length) return "";
  const asof = cps.map((c) => c.asof).filter(Boolean).sort().pop();
  const lag = lagDays({ asof, lag_days: cps.find((c) => Number.isInteger(c.lag_days))?.lag_days }, ed.generated);
  const chip = asof ? `截至 ${dateMD(asof, "zh")}` : "";
  const tier = (c) => (CP_CORE.has(c.name) ? 0 : Math.abs(cpPct(c) ?? 0) >= 15 ? 1 : 2);
  const sorted = [...cps].sort((a, b) => tier(a) - tier(b) || Math.abs(cpPct(b) ?? 0) - Math.abs(cpPct(a) ?? 0));
  const core = sorted.filter((c) => tier(c) < 2).length;
  return card("baro-ships", "海上咽喉", chip, `<ul class="cps">${sorted.map((c) => {
    const p = cpPct(c);
    const sp = (c.spark || []).slice(-42);
    return `<li class="${tier(c) >= 2 ? "extra" : ""}"><button type="button" class="cprow" data-cp="${esc(c.name)}">
      <span class="cp-n">${esc(cpName(c))}</span>
      <span class="cp-v mono">${fmtNum(c.week, 1)}<small>艘/天</small></span>
      ${chg(p, 0)}
      <svg class="spark ${chgCls(p ?? 0)}" viewBox="0 0 96 24" preserveAspectRatio="none" aria-hidden="true"><path d="${sparkPath(sp, 96, 24)}"/></svg>
    </button></li>`;
  }).join("")}</ul>${sorted.length > core ? `<button type="button" class="more-btn btn" data-expand>展开全部 ${sorted.length} 条通道</button>` : ""}`, { note, sub: lag ? `数据滞后 ${lag} 天` : "" });
}

function quakesCard(ed, geo, note) {
  const qs = [...(ed.data?.quakes || [])].map((q, i) => ({ q, i })).sort((a, b) => b.q.mag - a.q.mag);
  const ds = (ed.data?.disasters || []).map((d, i) => ({ d, i, z: disasterZh(d, geo) })).sort((a, b) => b.z.rank - a.z.rank);
  if (!qs.length && !ds.length) return "";
  return card("baro-quakes", "地震与灾害", "", `
    ${ds.length ? `<ul class="dzs">${ds.map(({ d, i, z }) => `<li><button type="button" class="dzrow" data-dz="${i}">
      <span class="lvtag lv-${esc(String(d.level || "green").toLowerCase())}">${esc(z.level || "预警")}</span>
      <span class="dz-n">${esc(z.name)}</span><span class="dz-t">${esc(z.type)}</span></button></li>`).join("")}</ul>` : ""}
    ${qs.length ? `<ul class="qks">${qs.map(({ q, i }, n) => `<li class="${n >= 8 ? "extra" : ""}"><button type="button" class="qkrow${q.mag >= 5.5 ? " strong" : ""}" data-qk="${i}">
      <span class="qk-m mono">${q.mag.toFixed(1)}</span>
      <span class="qk-p">${esc(quakePlace(q, geo))}</span>
      <span class="qk-t mono">${fmtDay(q.time)} ${fmtClock(q.time)}</span></button></li>`).join("")}</ul>
      ${qs.length > 8 ? `<button type="button" class="more-btn btn" data-expand>展开全部 ${qs.length} 次地震</button>` : ""}` : ""}`, { note });
}

export function renderBarometer(ed, geo) {
  const n = ed?.data_notes || {};
  const d = ed?.data || {};
  return [
    marketsCard(d.markets, n.markets),
    fxCard(d.fx, n.fx),
    shipsCard(ed, n.chokepoints),
    yieldsCard(ed, n.yields),
    quakesCard(ed, geo, n.quakes),
  ].filter(Boolean).join("");
}
