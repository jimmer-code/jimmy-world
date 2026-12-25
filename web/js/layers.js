// 地球图层数据与配套列表：要闻、股市、航运咽喉、地震；以及底图氛围层（星空、舞台、晨昏、球面明暗、城市灯火）。

import { esc, fmt, CAT, STATUS, ago, bjDateTime, num } from "./util.js";
import { spark } from "./charts.js";
import { topIds } from "./stories.js";
import { worldFills } from "./markets.js";

export const MODES = [
  ["news", "要闻"],
  ["stocks", "股市"],
  ["ships", "航运"],
  ["quakes", "地震"],
];

const ratio = (c) => (num(c.week) != null && num(c.base) ? c.week / c.base : 1);

export function newsItems(ed, lens, col) {
  const top = topIds(ed, lens);
  return (ed.stories || []).filter((s) => num(s.lat) != null && num(s.lng) != null).map((s) => {
    const rank = top.indexOf(s.id);
    return {
      id: s.id, lng: s.lng, lat: s.lat, z: rank >= 0 ? 100 - rank : s.imp,
      r: rank >= 0 ? 9 : 3 + Math.max(0, s.imp - 3) * 0.6,
      color: col.cat[s.cat] || col.accent,
      label: rank >= 0 ? String(rank + 1) : "",
      ring: s.severity === "urgent",
      kind: "story",
      // 地球标题标签：五件大事恒有，其次紧急、再其次重要度 ≥6；pri < 0 不出标签
      title: s.title, rank: rank + 1, cat: s.cat,
      pri: rank >= 0 ? 1000 - rank : s.severity === "urgent" ? 500 + s.imp : s.imp >= 6 ? s.imp : -1,
      tip: `<b>${esc(s.title)}</b><small>${STATUS[s.status] ? `${STATUS[s.status]} · ` : ""}${CAT[s.cat] || ""} · ${esc(s.place || "")}</small>`,
    };
  });
}

export function shipItems(ed, col) {
  return (ed.data?.chokepoints || []).map((c, i) => {
    const r = ratio(c);
    const low = r < 0.85, high = r > 1.15;
    return {
      id: `cp${i}`, idx: i, lng: c.lng, lat: c.lat, z: c.week,
      r: 3 + Math.sqrt(Math.max(0, c.week || 0)) * 0.9,
      color: low ? col.cat.conflict : high ? col.cat.science : col.cat.tech,
      kind: "choke",
      tip: `<b>${esc(c.name_zh || c.name)}</b><span class="num">日均 ${fmt(c.week, 1)} 艘</span> <small>前四周 ${fmt(c.base, 1)} · ${r >= 1 ? "+" : "−"}${Math.abs((r - 1) * 100).toFixed(0)}%</small><small>截至 ${esc(c.asof || "")}（滞后 ${c.lag_days ?? "?"} 天）</small>`,
    };
  });
}

export function quakeItems(ed, col) {
  return (ed.data?.quakes || []).map((q, i) => ({
    id: `qk${i}`, idx: i, lng: q.lng, lat: q.lat, z: q.mag,
    r: 2 + Math.pow(Math.max(0, q.mag - 4), 1.6) * 2.4,
    color: q.depth < 70 ? col.cat.conflict : q.depth < 300 ? col.cat.disaster : col.cat.politics,
    alpha: 0.75,
    ring: q.mag >= 6,
    kind: "quake",
    tip: `<b>M${fmt(q.mag, 1)} · ${esc(q.place_zh || q.place)}</b><small>震源深度 ${fmt(q.depth, 0)} km · ${bjDateTime(q.time)}</small>`,
  }));
}

export function layerFor(mode, ed, lens, col) {
  if (mode === "stocks") {
    const { fills } = worldFills(ed);
    return { items: [], fills };
  }
  if (mode === "ships") return { items: shipItems(ed, col), fills: null };
  if (mode === "quakes") return { items: quakeItems(ed, col), fills: null };
  return { items: newsItems(ed, lens, col), fills: null };
}

export function legendHTML(mode, ed) {
  if (mode === "news") return `<span class="lg-t">圆点颜色 = 类别，数字 = 今日排名，外圈脉动 = 紧急，点标题看详情</span>`;
  if (mode === "stocks") return `<span class="lg-t">各国主要股指涨跌</span><span class="lg-ramp"><i class="down"></i>跌<i class="flat"></i>平<i class="up"></i>涨</span>`;
  if (mode === "ships") {
    const c = ed.data?.chokepoints?.[0];
    return `<span class="lg-t">28 条航运咽喉 7 日均通行量 vs 前四周</span><span class="lg-ramp"><i class="lg-c-conflict"></i>下降 15%+<i class="lg-c-tech"></i>持平<i class="lg-c-science"></i>上升 15%+</span>${c ? `<small>IMF PortWatch · 截至 ${esc(c.asof)}</small>` : ""}`;
  }
  return `<span class="lg-t">近 24 小时 M4.5+ 地震 · ${(ed.data?.quakes || []).length} 次</span><span class="lg-ramp"><i class="lg-c-conflict"></i>浅源<i class="lg-c-disaster"></i>中源<i class="lg-c-politics"></i>深源</span>`;
}

export function chokeHTML(ed) {
  const list = [...(ed.data?.chokepoints || [])].map((c, i) => ({ c, i, r: ratio(c) })).sort((a, b) => Math.abs(b.r - 1) - Math.abs(a.r - 1));
  if (!list.length) return "";
  return `<div class="pane-h"><h3>航运咽喉</h3><span class="sess">IMF PortWatch · 截至 ${esc(list[0].c.asof || "")}</span></div>
    <p class="note">按偏离前四周均值的幅度排序 · 共 ${list.length} 条，点击在地球上定位。</p>
    <ul class="cp-list">${list.map(({ c, i, r }) => `<li><button type="button" data-choke="${i}">
      <span class="cp-n">${esc(c.name_zh || c.name)}</span>
      ${spark(c.spark, { w: 90, h: 22, fill: false, cls: "neutral" })}
      <span class="num">${fmt(c.week, 1)}<small> 艘/日</small></span>
      <span class="chg ${r < 0.97 ? "down" : r > 1.03 ? "up" : "flat"}">${r >= 1 ? "+" : "−"}${Math.abs((r - 1) * 100).toFixed(0)}%</span>
    </button></li>`).join("")}</ul>`;
}

export function quakeHTML(ed, now = Date.now()) {
  const q = [...(ed.data?.quakes || [])].map((x, i) => ({ x, i })).sort((a, b) => b.x.mag - a.x.mag);
  if (!q.length) return "";
  return `<div class="pane-h"><h3>地震</h3><span class="sess">USGS · 近 24 小时 M4.5+</span></div>
    <p class="note">按震级排序 · 共 ${q.length} 次，点击在地球上定位。</p>
    <ul class="qk-list">${q.map(({ x, i }) => `<li><button type="button" data-quake="${i}"><b class="qk-m num${x.mag >= 6 ? " big" : ""}">${fmt(x.mag, 1)}</b><span class="qk-p">${esc(x.place_zh || x.place)}</span><span class="muted">${fmt(x.depth, 0)} km · ${ago(x.time, now)}</span></button></li>`).join("")}</ul>`;
}

/* ---------- 底图氛围层：纯 Canvas 绘制函数，由 globe.js 每帧调用；颜色 c 来自 CSS 变量 ---------- */
const TAU = Math.PI * 2, RAD = Math.PI / 180;
const CLEAR = "rgba(0,0,0,0)";
const cart = (lng, lat) => {
  const l = lng * RAD, p = lat * RAD, c = Math.cos(p);
  return [c * Math.cos(l), c * Math.sin(l), Math.sin(p)];
};

function subsolar(ms) {
  const d = new Date(ms);
  const day = (ms - Date.UTC(d.getUTCFullYear(), 0, 0)) / 864e5;
  const decl = -23.44 * Math.cos((TAU / 365) * (day + 10));
  const hours = d.getUTCHours() + d.getUTCMinutes() / 60 + d.getUTCSeconds() / 3600;
  return [(12 - hours) * 15, decl];
}

// 晨昏带：以太阳对跖点为圆心，按民用 / 航海 / 天文晨昏（太阳在地平线下 0° / 6° / 12° / 18°）逐层加深
const TWILIGHT = [[90, 0.2], [84, 0.24], [78, 0.28], [72, 0.36]];
export function twilight(ms) {
  const sun = subsolar(ms), anti = [sun[0] + 180, -sun[1]];
  return { sun: cart(sun[0], sun[1]), bands: TWILIGHT.map(([r, a]) => [d3.geoCircle().center(anti).radius(r)(), a]) };
}

// 深色舞台的星空：确定性伪随机生成一次点表，按色温与亮度分桶，绘制时随经度视差平移
export function makeStars(w, h) {
  let seed = 7;
  const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296);
  const tint = ["#eef2ff", "#9fc3ff", "#ffd9a8"], buckets = new Map();
  for (let i = 0, n = Math.round((w * h) / 2200); i < n; i++) {
    const x = rnd() * w, y = rnd() * h, m = rnd() ** 3, t = rnd();
    const key = `${t < 0.16 ? 1 : t < 0.26 ? 2 : 0}|${Math.min(3, (m * 4) | 0)}`;
    if (!buckets.has(key)) buckets.set(key, []);
    buckets.get(key).push(x, y, 0.35 + m * 1.05);
  }
  return [...buckets].map(([key, pts]) => {
    const [ti, a] = key.split("|").map(Number);
    return { color: tint[ti], alpha: 0.22 + a * 0.22, glow: a >= 2, pts };
  });
}

export function drawStars(ctx, stars, shift, w) {
  const off = ((shift % w) + w) % w;
  ctx.save();
  for (const b of stars) {
    ctx.fillStyle = b.color;
    for (const [scale, a] of b.glow ? [[4, 0.07], [1, b.alpha]] : [[1, b.alpha]]) {
      ctx.globalAlpha = a;
      ctx.beginPath();
      for (let i = 0; i < b.pts.length; i += 3) {
        const x = (b.pts[i] + off) % w, y = b.pts[i + 1], r = b.pts[i + 2] * scale;
        ctx.moveTo(x + r, y); ctx.arc(x, y, r, 0, TAU);
      }
      ctx.fill();
    }
  }
  ctx.restore();
}

// 只填环形区域：球体本身会盖住内圈，省去整块渐变的光栅化
function ring(ctx, x, y, r0, r1) {
  ctx.beginPath(); ctx.arc(x, y, r1, 0, TAU); ctx.moveTo(x + r0, y); ctx.arc(x, y, r0, 0, TAU, true); ctx.fill();
}

// 3D 舞台：纸面上的投影、大气外辉，以及随经度转动的刻度环
export function drawStage(ctx, cx, cy, R, lon, c) {
  const sh = ctx.createRadialGradient(cx + R * 0.05, cy + R * 0.08, R * 0.86, cx + R * 0.05, cy + R * 0.08, R * 1.16);
  sh.addColorStop(0, c.shadow); sh.addColorStop(1, CLEAR);
  ctx.fillStyle = sh; ring(ctx, cx + R * 0.05, cy + R * 0.08, R * 0.9, R * 1.16);
  const halo = ctx.createRadialGradient(cx, cy, R * 0.97, cx, cy, R * 1.14);
  halo.addColorStop(0, c.atm); halo.addColorStop(0.35, c.atm.replace(/[\d.]+\)$/, (m) => `${parseFloat(m) * 0.35})`)); halo.addColorStop(1, CLEAR);
  ctx.fillStyle = halo; ring(ctx, cx, cy, R * 0.98, R * 1.14);
  const r0 = R * 1.075;
  ctx.strokeStyle = c.ring; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.arc(cx, cy, r0, 0, TAU);
  for (let i = 0; i < 72; i++) {
    const a = (lon + i * 5) * RAD, len = i % 6 ? 4 : 10, ca = Math.cos(a), sa = Math.sin(a);
    ctx.moveTo(cx + ca * r0, cy + sa * r0); ctx.lineTo(cx + ca * (r0 + len), cy + sa * (r0 + len));
  }
  ctx.stroke();
  ctx.setLineDash([2, 6]);
  ctx.beginPath(); ctx.arc(cx, cy, R * 1.19, 0, TAU); ctx.stroke();
  ctx.setLineDash([]);
}

// 平面图：外缘柔影 + 大气描边，让图幅浮在纸面上
export function drawFlatHalo(ctx, path, c) {
  ctx.save();
  ctx.lineJoin = "round";
  ctx.translate(0, 5);
  ctx.beginPath(); path({ type: "Sphere" }); ctx.strokeStyle = c.shadow;
  for (const [lw, a] of [[22, 0.18], [12, 0.3], [5, 0.5]]) { ctx.globalAlpha = a; ctx.lineWidth = lw; ctx.stroke(); }
  ctx.translate(0, -5);
  ctx.beginPath(); path({ type: "Sphere" }); ctx.strokeStyle = c.atm;
  for (const [lw, a] of [[14, 0.25], [6, 0.5]]) { ctx.globalAlpha = a; ctx.lineWidth = lw; ctx.stroke(); }
  ctx.restore();
}

// 球面明暗：左上方主光源的高光与右下方的暗部，加上球缘的大气散射；平面图只留一层柔和的中心受光
export function drawShade(ctx, path, globe, cx, cy, R, c) {
  ctx.beginPath(); path({ type: "Sphere" });
  if (globe) {
    const key = ctx.createRadialGradient(cx - R * 0.4, cy - R * 0.45, 0, cx - R * 0.4, cy - R * 0.45, R * 1.75);
    key.addColorStop(0, c.hi); key.addColorStop(0.42, CLEAR); key.addColorStop(0.7, CLEAR); key.addColorStop(1, c.lo);
    ctx.fillStyle = key; ctx.fill();
    const fres = ctx.createRadialGradient(cx, cy, R * 0.8, cx, cy, R);
    fres.addColorStop(0, CLEAR); fres.addColorStop(1, c.atm);
    ctx.fillStyle = fres; ring(ctx, cx, cy, R * 0.8, R);
    return;
  }
  const hw = R * 2.6;
  ctx.save(); ctx.translate(cx, cy); ctx.scale(1, 0.5);
  const g = ctx.createRadialGradient(0, -hw * 0.2, 0, 0, 0, hw);
  g.addColorStop(0, c.hi); g.addColorStop(0.6, CLEAR);
  ctx.globalAlpha = 0.6; ctx.fillStyle = g; ctx.fill();
  ctx.restore();
}

// cities.json：[lng, lat, 人口等级 1–4] 扁平数组 → 单位向量 + 经纬度
export function cityIndex(d) {
  const p = d?.p || [], n = Math.floor(p.length / 3);
  if (!n) return null;
  const v = new Float32Array(n * 3), ll = new Float32Array(n * 2), w = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    v.set(cart(p[i * 3], p[i * 3 + 1]), i * 3);
    ll[i * 2] = p[i * 3]; ll[i * 2 + 1] = p[i * 3 + 1];
    w[i] = Math.max(1, Math.min(4, p[i * 3 + 2] | 0));
  }
  return { n, v, ll, w };
}

// 夜面城市灯火：按太阳高度角分三档渐亮，按人口等级定大小；深色舞台用加色混合并给大城市加光晕
export function drawLights(ctx, p, C, sun, globe, zb, c) {
  if (!C) return;
  const r = p.rotate(), vc = cart(-r[0], -r[1]);
  const paths = Array.from({ length: 12 }, () => []);
  for (let i = 0; i < C.n; i++) {
    const x = C.v[i * 3], y = C.v[i * 3 + 1], z = C.v[i * 3 + 2];
    const d = x * sun[0] + y * sun[1] + z * sun[2];
    if (d > 0.03 || (globe && x * vc[0] + y * vc[1] + z * vc[2] < 0.08)) continue;
    const xy = p([C.ll[i * 2], C.ll[i * 2 + 1]]);
    if (xy) paths[(C.w[i] - 1) * 3 + (d > -0.05 ? 0 : d > -0.14 ? 1 : 2)].push(xy[0], xy[1]);
  }
  ctx.save();
  if (c.space) ctx.globalCompositeOperation = "lighter";
  ctx.fillStyle = c.lights;
  paths.forEach((pts, k) => {
    const w = ((k / 3) | 0) + 1, a = [0.3, 0.6, 1][k % 3], rad = (0.45 + w * 0.3) * zb;
    for (const [s, al] of w >= 3 && c.space ? [[3.2, a * 0.12], [1, a * 0.9]] : [[1, a * (c.space ? 0.9 : 0.6)]]) {
      if (!pts.length) break;
      ctx.globalAlpha = al;
      ctx.beginPath();
      for (let i = 0; i < pts.length; i += 2) { ctx.moveTo(pts[i] + rad * s, pts[i + 1]); ctx.arc(pts[i], pts[i + 1], rad * s, 0, TAU); }
      ctx.fill();
    }
  });
  ctx.restore();
}
