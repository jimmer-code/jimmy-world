// 专题策略编排与场景绘制：国家色批严格位于晨昏线 / 球体光照下，标记、引线、标签与浮层严格位于光照上。
import { catOf, clipText, quakePlace, disasterZh, reducedMotion } from "../../util.js";
import { placeLabels } from "../layout.js";
import { TAU, NE_Y } from "../projection.js";
import { createNewsTheme } from "./news.js";
import { createShippingTheme } from "./shipping.js";
import { createStocksTheme } from "./stocks.js";
import { createSurface, shadeStops } from "../surface.js";

export function createThemes(rc) {
  const news = createNewsTheme(rc);
  const shipping = createShippingTheme(rc);
  const stocks = createStocksTheme(rc);
  const byMode = { news, ships: shipping, stocks };
  const active = () => byMode[rc.st.mode] || news;
  const surface = createSurface(rc);
  let starCache = null;
  let gradCache = null;

  function drawStars() {
    const { ctx, pal, w, h, dpr } = rc;
    const key = `${w}|${h}|${dpr}|${pal.star}`;
    if (!starCache || starCache.key !== key) {
      const cv = document.createElement("canvas");
      cv.width = Math.max(1, Math.round(w * dpr));
      cv.height = Math.max(1, Math.round(h * dpr));
      const g = cv.getContext("2d");
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.fillStyle = pal.star;
      for (const s of rc.stars) {
        g.globalAlpha = s.a;
        g.beginPath();
        g.arc(s.x * w, s.y * h, s.r, 0, TAU);
        g.fill();
      }
      starCache = { key, cv };
    }
    ctx.drawImage(starCache.cv, 0, 0, w, h);
  }

  function sceneGrads(cx, cy, R, isFlat) {
    const { ctx, pal } = rc;
    const key = `${cx.toFixed(1)}|${cy.toFixed(1)}|${R.toFixed(1)}|${isFlat ? 1 : 0}|${pal.oceanHi}|${pal.atmo}|${pal.shade}|${pal.fresnel}|${pal.shadow}`;
    if (gradCache && gradCache.key === key) return gradCache;
    let shadow = null;
    if (pal.shadow) {
      shadow = ctx.createRadialGradient(0, 0, 0, 0, 0, R * 0.8);
      shadow.addColorStop(0, pal.shadow);
      shadow.addColorStop(1, "rgba(0,0,0,0)");
    }
    const atmo = ctx.createRadialGradient(cx, cy, R * 0.94, cx, cy, R * 1.17);
    atmo.addColorStop(0, pal.atmo);
    atmo.addColorStop(0.32, pal.atmoMid);
    atmo.addColorStop(1, pal.atmo0);
    let ocean;
    if (!isFlat) {
      ocean = ctx.createRadialGradient(cx - R * 0.38, cy - R * 0.42, R * 0.04, cx, cy, R * 1.02);
      ocean.addColorStop(0, pal.oceanHi);
      ocean.addColorStop(0.58, pal.oceanMid);
      ocean.addColorStop(1, pal.oceanLo);
    } else {
      const ext = NE_Y * R;
      ocean = ctx.createLinearGradient(0, cy - ext, 0, cy + ext);
      ocean.addColorStop(0, pal.oceanMid);
      ocean.addColorStop(0.5, pal.oceanHi);
      ocean.addColorStop(1, pal.oceanMid);
    }
    const shade = ctx.createRadialGradient(cx, cy, R * 0.5, cx, cy, R);
    for (const [t, c] of shadeStops(pal.shade, pal.fresnel)) shade.addColorStop(t, c);
    const spec = ctx.createRadialGradient(cx - R * 0.42, cy - R * 0.5, 0, cx - R * 0.42, cy - R * 0.5, R * 0.95);
    spec.addColorStop(0, pal.spec);
    spec.addColorStop(1, pal.spec0);
    gradCache = { key, shadow, atmo, ocean, shade, spec };
    return gradCache;
  }

  function groups() {
    if (rc.groupsCache) return rc.groupsCache;
    const m = new Map();
    const add = (key, fill, line, f) => {
      if (!fill) return;
      if (!m.has(key)) m.set(key, { fill, line, list: [] });
      m.get(key).list.push(f);
    };
    active().countryGroups?.(rc, add);
    const order = ["h0", "h1", "h2", "h3", "h4", "dim", "thread", "nd", "d1", "d2", "d3", "d4", "u1", "u2", "u3", "u4", "sel"];
    rc.groupsCache = order.filter((k) => m.has(k)).map((k) => {
      const g = m.get(k);
      return { fill: g.fill, line: g.line, fc: { type: "FeatureCollection", features: g.list } };
    });
    return rc.groupsCache;
  }

  // 地震 / 灾害不再单独成专题：只在从数据卡点过来时画这一个标记
  function drawDisaster(now, obstacles, items) {
    const f = rc.st.focusQ;
    const { ctx, pal } = rc;
    for (const q of f.mag != null ? [f] : []) {
      const p = rc.projection.P(q.lng, q.lat);
      if (!p) continue;
      const r = 4 + Math.max(q.mag - 4, 0) ** 1.5 * 5;
      const strong = q.mag >= 5.5;
      ctx.globalAlpha = p.a * 0.16;
      ctx.beginPath();
      ctx.arc(p.x, p.y, r, 0, TAU);
      ctx.fillStyle = pal.qk;
      ctx.fill();
      ctx.globalAlpha = p.a;
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = pal.qk;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(p.x, p.y, 2.2, 0, TAU);
      ctx.fill();
      if (strong && !reducedMotion()) {
        const ph = (now % 2600) / 2600;
        ctx.globalAlpha = p.a * (1 - ph) * 0.5;
        ctx.beginPath();
        ctx.arc(p.x, p.y, r + ph * 18, 0, TAU);
        ctx.stroke();
        ctx.globalAlpha = p.a;
      }
      rc.hits.push({ x: p.x, y: p.y, r: Math.max(r, 13), type: "qk", q });
      if (strong) items.push({ key: `q-${q.time}-${q.lng}`, x: p.x, y: p.y, r: r + 2, a: p.a, fs: 12, wt: 500, parts: [{ t: `${q.mag.toFixed(1)}级 ${clipText(quakePlace(q, rc.geo), 8)}` }], prio: q.mag * 10 });
    }
    (f.mag == null ? [f] : []).forEach((d) => {
      const p = rc.projection.P(d.lng, d.lat);
      if (!p) return;
      const z = disasterZh(d, rc.geo);
      const lv = String(d.level || "Green").toLowerCase();
      ctx.globalAlpha = p.a;
      ctx.beginPath();
      ctx.moveTo(p.x, p.y - 10);
      ctx.lineTo(p.x + 9, p.y + 6);
      ctx.lineTo(p.x - 9, p.y + 6);
      ctx.closePath();
      ctx.fillStyle = pal.lv[lv] || pal.lv.green;
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = pal.ring;
      ctx.stroke();
      rc.hits.push({ x: p.x, y: p.y - 1, r: 14, type: "dz", d });
      obstacles.push({ x: p.x - 10, y: p.y - 11, w: 20, h: 18 });
      if (z.rank >= 2) items.push({ key: `d-${d.lng}-${d.lat}`, x: p.x, y: p.y, r: 11, a: p.a, fs: 12, wt: 500, parts: [{ t: clipText(z.name, 10) }], prio: 60 + z.rank });
    });
    ctx.globalAlpha = 1;
  }

  function drawLabels(list) {
    const { ctx, pal } = rc;
    for (const L of list) {
      if (!L.forced && (L.a ?? 1) < 0.45) continue;
      ctx.globalAlpha = Math.max(L.a ?? 1, 0.88);
      ctx.save();
      ctx.shadowColor = pal.labelShadow;
      ctx.shadowBlur = 12;
      ctx.shadowOffsetY = 3;
      rc.rr(L.x, L.y, L.w, L.h, L.h / 2);
      ctx.fillStyle = pal.labelBg;
      ctx.fill();
      ctx.restore();
      ctx.lineWidth = 0.5;
      ctx.strokeStyle = pal.labelLine;
      rc.rr(L.x + 0.25, L.y + 0.25, L.w - 0.5, L.h - 0.5, L.h / 2);
      ctx.stroke();
      let x = L.x + 10;
      const cy = L.y + L.h / 2;
      if (L.cat) {
        ctx.beginPath();
        ctx.arc(x + 3, cy, 3.5, 0, TAU);
        ctx.fillStyle = pal.cat[catOf(L.cat)].c;
        ctx.fill();
        x += 11;
      }
      ctx.font = L.font;
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      for (const p of L.parts) {
        ctx.fillStyle = p.c || pal.labelInk;
        ctx.fillText(p.t, x, cy + 0.5);
        x += rc.measure(p.t, L.font);
      }
      if (L.id != null) rc.hits.push({ rect: L, type: "story", id: L.id });
    }
    ctx.globalAlpha = 1;
  }

  function drawScene(now) {
    if (!rc.ed || !rc.LAND || !rc.pal) return;
    rc.updateBlocks(now);
    rc.projection.setup();
    const t = rc.morph;
    const gl = 1 - t;
    const R = rc.proj.scale();
    const [cx, cy] = rc.proj.translate();
    const { ctx, pal, path } = rc;
    ctx.setTransform(rc.dpr, 0, 0, rc.dpr, 0, 0);
    ctx.clearRect(0, 0, rc.w, rc.h);
    ctx.globalAlpha = 1;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";

    // 星空（深色主题：离屏画布缓存，每帧仅一次 drawImage）
    if (pal.stars) drawStars();
    const grads = sceneGrads(cx, cy, R, t >= 0.5);
    // 球底投影 + 大气光晕（只在地球视角）
    if (gl > 0.01) {
      ctx.globalAlpha = gl;
      if (grads.shadow) {
        ctx.save();
        const rx = R * 0.8;
        ctx.translate(cx, cy + R * 0.97);
        ctx.scale(1, 0.13);
        ctx.fillStyle = grads.shadow;
        ctx.beginPath();
        ctx.arc(0, 0, rx, 0, TAU);
        ctx.fill();
        ctx.restore();
      }
      ctx.fillStyle = grads.atmo;
      ctx.beginPath();
      ctx.arc(cx, cy, R * 1.17, 0, TAU);
      ctx.fill();
      ctx.globalAlpha = 1;
    }
    // 海洋
    ctx.beginPath();
    path(rc.SPHERE);
    ctx.fillStyle = grads.ocean;
    ctx.fill();
    surface.ocean();  // 海洋深度分层
    // 经纬网（只露在海面上）
    ctx.beginPath();
    path(rc.GRAT);
    ctx.lineWidth = 0.5;
    ctx.strokeStyle = pal.grat;
    ctx.stroke();
    surface.lats();
    // 陆地 + 国界：一次几何（含纸面浮起投影与极地冰盖）
    surface.land();

    // 第一阶段：专题国家色批（要闻热度 / 股市涨跌与无数据斜纹）必须在夜影与球体光照之下。
    // 冲突国家 / 主线国家 / 选中国家 / 汇率色阶
    for (const g of groups()) {
      ctx.beginPath();
      path(g.fc);
      ctx.fillStyle = g.fill;
      ctx.fill();
      if (g.line) { ctx.lineWidth = 0.8; ctx.strokeStyle = g.line; ctx.stroke(); }
    }
    if (rc.st.hoverIso) {
      const f = rc.feats.find((x) => x.properties.iso === rc.st.hoverIso);
      if (f) { ctx.beginPath(); path(f); ctx.fillStyle = pal.hover; ctx.fill(); ctx.lineWidth = 0.8; ctx.strokeStyle = pal.selLine; ctx.stroke(); }
    }
    // 晨昏线：夜半球由外向内叠几层，边缘柔和
    if (pal.nightA > 0) {
      ctx.fillStyle = pal.night;
      ctx.globalAlpha = pal.nightA / 4;
      for (const ring of rc.projection.nightPaths()) { ctx.beginPath(); path(ring); ctx.fill(); }
      ctx.globalAlpha = 1;
      surface.night(R);
    }
    // 球体明暗：边缘暗角 + 左上高光 + 边缘光
    if (gl > 0.01) {
      ctx.save();
      ctx.beginPath();
      path(rc.SPHERE);
      ctx.clip();
      ctx.globalAlpha = gl * gl;
      ctx.fillStyle = grads.shade;
      ctx.fillRect(Math.max(0, cx - R), Math.max(0, cy - R), Math.min(rc.w, 2 * R), Math.min(rc.h, 2 * R));
      ctx.fillStyle = grads.spec;
      ctx.fillRect(0, 0, rc.w, rc.h);
      ctx.restore();
      ctx.globalAlpha = gl;
      ctx.beginPath();
      path(rc.SPHERE);
      ctx.lineWidth = 1;
      ctx.strokeStyle = pal.rim;
      ctx.stroke();
      ctx.globalAlpha = 1;
    }
    if (t > 0.5) {
      ctx.beginPath();
      path(rc.SPHERE);
      ctx.lineWidth = 0.5;
      ctx.strokeStyle = pal.outline;
      ctx.stroke();
    }

    // 第二阶段：航线、关联弧、标记、国家标签、标题卡、灾害 pin 与一般标签必须在光照之上。
    // 标记层
    rc.hits = [];
    rc.pinPos.clear();
    const obstacles = [];
    const modeItems = [];
    const settled = t === 0 || t === 1;
    if (rc.st.mode === "news" && rc.st.focusQ) drawDisaster(now, obstacles, modeItems);
    active().drawOverlay(rc, now, obstacles, modeItems);
    if (rc.st.mode !== "news" && rc.st.focusQ) drawDisaster(now, obstacles, modeItems);
    if (settled) {
      const sorted = modeItems.sort((a, b) => (b.forced ? 1 : 0) - (a.forced ? 1 : 0) || (b.prio || 0) - (a.prio || 0));
      drawLabels(placeLabels(sorted, obstacles, {
        bounds: { x0: 8, y0: 8, x1: rc.w - rc.inset - 8, y1: rc.h - 8 },
        blocks: rc.blocks,
        measure: rc.measure,
        fontOf: rc.fontOf,
      }));
    }
    ctx.globalAlpha = 1;
    rc.tt.placeTip();
  }

  return { news, shipping, stocks, active, groups, drawDisaster, drawLabels, drawScene };
}
