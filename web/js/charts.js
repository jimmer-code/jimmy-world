// 轻量 SVG 图表：迷你走势线、折线（带基线）、分布条。全部输出字符串，按 viewBox 自适应宽度。
// 可读数的区域带 data-tip，由 bindChartTips 统一委托出悬停 / 聚焦 / 轻点读数。

import { num, esc } from "./util.js";

// 透明命中区：x0–x1 整列，悬停时淡淡加底
export const hitCol = (x0, x1, h, tip, cls = "hit") =>
  `<rect class="${cls}" x="${x0.toFixed(1)}" y="0" width="${Math.max(0.5, x1 - x0).toFixed(1)}" height="${h}" data-tip="${esc(tip)}" tabindex="0"/>`;
const mids = (xs, lo, hi) => xs.map((x, i) => [i ? (xs[i - 1] + x) / 2 : lo, i < xs.length - 1 ? (x + xs[i + 1]) / 2 : hi]);

const clean = (vals) => vals.map(num).filter((v) => v != null);

// values: number[] 或 [x, y][]；baseline: 可选参考值（昨收），画虚线并按其决定颜色
export function spark(values, { w = 120, h = 32, baseline = null, span = null, cls = "", fill = true } = {}) {
  const pts = (values || []).map((v, i) => (Array.isArray(v) ? [num(v[0]), num(v[1])] : [i, num(v)])).filter((p) => p[0] != null && p[1] != null);
  if (pts.length < 2) return "";
  const ys = pts.map((p) => p[1]);
  if (num(baseline) != null) ys.push(baseline);
  let lo = Math.min(...ys), hi = Math.max(...ys);
  if (hi - lo < 1e-9) { hi += 1; lo -= 1; }
  const x0 = pts[0][0], x1 = span ?? pts[pts.length - 1][0];
  const sx = (x) => ((x - x0) / (x1 - x0 || 1)) * (w - 2) + 1;
  const sy = (y) => h - 2 - ((y - lo) / (hi - lo)) * (h - 4);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join("");
  const last = pts[pts.length - 1];
  const ref = num(baseline) != null ? baseline : pts[0][1];
  const tone = last[1] > ref ? "up" : last[1] < ref ? "down" : "flat";
  const area = fill ? `<path class="sp-area" d="${d}L${sx(last[0]).toFixed(1)},${h}L${sx(pts[0][0]).toFixed(1)},${h}Z"/>` : "";
  const base = num(baseline) != null ? `<line class="sp-base" x1="0" x2="${w}" y1="${sy(baseline).toFixed(1)}" y2="${sy(baseline).toFixed(1)}"/>` : "";
  return `<svg class="spark ${tone} ${cls}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">${area}${base}<path class="sp-line" d="${d}"/><circle class="sp-dot" cx="${sx(last[0]).toFixed(1)}" cy="${sy(last[1]).toFixed(1)}" r="1.8"/></svg>`;
}

// 多条曲线（收益率曲线）：series [{name, cls, pts:[[x,y]...]}]，x 用对数刻度（期限年）
export function curves(series, { w = 520, h = 220, pad = [14, 34, 26, 34] } = {}) {
  const all = series.flatMap((s) => s.pts);
  if (!all.length) return "";
  const [pt, pr, pb, pl] = pad;
  const lx = (x) => Math.log10(Math.max(x, 0.2));
  const xs = all.map((p) => lx(p[0])), ys = clean(all.map((p) => p[1]));
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  const y0 = Math.floor(Math.min(...ys)), y1 = Math.ceil(Math.max(...ys));
  const sx = (x) => pl + ((lx(x) - x0) / (x1 - x0 || 1)) * (w - pl - pr);
  const sy = (y) => pt + (1 - (y - y0) / (y1 - y0 || 1)) * (h - pt - pb);
  let grid = "";
  for (let y = y0; y <= y1; y++) grid += `<line class="gl" x1="${pl}" x2="${w - pr}" y1="${sy(y)}" y2="${sy(y)}"/><text class="ax" x="${pl - 6}" y="${sy(y) + 3.5}" text-anchor="end">${y}%</text>`;
  for (const [x, lab] of [[0.25, "3M"], [1, "1Y"], [2, "2Y"], [5, "5Y"], [10, "10Y"], [30, "30Y"]]) {
    grid += `<text class="ax" x="${sx(x)}" y="${h - 8}" text-anchor="middle">${lab}</text>`;
  }
  // 曲线末端标签按纵向排序后错开，避免重叠
  const labelY = new Map();
  const ends = series.map((s) => ({ s, y: sy(s.pts[s.pts.length - 1][1]) + 3.5 })).sort((a, b) => a.y - b.y);
  ends.forEach((e, i) => { if (i && e.y - ends[i - 1].y < 12) e.y = ends[i - 1].y + 12; labelY.set(e.s, e.y); });
  const tenors = [...new Set(all.map((p) => p[0]))].sort((a, b) => a - b);
  const cols = mids(tenors.map(sx), pl, w - pr).map(([a, b], i) => {
    const x = tenors[i];
    const rows = series.map((s) => { const p = s.pts.find((q) => q[0] === x); return p ? `${s.full || s.name} ${num(p[1])?.toFixed(2)}%${s.date ? `（${s.date.slice(5)}）` : ""}` : ""; }).filter(Boolean);
    const lab = series.flatMap((s) => s.pts).find((p) => p[0] === x)?.[2] || `${x}Y`;
    return hitCol(a, b, h - pb, `${lab} 期限\n${rows.join("\n")}`, "col");
  }).join("");
  const lines = series.map((s) => {
    const d = s.pts.map((p, i) => `${i ? "L" : "M"}${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join("");
    const last = s.pts[s.pts.length - 1];
    return `<g class="cv ${s.cls}"><path d="${d}"/>${s.pts.map((p) => `<circle cx="${sx(p[0]).toFixed(1)}" cy="${sy(p[1]).toFixed(1)}" r="2.2"/>`).join("")}<text x="${(sx(last[0]) + 5).toFixed(1)}" y="${labelY.get(s).toFixed(1)}">${s.name}</text></g>`;
  }).join("");
  return `<svg class="curves" viewBox="0 0 ${w} ${h}" role="img" aria-label="收益率曲线">${grid}${cols}${lines}</svg>`;
}

// 时间序列面积图（鹰鸽指数）：pts [[dateStr, v]]，零轴居中，marks 为 [{date, label}]
export function series(pts, { w = 520, h = 120, marks = [], tip = null } = {}) {
  const ok = (pts || []).filter((p) => num(p[1]) != null);
  if (ok.length < 2) return "";
  const t = ok.map((p) => Date.parse(p[0]));
  const vals = ok.map((p) => p[1]);
  const m = Math.max(1, ...vals.map(Math.abs)) * 1.1;
  const sx = (ms) => ((ms - t[0]) / (t[t.length - 1] - t[0] || 1)) * w;
  const sy = (v) => h / 2 - (v / m) * (h / 2 - 4);
  const d = ok.map((p, i) => `${i ? "L" : "M"}${sx(t[i]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join("");
  const mk = marks.map((k) => {
    const x = sx(Date.parse(k.date));
    return x >= 0 && x <= w ? `<line class="mk" x1="${x}" x2="${x}" y1="0" y2="${h}"/>` : "";
  }).join("");
  const hits = tip ? mids(t.map(sx), 0, w).map(([a, b], i) => hitCol(a, b, h, tip(ok[i]))).join("") : "";
  return `<svg class="series" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="${!tip}"><rect class="hawk-zone" x="0" y="0" width="${w}" height="${h / 2}"/><line class="zero" x1="0" x2="${w}" y1="${h / 2}" y2="${h / 2}"/>${mk}<path class="area" d="${d}L${w},${h / 2}L0,${h / 2}Z"/><path class="line" d="${d}"/>${hits}</svg>`;
}

// 委托读数：一个浮层服务整页图表；鼠标跟随，触屏轻点显示，键盘聚焦显示
export function bindChartTips(root) {
  const tip = document.createElement("div");
  tip.className = "ctip";
  tip.setAttribute("role", "status");
  tip.hidden = true;
  document.body.append(tip);
  let cur = null;
  const place = (x, y) => {
    const tw = tip.offsetWidth, th = tip.offsetHeight;
    tip.style.transform = `translate(${Math.round(Math.max(8, Math.min(innerWidth - tw - 8, x - tw / 2)))}px, ${Math.round(y - th - 14 < 8 ? y + 18 : y - th - 14)}px)`;
  };
  const show = (el, x, y) => {
    if (cur !== el) { cur?.classList.remove("on"); cur = el; el.classList.add("on"); tip.textContent = el.dataset.tip; tip.hidden = false; }
    place(x, y);
  };
  const hide = () => { cur?.classList.remove("on"); cur = null; tip.hidden = true; };
  root.addEventListener("pointermove", (e) => { if (e.pointerType !== "mouse") return; const el = e.target.closest?.("[data-tip]"); if (el) show(el, e.clientX, e.clientY); else if (cur) hide(); });
  root.addEventListener("pointerdown", (e) => { const el = e.target.closest?.("[data-tip]"); if (el) show(el, e.clientX, e.clientY); else hide(); });
  root.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") hide(); });
  root.addEventListener("focusin", (e) => { const el = e.target.closest("[data-tip]"); if (!el) return; const r = el.getBoundingClientRect(); show(el, r.left + r.width / 2, r.top); });
  root.addEventListener("focusout", hide);
  addEventListener("scroll", () => { if (cur && !tip.hidden) hide(); }, { passive: true });
}
