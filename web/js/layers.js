// 地球图层数据与配套列表：要闻、股市、航运咽喉、地震；以及底图氛围层（星空、舞台、晨昏、球面明暗、城市灯火）。

import { $, esc, fmt, CAT, STATUS, ago, bjDateTime, num, pct, flashTo, reducedMotion } from "./util.js";
import { spark } from "./charts.js";
import { topIds, storyMap, filterStories, ICON } from "./stories.js";
import { worldFills } from "./markets.js";

export function mapColors(host) {
  const cs = getComputedStyle(host);
  const v = (n) => cs.getPropertyValue(n).trim();
  return {
    ocean: v("--g-ocean"), ocean2: v("--g-ocean-2"), ocean3: v("--g-ocean-3"), land: v("--g-land"), border: v("--g-border"),
    grat: v("--g-grat"), night: v("--g-night"), rim: v("--g-rim"), atm: v("--g-atm"), hi: v("--g-hi"), lo: v("--g-lo"),
    shadow: v("--g-shadow"), ring: v("--g-ring"), lights: v("--g-lights"), space: v("--g-stars") === "1", ink: v("--ink"), paper: v("--bg"),
    up: v("--up"), down: v("--down"), flat: v("--muted"), accent: v("--accent"), sel: v("--g-sel"),
    panel: v("--panel"), rule: v("--rule"), sans: v("--sans") || "sans-serif",
    cat: Object.fromEntries(["conflict", "politics", "economy", "tech", "disaster", "society", "science"].map((c) => [c, v(`--c-${c}`)])),
  };
}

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
      title: s.title, rank: rank + 1, cat: s.cat, pic: s.img?.sm || s.img?.src || "",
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
  if (mode === "news") return `<span class="lg-t">点国家或圆点聚焦，点标题看详情 · 数字为今日排名</span>`;
  if (mode === "stocks") return `<span class="lg-t">各国主要股指涨跌</span><span class="lg-ramp"><i class="down"></i>跌<i class="flat"></i>平<i class="up"></i>涨</span>`;
  if (mode === "ships") {
    const c = ed.data?.chokepoints?.[0];
    return `<span class="lg-t">${ed.data.chokepoints.length} 条航运咽喉 7 日均通行量 vs 前四周</span><span class="lg-ramp"><i class="lg-c-conflict"></i>下降 15%+<i class="lg-c-tech"></i>持平<i class="lg-c-science"></i>上升 15%+</span>${c ? `<small>IMF PortWatch · 截至 ${esc(c.asof)}</small>` : ""}`;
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

// 地图与列表共用版次内的原始 ID。航运与地震列表各自排序，不能按 DOM 顺序定位。
export function bindMapFocus(globe, state, { setMode, renderNews, closeStory, toast }) {
  const bar = $("mapFocus");
  let point = null, dismissNotice;

  function markRows() {
    for (const entry of document.querySelectorAll("[data-locate], [data-choke], [data-quake]")) {
      const { locate, choke, quake } = entry.dataset;
      const id = locate != null ? Number(locate) : choke != null ? "cp" + choke : "qk" + quake;
      if (id === point?.id) entry.setAttribute("aria-current", "location");
      else entry.removeAttribute("aria-current");
    }
  }

  function clear() {
    point = null;
    markRows();
    dismissNotice?.();
    bar.hidden = true;
    bar.replaceChildren();
    $("legend").hidden = false;
    globe.reset();
  }

  function fly() {
    if (!point) return;
    globe.select(point.id);
    globe.flyTo(point.lng, point.lat, point.zoom);
  }

  function show(item, title, info, actions, zoom) {
    dismissNotice?.();
    point = { id: item.id, lng: item.lng, lat: item.lat, zoom, title };
    bar.innerHTML = `<div><strong>${esc(title)}</strong><span>${esc(info)}</span></div>
      ${actions}<button type="button" class="ib" data-zoom="reset" aria-label="清除聚焦，回到全球" title="回到全球">${ICON.x}</button>`;
    $("legend").hidden = true;
    bar.hidden = false;
    markRows();
    fly();
  }

  function country(item) {
    const { iso, zh } = item;
    const count = filterStories(state.ed, `country:${iso}`).length;
    const asset = worldFills(state.ed).byIso.get(iso);
    const info = asset ? `${asset.name} ${fmt(asset.price, 2)}  ${pct(asset.change_pct)}` : `本期 ${count} 条相关要闻`;
    const panel = iso === "CHN" ? "#paneA" : iso === "USA" ? "#paneUS" : "#paneG";
    const target = panel === "#paneG" ? `#paneG [data-keywords~="${CSS.escape(iso)}"]` : panel;
    const market = asset && document.querySelector(target + ":not([hidden])")
      ? `<button data-jump="${esc(target)}">行情</button>` : "";
    const news = count ? `<button data-filter="country:${esc(iso)}">看要闻</button>` : "";
    show({ ...item, id: iso }, zh || iso, info, market + news, 1.65);
  }

  function storyRow(id) {
    if (!$("grid").querySelector(`[data-story="${id}"]`)) {
      state.filter = "all";
      renderNews();
    }
    return $("grid").querySelector(`[data-story="${id}"]`)?.closest(".card, li");
  }

  function locate(kind, id, scroll = true) {
    const isStory = kind === "story", ship = kind === "choke";
    const item = isStory ? storyMap(state.ed).get(id) : state.ed.data[ship ? "chokepoints" : "quakes"][id];
    if (!item || num(item.lat) == null || num(item.lng) == null) return false;
    setMode(isStory ? "news" : ship ? "ships" : "quakes");
    if (isStory) {
      const related = state.ed.threads?.some((t) => t.id === item.thread) ? `<button data-related="${esc(item.thread)}">同主线</button>` : "";
      show(item, item.place || item.country || "要闻", item.title,
        `<button data-show-story="${id}">看要闻</button>${related}`, 1.85);
    } else {
      const name = ship ? item.name_zh || item.name : item.place_zh || item.place;
      const info = ship ? `日均 ${fmt(item.week, 1)} 艘 · 前四周 ${fmt(item.base, 1)} 艘` :
        `M${fmt(item.mag, 1)} · 深度 ${fmt(item.depth, 0)} km · ${bjDateTime(item.time)}`;
      show({ ...item, id: (ship ? "cp" : "qk") + id }, name, info,
        `<button data-jump="[data-${kind}='${id}']">查看列表</button>`, 3);
    }
    if (scroll) {
      bar.querySelector("button").focus({ preventScroll: true });
      $("globe").scrollIntoView({ behavior: reducedMotion() ? "instant" : "smooth", block: "nearest" });
    }
    return true;
  }

  function navigate({ kind, id, target }) {
    closeStory();
    if (kind === "thread") {
      const thread = $("th-" + id);
      if (!thread) return;
      thread.open = true;
      thread.querySelector("summary").focus({ preventScroll: true });
      flashTo(thread, { block: "start", scrollEl: thread.querySelector("summary") });
    } else if (kind === "story") {
      const row = storyRow(id);
      row?.querySelector("[data-story]").focus({ preventScroll: true });
      flashTo(row);
      if (locate(kind, id, false)) {
        dismissNotice = toast("已定位到" + point.title, {
          action: { label: "查看地图", fn: () => locate(kind, id) },
        });
      }
    } else if (kind === "data") {
      flashTo(target);
    } else {
      locate(kind, id);
    }
  }

  bar.addEventListener("click", (event) => {
    const button = event.target.closest("[data-show-story]");
    if (button) flashTo(storyRow(Number(button.dataset.showStory)));
  });
  return { clear, fly, country, locate, navigate, markRows, get current() { return point; } };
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

/* ---------- 要闻标签：标题截断、照片卡 ---------- */
export const clipTitle = (t, n) => {
  const cs = [...String(t || "")];
  if (cs.length <= n) return cs.join("");
  for (let i = n - 1; i >= 6; i--) if (/[\s，、：:；,]/.test(cs[i])) return cs.slice(0, i).join("");
  return cs.slice(0, n - 1).join("") + "…";
};

export const boxHit = (a, b, m) => a.x < b.x + b.w + m && b.x < a.x + a.w + m && a.y < b.y + b.h + m && b.y < a.y + a.h + m;
export const circHit = (c, b) => Math.hypot(c.x - Math.max(b.x, Math.min(c.x, b.x + b.w)), c.y - Math.max(b.y, Math.min(c.y, b.y + b.h))) < c.r;

// 紧贴圆点的位置用窄卡（圆点自带排名数字），带引线的位置用加排名徽标的宽卡
export function slots(a, wn, wl, h, outward) {
  const g = a.r + 5, L = 18, step = h + 5;
  const R = (dy, lead) => ({ x: a.x + g + (lead ? L : 0), y: a.y - h / 2 + dy, w: lead ? wl : wn, h, lead });
  const Lf = (dy, lead) => ({ x: a.x - g - (lead ? L : 0) - (lead ? wl : wn), y: a.y - h / 2 + dy, w: lead ? wl : wn, h, lead });
  const [A, B] = outward ? [Lf, R] : [R, Lf];
  const out = [A(0), B(0)];
  for (const st of [1, 2, 3, 4]) {
    for (const sg of [-1, 1]) out.push(A(sg * st * step, 1), B(sg * st * step, 1));
    if (st === 1) out.push({ x: a.x - wl / 2, y: a.y - g - 14 - h, w: wl, h, lead: 1 }, { x: a.x - wl / 2, y: a.y + g + 14, w: wl, h, lead: 1 });
  }
  return out;
}

// 照片卡候选位：先贴近圆点、朝球外一侧，再到上下，最后放远一圈
export function photoSlots(a, w, h, outward) {
  const out = [];
  for (const L of [20, 64]) {
    const g = a.r + L;
    const R = (dy) => ({ x: a.x + g, y: a.y - h / 2 + dy * h, w, h, lead: 1 });
    const Lf = (dy) => ({ x: a.x - g - w, y: a.y - h / 2 + dy * h, w, h, lead: 1 });
    const V = (sg, dx) => ({ x: a.x - w / 2 + dx * w, y: sg < 0 ? a.y - g - h : a.y + g, w, h, lead: 1 });
    const [A, B] = outward ? [Lf, R] : [R, Lf];
    out.push(A(0), A(-0.45), A(0.45), V(-1, 0), V(1, 0), B(0), A(-0.9), A(0.9), B(-0.45), B(0.45), V(-1, -0.4), V(-1, 0.4), V(1, -0.4), V(1, 0.4), B(-0.9), B(0.9));
  }
  return out;
}

// 新闻配图按需加载；未就绪或失败返回 null，标签退回纯文字
export function picLoader(onReady) {
  const pics = new Map();
  return (src) => {
    if (!src) return null;
    let p = pics.get(src);
    if (!p) {
      p = { img: new Image(), ok: false };
      pics.set(src, p);
      p.img.decoding = "async";
      p.img.onload = () => { p.ok = p.img.naturalWidth > 0 && p.img.naturalHeight > 0; if (p.ok) onReady(); };
      p.img.src = src;
    }
    return p.ok ? p.img : null;
  };
}

const box = (ctx, x, y, w, h, r) => { ctx.beginPath(); if (ctx.roundRect) ctx.roundRect(x, y, w, h, r); else ctx.rect(x, y, w, h); };

function drawCover(ctx, img, x, y, w, h, r) {
  const k = Math.max(w / img.naturalWidth, h / img.naturalHeight);
  const sw = w / k, sh = h / k;
  ctx.save();
  box(ctx, x, y, w, h, r); ctx.clip();
  ctx.drawImage(img, (img.naturalWidth - sw) / 2, (img.naturalHeight - sh) * 0.35, sw, sh, x, y, w, h);
  ctx.restore();
}

function wrapTitle(t, width, measure) {
  const lines = [""];
  let w = 0;
  // 数字、英文词与紧跟的标点单位不拆行
  for (const ch of String(t || "").match(/[A-Za-z0-9.,%+-]+|[^]/gu) || []) {
    const cw = measure(ch);
    if (w && w + cw > width) {
      if (lines.length === 2) { lines[1] = `${lines[1].slice(0, -1)}…`; break; }
      lines.push(""); w = 0;
      if (ch === " ") continue;
    }
    lines[lines.length - 1] += ch; w += cw;
  }
  return lines;
}

export function drawPill(ctx, L, on, color, c) {
  const { b } = L, h = b.h;
  ctx.save();
  ctx.shadowColor = "rgba(0,0,0,.14)"; ctx.shadowBlur = 8; ctx.shadowOffsetY = 2;
  box(ctx, b.x, b.y, b.w, b.h, h / 2);
  ctx.fillStyle = on ? c.ink : c.panel; ctx.fill();
  ctx.restore();
  if (!on) { ctx.strokeStyle = c.rule; ctx.lineWidth = 1; ctx.stroke(); }
  const my = b.y + h / 2;
  if (L.pic) drawCover(ctx, L.pic, b.x + 4, b.y + 4, 32, h - 8, (h - 8) / 2);
  else if (L.mark) {
    ctx.beginPath();
    if (L.mark === "badge") ctx.arc(b.x + h / 2, my, h / 2 - 4, 0, TAU); else ctx.arc(b.x + 11, my, 3.5, 0, TAU);
    ctx.fillStyle = color; ctx.fill();
  }
  ctx.textBaseline = "middle"; ctx.textAlign = "center";
  if (L.mark === "badge") {
    ctx.font = `600 10px "JetBrains Mono", ui-monospace, monospace`; ctx.fillStyle = "#fff";
    ctx.fillText(String(L.a.it.rank), b.x + h / 2, my + 0.5);
  }
  ctx.font = L.font; ctx.textAlign = "left"; ctx.fillStyle = on ? c.paper : c.ink;
  ctx.fillText(L.text, b.x + (L.pic ? 42 : L.mark === "badge" ? h + 2 : L.mark ? 19 : 10), my + 0.5);
}

export function drawPhotoCard(ctx, { a, b, pic }, on, color, c, textW) {
  const pad = 3;
  ctx.save();
  ctx.shadowColor = "rgba(0,0,0,.24)"; ctx.shadowBlur = 16; ctx.shadowOffsetY = 5;
  box(ctx, b.x, b.y, b.w, b.h, 11); ctx.fillStyle = on ? c.ink : c.panel; ctx.fill();
  ctx.restore();
  const x = b.x + pad, y = b.y + pad, w = b.w - pad * 2, h = b.h - pad * 2;
  drawCover(ctx, pic, x, y, w, h, 8);
  const g = ctx.createLinearGradient(0, y + h * 0.28, 0, y + h);
  g.addColorStop(0, "rgba(10,12,16,0)"); g.addColorStop(0.5, "rgba(10,12,16,.62)"); g.addColorStop(1, "rgba(10,12,16,.8)");
  box(ctx, x, y, w, h, 8); ctx.fillStyle = g; ctx.fill();
  const font = `600 12.5px ${c.sans}`;
  const lines = wrapTitle(a.it.title, w - 16, (ch) => textW(ch, font));
  ctx.font = font; ctx.textAlign = "left"; ctx.textBaseline = "middle"; ctx.fillStyle = "#fff";
  lines.forEach((t, i) => ctx.fillText(t, x + 8, y + h - 14 - (lines.length - 1 - i) * 17, w - 16));
  if (a.it.rank > 0) {
    ctx.beginPath(); ctx.arc(x + 14, y + 14, 9, 0, TAU); ctx.fillStyle = color; ctx.fill();
    ctx.font = `600 11px "JetBrains Mono", ui-monospace, monospace`; ctx.textAlign = "center"; ctx.fillStyle = "#fff";
    ctx.fillText(String(a.it.rank), x + 14, y + 14.5);
  }
}
