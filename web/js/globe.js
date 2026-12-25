// 交互式地球：Canvas 2D + d3-geo（全局 d3，来自 vendor/d3-geo.min.js）。
// 正射投影的 3D 地球与 Natural Earth 平面图两种视角；拖拽旋转 / 平移、滚轮与双指缩放、点击拾取、悬停提示、
// 实时晨昏线、海底等深分层；空闲时缓慢自转，离开视口或页面隐藏时停止绘制。颜色全部读 CSS 变量。

import { reducedMotion } from "./util.js";

const TAU = Math.PI * 2;
const RAD = Math.PI / 180;
const MIN_K = 0.85, MAX_K = 9;
const AUTO_DEG_PER_S = 4;
const IDLE_MS = 9000;

function subsolar(ms) {
  const d = new Date(ms);
  const start = Date.UTC(d.getUTCFullYear(), 0, 0);
  const day = (ms - start) / 864e5;
  const decl = -23.44 * Math.cos((TAU / 365) * (day + 10));
  const hours = d.getUTCHours() + d.getUTCMinutes() / 60 + d.getUTCSeconds() / 3600;
  return [(12 - hours) * 15, decl];
}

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
    countries: null, bathy: null, layer: { mode: "news", items: [], fills: null },
    sel: null, hover: null, hl: null, auto: !reducedMotion(), lastInput: 0, anim: null,
    visible: true, raf: 0, last: 0, hits: [], col: {}, dirty: true,
  };

  const proj = () => (s.view === "globe" ? ortho : flat);

  function readColors() {
    const cs = getComputedStyle(host);
    const v = (n) => cs.getPropertyValue(n).trim();
    s.col = {
      ocean: v("--g-ocean"), ocean2: v("--g-ocean-2"), ocean3: v("--g-ocean-3"), land: v("--g-land"), border: v("--g-border"),
      grat: v("--g-grat"), night: v("--g-night"), rim: v("--g-rim"), halo: v("--g-halo"), ink: v("--ink"), paper: v("--bg"),
      up: v("--up"), down: v("--down"), flat: v("--muted"), accent: v("--accent"), sel: v("--g-sel"),
      cat: Object.fromEntries(["conflict", "politics", "economy", "tech", "disaster", "society", "science"].map((c) => [c, v(`--c-${c}`)])),
    };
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

    if (globe) {
      const halo = ctx.createRadialGradient(cx, cy, R * 0.98, cx, cy, R * 1.18);
      halo.addColorStop(0, c.halo);
      halo.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = halo;
      ctx.fillRect(0, 0, s.w, s.h);
    }
    ctx.beginPath(); path(sphere); ctx.fillStyle = c.ocean; ctx.fill();

    if (s.bathy) {
      for (const [i, layer] of s.bathy.entries()) {
        ctx.beginPath(); path(layer); ctx.fillStyle = i ? c.ocean3 : c.ocean2; ctx.fill();
      }
    }
    ctx.beginPath(); path(graticule); ctx.strokeStyle = c.grat; ctx.lineWidth = 0.6; ctx.stroke();

    if (s.countries) {
      const fills = s.layer.fills;
      ctx.beginPath(); path(s.countries); ctx.fillStyle = c.land; ctx.fill();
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
      ctx.beginPath(); path(s.countries); ctx.strokeStyle = c.border; ctx.lineWidth = 0.5; ctx.stroke();
      if (s.hover?.kind === "country") {
        ctx.beginPath(); path(s.hover.feature); ctx.strokeStyle = c.ink; ctx.lineWidth = 1.2; ctx.stroke();
      }
    }

    // 晨昏线：以太阳直射点的对跖点为圆心、90° 半径的半球
    const sun = subsolar(Date.now());
    const night = d3.geoCircle().center([sun[0] + 180, -sun[1]]).radius(90)();
    ctx.beginPath(); path(night); ctx.fillStyle = c.night; ctx.fill();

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
    }
  }

  function frame(now) {
    s.raf = 0;
    if (!s.visible || document.hidden) return;
    const dt = s.last ? Math.min(64, now - s.last) : 16;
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
    } else if (s.auto && s.view === "globe" && now - s.lastInput > IDLE_MS && s.sel == null) {
      s.rot[0] += (AUTO_DEG_PER_S * dt) / 1000;
      active = true;
    }
    const hasPulse = !reducedMotion() && s.layer.items.some((i) => i.ring);
    if (active || s.dirty || hasPulse) {
      draw(now);
      s.dirty = false;
    }
    if (active || hasPulse || s.dragging) schedule();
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
  canvas.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") { s.hover = null; hideTip(); redraw(); } });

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

  function hitItem(xy) {
    let best = null, bd = Infinity;
    for (const h of s.hits) {
      const d = Math.hypot(h.x - xy[0], h.y - xy[1]);
      if (d <= h.r && d < bd) { best = h; bd = d; }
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

  function pickAt(xy, type) {
    const h = hitItem(xy);
    if (h) {
      if (type !== "mouse") showTip(xy, h.it.tip);
      onPick?.(h.it);
      return;
    }
    const f = hitCountry(xy);
    if (f) {
      s.hover = { kind: "country", feature: f };
      showTip(xy, onHover?.("country", f.properties));
      redraw();
      return;
    }
    hideTip();
  }

  function showTip(xy, html) {
    if (!tip || !html) return hideTip();
    tip.innerHTML = html;
    tip.hidden = false;
    const tw = tip.offsetWidth, th = tip.offsetHeight;
    let x = xy[0] + 14, y = xy[1] + 14;
    if (x + tw > s.w - 8) x = xy[0] - tw - 14;
    if (y + th > s.h - 8) y = xy[1] - th - 14;
    tip.style.transform = `translate(${Math.max(8, x)}px, ${Math.max(8, y)}px)`;
  }
  function hideTip() { if (tip) tip.hidden = true; }

  /* ---------- 可见性 ---------- */
  new ResizeObserver(() => { fit(); redraw(); }).observe(host);
  new IntersectionObserver(([en]) => { s.visible = en.isIntersecting; if (s.visible) { s.last = 0; redraw(); } }).observe(host);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { s.last = 0; redraw(); } });
  setInterval(redraw, 60e3); // 晨昏线每分钟推进

  fit();
  readColors();

  return {
    setGeo(countries) { s.countries = countries; redraw(); },
    setBathy(b) {
      s.bathy = (b?.layers || []).sort((x, y) => x.d - y.d).map((l) => ({ type: "MultiPolygon", coordinates: l.c }));
      redraw();
    },
    setLayer(mode, items, fills = null) { s.layer = { mode, items, fills }; s.hover = null; hideTip(); redraw(); },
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
