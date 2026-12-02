// 美联储利率预期与 FOMC：版次数据的纯函数渲染，不碰 DOM，Node 可直接导入测试。
import { esc, fmtNum, num, dateMD, fmtClock, icon } from "./util.js";
import { hawkDoveHtml } from "./hawkdove.js";

const SURPRISE_ZH = { hawkish: "高于预期（偏鹰）", dovish: "低于预期（偏鸽）", inline: "符合预期" };
const fixed = (v, d = 2) => Number.isFinite(num(v)) ? num(v).toFixed(d) : "";
const pct = (v, d = 1) => Number.isFinite(num(v)) ? `${num(v).toFixed(d)}%` : "—";
const rangeText = (low, high) => Number.isFinite(num(low)) && Number.isFinite(num(high)) ? `${fixed(low)}%–${fixed(high)}%` : "";
const hmOf = (s) => /^\d{4}-\d{2}-\d{2}\s+(\d{2}:\d{2})/.exec(String(s || ""))?.[1] || "";
const mdTime = (s) => [dateMD(s, "zh"), hmOf(s)].filter(Boolean).join(" ");
const mdOnly = (s) => dateMD(s, "zh");
const shortDate = (s) => dateMD(s) || "";
const sourceLabel = (fed) => fed?.source_label || "Polymarket";

function untilText(releaseAt, nowMs) {
  const t = Date.parse(releaseAt || "");
  if (!Number.isFinite(t)) return "";
  const diff = t - (Number.isFinite(nowMs) ? nowMs : Date.now());
  if (diff <= 0) return "已公布";
  if (diff < 24 * 3600e3) return `${Math.max(1, Math.ceil(diff / 3600e3))} 小时后`;
  const days = Math.ceil(diff / (24 * 3600e3));
  return days === 1 ? "明天" : `${days} 天后`;
}

function upperRate(value) {
  const text = String(value ?? "");
  const hits = [...text.matchAll(/(\d+(?:\.\d+)?)\s*%/g)].map((m) => Number(m[1]));
  return hits.length ? hits[hits.length - 1] : num(text.replace(/%/g, ""));
}

// 快轨刚公布利率决议时，与版次里的会前主流预期做确定性对比；非最新版次 / 时间未越过 fed.asof 一律不出。
export function liveFedOverlay(fed, cal, live = {}) {
  if (!live?.latest || !fed?.asof || !fed?.next_meeting) return null;
  const asofMs = Date.parse(fed.asof);
  if (!Number.isFinite(asofMs)) return null;
  const rows = (Array.isArray(cal?.economic) ? cal.economic : []).filter((row) => {
    const t = Date.parse(row?.release_at || "");
    return row?.status === "released" && Number.isFinite(t) && t > asofMs
      && /美联储.*利率决定|联邦基金.*目标利率|Federal Funds Rate/i.test(`${row?.title || ""} ${row?.title_en || ""}`);
  }).sort((a, b) => Date.parse(b.release_at) - Date.parse(a.release_at));
  const row = rows[0];
  if (!row) return null;
  const actual = upperRate(row.actual);
  let expected = num(fed.next_meeting?.consensus?.target_high);
  if (expected == null) expected = upperRate(row.forecast);
  if (actual == null || expected == null) return null;
  const diff = actual - expected;
  const surprise = Math.abs(diff) < 1e-9 ? "inline" : diff > 0 ? "hawkish" : "dovish";
  return { actual, expected, surprise, surprise_zh: SURPRISE_ZH[surprise], time_bj: row.time_bj || "", release_at: row.release_at };
}

function targetPhrase(cons) {
  const low = num(cons?.target_low), high = num(cons?.target_high), bp = num(cons?.bp);
  if (low == null || high == null || bp == null) return "";
  if (bp === 50) return `利率升至 ${fixed(low)}% 以上`;
  if (bp === -50) return `利率降至 ${fixed(high)}% 以下`;
  const range = rangeText(low, high);
  if (bp === 0) return `利率维持 ${range}`;
  return `利率${bp > 0 ? "升至" : "降至"} ${range}`;
}

function deltaText(v) {
  const n = num(v);
  if (n == null || n === 0) return "";
  return `较昨日 ${n > 0 ? "+" : ""}${n.toFixed(1)}pp`;
}

function scenarioCell(title, sc) {
  if (!sc || typeof sc !== "object") return "";
  const prob = num(sc.prob);
  const meaningful = sc.label && prob != null && prob >= 0.5;
  const head = meaningful
    ? `<b>${esc(sc.label)}</b><em class="num">${pct(prob)}</em>`
    : `<b>概率极低</b><em class="num">&lt;0.5%</em>`;
  const note = sc.target_note && sc.label ? `<small>${esc(sc.target_note)}</small>` : "";
  return `<div class="fed-sc"><span class="fs-k">${esc(title)}</span><div class="fs-v">${head}</div>${note}</div>`;
}

// 各档 <0.5% 的尾部不单列，但合并成一行保留：分布要能加总，偏鸽/偏鹰情景也要能在条形里对上
function tailRow(tail) {
  const sum = tail.reduce((t, row) => t + Math.max(0, num(row.prob) ?? 0), 0);
  if (sum < 0.05) return null;
  const bps = tail.map((row) => num(row.bp));
  const label = tail.length === 1 ? tail[0].label || tail[0].key
    : bps.every((bp) => bp != null && bp < 0) ? "降息（各档合计）"
      : bps.every((bp) => bp != null && bp > 0) ? "加息（其余合计）" : "其余（合计）";
  return { key: "_tail", label, prob: Math.round(sum * 10) / 10 };
}

function barsHtml(outcomes, consensusKey) {
  const all = (Array.isArray(outcomes) ? outcomes : []).filter(Boolean);
  const alts = all.filter((row) => row.key !== consensusKey);
  const keep = (row) => (num(row.prob) ?? 0) >= 0.5;
  const tail = tailRow(alts.filter((row) => !keep(row)));
  const rows = alts.filter(keep).concat(tail ? [tail] : [])
    .sort((a, b) => (num(b.prob) ?? 0) - (num(a.prob) ?? 0));
  if (!rows.length) return "";
  return `<div class="fed-alts"><div class="fed-alt-h">其余情景分布（与主流预期合计 100%）</div><ul class="fed-bars">${rows.map((row) => { const prob = Math.max(0, num(row.prob) ?? 0); const width = Math.min(100, prob > 0 ? Math.max(prob, 2) : 0); return `<li><span class="fb-l">${esc(row.label || row.key)}</span>
      <span class="fb-track"><i style="width:${width.toFixed(1)}%"></i></span>
      <span class="fb-p num">${pct(prob)}</span></li>`; }).join("")}</ul></div>`;
}

// 后续会议：跳过已在主区展示的下次会议，每场一行精简展示，不堆砌次级数字
function followPathHtml(meetings, nextId) {
  const all = (Array.isArray(meetings) ? meetings : []).filter((x) => x && x.consensus_label);
  const rest = all.filter((m, idx) => (nextId ? m.id !== nextId : idx > 0)).slice(0, 3);
  if (!rest.length) return "";
  return `<div class="fed-path"><div class="fed-subh">后续议息路径<small>每场是当次决议最可能的结果（相对那时的利率），不是累计幅度</small></div><ul>${rest.map((m) => { const prob = Math.min(100, Math.max(0, num(m.consensus_prob) ?? 0)); return `<li><span class="fp-d"><b class="num">${esc(mdOnly(m.time_bj || m.date))}</b>${m.has_sep ? `<i>SEP</i>` : ""}</span>
      <span class="fp-l">${esc(m.consensus_label)}</span>
      <span class="fp-bar"><i style="width:${prob.toFixed(1)}%"></i></span>
      <span class="fp-p num">${pct(m.consensus_prob)}</span></li>`; }).join("")}</ul></div>`;
}

function lastRowHtml(last) {
  if (!last?.actual_label) return "";
  const cls = last.surprise === "hawkish" || last.surprise === "dovish" ? last.surprise : "inline";
  const exp = last.expected_label
    ? `（会前预期${esc(last.expected_label)}${Number.isFinite(num(last.expected_prob)) ? ` <span class="num">${pct(last.expected_prob, 0)}</span>` : ""}）` : "";
  return `<div class="fed-last"><span class="fl-txt">上次 ${esc(mdOnly(last.time_bj || last.date))}：<b>${esc(last.actual_label)}</b>${exp}</span> <i class="fl-badge ${cls}">${esc(last.surprise_zh || SURPRISE_ZH[cls])}</i></div>`;
}

function volumeText(v) {
  const n = num(v);
  if (n == null || n <= 0) return "";
  return n >= 1e8 ? `$${fmtNum(n / 1e8, 1)} 亿` : `$${fmtNum(n / 1e4, 0)} 万`;
}

// 美联储官方 SEP 点阵图（纯 SVG）：每个圆点 = 1 位官员，蓝实线本期中位数，灰虚线上期中位数，橙虚线当前利率中点。
export function dotPlotHtml(dp, current) {
  const cols = (Array.isArray(dp?.columns) ? dp.columns : []).filter((c) => c && Array.isArray(c.dots) && c.dots.length);
  if (!cols.length) return "";
  const curLow = num(current?.low), curHigh = num(current?.high);
  const curMid = curLow != null && curHigh != null ? (curLow + curHigh) / 2 : null;
  const vals = cols.flatMap((c) => [
    ...c.dots.map((d) => num(d?.[0])), num(c.median), num(c.prev_median),
  ]).concat(curMid != null ? [curMid] : []).filter((v) => v != null);
  if (!vals.length) return "";
  const lo = Math.floor((Math.min(...vals) - 0.125) * 4) / 4;
  const hi = Math.ceil((Math.max(...vals) + 0.125) * 4) / 4;
  const span = Math.max(0.5, hi - lo);
  const W = 680, H = 238, L = 44, R = 64, T = 12, B = 54;
  const plotW = W - L - R, plotH = H - T - B;
  const colW = plotW / cols.length;
  const X = (i) => L + colW * (i + 0.5);
  const Y = (v) => T + (1 - (v - lo) / span) * plotH;

  const grid = [];
  for (let v = lo; v <= hi + 1e-6; v = Math.round((v + 0.25) * 100) / 100) {
    const y = Y(v).toFixed(1);
    const major = Math.abs(Math.round(v * 2) - v * 2) < 1e-6;
    grid.push(`<line class="fd-g${major ? "" : " is-sub"}" x1="${L}" x2="${W - R}" y1="${y}" y2="${y}"/>`);
    if (major) grid.push(`<text class="fd-yl num" x="${L - 8}" y="${(Number(y) + 4).toFixed(1)}">${v.toFixed(2)}%</text>`);
  }
  const lrIdx = cols.findIndex((c) => c.key === "longer_run");
  const sepLine = lrIdx > 0
    ? `<line class="fd-sep" x1="${(L + colW * lrIdx).toFixed(1)}" x2="${(L + colW * lrIdx).toFixed(1)}" y1="${T}" y2="${H - B}"/>` : "";
  const curLine = curMid != null && curMid >= lo - 1e-6 && curMid <= hi + 1e-6
    ? `<g class="fd-cur"><line x1="${L}" x2="${W - R}" y1="${Y(curMid).toFixed(1)}" y2="${Y(curMid).toFixed(1)}"/> <text class="num" x="${W - R + 6}" y="${(Y(curMid) + 4).toFixed(1)}">当前 ${curMid.toFixed(2)}%</text></g>` : "";

  const yearCols = cols.map((c, i) => [c, i]).filter(([c]) => c.key !== "longer_run");
  const poly = (pts) => pts.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join("");
  const prevPts = yearCols.filter(([c]) => num(c.prev_median) != null).map(([c, i]) => [X(i), Y(num(c.prev_median))]);
  const medPts = yearCols.filter(([c]) => num(c.median) != null).map(([c, i]) => [X(i), Y(num(c.median))]);
  const hasPrev = cols.some((c) => num(c.prev_median) != null);

  const dotsSvg = cols.map((c, i) => {
    const cx = X(i), med = num(c.median);
    return c.dots.map(([rate, cnt]) => {
      const rVal = num(rate), n = Math.max(0, Math.round(num(cnt) ?? 0));
      if (rVal == null || !n) return "";
      const y = Y(rVal).toFixed(1);
      const dx = Math.min(9.6, (colW * 0.80) / Math.max(n, 1));
      const r = n > 10 ? 3.2 : 4.0;
      const isMed = med != null && Math.abs(rVal - med) < 0.002;
      const band = `${(rVal - 0.125).toFixed(2)}%–${(rVal + 0.125).toFixed(2)}%`;
      const circles = Array.from({ length: n }, (_, k) => {
        const x = (cx + (k - (n - 1) / 2) * dx).toFixed(1);
        return `<circle class="fd-dot${isMed ? " is-med" : ""}" cx="${x}" cy="${y}" r="${r}"/>`;
      }).join("");
      return `<g class="fd-cl"><title>${esc(c.label || c.key)} · ${rVal.toFixed(3)}%（${band}）：${n} 位官员</title>${circles}</g>`;
    }).join("");
  }).join("");

  const prevMarkers = cols.map((c, i) => {
    const v = num(c.prev_median);
    return v == null ? "" : `<circle class="fd-prev-pt" cx="${X(i).toFixed(1)}" cy="${Y(v).toFixed(1)}" r="3.1"><title>${esc(c.label || c.key)} 上期中位数：${v.toFixed(2)}%</title></circle>`;
  }).join("");
  const medMarkers = cols.map((c, i) => {
    const v = num(c.median);
    if (v == null) return "";
    const cx = X(i), y = Y(v);
    const tick = c.key === "longer_run" ? `<line class="fd-med-tick" x1="${(cx - 16).toFixed(1)}" x2="${(cx + 16).toFixed(1)}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}"/>` : "";
    return `${tick}<circle class="fd-med-pt" cx="${cx.toFixed(1)}" cy="${y.toFixed(1)}" r="4.3"><title>${esc(c.label || c.key)} 本期中位数：${v.toFixed(2)}%</title></circle>`;
  }).join("");

  const xAxis = cols.map((c, i) => {
    const cx = X(i).toFixed(1), med = num(c.median), prev = num(c.prev_median);
    const sub = prev != null ? `<text class="fd-xp num" x="${cx}" y="${H - 4}">前 ${prev.toFixed(1)}%</text>` : "";
    return `<text class="fd-xl" x="${cx}" y="${H - B + 17}">${esc(c.label || c.key)}</text>`
      + (med != null ? `<text class="fd-xm num" x="${cx}" y="${H - B + 33}">${med.toFixed(2)}%</text>` : "") + sub;
  }).join("");

  // 远期年份常有官员不填（如 2026 年 9 月：2028、2029 年各 17 点），点数不足的列单独注明，免得被当成漏画
  const colN = (c) => c.dots.reduce((t, d) => t + Math.max(0, Math.round(num(d?.[1]) ?? 0)), 0);
  const total = Math.max(num(dp.participants) ?? 0, ...cols.map(colN));
  const short = total ? cols.filter((c) => colN(c) < total) : [];
  const colName = (c) => `${c.label || c.key}${/^\d{4}$/.test(String(c.key)) ? " 年" : ""}`;
  const shortNote = !short.length ? ""
    : new Set(short.map(colN)).size === 1 ? `${short.map(colName).join("、")}各 ${colN(short[0])} 位给出预测`
      : `${short.map((c) => `${colName(c)} ${colN(c)} 位`).join("、")}给出预测`;
  const meta = [dp.label ? `${dp.label}发布` : "", total ? `${total} 位官员` : "", shortNote].filter(Boolean).join(" · ");
  return `<section class="fed-dots"> <div class="fd-head"><h4>美联储官方点阵图（SEP）</h4>${meta ? `<span class="fd-meta">${esc(meta)}</span>` : ""}</div> <div class="fd-wrap"><svg class="fd-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="美联储 FOMC 官方利率点阵图"> ${grid.join("")}${sepLine}${curLine} ${prevPts.length >= 2 ? `<path class="fd-prev" d="${poly(prevPts)}"/>` : ""} ${medPts.length >= 2 ? `<path class="fd-med" d="${poly(medPts)}"/>` : ""} ${dotsSvg}${prevMarkers}${medMarkers}${xAxis} </svg></div> <div class="fd-leg"> <span><i class="lg-dot"></i>每点 = 1 位官员</span> <span><i class="lg-med"></i>本期中位数</span> ${hasPrev ? `<span><i class="lg-prev"></i>上期${dp.prev_label ? `（${esc(dp.prev_label)}）` : ""}</span>` : ""} ${curMid != null ? `<span><i class="lg-cur"></i>当前中点</span>` : ""} </div> </section>`;
}

function liveBanner(overlay) {
  if (!overlay) return "";
  return `<div class="fed-live is-${esc(overlay.surprise)}"><b>刚公布决议结果：利率上限 ${fixed(overlay.actual)}%</b> <span>会前预期上限 <span class="num">${fixed(overlay.expected)}%</span></span><i>${esc(overlay.surprise_zh)}</i> ${overlay.time_bj ? `<time class="num">${esc(mdTime(overlay.time_bj))}</time>` : ""}</div>`;
}

export function fedCard(ed, live = {}) {
  const fed = ed?.data?.fed_rates;
  const meeting = fed?.next_meeting;
  const cons = meeting?.consensus;
  if (!meeting || !cons?.label) return "";
  const cur = fed.current && typeof fed.current === "object" ? fed.current : null;
  const curRange = cur ? rangeText(cur.low, cur.high) : "";
  const when = mdTime(meeting.time_bj);
  const until = live?.latest && Number.isFinite(live.nowMs) && live.nowMs > 0 ? untilText(meeting.release_at, live.nowMs) : "";
  const overlay = liveFedOverlay(fed, ed?.data?.calendar, live);
  const delta = deltaText(cons.delta_1d);
  const scenarios = meeting.scenarios || {};
  const volume = volumeText(meeting.volume_usd);
  const kalshi = meeting.kalshi_consensus;
  const dotPlot = dotPlotHtml(fed.dot_plot, cur);
  const hd = ed?.data?.fed_hawk_dove;
  const hawkDove = hawkDoveHtml(hd);
  const right = dotPlot || hawkDove ? `<div class="fed-right">${dotPlot}${hawkDove}</div>` : "";
  const polyUrl = fed.dashboard_url || "https://polymarket.com/zh/dashboards/fed-rates";
  const sepUrl = fed.dot_plot?.url || "";
  const sepTag = meeting.has_sep ? " · 含点阵图" : "";
  const target = targetPhrase(cons);
  const source = sourceLabel(fed);
  const asofClock = fmtClock(fed.asof);
  const sourceStamp = asofClock ? `${source} · 北京时间 ${asofClock}` : source;

  const follow = followPathHtml(fed.meetings, meeting.id) + lastRowHtml(fed.last_decision);
  return `<article class="tile brief t-fed" id="baro-fed"> <header class="tile-h"><h3>美联储利率预期与 FOMC</h3>${curRange ? `<span class="pill num">现行 ${esc(curRange)}</span>` : ""} <span class="sub">下次决议 ${when ? `<span class="num">${esc(when)}</span>` : "—"}${until ? `<em>${esc(until)}</em>` : ""}${sepTag}</span></header> ${liveBanner(overlay)} <div class="fed-body${right ? " has-dots" : ""}"> <section class="fed-left"> <div class="fed-now"> <div class="fed-hero"> <div class="fed-hv"><b>${esc(cons.label)}</b><strong class="num">${pct(cons.prob)}</strong></div> <div class="fed-hs"><span class="fed-src">${esc(sourceStamp)}</span>${target ? `<span>${esc(target)}</span>` : ""}${delta ? `<span class="fed-dl num">${esc(delta)}</span>` : ""}</div> </div> ${barsHtml(meeting.outcomes, cons.key)} <div class="fed-scens">${scenarioCell("若高于预期（偏鹰）", scenarios.hawkish)}${scenarioCell("若低于预期（偏鸽）", scenarios.dovish)}</div> </div> ${follow ? `<div class="fed-follow">${follow}</div>` : ""} </section> ${right} </div> <footer class="fed-foot"> <span>市场预期：${esc(source)}${volume ? `（成交 ${esc(volume)}）` : ""}</span> ${kalshi?.label ? `<span>Kalshi：${esc(kalshi.label)} <span class="num">${pct(kalshi.prob)}</span></span> <span class="fed-spread">两家预测市场独立撮合，常见 1–3pp 价差</span>` : ""} <span class="fed-links"> <a href="${esc(polyUrl)}" target="_blank" rel="noopener noreferrer">Polymarket 利率看板${icon("external", 13)}</a> ${sepUrl ? `<a href="${esc(sepUrl)}" target="_blank" rel="noopener noreferrer">美联储 SEP 原文${icon("external", 13)}</a>` : ""} ${hawkDove && hd.url ? `<a href="${esc(hd.url)}" target="_blank" rel="noopener noreferrer">鹰鸽指数来源：${esc(hd.source_label || "宏观边际 MacroMargin")}${icon("external", 13)}</a>` : ""} </span> </footer> </article>`;
}

export function fedRailBlock(ed, live = {}) {
  const fed = ed?.data?.fed_rates;
  const meeting = fed?.next_meeting;
  const cons = meeting?.consensus;
  if (!meeting || !cons?.label) return "";
  const cur = fed.current && typeof fed.current === "object" ? fed.current : null;
  const curRange = cur ? rangeText(cur.low, cur.high) : "";
  const overlay = liveFedOverlay(fed, ed?.data?.calendar, live);
  const main = overlay
    ? `<span class="fr-main"><strong>上限 ${fixed(overlay.actual)}%</strong><b class="num">${esc(overlay.surprise_zh)}</b></span>`
    : `<span class="fr-main"><strong>${esc(cons.label)}</strong><b class="num">${pct(cons.prob)}</b></span>`;
  const source = sourceLabel(fed);
  const railSub = curRange ? `现行 ${curRange} · ${source}` : `${source} · 查看 FOMC 路径与点阵图`;
  return `<button type="button" class="fed-rail" data-jump="baro-fed"> <span class="fr-h"><b>美联储利率预期</b><em class="num">${overlay ? "刚公布" : `下次 ${esc(shortDate(meeting.time_bj || meeting.date))}`}</em></span> ${main} <span class="fr-sub">${esc(railSub)}</span> </button>`;
}
