// 地球表面质感层：海洋深度分层（大陆架 / 大洋 / 深海平原）、赤道与回归线、陆地纸面浮起投影、极地冰盖、球缘菲涅尔辉光（并入球缘暗角渐变），以及深色主题夜面的城市灯光与晨昏暖边。
// 性能约束：陆地只投影一次（Path2D 供投影 / 填充 / 国界共用），不做宽描边；深度分层只填充不描边；辉光不额外整球填充；渐变按球心与半径缓存；
// 等深面与城市灯光数据都低优先级懒加载（城市只在深色），夜面城市集合随晨昏线每分钟重算一次，逐帧只做投影 + 预渲染光点贴图。
// 所有颜色读 CSS 变量（--g-depth-1|2 / --g-lat / --g-land-lift / --g-ice / --g-fresnel / --g-city / --g-city-a / --g-dusk），缺省即关闭该效果。
import { RAD } from "./projection.js";
import { fetchImmutableJSON } from "../data-cache.js";

const ICE = new Set(["GRL", "ATA"]);
const SPRITE_R = [4.5, 6.5, 9, 13];  // 城市光点半径（CSS px，按人口 4 档）

// "rgba(r,g,b,a)" / "#rrggbb" → [r, g, b, a]；无法解析返回 null
export function parseColor(c) {
  const m = /^rgba?\(([^)]+)\)$/i.exec(String(c).trim());
  if (m) { const v = m[1].split(",").map(Number); return [v[0], v[1], v[2], v.length > 3 ? v[3] : 1]; }
  const h = /^#([0-9a-f]{6})$/i.exec(String(c).trim());
  if (h) { const n = parseInt(h[1], 16); return [n >> 16, (n >> 8) & 255, n & 255, 1]; }
  return null;
}

// 球缘明暗 + 菲涅尔辉光合成一张径向渐变（R·0.5 → R），省掉一次整球填充：
// 每个色标预先做「辉光 over 暗角」的 alpha 合成；无辉光或颜色无法解析时退回原来的两色标暗角
export function shadeStops(shade, fresnel) {
  const b = parseColor(shade), f = fresnel ? parseColor(fresnel) : null;
  const str = (c) => `rgba(${c.slice(0, 3).map((x) => Math.round(x)).join(",")},${+c[3].toFixed(3)})`;
  if (!b) return [[0, "rgba(0,0,0,0)"], [1, shade]];
  if (!f) return [[0, str([...b.slice(0, 3), 0])], [1, shade]];
  // 原辉光：R·0.83 起由透明渐浓，R·0.95 处 38%，球缘 100%（换算到 0.5R→R 的渐变坐标）
  return [[0, 0], [0.66, 0], [0.894, 0.38], [1, 1]].map(([t, k]) => {
    const ab = b[3] * t, at = f[3] * k, a = at + ab * (1 - at);
    const c = a > 0 ? [0, 1, 2].map((i) => (f[i] * at + b[i] * ab * (1 - at)) / a) : b.slice(0, 3);
    return [t, str([...c, a])];
  });
}

// 夜面城市：pts 为扁平 [lng, lat, w, ...]，anti 为夜半球中心；返回 [lng, lat, w, k, ...]，k 为晨昏线附近平滑过渡的亮度
export function nightCities(pts, anti) {
  const sa = Math.sin(anti[1] * RAD), ca = Math.cos(anti[1] * RAD); const out = [];
  for (let i = 0; i + 2 < pts.length; i += 3) {
    const lng = pts[i], lat = pts[i + 1];
    const c = Math.sin(lat * RAD) * sa + Math.cos(lat * RAD) * ca * Math.cos((lng - anti[0]) * RAD);  // 到夜心角距的余弦
    const k = Math.min(1, Math.max(0, (c + 0.02) / 0.14));  // 夜面 c>0；晨昏线外侧约 1°、内侧约 7° 内渐亮
    if (k > 0.02) out.push(lng, lat, pts[i + 2], k);
  }
  return out;
}

// 回归线与极圈（虚线）+ 赤道：沿纬线 2.5° 取点，足够贴合
const parallel = (lat) => Array.from({ length: 145 }, (_, i) => [-180 + i * 2.5, lat]);
const TROPICS = { type: "MultiLineString", coordinates: [23.44, -23.44, 66.56, -66.56].map(parallel) };
const EQUATOR = { type: "LineString", coordinates: parallel(0) };
const LIFT = [0.7, 1.4];
const BATHY_PRECISION = 2.5;  // 等深面投影的重采样精度（px）  // 陆地「纸面浮起」投影偏移（CSS px，光从左上来）

export function createSurface(rc) {
  let iceFc = null, iceSrc = null;
  const city = { pts: null, loading: false, night: null, key: "", sprites: null, spriteKey: "" };
  const bathy = { layers: null, loading: false };

  function lazy(box, src, take) {
    if (box.loading) return;
    box.loading = true;
    fetchImmutableJSON(src, { priority: "low" }).then((d) => { take(d); rc.invalidate(); }).catch(() => take(null));
  }

  // 海洋深度分层：200 / 4000 m 以深的海域逐层叠半透明色，近岸自然留出浅色大陆架（在海洋底色之上、经纬网与陆地之下）
  function ocean() {
    const { ctx, pal, path } = rc;
    if (!pal.depth.some(Boolean)) return;
    if (!bathy.layers) {
      lazy(bathy, document.documentElement.dataset.bathySrc || "data/bathy.json",
        (d) => { bathy.layers = (Array.isArray(d?.layers) ? d.layers : []).map((l) => ({ type: "MultiPolygon", coordinates: l.c })); });
      return;
    }
    // 软色带不需要 0.45px 的自适应重采样：临时放粗投影精度，省掉大部分插值点
    const prec = rc.proj.precision(); rc.proj.precision(BATHY_PRECISION);
    bathy.layers.forEach((g, i) => {
      if (!pal.depth[i]) return;
      ctx.beginPath(); path(g); ctx.fillStyle = pal.depth[i]; ctx.fill();
    });
    rc.proj.precision(prec);
  }

  // 赤道实线 + 回归线 / 极圈虚线：比普通经纬网略重，给球面一点地图册的骨架感
  function lats() {
    const { ctx, pal, path } = rc;
    if (!pal.lat) return;
    ctx.strokeStyle = pal.lat;
    ctx.setLineDash([3, 4]); ctx.lineWidth = 0.6;
    ctx.beginPath(); path(TROPICS); ctx.stroke();
    ctx.setLineDash([]); ctx.lineWidth = 0.8;
    ctx.beginPath(); path(EQUATOR); ctx.stroke();
  }

  // 陆地一次投影到 Path2D：先在球面裁剪内向右下错位填一层投影（纸面浮起感），再填陆地、描国界（兼作海岸线）；最后补极地冰盖
  function land() {
    const { ctx, pal, path } = rc;
    const p = new Path2D();
    path.context(p); path(rc.LAND); path.context(ctx);
    if (pal.landLift) {
      ctx.save();
      ctx.beginPath(); path(rc.SPHERE); ctx.clip();
      ctx.translate(LIFT[0], LIFT[1]);
      ctx.fillStyle = pal.landLift; ctx.fill(p);
      ctx.restore();
    }
    ctx.fillStyle = pal.land;
    ctx.fill(p);
    ctx.lineWidth = 0.5;
    ctx.strokeStyle = pal.border;
    ctx.stroke(p);
    if (!pal.ice) return;
    if (iceSrc !== rc.feats) { iceSrc = rc.feats; iceFc = { type: "FeatureCollection", features: rc.feats.filter((f) => ICE.has(f.properties.iso)) }; }
    if (!iceFc.features.length) return;
    ctx.beginPath();
    path(iceFc);
    ctx.fillStyle = pal.ice;
    ctx.fill();
    ctx.stroke();
  }

  function sprites() {
    const { pal, dpr } = rc;
    const key = `${dpr}|${pal.city}`;
    if (city.spriteKey === key) return city.sprites;
    const rgb = pal.city || "255,204,140";
    city.sprites = SPRITE_R.map((r) => {
      const cv = document.createElement("canvas"); const n = Math.max(2, Math.ceil(r * 2 * dpr)); cv.width = cv.height = n;
      const g = cv.getContext("2d"); const c = n / 2;
      const gr = g.createRadialGradient(c, c, 0, c, c, c);
      gr.addColorStop(0, "rgba(255,250,236,1)"); gr.addColorStop(0.1, `rgba(${rgb},0.95)`); gr.addColorStop(0.32, `rgba(${rgb},0.32)`); gr.addColorStop(1, `rgba(${rgb},0)`);
      g.fillStyle = gr; g.fillRect(0, 0, n, n);
      return { cv, r };
    });
    city.spriteKey = key;
    return city.sprites;
  }

  // 晨昏线暖边 + 夜面城市灯光（深色主题）；叠在夜影之上、球体明暗之下，球缘随明暗一起压暗
  function night(R) {
    const { ctx, pal, path } = rc;
    if (pal.dusk && pal.nightA > 0) {
      const ring = rc.projection.nightPaths()[0];
      ctx.save();
      ctx.beginPath(); path(rc.SPHERE); ctx.clip();
      ctx.beginPath(); path({ type: "LineString", coordinates: ring.coordinates[0] });
      ctx.strokeStyle = pal.dusk;
      for (const [w, a] of [[0.04, 0.18], [0.016, 0.34], [0.005, 0.5]]) { ctx.lineWidth = Math.max(1, R * w); ctx.globalAlpha = a; ctx.stroke(); }
      ctx.restore();
    }
    if (!(pal.cityA > 0)) return;
    if (!city.pts) { lazy(city, document.documentElement.dataset.citiesSrc || "data/cities.json", (d) => { city.pts = Array.isArray(d?.p) ? d.p : []; }); return; }
    const key = `${rc.anti[0]}|${rc.anti[1]}|${city.pts.length}`;
    if (city.key !== key) { city.night = nightCities(city.pts, rc.anti); city.key = key; }
    const pts = city.night;
    if (!pts.length) return;
    const sp = sprites(); const z = Math.min(1.8, Math.pow(rc.v.zoom, 0.4));
    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    for (let i = 0; i < pts.length; i += 4) {
      const p = rc.projection.P(pts[i], pts[i + 1], 16);
      if (!p) continue;
      const s = sp[pts[i + 2] - 1]; const r = s.r * z;
      ctx.globalAlpha = pal.cityA * pts[i + 3] * p.a;
      ctx.drawImage(s.cv, p.x - r, p.y - r, r * 2, r * 2);
    }
    ctx.restore();
  }

  return { ocean, lats, land, night };
}
