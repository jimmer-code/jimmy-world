// 交互式地球：Canvas 2D + d3-geo（全局 d3，来自 vendor/d3-geo.min.js）。
// 正射投影的 3D 地球与 Natural Earth 平面图两种视角；拖拽旋转 / 平移、滚轮与双指缩放、点击拾取、悬停提示、
// 实时晨昏线（分层柔化）与夜面城市灯火、海底等深分层、主光源球面明暗与大气辉光；空闲时缓慢自转，
// 离开视口或页面隐藏时停止绘制。颜色全部读 CSS 变量。

import { reducedMotion } from "./util.js";
import { twilight, makeStars, drawStars, drawStage, drawFlatHalo, drawShade, cityIndex, drawLights } from "./layers.js";

const TAU = Math.PI * 2;
const MIN_K = 0.85, MAX_K = 9;
const AUTO_DEG_PER_S = 4;
const IDLE_MS = 9000;
const AMBIENT_FRAME_MS = 30; // 只有自转或脉冲时最多约 30fps，且绘制至多占一半时间；拖动、飞行、淡入不限

export function createGlobe(host, { onPick, onHover } = {}) {
  const canvas = document.createElement("canvas");
  canvas.className = "globe-cv";
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", "可拖动旋转的交互式地球");
  host.prepend(canvas);
  const ctx = canvas.getContext("2d");
  const tip = host.querySelector(".gtip");

  const ortho = d3.geoProjectionMutator(() => d3.geoOrthographicRaw)().clipAngle(90).precision(0.6);
  const flat = d3.geoProjectionMutator(() => d3.geoNaturalEarth1Raw)().precision(0.6);
  const graticule = d3.geoGraticule().step([20, 20])();
  const sphere = { type: "Sphere" };

  const s = {
    view: "globe", w: 0, h: 0, dpr: 1, k: 1, rot: [-105, -22], pan: [0, 0],
    countries: null, bathy: null, cities: null, stars: null, nightKey: -1, night: null, layer: { mode: "news", items: [], fills: null },
    sel: null, hover: null, hl: null, auto: !reducedMotion(), lastInput: 0, anim: null,
    visible: true, raf: 0, last: 0, hits: [], col: {}, dirty: true,
    lab: new Map(), labHits: [], fading: false, lastDraw: 0, drawMs: 0, ui: [], uiT: -1e9,
  };

  const proj = () => (s.view === "globe" ? ortho : flat);

  function readColors() {
    const cs = getComputedStyle(host);
    const v = (n) => cs.getPropertyValue(n).trim();
    s.col = {
      ocean: v("--g-ocean"), ocean2: v("--g-ocean-2"), ocean3: v("--g-ocean-3"), land: v("--g-land"), border: v("--g-border"),
      grat: v("--g-grat"), night: v("--g-night"), rim: v("--g-rim"), atm: v("--g-atm"), hi: v("--g-hi"), lo: v("--g-lo"),
      shadow: v("--g-shadow"), ring: v("--g-ring"), lights: v("--g-lights"), space: v("--g-stars") === "1", ink: v("--ink"), paper: v("--bg"),
      up: v("--up"), down: v("--down"), flat: v("--muted"), accent: v("--accent"), sel: v("--g-sel"),
      panel: v("--panel"), rule: v("--rule"), sans: v("--sans") || "sans-serif",
      cat: Object.fromEntries(["conflict", "politics", "economy", "tech", "disaster", "society", "science"].map((c) => [c, v(`--c-${c}`)])),
    };
    textW.cache.clear();
    s.stars = s.col.space ? makeStars(s.w, s.h) : null;
    s.dirty = true;
  }

  function fit() {
    const r = host.getBoundingClientRect();
    s.w = Math.max(1, Math.round(r.width));
    s.h = Math.max(1, Math.round(r.height));
    s.dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(s.w * s.dpr);
    canvas.height = Math.round(s.h * s.dpr);
    canvas.style.width = `${s.w}px`;
    canvas.style.height = `${s.h}px`;
    if (s.col.space) s.stars = makeStars(s.w, s.h);
    s.uiT = -1e9;
    s.dirty = true;
  }

  function configure() {
    const p = proj();
    if (s.view === "globe") {
      const base = Math.min(s.w, s.h) * 0.46;
      p.scale(base * s.k).translate([s.w / 2 + s.pan[0], s.h / 2 + s.pan[1]]).rotate([s.rot[0], s.rot[1], 0]);
    } else {
      const base = Math.min(s.w / 5.6, s.h / 2.9);
      p.scale(base * s.k).translate([s.w / 2 + s.pan[0], s.h / 2 + s.pan[1]]).rotate([s.rot[0], 0, 0]);
    }
    return p;
  }

  function draw(now) {
    const c = s.col;
    const p = configure();
    const path = d3.geoPath(p, ctx);
    ctx.setTransform(s.dpr, 0, 0, s.dpr, 0, 0);
    ctx.clearRect(0, 0, s.w, s.h);
    const globe = s.view === "globe";
    const [cx, cy] = p.translate();
    const R = p.scale();

    if (s.stars) drawStars(ctx, s.stars, globe ? s.rot[0] * 0.6 : s.rot[0] * 0.3 + s.pan[0] * 0.12, s.w);

    if (globe) drawStage(ctx, cx, cy, R, s.rot[0], c);
    else drawFlatHalo(ctx, path, c);
    ctx.beginPath(); path(sphere); ctx.fillStyle = c.ocean; ctx.fill();

    if (s.bathy) {
      for (const [i, layer] of s.bathy.entries()) {
        ctx.beginPath(); path(layer); ctx.fillStyle = i ? c.ocean3 : c.ocean2; ctx.fill();
      }
    }
    ctx.beginPath(); path(graticule); ctx.strokeStyle = c.grat; ctx.lineWidth = 0.6; ctx.stroke();

    if (s.countries) {
      const fills = s.layer.fills;
      // 国界只投影一次，填充与描边共用同一个 Path2D
      const land = new Path2D();
      d3.geoPath(p, land)(s.countries);
      ctx.fillStyle = c.land; ctx.fill(land);
      if (fills) {
        for (const f of s.countries.features) {
          const val = fills.get(f.properties.iso);
          if (val == null) continue;
          const a = Math.min(1, 0.25 + Math.abs(val) / 2.2);
          ctx.beginPath(); path(f);
          ctx.globalAlpha = a;
          ctx.fillStyle = Math.abs(val) < 0.005 ? c.flat : val > 0 ? c.up : c.down;
          ctx.fill();
          ctx.globalAlpha = 1;
        }
      }
      ctx.strokeStyle = c.border; ctx.lineWidth = 0.5; ctx.stroke(land);
      if (s.hover?.kind === "country") {
        ctx.beginPath(); path(s.hover.feature); ctx.strokeStyle = c.ink; ctx.lineWidth = 1.2; ctx.stroke();
      }
    }

    // 晨昏线：以太阳直射点的对跖点为圆心的多层半球叠加，晨昏带由浅入深
    const minute = Math.floor(Date.now() / 60e3);
    if (s.nightKey !== minute) { s.nightKey = minute; s.night = twilight(Date.now()); }
    const night = s.night;
    ctx.fillStyle = c.night;
    for (const [g, a] of night.bands) { ctx.beginPath(); path(g); ctx.globalAlpha = a; ctx.fill(); }
    ctx.globalAlpha = 1;

    drawShade(ctx, path, globe, cx, cy, R, c);
    drawLights(ctx, p, s.cities, night.sun, globe, Math.sqrt(Math.min(s.k, 4)) * (s.w < 560 ? 0.8 : 1), c);

    ctx.beginPath(); path(sphere); ctx.strokeStyle = c.rim; ctx.lineWidth = 1; ctx.stroke();

    drawMarkers(p, now);
  }

  function visibleAt(p, lng, lat) {
    if (s.view !== "globe") return true;
    const r = p.rotate();
    return d3.geoDistance([lng, lat], [-r[0], -r[1]]) < Math.PI / 2 - 0.02;
  }

  function drawMarkers(p, now) {
    const c = s.col;
    const { mode, items } = s.layer;
    s.hits = [];
    const anchors = [], obst = [];
    const zoomBoost = Math.sqrt(Math.min(s.k, 4));
    const list = [...items].sort((a, b) => (a.z || 0) - (b.z || 0));
    const pulse = reducedMotion() ? 0.5 : (now % 2000) / 2000;
    for (const it of list) {
      if (!visibleAt(p, it.lng, it.lat)) continue;
      const xy = p([it.lng, it.lat]);
      if (!xy) continue;
      const [x, y] = xy;
      const r = it.r * (mode === "news" ? 1 : zoomBoost * 0.8 + 0.2);
      const isSel = s.sel != null && it.id === s.sel;
      const isHl = (s.hl != null && it.id === s.hl) || (s.hover?.kind === "item" && s.hover.item === it);
      const color = it.color || c.accent;
      if (it.ring && !isSel) {
        ctx.beginPath(); ctx.arc(x, y, r + 3 + pulse * 10, 0, TAU);
        ctx.strokeStyle = color; ctx.globalAlpha = 0.55 * (1 - pulse); ctx.lineWidth = 1.5; ctx.stroke(); ctx.globalAlpha = 1;
      }
      ctx.beginPath(); ctx.arc(x, y, r, 0, TAU);
      ctx.fillStyle = color; ctx.globalAlpha = it.alpha ?? 0.9; ctx.fill(); ctx.globalAlpha = 1;
      ctx.lineWidth = isSel || isHl ? 2 : 1; ctx.strokeStyle = isSel || isHl ? c.sel : c.paper; ctx.stroke();
      if (isSel) {
        ctx.beginPath(); ctx.arc(x, y, r + 5, 0, TAU); ctx.strokeStyle = c.sel; ctx.lineWidth = 1.5; ctx.stroke();
      }
      if (it.label) {
        ctx.font = `600 ${it.label.length > 1 ? 10 : 11}px "JetBrains Mono", ui-monospace, monospace`;
        ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillStyle = "#fff";
        ctx.fillText(it.label, x, y + 0.5);
      }
      s.hits.push({ it, x, y, r: Math.max(r, 7) + 3 });
      if (mode !== "news") continue;
      if (it.label) obst.push({ x, y, r: r + 2 });
      if (it.pri >= 0 || it.id === s.sel) anchors.push({ it, x, y, r, fade: limbFade(p, it) });
    }
    drawLabels(anchors, obst, now);
  }

  /* ---------- 标题标签：贪心放置 + 上一帧位置优先（迟滞），互不重叠、避开控件与排名圆点 ---------- */
  function textW(t, font) {
    const key = font + t;
    let w = textW.cache.get(key);
    if (w == null) { ctx.font = font; w = ctx.measureText(t).width; textW.cache.set(key, w); }
    return w;
  }
  textW.cache = new Map();

  const clipTitle = (t, n) => {
    const cs = [...String(t || "")];
    if (cs.length <= n) return cs.join("");
    for (let i = n - 1; i >= 6; i--) if (/[\s，、：:；,]/.test(cs[i])) return cs.slice(0, i).join("");
    return cs.slice(0, n - 1).join("") + "…";
  };

  // 3D 视角下越靠近球缘越淡（66° 起渐隐，80° 外不出标签）；平面图恒为 1
  function limbFade(p, it) {
    if (s.view !== "globe") return 1;
    const r = p.rotate();
    const d = d3.geoDistance([it.lng, it.lat], [-r[0], -r[1]]);
    return Math.max(0, Math.min(1, (1.4 - d) / 0.25));
  }

  function uiRects(now) {
    if (now - s.uiT < 800) return s.ui;
    s.uiT = now;
    const hr = host.getBoundingClientRect();
    s.ui = [...host.querySelectorAll(".g-modes, .g-ctrl, .g-legend")].map((e) => e.getBoundingClientRect())
      .filter((r) => r.width && r.height).map((r) => ({ x: r.left - hr.left, y: r.top - hr.top, w: r.width, h: r.height }));
    return s.ui;
  }

  const boxHit = (a, b, m) => a.x < b.x + b.w + m && b.x < a.x + a.w + m && a.y < b.y + b.h + m && b.y < a.y + a.h + m;
  const circHit = (c, b) => Math.hypot(c.x - Math.max(b.x, Math.min(c.x, b.x + b.w)), c.y - Math.max(b.y, Math.min(c.y, b.y + b.h))) < c.r;

  // 紧贴圆点的位置用窄卡（圆点自带排名数字），带引线的位置用加排名徽标的宽卡
  function slots(a, wn, wl, h, outward) {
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

  function drawLabels(anchors, obst, now) {
    const dt = Math.min(120, now - (s.lastDraw || now));
    s.lastDraw = now;
    s.labHits = [];
    s.fading = false;
    if (!anchors.length) { s.lab.clear(); return; }
    const c = s.col;
    const small = s.w < 560;
    const h = small ? 22 : 24, n = small ? 11 : 15;
    const fs = small ? 12 : 12.5;
    const max = small ? (s.w < 420 ? 4 : 5) : Math.max(5, Math.min(9, Math.round(Math.min(s.w, s.h) / 95)));
    const ui = uiRects(now), m = 8;
    const [cx] = proj().translate();
    const placed = [];
    const free = (b) => b.x >= m && b.y >= m && b.x + b.w <= s.w - m && b.y + b.h <= s.h - m
      && !placed.some((o) => boxHit(b, o.b, 4)) && !ui.some((u) => boxHit(b, u, 6)) && !obst.some((o) => circHit(o, b));
    const pri = (it) => (it.id === s.sel ? 1e4 : it.pri);
    anchors.sort((x, y) => pri(y.it) - pri(x.it));
    for (const a of anchors) {
      if (placed.length >= max) break;
      if (a.fade < 0.3) continue;
      const it = a.it;
      const text = clipTitle(it.title, n);
      const rank = it.rank > 0;
      const font = `${rank ? 600 : 500} ${fs}px ${c.sans}`;
      const tw = Math.ceil(textW(text, font));
      const opts = slots(a, tw + (rank ? 10 : 19) + 10, tw + (rank ? h + 2 : 19) + 10, h, a.x < cx);
      const prev = s.lab.get(it.id);
      const order = prev && opts[prev.k] ? [prev.k, ...opts.keys()] : [...opts.keys()];
      const k = order.find((i) => free(opts[i]));
      if (k == null) continue;
      const b = opts[k];
      placed.push({ a, b, k, text, font, mark: rank ? (b.lead ? "badge" : "") : "dot", alpha: prev ? prev.alpha : 0 });
    }
    const next = new Map();
    const hot = (id) => id === s.sel || id === s.hl || (s.hover?.kind === "item" && s.hover.item.id === id);
    for (const L of placed) {
      L.alpha = reducedMotion() ? 1 : Math.min(1, L.alpha + dt / 220);
      if (L.alpha < 1) s.fading = true;
      next.set(L.a.it.id, { k: L.k, alpha: L.alpha });
      const { a, b } = L;
      const color = a.it.color || c.accent;
      const on = hot(a.it.id);
      ctx.globalAlpha = L.alpha * a.fade;
      if (b.lead) {
        const ex = Math.max(b.x, Math.min(a.x, b.x + b.w)), ey = Math.max(b.y, Math.min(a.y, b.y + b.h));
        const d = Math.hypot(ex - a.x, ey - a.y) || 1;
        ctx.beginPath(); ctx.moveTo(a.x + ((ex - a.x) / d) * (a.r + 1.5), a.y + ((ey - a.y) / d) * (a.r + 1.5)); ctx.lineTo(ex, ey);
        ctx.strokeStyle = on ? c.ink : c.flat; ctx.lineWidth = 1; ctx.stroke();
      }
      ctx.save();
      ctx.shadowColor = "rgba(0,0,0,.14)"; ctx.shadowBlur = 8; ctx.shadowOffsetY = 2;
      ctx.beginPath(); ctx.roundRect ? ctx.roundRect(b.x, b.y, b.w, b.h, h / 2) : ctx.rect(b.x, b.y, b.w, b.h);
      ctx.fillStyle = on ? c.ink : c.panel; ctx.fill();
      ctx.restore();
      if (!on) { ctx.strokeStyle = c.rule; ctx.lineWidth = 1; ctx.stroke(); }
      const my = b.y + h / 2;
      if (L.mark) {
        ctx.beginPath();
        if (L.mark === "badge") ctx.arc(b.x + h / 2, my, h / 2 - 4, 0, TAU); else ctx.arc(b.x + 11, my, 3.5, 0, TAU);
        ctx.fillStyle = color; ctx.fill();
      }
      ctx.textBaseline = "middle"; ctx.textAlign = "center";
      if (L.mark === "badge") {
        ctx.font = `600 10px "JetBrains Mono", ui-monospace, monospace`; ctx.fillStyle = "#fff";
        ctx.fillText(String(a.it.rank), b.x + h / 2, my + 0.5);
      }
      ctx.font = L.font; ctx.textAlign = "left"; ctx.fillStyle = on ? c.paper : c.ink;
      ctx.fillText(L.text, b.x + (L.mark === "badge" ? h + 2 : L.mark ? 19 : 10), my + 0.5);
      ctx.globalAlpha = 1;
      s.labHits.push({ it: a.it, b });
    }
    s.lab = next;
  }

  function frame(now) {
    s.raf = 0;
    if (!s.visible || document.hidden) return;
    const ambient = !s.anim && !s.dirty && !s.dragging && !s.fading;
    if (ambient && now - s.last < Math.max(AMBIENT_FRAME_MS, s.drawMs * 2)) { schedule(); return; }
    const dt = s.last ? Math.min(120, now - s.last) : 16;
    s.last = now;
    let active = false;
    if (s.anim) {
      const a = s.anim;
      const t = Math.min(1, (now - a.t0) / a.dur);
      const e = d3.easeCubicInOut(t);
      const r = a.interp(e);
      s.rot = [-r[0], -r[1]];
      s.k = a.k0 + (a.k1 - a.k0) * e;
      s.pan = [a.pan0[0] * (1 - e), a.pan0[1] * (1 - e)];
      if (t >= 1) s.anim = null;
      active = true;
    } else if (s.auto && s.view === "globe" && now - s.lastInput > IDLE_MS && s.sel == null && !tip?.classList.contains("pin")) {
      s.rot[0] += (AUTO_DEG_PER_S * dt) / 1000;
      active = true;
    }
    const hasPulse = !reducedMotion() && s.layer.items.some((i) => i.ring);
    if (active || s.dirty || hasPulse || s.fading) {
      const t0 = performance.now();
      draw(now);
      s.drawMs = performance.now() - t0;
      s.dirty = false;
    }
    if (active || hasPulse || s.dragging || s.fading) schedule();
  }

  function schedule() {
    if (!s.raf) s.raf = requestAnimationFrame(frame);
  }
  const redraw = () => { s.dirty = true; schedule(); };

  /* ---------- 交互 ---------- */
  const pointers = new Map();
  let drag = null, pinch = null, moved = false;

  function localXY(e) {
    const r = canvas.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  }

  canvas.addEventListener("pointerdown", (e) => {
    canvas.setPointerCapture?.(e.pointerId);
    pointers.set(e.pointerId, localXY(e));
    s.anim = null;
    s.lastInput = performance.now();
    moved = false;
    if (pointers.size === 1) {
      drag = { xy: localXY(e), rot: [...s.rot], pan: [...s.pan], touch: e.pointerType === "touch" };
    } else if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), k: s.k };
      drag = null;
    }
    s.dragging = true;
    schedule();
  });

  canvas.addEventListener("pointermove", (e) => {
    const xy = localXY(e);
    if (pointers.has(e.pointerId)) pointers.set(e.pointerId, xy);
    if (pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      s.k = clampK(pinch.k * (Math.hypot(a[0] - b[0], a[1] - b[1]) / (pinch.d || 1)));
      s.lastInput = performance.now();
      redraw();
      return;
    }
    if (drag) {
      const dx = xy[0] - drag.xy[0], dy = xy[1] - drag.xy[1];
      if (Math.abs(dx) + Math.abs(dy) > 3) moved = true;
      if (s.view === "globe") {
        const deg = 90 / (proj().scale() || 1);
        s.rot = [drag.rot[0] + dx * deg * 1.3, drag.touch ? drag.rot[1] : Math.max(-80, Math.min(80, drag.rot[1] - dy * deg * 1.3))];
      } else {
        s.pan = [drag.pan[0] + dx, drag.touch ? drag.pan[1] : drag.pan[1] + dy];
      }
      s.lastInput = performance.now();
      hideTip();
      redraw();
      return;
    }
    if (e.pointerType === "mouse") hoverAt(xy);
  });

  function endPointer(e) {
    const wasDrag = drag && moved;
    pointers.delete(e.pointerId);
    if (pointers.size < 2) pinch = null;
    if (pointers.size === 0) {
      if (e.type === "pointerup" && !wasDrag && !pinch) pickAt(localXY(e), e.pointerType);
      drag = null;
      s.dragging = false;
    }
  }
  canvas.addEventListener("pointerup", endPointer);
  canvas.addEventListener("pointercancel", endPointer);
  canvas.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse" && !tip?.classList.contains("pin")) { s.hover = null; hideTip(); redraw(); } });

  // 滚轮默认留给页面滚动：按住 Ctrl/⌘，或刚与地球交互过（4 秒内）才缩放
  let hintTimer = 0;
  canvas.addEventListener("wheel", (e) => {
    if (!e.ctrlKey && !e.metaKey && performance.now() - s.lastInput > 4000) {
      const hint = host.querySelector(".ghint");
      if (hint) { hint.hidden = false; clearTimeout(hintTimer); hintTimer = setTimeout(() => { hint.hidden = true; }, 1600); }
      return;
    }
    e.preventDefault();
    s.anim = null;
    s.k = clampK(s.k * Math.exp(-e.deltaY * 0.0015));
    s.lastInput = performance.now();
    redraw();
  }, { passive: false });

  const clampK = (k) => Math.max(MIN_K, Math.min(MAX_K, k));

  function hitItem(xy, pad = 0) {
    for (let i = s.labHits.length - 1; i >= 0; i--) {
      const { it, b } = s.labHits[i];
      if (xy[0] >= b.x && xy[0] <= b.x + b.w && xy[1] >= b.y && xy[1] <= b.y + b.h) return { it };
    }
    let best = null, bd = Infinity;
    for (const h of s.hits) {
      const d = Math.hypot(h.x - xy[0], h.y - xy[1]);
      if (d <= Math.max(h.r, pad) && d < bd) { best = h; bd = d; }
    }
    return best;
  }

  function hitCountry(xy) {
    if (!s.countries || !s.layer.fills) return null;
    const ll = proj().invert(xy);
    if (!ll || !Number.isFinite(ll[0])) return null;
    if (s.view === "globe" && !visibleAt(proj(), ll[0], ll[1])) return null;
    return s.countries.features.find((f) => s.layer.fills.has(f.properties.iso) && d3.geoContains(f, ll)) || null;
  }

  function hoverAt(xy) {
    if (tip?.classList.contains("pin")) return; // 已钉住的信息卡不随悬停改变，点空白处收起
    const h = hitItem(xy);
    let next = null;
    if (h) next = { kind: "item", item: h.it };
    else {
      const f = hitCountry(xy);
      if (f) next = { kind: "country", feature: f };
    }
    const changed = next?.item !== s.hover?.item || next?.feature !== s.hover?.feature;
    s.hover = next;
    canvas.style.cursor = next ? "pointer" : "grab";
    if (next) showTip(xy, next.kind === "item" ? next.item.tip : onHover?.("country", next.feature.properties));
    else hideTip();
    if (changed) redraw();
  }

  // 非要闻点（航运 / 地震 / 股市国家）点按后钉住信息卡，onPick 可返回附加操作 HTML
  function pickAt(xy, type) {
    const h = hitItem(xy, type === "mouse" ? 0 : 14);
    if (h) {
      const extra = onPick?.(h.it);
      if (h.it.kind !== "story") showTip(xy, h.it.tip + (extra || ""), true);
      return;
    }
    const f = hitCountry(xy);
    if (f) {
      s.hover = { kind: "country", feature: f };
      showTip(xy, onHover?.("country", f.properties), true);
      redraw();
      return;
    }
    hideTip();
  }

  function showTip(xy, html, pin = false) {
    if (!tip || !html) return hideTip();
    tip.innerHTML = html;
    tip.hidden = false;
    tip.classList.toggle("pin", pin);
    const tw = tip.offsetWidth, th = tip.offsetHeight;
    let x = xy[0] + 14, y = xy[1] + 14;
    if (x + tw > s.w - 8) x = xy[0] - tw - 14;
    if (y + th > s.h - 8) y = xy[1] - th - 14;
    tip.style.transform = `translate(${Math.max(8, x)}px, ${Math.max(8, y)}px)`;
  }
  function hideTip() { if (tip) { tip.hidden = true; tip.classList.remove("pin"); } }

  /* ---------- 可见性 ---------- */
  new ResizeObserver(() => { fit(); redraw(); }).observe(host);
  new IntersectionObserver(([en]) => { s.visible = en.isIntersecting; if (s.visible) { s.last = 0; redraw(); } }).observe(host);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { s.last = 0; redraw(); } });
  setInterval(redraw, 60e3); // 晨昏线每分钟推进

  fit();
  readColors();

  return {
    setGeo(countries) { s.countries = countries; redraw(); },
    setCities(d) { s.cities = cityIndex(d); redraw(); },
    setBathy(b) {
      s.bathy = (b?.layers || []).sort((x, y) => x.d - y.d).map((l) => ({ type: "MultiPolygon", coordinates: l.c }));
      redraw();
    },
    setLayer(mode, items, fills = null) { s.layer = { mode, items, fills }; s.hover = null; s.uiT = -1e9; hideTip(); redraw(); },
    setView(v) {
      s.view = v; s.k = 1; s.pan = [0, 0]; s.anim = null; hideTip(); redraw();
    },
    get view() { return s.view; },
    setAuto(on) { s.auto = on; s.lastInput = 0; redraw(); },
    get auto() { return s.auto; },
    select(id) { s.sel = id; redraw(); },
    highlight(id) { s.hl = id; redraw(); },
    zoom(f) { s.anim = null; s.k = clampK(s.k * f); s.lastInput = performance.now(); redraw(); },
    flyTo(lng, lat, k = 2.2) {
      if (s.view === "flat") {
        s.rot = [-lng, 0]; s.k = Math.min(k, 3); s.pan = [0, (-lat / 90) * Math.min(s.w / 5.6, s.h / 2.9) * s.k * 1.1];
        redraw();
        return;
      }
      const from = [-s.rot[0], -s.rot[1]];
      const to = [lng, Math.max(-60, Math.min(60, lat))];
      const dist = d3.geoDistance(from, to);
      s.anim = { t0: performance.now(), dur: reducedMotion() ? 1 : 500 + dist * 380, interp: d3.geoInterpolate(from, to), k0: s.k, k1: k, pan0: [...s.pan] };
      s.lastInput = performance.now();
      schedule();
    },
    reset() {
      s.sel = null;
      if (s.view === "flat") { s.k = 1; s.pan = [0, 0]; s.rot = [-105, -22]; redraw(); return; }
      s.anim = { t0: performance.now(), dur: reducedMotion() ? 1 : 900, interp: d3.geoInterpolate([-s.rot[0], -s.rot[1]], [105, 22]), k0: s.k, k1: 1, pan0: [...s.pan] };
      schedule();
    },
    refreshTheme() { readColors(); redraw(); },
    colors: () => s.col,
  };
}
