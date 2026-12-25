// 市场：行情条、A 股（叠加实时快轨）、美股、全球股市与大宗、汇率。实时数据只在最新版次传入。

import { esc, fmt, chg, pct, dir, yi, num, bjDateTime } from "./util.js";
import { spark } from "./charts.js";

const SESSION = { open: "盘中", lunch: "午间休市", pre: "盘前", closed: "已收盘", close: "收盘", prev_close: "上一交易日收盘", intraday: "盘中" };
const NT = [["off", "没看到"], ["maybe", "有点动静"], ["likely", "像在上班"], ["on", "上班了"]];
const LIVE_MAX_AGE = 20 * 60e3;

const freshLive = (live, now) => live && now - Date.parse(live.asof || "") < 36 * 3600e3;
const isLiveSession = (sess) => sess === "open" || sess === "lunch" || sess === "pre";

// 实时 A 股可用：快轨的交易日不早于版次复盘的交易日
export function cnLive(ed, live, now = Date.now()) {
  const cn = freshLive(live, now) ? live.cn : null;
  if (!cn?.indices?.length) return null;
  const td = ed?.data?.ashare?.trade_date || "";
  return !td || (cn.trade_date || "") >= td ? cn : null;
}
export const usLive = (live, now = Date.now()) => (freshLive(live, now) && live.us?.indices?.length ? live.us : null);
export const marketIsLive = (live, now = Date.now()) =>
  !!live && now - Date.parse(live.asof || "") < LIVE_MAX_AGE && ["cn", "us"].some((k) => isLiveSession(live[k]?.session));

function tickItem(name, price, change, digits) {
  return `<li><span class="tk-n">${esc(name)}</span><span class="tk-p num">${fmt(price, digits)}</span>${chg(change)}</li>`;
}

export function tickerHTML(ed, live, now = Date.now()) {
  const m = ed?.data?.markets || {};
  const out = [];
  const cn = cnLive(ed, live, now), us = usLive(live, now);
  const pick = (arr, ids) => ids.map((id) => (arr || []).find((x) => x.id === id)).filter(Boolean);
  const cnIdx = cn ? pick(cn.indices, ["sse", "chinext", "star50"]) : pick(ed?.data?.ashare?.indices, ["sse", "chinext"]);
  for (const i of cnIdx) out.push(tickItem(i.name, i.price, i.change_pct, 2));
  const hsi = pick(m.indices, ["hsi", "n225"]);
  for (const i of hsi) out.push(tickItem(i.name, i.price, i.change_pct, 2));
  const usIdx = us ? us.indices : pick(m.indices, ["spx", "ndx", "dji"]);
  for (const i of usIdx) out.push(tickItem(i.name, i.price, i.change_pct, 2));
  for (const c of pick(m.commodities, ["brent", "gold", "gold_cny", "copper"])) out.push(tickItem(c.name, c.price, c.change_pct, 2));
  for (const c of m.crypto || []) out.push(tickItem(c.name, c.price, c.change_pct, 0));
  if (m.dxy) out.push(tickItem(m.dxy.name, m.dxy.price, m.dxy.change_pct, 2));
  const cny = (ed?.data?.fx?.usd || []).find((x) => x.code === "CNY");
  if (cny) out.push(tickItem("美元/人民币", cny.rate, cny.change_pct, 4));
  return out.join("");
}

function idxTile(i, { span = null } = {}) {
  return `<div class="ix ${dir(i.change_pct)}">
    <div class="ix-h"><span>${esc(i.name)}</span>${chg(i.change_pct)}</div>
    <div class="ix-p num">${fmt(i.price, 2)}</div>
    ${i.spark ? spark(i.spark, { w: 160, h: 34, baseline: i.prev_close, span }) : ""}
  </div>`;
}

export function ashareHTML(ed, live, now = Date.now()) {
  const a = ed?.data?.ashare;
  if (!a) return "";
  const cn = cnLive(ed, live, now);
  const nt = cn && live.nt && live.nt.date === cn.trade_date ? live.nt : null;
  const indices = cn ? cn.indices : a.indices || [];
  const sess = cn ? `${SESSION[cn.session] || ""} · ${cn.quote_time_bj?.slice(5) || ""}` : `${a.trade_date} ${SESSION[a.session] || "收盘"}`;
  const turnover = cn ? cn.turnover_bn : a.turnover_bn;
  const prevT = cn ? nt?.prev_mkt : a.prev_turnover_bn;
  const deltaT = cn ? (num(turnover) != null && num(prevT) != null ? turnover - prevT : null) : a.turnover_delta_bn;
  const ntSrc = nt || a.national_team;
  const lvl = ntSrc?.level || "none";
  const b = a.breadth;
  return `<div class="pane-h"><h3>A 股</h3><span class="sess${cn && isLiveSession(cn.session) ? " live" : ""}">${esc(sess)}</span></div>
    <div class="ix-row">${indices.map((i) => idxTile(i, { span: cn?.span })).join("")}</div>
    <div class="a-stats">
      <div class="a-to"><span class="lbl">两市成交${cn && isLiveSession(cn.session) ? "（盘中累计）" : ""}</span><b class="num">${yi(turnover)}</b>${num(deltaT) != null && !(cn && isLiveSession(cn.session)) ? `<span class="${deltaT >= 0 ? "up" : "down"}">较前日${deltaT >= 0 ? "放量" : "缩量"} ${yi(Math.abs(deltaT))}</span>` : num(prevT) != null ? `<span class="muted">前日全天 ${yi(prevT)}</span>` : ""}</div>
      <div class="a-nt"><span class="lbl">国家队信号</span>
        <div class="nt-g" role="img" aria-label="国家队信号：${esc(ntSrc?.title || "暂无")}">${NT.map(([k, t]) => `<i class="${k === lvl ? "on" : ""}" title="${t}"></i>`).join("")}</div>
        <b>${esc(ntSrc?.title || "等开盘")}</b>${num(ntSrc?.p) != null ? `<span class="muted num">概率 ${(ntSrc.p * 100).toFixed(0)}%</span>` : ""}
      </div>
    </div>
    ${b ? `<div class="breadth"><div class="lbl">${esc(a.trade_date)} 涨跌家数 <span class="muted">涨停 ${b.limit_up} · 跌停 ${b.limit_down}</span></div>
      <div class="br-bar"><i class="up" style="flex:${b.up}"></i><i class="flat" style="flex:${b.flat || 0}"></i><i class="down" style="flex:${b.down}"></i></div>
      <div class="br-n"><span class="up">涨 ${b.up}</span>${b.flat ? `<span class="muted">平 ${b.flat}</span>` : ""}<span class="down">跌 ${b.down}</span></div></div>` : ""}
`;
}

export function ashareSectorsHTML(ed) {
  const a = ed?.data?.ashare;
  if (!a || !(a.leaders?.length || a.policy_highlights?.length)) return "";
  const sectors = (arr, cls) => (arr || []).slice(0, 5).map((x) => `<li class="${cls}"><span>${esc(x.name)}</span>${chg(x.change_pct)}</li>`).join("");
  return `<div class="pane-h"><h3>A 股复盘</h3><span class="sess">${esc(a.trade_date || "")} 收盘</span></div>
    <div class="sectors"><div><h4>领涨行业</h4><ul>${sectors(a.leaders, "up")}</ul></div><div><h4>领跌行业</h4><ul>${sectors(a.laggards, "down")}</ul></div></div>
    ${(a.policy_highlights || []).length ? `<div class="policy"><h4>政策要点</h4><ul>${a.policy_highlights.map((p) => `<li><b>${esc(p.title)}</b><span>${esc(p.impact)}</span></li>`).join("")}</ul></div>` : ""}`;
}

export function usHTML(ed, live, now = Date.now()) {
  const us = usLive(live, now);
  const idx = us ? us.indices : (ed?.data?.markets?.indices || []).filter((i) => i.iso === "USA");
  if (!idx.length) return "";
  const sess = us ? `${SESSION[us.session] || ""} · 北京时间 ${us.quote_time_bj?.slice(5) || ""}` : `北京时间 ${idx[0].bj_time?.slice(5) || ""} ${SESSION[idx[0].session] || ""}`;
  return `<div class="pane-h"><h3>美股</h3><span class="sess${us && isLiveSession(us.session) ? " live" : ""}">${esc(sess)}</span></div>
    <div class="ix-row ix-3">${idx.map((i) => idxTile(i, { span: us?.span })).join("")}</div>`;
}

const assetRow = (name, price, c, digits, unit = "") => `<li><span class="g-n">${esc(name)}</span><span class="num">${fmt(price, digits)}${unit ? `<small>${esc(unit)}</small>` : ""}</span>${chg(c)}</li>`;

export function worldHTML(ed) {
  const m = ed?.data?.markets;
  const world = (m?.world || []).filter((w) => w.iso !== "CHN" && w.iso !== "USA");
  if (!world.length) return "";
  return `<div class="pane-h"><h3>全球股市</h3><span class="sess">${m.asof ? `${bjDateTime(m.asof)} 快照 · 地球「股市」图层同源` : ""}</span></div>
    <ul class="g-list g-world">${world.map((w) => assetRow(w.name, w.price, w.change_pct, 2)).join("")}</ul>`;
}

export function commoditiesHTML(ed) {
  const m = ed?.data?.markets;
  if (!m?.commodities?.length && !m?.crypto?.length) return "";
  return `<div class="pane-h"><h3>大宗商品与加密</h3><span class="sess">收盘价 / 结算价</span></div>
    <ul class="g-list">${(m.commodities || []).map((c) => assetRow(c.name, c.price, c.change_pct, 2, c.unit)).join("")}
      ${(m.crypto || []).map((c) => assetRow(c.name, c.price, c.change_pct, 0, c.unit)).join("")}
      ${m.dxy ? assetRow(m.dxy.name, m.dxy.price, m.dxy.change_pct, 2) : ""}</ul>`;
}

export function fxHTML(ed) {
  const fx = ed?.data?.fx;
  if (!fx) return "";
  const usd = fx.usd || [];
  const cny = fx.cny || [];
  return `<div class="pane-h"><h3>汇率</h3><span class="sess">${esc(usd[0]?.date || fx.to || "")}</span></div>
    <div class="fx-cols">
      <div><h4>1 单位外币合人民币</h4><ul class="g-list">${cny.map((c) => `<li><span class="g-n">${c.per > 1 ? c.per : ""}${esc(c.name)}</span><span class="num">${fmt(c.rate, 4)}</span>${chg(c.change_pct)}</li>`).join("")}</ul></div>
      <div><h4>1 美元合</h4><ul class="g-list">${usd.map((c) => `<li><span class="g-n">${esc(c.name)}</span><span class="num">${fmt(c.rate, c.rate > 100 ? 2 : 4)}</span>${chg(c.change_pct)}</li>`).join("")}</ul></div>
    </div>`;
}

// 地球「股市」图层：国家填色 + 提示
export function worldFills(ed) {
  const fills = new Map();
  const byIso = new Map();
  for (const w of ed?.data?.markets?.world || []) {
    if (num(w.change_pct) == null) continue;
    fills.set(w.iso, w.change_pct);
    byIso.set(w.iso, w);
  }
  return { fills, byIso };
}

export const worldTip = (w, zh) =>
  w ? `<b>${esc(zh || w.iso)} · ${esc(w.name)}</b><span class="num">${fmt(w.price, 2)}</span> <span class="chg ${dir(w.change_pct)}">${pct(w.change_pct)}</span><small>${SESSION[w.session] || ""} ${esc(w.bj_time?.slice(5) || "")}</small>` : "";
