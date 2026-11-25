// 投影与经纬拾取：3D 正射、平面 Natural Earth，以及两者之间的逐帧插值投影。
import { clamp } from "../util.js";

export const TAU = Math.PI * 2;
export const RAD = Math.PI / 180;
export const DEG = 180 / Math.PI;
export const NE_X = d3.geoNaturalEarth1Raw(Math.PI, 0)[0];  // 平面图半宽（单位投影坐标）
export const NE_Y = d3.geoNaturalEarth1Raw(0, Math.PI / 2)[1];  // 平面图半高
export const ZOOM = { globe: [1, 7], flat: [1, 8] };
export const HOME = { lng: 105, lat: 24 };  // 地球首屏朝向亚洲中心：rotate([-105, -24])
export const FLAT_LNG = 150;  // 平面图中心经度：接缝落在大西洋，美洲不被切开
// 地球视角下每个地区的中心与缩放；平面图按 REGION_BOX 现算
export const REGION_VIEW = {
  global: { lng: HOME.lng, lat: HOME.lat, zoom: 1 },
  asia: { lng: 102, lat: 28, zoom: 1.6 },
  mideast: { lng: 46, lat: 28, zoom: 2.7 },
  europe: { lng: 14, lat: 50, zoom: 2.4 },
  africa: { lng: 18, lat: 3, zoom: 1.65 },
  americas: { lng: -84, lat: 12, zoom: 1.3 },
  oceania: { lng: 150, lat: -24, zoom: 2 },
};
export const wrap = (d) => ((((d + 180) % 360) + 360) % 360) - 180;

// 太阳直射点的对跖点（夜半球中心），用于晨昏线
export function antisolar(d = new Date()) {
  const doy = (d - Date.UTC(d.getUTCFullYear(), 0, 0)) / 864e5;
  const decl = -23.44 * Math.cos((TAU / 365) * (doy + 10));
  const hours = d.getUTCHours() + d.getUTCMinutes() / 60;
  const g = (TAU / 365) * (doy - 1 + (hours - 12) / 24);
  const eot = 229.18 * (0.000075 + 0.001868 * Math.cos(g) - 0.032077 * Math.sin(g) - 0.014615 * Math.cos(2 * g) - 0.040849 * Math.sin(2 * g));
  const sunLng = -15 * (hours - 12 + eot / 60);
  return [wrap(sunLng + 180), -decl];
}

export function makeStars(n) {
  let seed = 7;
  const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  return Array.from({ length: n }, () => ({ x: rnd(), y: rnd(), r: rnd() < 0.86 ? 0.5 + rnd() * 0.4 : 0.9 + rnd() * 0.5, a: 0.12 + rnd() * rnd() * 0.55 }));
}

export function createProjection(rc) {
  // 投影：t=0 正射（地球），t=1 自然地球（平面），中间逐帧插值
  const mutate = d3.geoProjectionMutator((t) => (t <= 0 ? d3.geoOrthographicRaw : t >= 1 ? d3.geoNaturalEarth1Raw
    : (x, y) => {
      const a = d3.geoOrthographicRaw(x, y);
      const b = d3.geoNaturalEarth1Raw(x, y);
      return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
    }));
  const proj = mutate(0).precision(0.45).clipAngle(90);
  let projT = 0;
  const path = d3.geoPath(proj, rc.ctx);
  rc.proj = proj;
  rc.path = path;
  rc.SPHERE = { type: "Sphere" };
  rc.GRAT = d3.geoGraticule().step([20, 20])();

  /* ---------- 视野与投影 ---------- */
  function flatTy(lat, s) {
    const ext = NE_Y * s;
    if (2 * ext <= rc.h) return rc.h / 2;
    const y = d3.geoNaturalEarth1Raw(0, clamp(lat, -85, 85) * RAD)[1];
    return clamp(rc.h / 2 + y * s, rc.h - ext, ext);
  }
  const flatLocked = () => 2 * NE_Y * rc.baseF * rc.v.zoom <= rc.h;
  const viewCenter = () => [rc.v.lng, rc.v.lat * (1 - rc.morph)];

  function setup() {
    const t = rc.morph;
    if (t !== projT) { mutate(t); projT = t; }
    const sG = rc.baseR * rc.v.zoom;
    const sF = rc.baseF * rc.v.zoom;
    const s = sG + (sF - sG) * t;
    // 球心纵向位置带上 rc.oy（手机避开上下控件）；摊平成平面图时逐帧过渡到平面居中
    const cy = rc.h / 2 + (rc.oy || 0);
    const ty = cy + (flatTy(rc.v.lat, sF) - cy) * t;
    proj.scale(s).translate([(rc.w - rc.inset) / 2, ty]).rotate([-rc.v.lng, -rc.v.lat * (1 - t), 0])
      .clipAngle(t <= 0 ? 90 : t >= 1 ? null : 90 + 89 * t);
  }

  function clampView() {
    const [z0, z1] = ZOOM[rc.viewMode];
    rc.zoomTarget = clamp(rc.zoomTarget, z0, z1);
    rc.v.zoom = clamp(rc.v.zoom, rc.flight ? z0 * 0.7 : z0, z1);
    rc.v.lng = wrap(rc.v.lng);
    rc.v.lat = clamp(rc.v.lat, -78, 78);
    if (rc.viewMode === "flat" && !rc.morphAnim && !flatLocked()) {
      const s = rc.baseF * rc.v.zoom;
      rc.v.lat = d3.geoNaturalEarth1Raw.invert(0, (flatTy(rc.v.lat, s) - rc.h / 2) / s)[1] * DEG;
    }
  }

  const degPerPx = () => (rc.morph < 0.5 ? DEG / (rc.baseR * rc.v.zoom) : DEG / (rc.baseF * rc.v.zoom * 0.8707));

  // 经纬度 → 屏幕坐标 + 可见度（背面不画，球缘渐隐）
  function P(lng, lat, margin = 40) {
    if (!Number.isFinite(lng) || !Number.isFinite(lat)) return null;
    let a = 1;
    if (rc.morph < 1) {
      const clip = (rc.morph <= 0 ? 90 : 90 + 89 * rc.morph) * RAD;
      const d = d3.geoDistance([lng, lat], viewCenter());
      if (d >= clip) return null;
      if (rc.morph <= 0) a = clamp((Math.cos(d) - 0.03) / 0.22, 0, 1);
      if (a <= 0) return null;
    }
    const p = proj([lng, lat]);
    if (!p || p[0] < -margin || p[0] > rc.w + margin || p[1] < -margin || p[1] > rc.h + margin) return null;
    return { x: p[0], y: p[1], a };
  }

  function nightPaths() {
    if (!rc.nightRings) rc.nightRings = [90, 87, 84, 80].map((r) => d3.geoCircle().center(rc.anti).radius(r).precision(3)());
    return rc.nightRings;
  }

  function lngLatAt(x, y) {
    if (rc.morph > 0 && rc.morph < 1) return null;
    setup();
    const ll = proj.invert([x, y]);
    if (!ll || !Number.isFinite(ll[0]) || !Number.isFinite(ll[1])) return null;
    if (rc.morph === 0 && d3.geoDistance(ll, viewCenter()) > Math.PI / 2) return null;
    const back = proj(ll);
    if (!back || Math.hypot(back[0] - x, back[1] - y) > 1.5) return null;
    return ll;
  }

  function countryAt(x, y) {
    const ll = lngLatAt(x, y);
    if (!ll) return null;
    if (!rc.bboxes) rc.bboxes = rc.feats.map((f) => d3.geoBounds(f));
    for (let i = 0; i < rc.feats.length; i++) {
      const [[w0, s0], [e0, n0]] = rc.bboxes[i];
      if (ll[1] < s0 - 0.5 || ll[1] > n0 + 0.5) continue;
      const inLng = w0 <= e0 ? ll[0] >= w0 - 0.5 && ll[0] <= e0 + 0.5 : ll[0] >= w0 - 0.5 || ll[0] <= e0 + 0.5;
      if (!inLng) continue;
      if (d3.geoContains(rc.feats[i], ll)) return { f: rc.feats[i], ll };
    }
    return null;
  }

  return { setup, clampView, degPerPx, P, flatLocked, viewCenter, nightPaths, lngLatAt, countryAt, flatTy };
}
