// 圣诞画布场景：首屏雪夜小镇 + 圣诞树串灯 + 30 秒飞过一次的雪橇 + 慢雪，以及页脚雪夜小镇。
// 遵循能耗与可访问性规则：离开视口或标签页隐藏时停画；系统开启「减少动态效果」时只画静止雪景；切换深浅主题即时重绘。
import { isDesktop, reducedMotion } from "../util.js";

const TAU = Math.PI * 2;
export const cssVar = (k) => getComputedStyle(document.documentElement).getPropertyValue(k).trim();
export const isDark = () => document.documentElement.dataset.theme === "dark";

export function rng(seed) {
  let s = seed | 0;
  return () => {
    s = (s + 0x6d2b79f5) | 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// 锯齿状下垂枝层云杉：返回枝尖列表供圣诞树挂球与绕灯
export function drawSpruce(c, x, base, h, col, snow, rand, { shade = true, snowP = 0.75 } = {}) {
  const n = Math.max(6, Math.round(h / 5.5));
  const W = h * (0.3 + rand() * 0.06);
  const lean = (rand() - 0.5) * h * 0.05;
  const top = base - h;
  const lv = [];
  for (let i = 0; i < n; i++) {
    const t = (i + 1) / n;
    const y = top + h * 0.05 + t * h * 0.86;
    const hw = W * Math.pow(t, 0.92);
    const cx = x + lean * (1 - t);
    lv.push({
      y, cx,
      R: hw * (0.78 + rand() * 0.36), Lf: hw * (0.78 + rand() * 0.36),
      d: h * 0.03 * (0.6 + rand() * 0.9), sr: rand() < snowP, sl: rand() < snowP,
    });
  }
  const p = new Path2D();
  p.moveTo(x + lean, top);
  for (const v of lv) {
    p.lineTo(v.cx + v.R * 0.28, v.y - v.d * 1.3);
    p.quadraticCurveTo(v.cx + v.R * 0.78, v.y - v.d * 0.5, v.cx + v.R, v.y + v.d);
  }
  const tw = h * 0.028;
  p.lineTo(x + tw, base - h * 0.06); p.lineTo(x + tw, base); p.lineTo(x - tw, base); p.lineTo(x - tw, base - h * 0.06);
  for (let i = lv.length - 1; i >= 0; i--) {
    const v = lv[i];
    p.lineTo(v.cx - v.Lf, v.y + v.d);
    p.quadraticCurveTo(v.cx - v.Lf * 0.78, v.y - v.d * 0.5, v.cx - v.Lf * 0.28, v.y - v.d * 1.3);
  }
  p.closePath();
  c.fillStyle = col; c.fill(p);
  if (shade) {
    const g = c.createLinearGradient(x - W, 0, x + W, 0);
    g.addColorStop(0, "rgba(255,255,255,0.07)"); g.addColorStop(0.55, "rgba(0,0,0,0)"); g.addColorStop(1, "rgba(0,0,0,0.16)");
    c.fillStyle = g; c.fill(p);
  }
  if (snow) {
    c.fillStyle = snow;
    for (const v of lv) {
      for (const m of [1, -1]) {
        if (!(m > 0 ? v.sr : v.sl)) continue;
        const L = m > 0 ? v.R : v.Lf;
        const th = Math.max(0.7, h * 0.0075) * (0.7 + rand() * 0.6);
        const a0 = 0.32 + rand() * 0.12, a1 = 0.6 + rand() * 0.22;
        const x0 = v.cx + m * L * a0, y0 = v.y - v.d * (1.3 - a0);
        const x1 = v.cx + m * L * a1, y1 = v.y - v.d * (0.75 - a1);
        c.beginPath(); c.moveTo(x0, y0 - th * 0.4);
        c.quadraticCurveTo(v.cx + m * L * (a0 + a1) / 2, (y0 + y1) / 2 - th * 1.2, x1, y1);
        c.quadraticCurveTo(v.cx + m * L * (a0 + a1) / 2, (y0 + y1) / 2 + th * 0.4, x0, y0 + th * 0.3);
        c.fill();
      }
    }
    c.beginPath(); c.moveTo(x + lean, top - h * 0.005);
    c.lineTo(x + lean + W * 0.12, top + h * 0.09); c.lineTo(x + lean - W * 0.12, top + h * 0.09); c.fill();
  }
  return lv;
}

function drawBauble(ctx, x, y, r, kind = "gold") {
  const base = cssVar(`--xm-${kind}`), hi = cssVar(`--xm-${kind}-hi`), lo = cssVar(`--xm-${kind}-lo`);
  ctx.save();
  ctx.fillStyle = "rgba(0,0,0,0.14)"; ctx.beginPath(); ctx.ellipse(x + r * 0.15, y + r * 0.2, r, r, 0, 0, TAU); ctx.fill();
  const g = ctx.createRadialGradient(x - r * 0.38, y - r * 0.42, r * 0.05, x, y, r * 1.02);
  g.addColorStop(0, hi); g.addColorStop(0.42, base); g.addColorStop(1, lo);
  ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, r, 0, TAU); ctx.fill();
  ctx.fillStyle = "rgba(255,255,255,0.7)"; ctx.beginPath(); ctx.ellipse(x - r * 0.4, y - r * 0.44, r * 0.2, r * 0.11, -0.75, 0, TAU); ctx.fill();
  const cw = r * 0.46, ch = r * 0.34;
  const cg = ctx.createLinearGradient(x - cw / 2, 0, x + cw / 2, 0);
  cg.addColorStop(0, cssVar("--xm-gold-lo")); cg.addColorStop(0.4, cssVar("--xm-gold-hi")); cg.addColorStop(1, cssVar("--xm-gold-lo"));
  ctx.fillStyle = cg; ctx.fillRect(x - cw / 2, y - r - ch * 0.55, cw, ch);
  ctx.restore();
}

function drawBulb(ctx, x, y, a = 1, s = 1) {
  const rgb = cssVar("--xm-bulb"); const R = 7 * s;
  const g = ctx.createRadialGradient(x, y, 0, x, y, R);
  g.addColorStop(0, `rgba(${rgb},${0.55 * a})`); g.addColorStop(1, `rgba(${rgb},0)`);
  ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, R, 0, TAU); ctx.fill();
  ctx.fillStyle = `rgba(255,246,220,${0.55 + 0.45 * a})`; ctx.beginPath(); ctx.arc(x, y, 1.7 * s, 0, TAU); ctx.fill();
}

function drawSleigh(ctx, x, y, s, col, now) {
  ctx.save(); ctx.translate(x, y); ctx.scale(s, s);
  ctx.fillStyle = col; ctx.strokeStyle = col; ctx.lineCap = "round"; ctx.lineJoin = "round";
  const deer = (dx, ph) => {
    ctx.save(); ctx.translate(dx, Math.sin(ph) * 1.2);
    ctx.beginPath(); ctx.ellipse(0, 0, 7, 3, -0.08, 0, TAU); ctx.fill();
    ctx.lineWidth = 1.6; ctx.beginPath(); ctx.moveTo(5, -1); ctx.lineTo(8.5, -6); ctx.stroke();
    ctx.beginPath(); ctx.ellipse(10, -6.6, 2.6, 1.5, 0.3, 0, TAU); ctx.fill();
    ctx.lineWidth = 0.9;
    ctx.beginPath();
    ctx.moveTo(9, -8); ctx.lineTo(7.5, -12); ctx.moveTo(8.2, -10.2); ctx.lineTo(6, -11);
    ctx.moveTo(9.6, -8); ctx.lineTo(10.5, -12); ctx.moveTo(10.2, -10.5); ctx.lineTo(12.2, -11.2);
    ctx.stroke();
    ctx.lineWidth = 1.2; const g = Math.sin(ph) * 1.5;
    ctx.beginPath();
    ctx.moveTo(4.5, 1.5); ctx.lineTo(9.5 + g, 5); ctx.moveTo(3, 2); ctx.lineTo(7 + g, 6);
    ctx.moveTo(-4.5, 1.5); ctx.lineTo(-10 - g, 4.5); ctx.moveTo(-3.5, 2); ctx.lineTo(-8 - g, 6);
    ctx.stroke();
    ctx.restore();
  };
  const t = now * 0.012; deer(42, t); deer(22, t + 1.3);
  ctx.lineWidth = 0.6; ctx.beginPath(); ctx.moveTo(9, -2); ctx.lineTo(16, -1); ctx.moveTo(29, -2); ctx.lineTo(36, -1); ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(-12, -8); ctx.quadraticCurveTo(-13, 2, -4, 3); ctx.lineTo(9, 3);
  ctx.quadraticCurveTo(12, 3, 11, -2); ctx.lineTo(2, -2); ctx.lineTo(0, -6); ctx.closePath(); ctx.fill();
  ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(-13, 6); ctx.lineTo(10, 6); ctx.quadraticCurveTo(15, 6, 14, 2); ctx.stroke();
  ctx.beginPath(); ctx.arc(-5, -10, 2.4, 0, TAU); ctx.fill();
  ctx.beginPath(); ctx.moveTo(-7, -11.5); ctx.lineTo(-3, -11.5); ctx.lineTo(-8, -16); ctx.closePath(); ctx.fill();
  ctx.restore();
}

// 桌面右栏悬浮压住的宽度扣掉，与 map.js 保持同一球心构图
function visibleWidth(host, w) {
  if (!isDesktop() || !host.dataset.inset) return w;
  const ov = document.querySelector(host.dataset.inset);
  if (!ov || getComputedStyle(ov).position !== "absolute") return w;
  const hr = host.getBoundingClientRect();
  const ob = ov.getBoundingClientRect();
  if (ob.width <= 0 || ob.height <= 0) return w;
  const inset = Math.max(0, Math.min(w * 0.6, Math.round(hr.right - ob.left)));
  return Math.max(w * 0.4, w - inset);
}

function attachLayer(host, z) {
  const cv = host.querySelector("canvas");
  const c = document.createElement("canvas");
  c.setAttribute("aria-hidden", "true");
  c.style.cssText = `position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:${z}`;
  if (cv) host.insertBefore(c, cv); else host.prepend(c);
  const L = { c, ctx: c.getContext("2d"), w: 1, h: 1, dpr: 1, ver: 0 };
  const fit = () => {
    const r = host.getBoundingClientRect();
    L.dpr = Math.min(devicePixelRatio || 1, 2);
    L.w = Math.max(1, Math.round(r.width));
    L.h = Math.max(1, Math.round(r.height));
    c.width = Math.round(L.w * L.dpr);
    c.height = Math.round(L.h * L.dpr);
    L.ver++;
  };
  new ResizeObserver(fit).observe(host);
  fit();
  return L;
}

export function mountHeroScene(host) {
  if (!host || host.dataset.xmMounted) return;
  host.dataset.xmMounted = "1";
  const Lbg = attachLayer(host, -2);
  const Lsnow = attachLayer(host, -1);

  let cache = null, key = "", vis = true, raf = 0;
  const t0 = performance.now();
  const flakes = [];
  const spawn = (f, top) => {
    const z = Math.random();
    return Object.assign(f, {
      z, x: Math.random() * Lsnow.w, y: top ? -10 : Math.random() * Lsnow.h,
      r: 0.9 + z * 2.1, vy: 9 + z * 20, sw: 6 + Math.random() * 14, ph: Math.random() * TAU, fq: 0.0004 + Math.random() * 0.0006,
    });
  };

  function buildVillage(W) {
    const off = document.createElement("canvas");
    off.width = Math.round(Lbg.w * Lbg.dpr); off.height = Math.round(Lbg.h * Lbg.dpr);
    const c = off.getContext("2d"); c.setTransform(Lbg.dpr, 0, 0, Lbg.dpr, 0, 0);
    const rand = rng(5); const dark = isDark(); const h = Lbg.h, w = Lbg.w;
    const mobile = w < 700; const k = mobile ? 0.75 : 1.3;
    const field = cssVar("--xm-snowfield"), shade = cssVar("--xm-snowshade");
    const C = dark
      ? { far: "#1a2c24", mid: "#15261e", near: "#0f1f18", tree: "#16362a", snow: "rgba(228,236,230,0.72)", snowFar: "rgba(220,230,224,0.22)", sh: "rgba(0,0,0,0.35)", fog: "rgba(10,20,16," }
      : { far: "#c6d2c9", mid: "#93a99a", near: "#34503f", tree: "#2c5442", snow: "#ffffff", snowFar: "rgba(255,255,255,0.7)", sh: "rgba(70,85,110,0.16)", fog: "rgba(248,244,236," };
    const hill = (y0, amp, fq, ph) => (x) => y0 + Math.sin(x * fq + ph) * amp + Math.sin(x * fq * 2.3 + ph * 1.7) * amp * 0.4;
    const avoid = (x) => Math.abs(x - W / 2) < W * 0.13;

    const far = hill(h * (mobile ? 0.82 : 0.795), 9 * k, 0.006, 1.2);
    c.fillStyle = shade; c.beginPath(); c.moveTo(0, h); for (let x = 0; x <= w; x += 6) c.lineTo(x, far(x)); c.lineTo(w, h); c.fill();
    for (let x = 2; x < w; x += 5 + rand() * 11) drawSpruce(c, x, far(x) + 5, (14 + rand() * 22) * k, C.far, C.snowFar, rand, { shade: false, snowP: 0.5 });
    const fy = far(w / 2); const fog = c.createLinearGradient(0, fy - 30 * k, 0, fy + 14 * k);
    fog.addColorStop(0, C.fog + "0)"); fog.addColorStop(1, C.fog + "0.75)");
    c.fillStyle = fog; c.fillRect(0, fy - 30 * k, w, 44 * k + 20);

    const mid = hill(h * (mobile ? 0.86 : 0.835), 6 * k, 0.005, 2.1);
    c.fillStyle = shade; c.beginPath(); c.moveTo(0, h); for (let x = 0; x <= w; x += 6) c.lineTo(x, mid(x) + 6); c.lineTo(w, h); c.fill();
    for (let x = 0; x < w; x += 10 + rand() * 26) { if (avoid(x) && rand() < 0.7) continue; drawSpruce(c, x, mid(x) + 6, (24 + rand() * 26) * k, C.mid, C.snow, rand, { snowP: 0.6 }); }

    const near = hill(h * (mobile ? 0.89 : 0.87), 7 * k, 0.004, 0.3);
    c.fillStyle = field; c.beginPath(); c.moveTo(0, h); for (let x = 0; x <= w; x += 6) c.lineTo(x, near(x)); c.lineTo(w, h); c.fill();
    const mound = (x, y, rw) => {
      c.save(); c.translate(x + rw * 0.3, y + 1); c.scale(1, 0.14);
      const sg = c.createRadialGradient(0, 0, 0, 0, 0, rw * 1.1);
      sg.addColorStop(0, C.sh); sg.addColorStop(1, C.sh.replace(/[\d.]+\)$/, "0)"));
      c.fillStyle = sg; c.beginPath(); c.arc(0, 0, rw * 1.1, 0, TAU); c.fill(); c.restore();
      c.fillStyle = field; c.beginPath(); c.ellipse(x, y, rw * 0.55, rw * 0.11, 0, 0, TAU); c.fill();
    };
    const house = (x, s, roof) => {
      const y = near(x) + 3, bw = 30 * s, bh = 20 * s;
      mound(x, y, bw * 0.9);
      c.fillStyle = dark ? "#2b2620" : "#e3d6c2"; c.fillRect(x - bw / 2, y - bh, bw, bh);
      c.fillStyle = dark ? "#1d1a16" : "#cdbda5"; c.fillRect(x + bw * 0.18, y - bh - 15 * s, 5 * s, 10 * s);
      c.fillStyle = roof; c.beginPath(); c.moveTo(x - bw * 0.62, y - bh + 1); c.lineTo(x, y - bh - 15 * s); c.lineTo(x + bw * 0.62, y - bh + 1); c.fill();
      c.strokeStyle = C.snow; c.lineWidth = 3.2 * s; c.lineCap = "round";
      c.beginPath(); c.moveTo(x - bw * 0.6, y - bh); c.lineTo(x, y - bh - 14 * s); c.lineTo(x + bw * 0.6, y - bh); c.stroke();
      for (const wx of [-0.24, 0.24]) {
        const gx = x + wx * bw, gy = y - bh * 0.55;
        const g = c.createRadialGradient(gx, gy, 0, gx, gy, 12 * s);
        g.addColorStop(0, "rgba(255,200,110,0.5)"); g.addColorStop(1, "rgba(255,200,110,0)");
        c.fillStyle = g; c.beginPath(); c.arc(gx, gy, 12 * s, 0, TAU); c.fill();
        c.fillStyle = "#ffd590"; c.fillRect(gx - 3 * s, gy - 3.5 * s, 6 * s, 7 * s);
        c.fillStyle = dark ? "#2b2620" : "#e3d6c2";
        c.fillRect(gx - 0.4 * s, gy - 3.5 * s, 0.8 * s, 7 * s); c.fillRect(gx - 3 * s, gy - 0.4 * s, 6 * s, 0.8 * s);
      }
    };
    const roofs = [cssVar("--xm-berry-lo"), dark ? "#3a2f25" : "#7b5a3c", dark ? "#26332c" : "#4d5f55"];
    [0.22, 0.3, 0.71, 0.79, 0.9, 0.97].forEach((f, i) => house(f * W + (rand() - 0.5) * 20, (0.85 + rand() * 0.3) * k, roofs[i % 3]));

    const trees = [];
    for (const g0 of [0.03, 0.35, 0.62, 0.86, 1.02, 1.12]) {
      const gx = g0 * W, cnt = 2 + Math.floor(rand() * 3);
      for (let j = 0; j < cnt; j++) trees.push({ x: gx + (rand() - 0.5) * 50 * k, s: 0.55 + rand() * 0.7 });
    }
    trees.filter((t) => t.x < w + 30 && !avoid(t.x)).map((t) => ({ ...t, b: near(t.x) + 4 + t.s * 6 })).sort((a, b) => a.b - b.b)
      .forEach((t) => { const th = (44 + t.s * 50) * k; mound(t.x, t.b, th * 0.34); drawSpruce(c, t.x, t.b, th, C.near, C.snow, rand, { snowP: 0.5 }); });

    // 主角圣诞树：串灯垂弧 + 枝尖挂球 + 顶星暖晕
    const tx = W * (mobile ? 0.1 : 0.11), th = 128 * k, tb = near(tx) + 10;
    const glow = c.createRadialGradient(tx, tb, 0, tx, tb, th * 0.75);
    glow.addColorStop(0, "rgba(255,200,120,0.35)"); glow.addColorStop(1, "rgba(255,200,120,0)");
    c.fillStyle = glow; c.beginPath(); c.ellipse(tx, tb, th * 0.75, th * 0.2, 0, 0, TAU); c.fill();
    mound(tx, tb, th * 0.36);
    const lv = drawSpruce(c, tx, tb, th, C.tree, C.snow, rng(21), { snowP: 0.22 });
    const lights = [];
    for (let s = 0; s < 5; s++) {
      const a = lv[Math.floor((s + 0.6) * lv.length / 5.4)];
      const b = lv[Math.min(lv.length - 1, Math.floor((s + 1.3) * lv.length / 5.4))];
      if (!a || !b) continue;
      const x0 = a.cx - a.Lf * 0.8, y0 = a.y, x1 = b.cx + b.R * 0.85, y1 = b.y - b.d, sag = th * 0.035;
      for (let t = 0.04; t < 1; t += 0.11) lights.push({ x: x0 + (x1 - x0) * t, y: y0 + (y1 - y0) * t + Math.sin(t * Math.PI) * sag, ph: rand() * TAU });
    }
    lv.forEach((v, i) => {
      if (i < 2 || i % 2) return;
      const m = i % 4 ? 1 : -1;
      drawBauble(c, v.cx + m * (m > 0 ? v.R : v.Lf) * 0.82, v.y + v.d + 3 * k, 3.2 * k, i % 6 === 0 ? "berry" : "gold");
    });
    const sy = tb - th + 1;
    const sg = c.createRadialGradient(tx, sy, 0, tx, sy, 16 * k);
    sg.addColorStop(0, "rgba(255,220,150,0.6)"); sg.addColorStop(1, "rgba(255,220,150,0)");
    c.fillStyle = sg; c.beginPath(); c.arc(tx, sy, 16 * k, 0, TAU); c.fill();
    const stg = c.createLinearGradient(tx - 7 * k, sy - 7 * k, tx + 7 * k, sy + 7 * k);
    stg.addColorStop(0, cssVar("--xm-gold-hi")); stg.addColorStop(1, cssVar("--xm-gold-lo"));
    c.fillStyle = stg; c.beginPath();
    for (let i = 0; i < 10; i++) {
      const a = -Math.PI / 2 + (i * Math.PI) / 5, r = i % 2 ? 2.8 * k : 7 * k;
      c.lineTo(tx + Math.cos(a) * r, sy + Math.sin(a) * r);
    }
    c.fill();
    return { off, lights };
  }

  let last = performance.now();
  function draw(now) {
    raf = 0;
    const dt = Math.min(50, now - last) / 1000; last = now;
    const reduced = reducedMotion();
    const dark = isDark();

    // 1. 雪夜小镇 + 圣诞树闪烁灯 + 30 秒周期雪橇
    const W = visibleWidth(host, Lbg.w);
    const k = `${Lbg.ver}|${dark}|${Math.round(W)}`;
    if (k !== key) { key = k; cache = buildVillage(W); }
    const ctx = Lbg.ctx;
    ctx.setTransform(Lbg.dpr, 0, 0, Lbg.dpr, 0, 0); ctx.clearRect(0, 0, Lbg.w, Lbg.h);
    ctx.drawImage(cache.off, 0, 0, Lbg.w, Lbg.h);
    for (const b of cache.lights) {
      const a = reduced ? 0.9 : 0.45 + 0.55 * (0.5 + 0.5 * Math.sin(now * 0.0017 + b.ph));
      drawBulb(ctx, b.x, b.y, a, Lbg.w < 700 ? 0.6 : 0.75);
    }
    if (!reduced) {
      const p = (((now - t0) / 1000 - 1.5) % 30) / 13;
      if (p >= 0 && p <= 1) {
        const x = -80 + p * (W + 160), y = Lbg.h * 0.2 - Math.sin(p * Math.PI) * Lbg.h * 0.06, s = Lbg.w < 700 ? 0.8 : 1.05;
        const gold = cssVar("--xm-gold");
        for (let i = 1; i < 26; i++) {
          ctx.globalAlpha = (1 - i / 26) * 0.8; ctx.fillStyle = gold;
          ctx.beginPath(); ctx.arc(x - 14 * s - i * 5, y + 4 + Math.sin(i * 0.9 + now * 0.004) * 1.5 + i * 0.4, (1 - i / 26) * 1.6, 0, TAU); ctx.fill();
        }
        ctx.globalAlpha = 1;
        drawSleigh(ctx, x, y, s, dark ? "rgba(240,226,190,0.85)" : "rgba(44,62,52,0.75)", now);
      }
    }

    // 2. 地球背后慢雪
    const sctx = Lsnow.ctx;
    const n = Math.round(Math.min(130, (Lsnow.w * Lsnow.h) / 9000) * 0.9);
    while (flakes.length < n) flakes.push(spawn({}, false));
    flakes.length = n;
    sctx.setTransform(Lsnow.dpr, 0, 0, Lsnow.dpr, 0, 0); sctx.clearRect(0, 0, Lsnow.w, Lsnow.h);
    const rgb = cssVar("--xm-snow");
    for (const f of flakes) {
      if (!reduced) { f.y += f.vy * dt; if (f.y > Lsnow.h + 10) spawn(f, true); }
      const x = f.x + Math.sin(now * f.fq + f.ph) * f.sw;
      if (dark) {
        sctx.globalAlpha = 0.35 + f.z * 0.55; sctx.fillStyle = `rgb(${rgb})`;
        sctx.beginPath(); sctx.arc(x, f.y, f.r, 0, TAU); sctx.fill();
      } else {
        sctx.globalAlpha = 0.55 + f.z * 0.45; sctx.fillStyle = `rgba(${rgb},0.3)`;
        sctx.beginPath(); sctx.arc(x, f.y + 0.4, f.r + 0.7, 0, TAU); sctx.fill();
        sctx.fillStyle = "#fff"; sctx.beginPath(); sctx.arc(x, f.y, f.r, 0, TAU); sctx.fill();
      }
    }
    sctx.globalAlpha = 1;
    if (vis && !document.hidden && !reduced) raf = requestAnimationFrame(draw);
  }

  const kick = () => { if (!raf) { last = performance.now(); raf = requestAnimationFrame(draw); } };
  new IntersectionObserver((en) => { vis = en[0]?.isIntersecting ?? true; if (vis) kick(); }, { threshold: 0.01 }).observe(host);
  new MutationObserver(() => { key = ""; kick(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  document.addEventListener("visibilitychange", () => { if (!document.hidden && vis) kick(); });
  kick();
}

export function mountFooterScene() {
  const foot = document.querySelector(".foot");
  if (!foot || document.querySelector(".xm-scene")) return;
  const box = document.createElement("div");
  box.className = "xm-scene";
  box.setAttribute("aria-hidden", "true");
  box.innerHTML = `<canvas></canvas><p class="xm-greet"><svg viewBox="0 0 24 24" width="14" height="14"><path d="M12 2.5l2.6 6.1 6.6.5-5 4.3 1.6 6.4L12 16.3 6.2 19.8l1.6-6.4-5-4.3 6.6-.5z" fill="var(--xm-gold)"/></svg>圣诞快乐，愿世界平安</p>`;
  foot.before(box);

  const cv = box.querySelector("canvas"), ctx = cv.getContext("2d");
  let bg = null, key = "", vis = false, w = 1, h = 1, dpr = 1, raf = 0;
  const flakes = [];

  const build = () => {
    dpr = Math.min(devicePixelRatio || 1, 2); w = Math.max(1, box.clientWidth); h = Math.max(1, box.clientHeight);
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    const off = document.createElement("canvas"); off.width = cv.width; off.height = cv.height;
    const c = off.getContext("2d"); c.setTransform(dpr, 0, 0, dpr, 0, 0);
    const dark = isDark(), rand = rng(9), k = 0.9;
    const C = dark
      ? { far: "#1a2c24", mid: "#15261e", near: "#0f1f18", snow: "rgba(228,236,230,0.72)", snowFar: "rgba(220,230,224,0.22)", sh: "rgba(0,0,0,0.34)", fog: "rgba(10,20,16," }
      : { far: "#c6d2c9", mid: "#93a99a", near: "#34503f", snow: "#ffffff", snowFar: "rgba(255,255,255,0.7)", sh: "rgba(70,85,110,0.14)", fog: "rgba(248,244,236," };
    const field = cssVar("--xm-snowfield"), shade = cssVar("--xm-snowshade");
    const hill = (y0, amp, fq, ph) => (x) => y0 + Math.sin(x * fq + ph) * amp + Math.sin(x * fq * 2.3 + ph * 1.7) * amp * 0.4;
    const far = hill(h * 0.6, 7, 0.007, 0.4), mid = hill(h * 0.74, 5, 0.005, 2.6), near = hill(h * 0.86, 4, 0.004, 1.1);
    c.fillStyle = shade; c.beginPath(); c.moveTo(0, h); for (let x = 0; x <= w; x += 6) c.lineTo(x, far(x)); c.lineTo(w, h); c.fill();
    for (let x = 2; x < w; x += 6 + rand() * 12) drawSpruce(c, x, far(x) + 4, (12 + rand() * 16) * k, C.far, C.snowFar, rand, { shade: false, snowP: 0.5 });
    const fy = far(w / 2); const fog = c.createLinearGradient(0, fy - 20, 0, fy + 10);
    fog.addColorStop(0, C.fog + "0)"); fog.addColorStop(1, C.fog + "0.8)"); c.fillStyle = fog; c.fillRect(0, fy - 20, w, 40);
    c.fillStyle = shade; c.beginPath(); c.moveTo(0, h); for (let x = 0; x <= w; x += 6) c.lineTo(x, mid(x) + 4); c.lineTo(w, h); c.fill();
    for (let x = 0; x < w; x += 14 + rand() * 30) { if (Math.abs(x - w / 2) < 175) continue; drawSpruce(c, x, mid(x) + 4, (22 + rand() * 24) * k, C.mid, C.snow, rand, { snowP: 0.55 }); }
    c.fillStyle = field; c.beginPath(); c.moveTo(0, h); for (let x = 0; x <= w; x += 6) c.lineTo(x, near(x)); c.lineTo(w, h); c.fill();
    const mound = (x, y, rw) => {
      c.save(); c.translate(x + rw * 0.28, y + 1); c.scale(1, 0.14);
      const sg = c.createRadialGradient(0, 0, 0, 0, 0, rw); sg.addColorStop(0, C.sh); sg.addColorStop(1, C.sh.replace(/[\d.]+\)$/, "0)"));
      c.fillStyle = sg; c.beginPath(); c.arc(0, 0, rw, 0, TAU); c.fill(); c.restore();
    };
    [0.12, 0.2, 0.78, 0.9].forEach((f, i) => {
      const x = f * w, y = near(x) + 2, s = k * (0.95 + (i % 2) * 0.2), bw = 30 * s, bh = 20 * s;
      mound(x, y, bw * 0.85);
      const wg = c.createRadialGradient(x, y + 1, 0, x, y + 1, bw * 0.85);
      wg.addColorStop(0, dark ? "rgba(255,200,110,0.22)" : "rgba(255,196,105,0.16)"); wg.addColorStop(1, "rgba(255,200,110,0)");
      c.fillStyle = wg; c.beginPath(); c.ellipse(x, y + 1, bw * 0.85, bh * 0.35, 0, 0, TAU); c.fill();
      c.fillStyle = dark ? "#2b2620" : "#e3d6c2"; c.fillRect(x - bw / 2, y - bh, bw, bh);
      c.fillStyle = [cssVar("--xm-berry-lo"), dark ? "#3a2f25" : "#7b5a3c"][i % 2];
      c.beginPath(); c.moveTo(x - bw * 0.62, y - bh + 1); c.lineTo(x, y - bh - 15 * s); c.lineTo(x + bw * 0.62, y - bh + 1); c.fill();
      c.strokeStyle = C.snow; c.lineWidth = 3 * s; c.lineCap = "round";
      c.beginPath(); c.moveTo(x - bw * 0.6, y - bh); c.lineTo(x, y - bh - 14 * s); c.lineTo(x + bw * 0.6, y - bh); c.stroke();
      for (const wx of [-0.24, 0.24]) {
        const gx = x + wx * bw, gy = y - bh * 0.55;
        const g = c.createRadialGradient(gx, gy, 0, gx, gy, 11 * s); g.addColorStop(0, "rgba(255,200,110,0.5)"); g.addColorStop(1, "rgba(255,200,110,0)");
        c.fillStyle = g; c.beginPath(); c.arc(gx, gy, 11 * s, 0, TAU); c.fill();
        c.fillStyle = "#ffd590"; c.fillRect(gx - 3 * s, gy - 3.5 * s, 6 * s, 7 * s);
      }
    });
    [0.04, 0.27, 0.33, 0.67, 0.72, 0.97].flatMap((g) => [0, 1, 2].map(() => ({ x: g * w + (rand() - 0.5) * 40, s: 0.5 + rand() * 0.7 })))
      .sort((a, b) => a.s - b.s).forEach((t) => drawSpruce(c, t.x, near(t.x) + 5, (34 + t.s * 34) * k, C.near, C.snow, rand, { snowP: 0.5 }));
    bg = off;
  };

  let last = performance.now();
  function frame(now) {
    raf = 0;
    if (!box.clientWidth || !box.clientHeight) return;
    const dark = isDark(), k2 = `${dark}|${box.clientWidth}`;
    if (k2 !== key) { key = k2; build(); }
    const dt = Math.min(50, now - last) / 1000; last = now;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h); ctx.drawImage(bg, 0, 0, w, h);
    const n = Math.round(w / 22);
    while (flakes.length < n) flakes.push({ x: Math.random() * w, y: Math.random() * h, r: 0.8 + Math.random() * 1.6, v: 8 + Math.random() * 14, p: Math.random() * TAU });
    flakes.length = n;
    const move = !reducedMotion();
    for (const f of flakes) {
      if (move) { f.y += f.v * dt; if (f.y > h) { f.y = -4; f.x = Math.random() * w; } }
      const x = f.x + Math.sin(now * 0.0008 + f.p) * 8;
      ctx.fillStyle = dark ? "rgba(232,238,230,0.75)" : "rgba(120,140,128,0.28)";
      ctx.beginPath(); ctx.arc(x, f.y + (dark ? 0 : 0.5), f.r + (dark ? 0 : 0.6), 0, TAU); ctx.fill();
      if (!dark) { ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(x, f.y, f.r, 0, TAU); ctx.fill(); }
    }
    if (vis && !document.hidden && move) raf = requestAnimationFrame(frame);
  }

  const kick = () => { if (!raf && vis) { last = performance.now(); raf = requestAnimationFrame(frame); } };
  new ResizeObserver(() => { key = ""; kick(); }).observe(box);
  new IntersectionObserver((en) => { vis = en[0]?.isIntersecting ?? false; if (vis) kick(); }).observe(box);
  new MutationObserver(() => { key = ""; kick(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  document.addEventListener("visibilitychange", () => { if (!document.hidden && vis) kick(); });
}
