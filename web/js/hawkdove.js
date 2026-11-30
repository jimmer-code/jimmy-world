// 美联储官员鹰鸽指数（宏观边际 MacroMargin）：读 data.fed_hawk_dove 的纯函数渲染，嵌在利率预期卡右栏点阵图下方。
// 读数 −10 ~ +10，正值偏鹰、负值偏鸽；它反映官员公开表态的倾向，不是利率预测，文案不往决议结果上引。
import { esc, num, dateMD } from "./util.js";

const signed = (v, d = 2) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}`;
const DECISION_ZH = { hike: "加息", cut: "降息", hold: "按兵不动" };
const stanceOf = (v) => (v > 0 ? "hawkish" : v < 0 ? "dovish" : "neutral");
const STANCE_ZH = { hawkish: "偏鹰", dovish: "偏鸽", neutral: "中性" };

function decisionText(d) {
  const zh = DECISION_ZH[d?.decision] || "";
  return d?.decision !== "hold" && num(d?.bp) ? `${zh} ${num(d.bp)}bp` : zh;
}

// 近一年走势：零轴上方橙（偏鹰）、下方蓝（偏鸽），底部标出每次议息结果（▲加息 ▼降息 ·按兵不动）
function trendSvg(history, decisions) {
  const pts = (Array.isArray(history) ? history : [])
    .map((r) => [Date.parse(`${r?.[0]}T00:00:00Z`), num(r?.[1])])
    .filter(([t, v]) => Number.isFinite(t) && v != null);
  if (pts.length < 2) return "";
  const W = 560, H = 116, L = 34, R = 46, T = 8, B = 32;
  const t0 = pts[0][0], t1 = pts[pts.length - 1][0];
  const vals = pts.map((p) => p[1]).concat(0);
  const step = Math.max(...vals) - Math.min(...vals) > 4 ? 2 : 1;
  const lo = Math.floor(Math.min(...vals) / step) * step, hi = Math.ceil(Math.max(...vals) / step) * step || step;
  const X = (t) => L + ((t - t0) / Math.max(1, t1 - t0)) * (W - L - R);
  const Y = (v) => T + (1 - (v - lo) / Math.max(1e-9, hi - lo)) * (H - T - B);
  const y0 = Y(0).toFixed(1);
  const line = pts.map(([t, v], i) => `${i ? "L" : "M"}${X(t).toFixed(1)},${Y(v).toFixed(1)}`).join("");
  const area = `${line}L${X(t1).toFixed(1)},${y0}L${X(t0).toFixed(1)},${y0}Z`;
  const zeroPct = Math.min(100, Math.max(0, ((Y(0) - T) / (H - T - B)) * 100)).toFixed(1);

  const grid = [];
  for (let v = lo; v <= hi + 1e-9; v += step) {
    const y = Y(v).toFixed(1);
    grid.push(`<line class="hd-g${v === 0 ? " is-zero" : ""}" x1="${L}" x2="${W - R}" y1="${y}" y2="${y}"/>`
      + `<text class="hd-yl num" x="${L - 6}" y="${(Number(y) + 3.5).toFixed(1)}">${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v)}</text>`);
  }
  // 季度刻度：1/4/7/10 月初，1 月写年份
  const ticks = [];
  const d = new Date(t0); d.setUTCDate(1); d.setUTCMonth(d.getUTCMonth() + 1);
  for (; d.getTime() <= t1; d.setUTCMonth(d.getUTCMonth() + 1)) {
    const m = d.getUTCMonth();
    if (m % 3) continue;
    const x = X(d.getTime()).toFixed(1);
    ticks.push(`<text class="hd-xl num" x="${x}" y="${H - 4}">${m === 0 ? `${d.getUTCFullYear()}` : `${m + 1}月`}</text>`);
  }
  const marks = (Array.isArray(decisions) ? decisions : []).map((row) => {
    const t = Date.parse(`${row?.date}T00:00:00Z`);
    if (!Number.isFinite(t) || t < t0 || t > t1 || !DECISION_ZH[row.decision]) return "";
    const x = X(t), y = H - B + 9;
    const shape = row.decision === "hike" ? `<path d="M${(x - 4.5).toFixed(1)},${(y + 3.5).toFixed(1)}L${x.toFixed(1)},${(y - 4).toFixed(1)}L${(x + 4.5).toFixed(1)},${(y + 3.5).toFixed(1)}Z"/>`
      : row.decision === "cut" ? `<path d="M${(x - 4.5).toFixed(1)},${(y - 3.5).toFixed(1)}L${x.toFixed(1)},${(y + 4).toFixed(1)}L${(x + 4.5).toFixed(1)},${(y - 3.5).toFixed(1)}Z"/>`
        : `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="2.2"/>`;
    return `<g class="hd-mk is-${row.decision}"><title>${esc(dateMD(row.date, "zh"))} 议息：${esc(decisionText(row))}</title>${shape}</g>`;
  }).join("");
  const [lt, lv] = pts[pts.length - 1];
  return `<svg class="hd-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="美联储鹰鸽指数近一年走势">
    <defs><linearGradient id="hd-fill" x1="0" y1="${T}" x2="0" y2="${H - B}" gradientUnits="userSpaceOnUse">
      <stop offset="${zeroPct}%" class="hd-st-hawk"/><stop offset="${zeroPct}%" class="hd-st-dove"/></linearGradient></defs>
    ${grid.join("")}
    <path class="hd-area" d="${area}" fill="url(#hd-fill)"/>
    <path class="hd-line" d="${line}" stroke="url(#hd-fill)"/>
    <circle class="hd-pt is-${stanceOf(lv)}" cx="${X(lt).toFixed(1)}" cy="${Y(lv).toFixed(1)}" r="3.6"/>
    <text class="hd-pl num is-${stanceOf(lv)}" x="${(X(lt) + 7).toFixed(1)}" y="${(Y(lv) + 4).toFixed(1)}">${signed(lv)}</text>
    ${marks}${ticks.join("")}
  </svg>`;
}

export function hawkDoveHtml(hd) {
  const v = num(hd?.index);
  if (v == null) return "";
  const stance = stanceOf(v);
  const lm = hd.last_meeting && typeof hd.last_meeting === "object" ? hd.last_meeting : null;
  const chg = num(hd.change_since_meeting);
  const disp = num(hd.dispersion);
  const pos = Math.min(100, Math.max(0, ((v + 10) / 20) * 100)).toFixed(1);
  const stats = [
    lm?.date && chg != null ? `较 ${esc(dateMD(lm.date, "zh"))}议息会议 <b class="num">${signed(chg)}</b>` : "",
    disp != null ? `官员分歧 <b class="num">${disp.toFixed(2)}</b>` : "",
  ].filter(Boolean).join("<i>·</i>");
  const trend = trendSvg(hd.history, hd.decisions);
  return `<section class="fed-hd">
    <div class="fd-head"><h4>官员鹰鸽指数</h4><span class="fd-meta">${hd.date ? `截至 ${esc(dateMD(hd.date, "zh"))} · ` : ""}有新讲话就更新</span></div>
    <div class="hd-top">
      <div class="hd-val"><strong class="num is-${stance}">${signed(v)}</strong><b class="hd-tag is-${stance}">${STANCE_ZH[stance]}</b></div>
      ${stats ? `<div class="hd-stats">${stats}</div>` : ""}
    </div>
    <div class="hd-scale" aria-hidden="true"><span class="hd-track"><i style="left:${pos}%"></i></span>
      <span class="hd-ends"><em>−10 鸽</em><em>0</em><em>鹰 +10</em></span></div>
    ${trend ? `<div class="hd-wrap">${trend}</div>` : ""}
    <p class="hd-note">按官员讲话逐句打分并按票权加权，正值偏鹰、负值偏鸽；反映表态倾向，不是利率预测。</p>
  </section>`;
}
