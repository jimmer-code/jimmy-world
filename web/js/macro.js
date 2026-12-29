// 宏观：美联储利率预期与点阵图、官员鹰鸽指数、美国经济读数、国债收益率曲线、日程（叠加 calendar-live）。

import { esc, fmt, num } from "./util.js";
import { spark, curves, series, hitCol } from "./charts.js";

export function fedHTML(ed) {
  const f = ed?.data?.fed_rates;
  if (!f?.next_meeting) return "";
  const n = f.next_meeting;
  const cur = f.current;
  const outs = (n.outcomes || []).filter((o) => num(o.prob) != null);
  const max = Math.max(1, ...outs.map((o) => o.prob));
  const last = f.last_decision;
  const path = (f.meetings || []).slice(0, 6);
  return `<div class="pane-h"><h3>美联储利率预期</h3><span class="sess">${esc(f.source_label || "")}</span></div>
    <div class="fed-now">
      <div><span class="lbl">现行目标区间</span><b class="num">${fmt(cur?.low, 2)}–${fmt(cur?.high, 2)}%</b>${num(cur?.effr) != null ? `<span class="muted">EFFR ${fmt(cur.effr, 2)}%</span>` : ""}</div>
      <div><span class="lbl">下次议息 · 北京时间</span><b>${esc(n.time_bj?.slice(5) || n.date)}</b>${n.has_sep ? `<span class="muted">含点阵图</span>` : ""}</div>
      ${last ? `<div><span class="lbl">上次决议 ${esc(last.date?.slice(5) || "")}</span><b>${esc(last.actual_label || "")}</b><span class="muted">${esc(last.surprise_zh || "")}</span></div>` : ""}
    </div>
    <div class="odds">${outs.map((o) => `<div class="odd${o.key === n.consensus?.key ? " top" : ""}"><span class="o-l">${esc(o.label)}</span><span class="o-bar"><i style="width:${((o.prob / max) * 100).toFixed(1)}%"></i></span><span class="o-p num">${o.prob.toFixed(1)}%</span></div>`).join("")}</div>
    ${path.length > 1 ? `<div class="fed-path"><h4>后续会议主流预期</h4><ol>${path.map((m) => `<li><time>${esc(m.date.slice(2, 7).replace("-", "/"))}</time><b class="${(m.hike_prob || 0) > (m.cut_prob || 0) ? "up" : (m.cut_prob || 0) > (m.hike_prob || 0) ? "down" : ""}">${esc(m.consensus_label || "")}</b><span class="num muted">${num(m.consensus_prob) != null ? m.consensus_prob.toFixed(0) + "%" : ""}</span></li>`).join("")}</ol></div>` : ""}
    ${dotHTML(f.dot_plot)}`;
}

function dotHTML(dp) {
  const cols = dp?.columns || [];
  if (!cols.length) return "";
  const vals = cols.flatMap((c) => (c.dots || []).map((d) => d[0]));
  const lo = Math.floor(Math.min(...vals) * 2) / 2 - 0.25, hi = Math.ceil(Math.max(...vals) * 2) / 2 + 0.25;
  const W = 520, H = 170, L = 36, B = 22;
  const cw = (W - L) / cols.length;
  const sy = (v) => 8 + (1 - (v - lo) / (hi - lo)) * (H - B - 8);
  let g = "";
  for (let v = Math.ceil(lo * 2) / 2; v <= hi; v += 0.5) g += `<line class="gl" x1="${L}" x2="${W}" y1="${sy(v)}" y2="${sy(v)}"/><text class="ax" x="${L - 5}" y="${sy(v) + 3.5}" text-anchor="end">${v.toFixed(1)}</text>`;
  const body = cols.map((c, i) => {
    const cx = L + cw * (i + 0.5);
    const dots = (c.dots || []).map(([v, n]) => Array.from({ length: n }, (_, k) => `<circle cx="${(cx + (k - (n - 1) / 2) * 6.2).toFixed(1)}" cy="${sy(v).toFixed(1)}" r="2.6"/>`).join("")).join("");
    const med = num(c.median) != null ? `<line class="med" x1="${cx - cw * 0.42}" x2="${cx + cw * 0.42}" y1="${sy(c.median)}" y2="${sy(c.median)}"/>` : "";
    const n = (c.dots || []).reduce((k, d) => k + d[1], 0), vs = (c.dots || []).map((d) => d[0]);
    const tip = `${c.label} 年底利率预测\n中位数 ${fmt(c.median, 3)}%${num(c.prev_median) != null ? `（上次 ${fmt(c.prev_median, 3)}%）` : ""}\n${n} 位官员 · 区间 ${fmt(Math.min(...vs), 3)}–${fmt(Math.max(...vs), 3)}%`;
    return `${hitCol(cx - cw / 2, cx + cw / 2, H - B + 16, tip, "col")}${med}${dots}<text class="ax" x="${cx}" y="${H - 6}" text-anchor="middle">${esc(c.label)}</text>`;
  }).join("");
  return `<div class="dots"><h4>FOMC 点阵图 <small>${esc(dp.label || "")} · ${dp.participants || ""} 位官员 · 横线为中位数</small></h4><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="FOMC 点阵图">${g}${body}</svg></div>`;
}

export function hawkHTML(ed) {
  const h = ed?.data?.fed_hawk_dove;
  if (!h || num(h.index) == null) return "";
  const pos = Math.max(0, Math.min(100, ((h.index + 10) / 20) * 100));
  const stance = h.index > 0.5 ? "偏鹰" : h.index < -0.5 ? "偏鸽" : "中性";
  const marks = (h.decisions || []).filter((d) => d.decision !== "hold").map((d) => ({ date: d.date }));
  return `<div class="pane-h"><h3>官员鹰鸽指数</h3><span class="sess">${esc(h.source_label || "")} · ${esc(h.date || "")}</span></div>
    <div class="hd-top"><b class="num hd-v">${h.index > 0 ? "+" : ""}${fmt(h.index, 2)}</b><span class="hd-s ${h.index > 0 ? "up" : "down"}">${stance}</span>
      <span class="muted">较上次议息 ${h.change_since_meeting > 0 ? "+" : ""}${fmt(h.change_since_meeting, 2)} · 分歧度 ${fmt(h.dispersion, 2)}</span></div>
    <div class="hd-scale"><span>鸽 −10</span><div class="hd-track"><i style="left:${pos}%"></i></div><span>+10 鹰</span></div>
    ${series(h.history, { marks, tip: ([d, v]) => `${d} · 鹰鸽指数 ${v > 0 ? "+" : ""}${fmt(v, 2)}（${v > 0.5 ? "偏鹰" : v < -0.5 ? "偏鸽" : "中性"}）` })}
    <p class="note">近一年走势，竖线为加息 / 降息的议息会议。</p>`;
}

export function usMacroHTML(ed) {
  const m = ed?.data?.us_macro;
  if (!m?.items?.length) return "";
  return `<div class="pane-h"><h3>美国经济</h3><span class="sess">${esc(m.source_label || "")}</span></div>
    <div class="mac-grid">${m.items.map((i) => {
      const c = num(i.change);
      const sp = (i.spark || []).map(num).filter((v) => v != null);
      const tip = `${i.name} ${fmt(i.value, 2)}${i.unit || ""}（${(i.period || "").slice(0, 7)}）\n前值 ${fmt(i.prev, 2)}${i.unit || ""}${c == null ? "" : ` · 变动 ${c > 0 ? "+" : ""}${fmt(c, 2)}`}${sp.length > 1 ? `\n近 ${sp.length} 期区间 ${fmt(Math.min(...sp), 2)}–${fmt(Math.max(...sp), 2)}` : ""}`;
      return `<a class="mac" data-keywords="${esc([i.id, i.series].join(" "))}" href="${esc(i.url || "#")}" target="_blank" rel="noopener noreferrer" data-tip="${esc(tip)}">
        <span class="mac-n">${esc(i.name)}</span>
        <span class="mac-v num">${fmt(i.value, Math.abs(i.value) >= 100 ? 1 : i.unit === "%" ? 1 : 1)}<small>${esc(i.unit || "")}</small></span>
        <span class="mac-c num muted">${c == null ? "" : `${c > 0 ? "+" : c < 0 ? "−" : "±"}${Math.abs(c).toFixed(Math.abs(c) < 1 ? 2 : 1)}`} · ${esc((i.period || "").slice(0, 7))}</span>
        ${spark(i.spark, { w: 120, h: 26, fill: false, cls: "neutral" })}
      </a>`;
    }).join("")}</div>`;
}

const YC = { US: ["美国", "c-us"], CN: ["中国", "c-cn"], DE: ["德国", "c-de"], JP: ["日本", "c-jp"] };

export function yieldsHTML(ed) {
  const y = ed?.data?.yields;
  if (!y) return "";
  const list = Object.entries(YC).filter(([k]) => y[k]?.curve?.length).map(([k, [name, cls]]) => ({ name: name.slice(0, 1), full: name, cls, pts: y[k].curve.map((c) => [c[1], c[2], c[0]]), date: y[k].date, raw: y[k] }));
  if (!list.length) return "";
  const ten = (raw) => raw.curve.find((c) => c[0] === "10Y")?.[2];
  const note = ed.data_notes?.yields || ed.data?.derived_facts?.us_yield_curve?.text || "";
  return `<div class="pane-h"><h3>国债收益率曲线</h3><span class="sess">10 年期</span></div>
    <div class="yc-legend">${list.map((l) => `<span class="${l.cls}" data-country="${l.full}"><i></i>${l.full} <b class="num">${fmt(ten(l.raw), 2)}%</b><small>${esc(l.raw.date?.slice(5) || "")}</small></span>`).join("")}</div>
    ${curves(list)}
    ${note ? `<p class="note">${esc(note)}</p>` : ""}`;
}

// 日程：最新版次用 calendar-live 的经济数据 / 财报替换版次快照（往期不传 live）
export function calendarHTML(ed, live, now = Date.now()) {
  const cal = ed?.data?.calendar;
  if (!cal && !live) return "";
  const eco = live?.economic ?? cal?.economic ?? [];
  const earn = (live?.sources?.earnings ? live.earnings : null) ?? cal?.earnings ?? [];
  const speakers = cal?.fed_speakers || [];
  const rows = [
    ...eco.map((e) => ({ t: e.release_at, kind: "eco", e })),
    ...earn.map((e) => ({ t: e.release_at || e.time, kind: "earn", e })),
    ...speakers.map((e) => ({ t: e.time || e.release_at, kind: "fed", e })),
  ].sort((a, b) => Date.parse(a.t) - Date.parse(b.t));
  const STATUS = { upcoming: "待公布", pending: "即将公布", released: "已公布" };
  const imp = { high: "高", medium: "中", low: "低" };
  const body = rows.length ? rows.map(({ kind, e }) => {
    const st = e.status || (Date.parse(e.release_at) < now ? "released" : "upcoming");
    const time = e.time_bj?.slice(11, 16) || "";
    const day = e.time_bj?.slice(5, 10).replace("-", "/") || "";
    if (kind === "eco") {
      return `<li class="cal-i ${esc(st)}" data-keywords="${esc(e.country)}" data-label="${esc(e.title)}"><time><b>${esc(time)}</b><small>${esc(day)}</small></time>
        <div class="cal-b"><div class="cal-t"><span class="flag">${esc(e.country_zh || e.country || "")}</span>${esc(e.title)}${e.impact ? `<i class="imp imp-${esc(e.impact)}">${imp[e.impact] || ""}</i>` : ""}</div>
        <div class="cal-v"><span>实际 <b class="num">${esc(e.actual ?? "—")}</b></span><span>预期 <b class="num">${esc(e.forecast ?? "—")}</b></span><span>前值 <b class="num">${esc(e.previous ?? "—")}</b></span>${e.surprise_zh ? `<span class="sur sur-${esc(e.surprise || "")}">${esc(e.surprise_zh)}</span>` : ""}</div></div>
        <span class="cal-s">${STATUS[st] || ""}</span></li>`;
    }
    const label = kind === "earn" ? `${esc(e.name || e.symbol || "")} 财报` : `${esc(e.name || e.speaker || "")} 讲话`;
    return `<li class="cal-i ${esc(st)}" data-keywords="${esc(e.symbol)}" data-label="${label}"><time><b>${esc(time)}</b><small>${esc(day)}</small></time><div class="cal-b"><div class="cal-t"><span class="flag">${kind === "earn" ? "财报" : "美联储"}</span>${label}</div>${e.title ? `<div class="cal-v">${esc(e.title)}</div>` : ""}</div><span class="cal-s">${STATUS[st] || ""}</span></li>`;
  }).join("") : `<li class="empty">${esc(cal?.window_label || "未来 24 小时")}暂无重要数据与财报。</li>`;
  return `<div class="pane-h"><h3>日程 <small>北京时间</small></h3><span class="sess${live ? " live" : ""}">${live ? "实时更新" : esc(cal?.window_label || "")}</span></div><ol class="cal">${body}</ol>`;
}
