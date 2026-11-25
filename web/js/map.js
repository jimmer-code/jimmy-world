// 交互式地球：HiDPI canvas + 本地 d3 v7。
// 两种视角共用一套视野状态 {lng, lat, zoom}：
//   3D 地球 = d3.geoOrthographic，平面图 = d3.geoNaturalEarth1；切换时用 geoProjectionMutator 把两种投影逐帧插值，地球平滑摊开成平面。
// 画面：星空 / 球底投影 / 大气光晕 / 径向渐变海洋 / 经纬网 / 陆地与国界 / 晨昏线 / 球体明暗与边缘光，颜色全部读 CSS 变量（--g-*）。
// 交互：拖拽旋转带惯性、滚轮与双指缩放（有阻尼和上下限）、闲置极缓自转、沿球面大圆飞行、悬停毛玻璃浮卡、点国家开该国事件列表。
// 标记：只画正面可见的点并在球缘渐隐；五件大事编号图钉、同城聚合气泡、防碰撞标签、拱起的大圆关联弧线与光流、专题图层。
import {
  esc, clamp, isDesktop, reducedMotion, CAT, CAT_KEYS, catOf, ccls,
  cpShort, cpName, cpPct, chg, quakePlace, disasterZh, makeGeo, fmtNum, dateMD, fmtDay,
  oneSentence, clipText, icon, REGION_BOX,
} from "./util.js";
import { buildLanes, laneAt } from "./lanes.js";

const TAU = Math.PI * 2;
const RAD = Math.PI / 180;
const DEG = 180 / Math.PI;
const NE_X = d3.geoNaturalEarth1Raw(Math.PI, 0)[0];     // 平面图半宽（单位投影坐标）
const NE_Y = d3.geoNaturalEarth1Raw(0, Math.PI / 2)[1]; // 平面图半高
const ZOOM = { globe: [1, 7], flat: [1, 8] };
const AUTO_SPEED = 0.0011;   // 自转：度 / 毫秒，约 5.5 分钟一圈
const AUTO_IDLE = 2600;      // 交互结束多久后恢复自转
const INERTIA_TAU = 380;     // 惯性衰减时间常数（毫秒）
const MORPH_MS = 900;
const HOME = { lng: 105, lat: 24 }; // 地球首屏朝向亚洲中心：rotate([-105, -24])
const FLAT_LNG = 150;               // 平面图中心经度：接缝落在大西洋，美洲不被切开
const VIEW_KEY = "jworld.view";
const AUTO_KEY = "jworld.autorotate";

// 地球视角下每个地区的中心与缩放；平面图按 REGION_BOX 现算
const REGION_VIEW = {
  global: { lng: HOME.lng, lat: HOME.lat, zoom: 1 },
  asia: { lng: 102, lat: 28, zoom: 1.6 },
  mideast: { lng: 46, lat: 28, zoom: 2.7 },
  europe: { lng: 14, lat: 50, zoom: 2.4 },
  africa: { lng: 18, lat: 3, zoom: 1.65 },
  americas: { lng: -84, lat: 12, zoom: 1.3 },
  oceania: { lng: 150, lat: -24, zoom: 2 },
};

// 航运主干道（权重 ×3，恒标名字）；其余咽喉按 权重 × |偏离| 竞争标签位
const CP_MAJOR = new Set(["Strait of Hormuz", "Suez Canal", "Bab el-Mandeb Strait", "Malacca Strait", "Panama Canal", "Taiwan Strait", "Bosporus Strait", "Cape of Good Hope"]);
// 股市短标签：world[].label 优先，旧版次没有 label 时用 ISO3 → 短名兜底；STOCK_PT 是放标签的代表点（国土质心常跑偏）
const ISO_SHORT = { USA: "美", CHN: "中", HKG: "港", TWN: "台", JPN: "日", KOR: "韩", IND: "印", DEU: "德", GBR: "英", FRA: "法", AUS: "澳", BRA: "巴", CAN: "加", SGP: "新", ITA: "意", ESP: "西", RUS: "俄", MEX: "墨", IDN: "印尼", ZAF: "南非", SAU: "沙", TUR: "土", NLD: "荷", CHE: "瑞", NZL: "新西兰", ARG: "阿根廷", CHL: "智利", POL: "波", ISR: "以", ARE: "阿", NOR: "挪", SWE: "瑞典" };
const STOCK_PT = { USA: [-98, 39], CHN: [104, 35], HKG: [114.2, 22.3], TWN: [121, 23.7], JPN: [138, 37], KOR: [127.9, 36.4], IND: [79, 22.5], DEU: [10.4, 51], GBR: [-1.8, 53.5], FRA: [2.4, 46.6], AUS: [134, -25], BRA: [-52, -10], CAN: [-106, 56], SGP: [103.8, 1.35] };
// 股市标签占位优先级：按经济体量排，序号越小越先占位（同屏放不下时小市场让位）
const STOCK_CORE = new Map(["USA", "CHN", "JPN", "DEU", "GBR", "FRA", "IND", "HKG", "TWN", "KOR", "BRA", "AUS", "CAN", "ITA"].map((iso, i) => [iso, i]));
// 标题卡尺寸档：先全宽标题，挤不下逐级缩到 13 字、11 字，最后再缩字号一级——平面图 5 卡必现，绝不丢卡
// 标题截短优先断在空格 / 标点处（「COP31未达成协议 欧盟拒绝签字」→「COP31未达成协议」），断不出完整短语再加省略号
const clipTitle = (t, n) => {
  const cs = [...String(t ?? "")];
  if (cs.length <= n) return cs.join("");
  for (let i = n; i >= 5; i--) if (/[\s，、：:；]/.test(cs[i] || "")) return cs.slice(0, i).join("");
  return clipText(t, n);
};
const CTIERS = [
  { clip: 18, fs: 14, sub: 12, h: 44 },
  { clip: 13, fs: 14, sub: 12, h: 44 },
  { clip: 11, fs: 14, sub: 12, h: 44 },
  { clip: 11, fs: 12.5, sub: 11, h: 38 },
];

const wrap = (d) => ((((d + 180) % 360) + 360) % 360) - 180;
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, val) { try { localStorage.setItem(k, val); } catch { /* 无痕模式不记 */ } },
};

// 跨模块契约：map.js 自己把地区改回全球时派发（main.js 是地区状态的所有者，不在此直接改它的状态）
const dispatchRegion = (region, source) =>
  document.dispatchEvent(new CustomEvent("jw:regionchange", { bubbles: true, detail: { region, source } }));

// 太阳直射点的对跖点（夜半球中心），用于晨昏线
function antisolar(d = new Date()) {
  const doy = (d - Date.UTC(d.getUTCFullYear(), 0, 0)) / 864e5;
  const decl = -23.44 * Math.cos((TAU / 365) * (doy + 10));
  const hours = d.getUTCHours() + d.getUTCMinutes() / 60;
  const g = (TAU / 365) * (doy - 1 + (hours - 12) / 24);
  const eot = 229.18 * (0.000075 + 0.001868 * Math.cos(g) - 0.032077 * Math.sin(g) - 0.014615 * Math.cos(2 * g) - 0.040849 * Math.sin(2 * g));
  const sunLng = -15 * (hours - 12 + eot / 60);
  return [wrap(sunLng + 180), -decl];
}

function makeStars(n) {
  let seed = 7;
  const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  return Array.from({ length: n }, () => ({ x: rnd(), y: rnd(), r: rnd() < 0.86 ? 0.5 + rnd() * 0.4 : 0.9 + rnd() * 0.5, a: 0.12 + rnd() * rnd() * 0.55 }));
}

export function createMap({ el, on }) {
  const canvas = document.createElement("canvas");
  canvas.className = "globe-cv";
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", "交互式地球：拖动旋转，滚轮或双指缩放，点标记查看事件");
  el.prepend(canvas);
  const ctx = canvas.getContext("2d");
  const tipEl = el.querySelector("#maptip");

  // 投影：t=0 正射（地球），t=1 自然地球（平面），中间逐帧插值
  const mutate = d3.geoProjectionMutator((t) => (t <= 0 ? d3.geoOrthographicRaw : t >= 1 ? d3.geoNaturalEarth1Raw
    : (x, y) => {
      const a = d3.geoOrthographicRaw(x, y);
      const b = d3.geoNaturalEarth1Raw(x, y);
      return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
    }));
  const proj = mutate(0).precision(0.45).clipAngle(90);
  let projT = 0;
  const path = d3.geoPath(proj, ctx);
  const SPHERE = { type: "Sphere" };
  const GRAT = d3.geoGraticule().step([20, 20])();

  let w = 1;
  let h = 1;
  let inset = 0; // 右侧悬浮栏压住的宽度：球心、缩放、标签都只用左边这块
  let dpr = 1;
  let baseR = 1;
  let baseF = 1;
  const v = { lng: HOME.lng, lat: HOME.lat, zoom: 1 };
  let zoomTarget = 1;
  let viewMode = store.get(VIEW_KEY) === "flat" ? "flat" : "globe";
  let morph = viewMode === "flat" ? 1 : 0;
  let morphAnim = null;
  let flight = null;
  let inertia = null;
  let drag = null;
  let pinch = null;
  const pointers = new Map();
  let hovering = false;
  let autoHold = false; // main.js 通过 holdAuto() 在右栏详情期间按住自转
  let lastInteract = 0;
  let autoOn = store.get(AUTO_KEY) ? store.get(AUTO_KEY) === "on" : !reducedMotion();
  let autoSpeed = 0;
  let autoTimer = 0;
  let raf = 0;
  let settleTimer = 0;
  let last = 0;
  let lastDraw = 0;
  let inView = true;
  let pal = null;
  const stars = makeStars(240);
  let anti = antisolar();
  let nightRings = null;
  let blocks = [];
  let blocksAt = 0;
  let dbgLayout = null;
  let hits = [];
  const pinPos = new Map();
  let tip = null;
  let lastScroll = 0;
  const textCache = new Map();

  let ed = null;
  let stories = [];
  let byId = new Map();
  let topRank = new Map();
  let feats = [];
  let LAND = null;
  let bboxes = [];
  let storyIso = new Map();
  let threadIso = new Set();
  let lanes = [];
  let geo = null;
  let mountedCountries = null;
  let groupsCache = null;
  const st = { focusQ: null, mode: "news", region: "global", thread: null, sel: null, hover: null, arcs: [], country: null, hoverIso: null };

  /* ---------- 调色板（CSS 变量） ---------- */
  // 细斜纹（股市专题无数据国家底色）：8px 对角线平铺
  function hatch(color) {
    const c = document.createElement("canvas");
    c.width = c.height = 8;
    const g2 = c.getContext("2d");
    g2.strokeStyle = color;
    g2.lineWidth = 1;
    g2.beginPath();
    g2.moveTo(-2, 10);
    g2.lineTo(10, -2);
    g2.stroke();
    return ctx.createPattern(c, "repeat");
  }
  function readPalette() {
    const cs = getComputedStyle(document.documentElement);
    const g = (k, fb = "") => cs.getPropertyValue(k).trim() || fb;
    const dark = document.documentElement.dataset.theme === "dark";
    pal = {
      font: g("--font-ui", "sans-serif"),
      oceanHi: g("--g-ocean-hi", "#dfe8f2"), oceanMid: g("--g-ocean-mid", "#c9d6e4"), oceanLo: g("--g-ocean-lo", "#b3c3d6"),
      land: g("--g-land", "#fbfaf7"), landDim: g("--g-land-dim", "rgba(0,0,0,0.04)"), border: g("--g-border", "rgba(0,0,0,0.2)"),
      grat: g("--g-grat", "rgba(0,0,0,0.06)"), outline: g("--g-outline", "rgba(0,0,0,0.12)"),
      atmo: g("--g-atmo", "rgba(120,160,230,0.3)"), atmoMid: g("--g-atmo-mid", "rgba(120,160,230,0.12)"), atmo0: g("--g-atmo-0", "rgba(120,160,230,0)"),
      shadow: g("--g-shadow", ""), rim: g("--g-rim", "rgba(255,255,255,0.6)"), shade: g("--g-shade", "rgba(0,0,0,0.1)"),
      spec: g("--g-spec", "rgba(255,255,255,0.3)"), spec0: g("--g-spec-0", "rgba(255,255,255,0)"),
      night: g("--g-night", "#000"), nightA: Number(g("--g-night-a", "0.1")) || 0, stars: g("--g-stars") === "1", star: g("--g-star", "#fff"),
      heat: [1, 2, 3, 4, 5].map((i) => g(`--g-heat-${i}`)), count: g("--g-count", "#0066cc"), labelSub: g("--g-label-sub", "#6e6e73"), sel: g("--g-sel"), selLine: g("--g-sel-line"), hover: g("--g-hover"), thread: g("--g-thread"),
      labelBg: g("--g-label-bg"), labelInk: g("--g-label-ink"), labelLine: g("--g-label-line"), labelShadow: g("--g-label-shadow"),
      ring: g("--g-ring", "#fff"), pinShadow: g("--g-pin-shadow", "rgba(0,0,0,0.25)"), bubble: g("--g-bubble"), bubbleInk: g("--g-bubble-ink"),
      up: g("--up-mk"), down: g("--down-mk"), flatMk: g("--flat-mk"), upT: g("--up"), downT: g("--down"),
      fx: { up: [1, 2, 3, 4].map((i) => g(`--fx-up-${i}`)), down: [1, 2, 3, 4].map((i) => g(`--fx-down-${i}`)) },
      lane: g("--g-lane", "#0071e3"), ship: g("--g-ship", "#0071e3"),
      // 航运警示色（--g-ship-*）与股市无数据底（--g-nodata）由 app.css 提供；缺失时用内置兜底，不报错
      shipOk: g("--g-ship-ok", dark ? "#8198b3" : "#7487a0"), shipWarn: g("--g-ship-warn", dark ? "#ff9f0a" : "#ff9500"), shipDanger: g("--g-ship-danger", dark ? "#ff453a" : "#ff3b30"),
      nodata: g("--g-nodata", dark ? "rgba(255,255,255,0.07)" : "rgba(110,110,115,0.10)"),
      lv: { red: g("--lv-red"), orange: g("--lv-orange"), green: g("--lv-green") }, qk: g("--qk"),
      cat: Object.fromEntries(CAT_KEYS.map((k) => [k, { c: g(`--c-${k}`), pin: g(`--c-${k}-pin`), on: g(`--c-${k}-on`, "#fff") }])),
    };
    pal.nodataPat = hatch(pal.nodata);
    textCache.clear();
    groupsCache = null;
  }
  readPalette();
  new MutationObserver(() => { readPalette(); invalidate(); })
    .observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  /* ---------- 视野与投影 ---------- */
  function flatTy(lat, s) {
    const ext = NE_Y * s;
    if (2 * ext <= h) return h / 2;
    const y = d3.geoNaturalEarth1Raw(0, clamp(lat, -85, 85) * RAD)[1];
    return clamp(h / 2 + y * s, h - ext, ext);
  }
  const flatLocked = () => 2 * NE_Y * baseF * v.zoom <= h;
  const viewCenter = () => [v.lng, v.lat * (1 - morph)];

  function setup() {
    const t = morph;
    if (t !== projT) { mutate(t); projT = t; }
    const sG = baseR * v.zoom;
    const sF = baseF * v.zoom;
    const s = sG + (sF - sG) * t;
    const ty = h / 2 + (flatTy(v.lat, sF) - h / 2) * t;
    proj.scale(s).translate([(w - inset) / 2, ty]).rotate([-v.lng, -v.lat * (1 - t), 0])
      .clipAngle(t <= 0 ? 90 : t >= 1 ? null : 90 + 89 * t);
  }

  function clampView() {
    const [z0, z1] = ZOOM[viewMode];
    zoomTarget = clamp(zoomTarget, z0, z1);
    v.zoom = clamp(v.zoom, flight ? z0 * 0.7 : z0, z1);
    v.lng = wrap(v.lng);
    v.lat = clamp(v.lat, -78, 78);
    if (viewMode === "flat" && !morphAnim && !flatLocked()) {
      const s = baseF * v.zoom;
      v.lat = d3.geoNaturalEarth1Raw.invert(0, (flatTy(v.lat, s) - h / 2) / s)[1] * DEG;
    }
  }

  const degPerPx = () => (morph < 0.5 ? DEG / (baseR * v.zoom) : DEG / (baseF * v.zoom * 0.8707));

  // 经纬度 → 屏幕坐标 + 可见度（背面不画，球缘渐隐）
  function P(lng, lat, margin = 40) {
    if (!Number.isFinite(lng) || !Number.isFinite(lat)) return null;
    let a = 1;
    if (morph < 1) {
      const clip = (morph <= 0 ? 90 : 90 + 89 * morph) * RAD;
      const d = d3.geoDistance([lng, lat], viewCenter());
      if (d >= clip) return null;
      if (morph <= 0) a = clamp((Math.cos(d) - 0.03) / 0.22, 0, 1);
      if (a <= 0) return null;
    }
    const p = proj([lng, lat]);
    if (!p || p[0] < -margin || p[0] > w + margin || p[1] < -margin || p[1] > h + margin) return null;
    return { x: p[0], y: p[1], a };
  }

  /* ---------- 动画循环 ---------- */
  function invalidate() { kick(); }
  function kick() {
    if (raf) return;
    last = performance.now();
    raf = requestAnimationFrame(frame);
  }
  function interacted() {
    lastInteract = performance.now();
    scheduleAuto();
  }
  function scheduleAuto(ms = AUTO_IDLE + 60) {
    clearTimeout(autoTimer);
    autoTimer = setTimeout(kick, ms);
  }
  function autoWanted(now) {
    return autoOn && inView && !document.hidden && viewMode === "globe" && morph === 0 && !reducedMotion()
      && !drag && !pinch && !flight && !inertia && !hovering && !autoHold && st.hover == null
      && st.sel == null && !st.thread && !st.country && st.region === "global" && !(tip && tip.pinned)
      && now - lastInteract > AUTO_IDLE;
  }
  function hasAmbient() {
    if (reducedMotion() || !inView || document.hidden || !ed) return false;
    if (st.mode === "news" && (st.sel != null || (st.arcs.length && (morph === 0 || morph === 1)))) return true;
    return st.mode === "ships" && lanes.length > 0 && (morph === 0 || morph === 1);
  }

  function refreshAfterSettle() {
    // 投影变形刚结束时再补一帧：平面图没有自转兜底，控件/字体布局若在末帧后稳定，
    // 不能把这帧的碰撞结果冻住；下一帧重算障碍物后空闲仍会自动停画。
    clearTimeout(settleTimer);
    blocksAt = 0;
    settleTimer = setTimeout(() => { blocksAt = 0; groupsCache = null; invalidate(); }, 80);
  }

  function frame(now) {
    raf = 0;
    const dt = clamp(now - last, 0, 50);
    last = now;
    let busy = false;
    if (morphAnim) {
      const e = clamp((now - morphAnim.start) / morphAnim.dur, 0, 1);
      morph = morphAnim.from + (morphAnim.to - morphAnim.from) * d3.easeCubicInOut(e);
      if (e >= 1) { morph = morphAnim.to; morphAnim = null; groupsCache = null; blocksAt = 0; refreshAfterSettle(); }
      busy = true;
    }
    if (flight) {
      const e = clamp((now - flight.start) / flight.dur, 0, 1);
      flight.step(d3.easeCubicInOut(e));
      if (e >= 1) { const f = flight; flight = null; Object.assign(v, f.to); f.done?.(); }
      busy = true;
    } else if (inertia) {
      const k = Math.exp(-dt / INERTIA_TAU);
      inertia.vx *= k;
      inertia.vy *= k;
      v.lng -= inertia.vx * dt;
      if (!(viewMode === "flat" && flatLocked())) v.lat += inertia.vy * dt;
      if (Math.hypot(inertia.vx, inertia.vy) < 0.0003) inertia = null;
      busy = true;
    }
    if (!flight) {
      if (Math.abs(zoomTarget - v.zoom) > 0.0004) { v.zoom += (zoomTarget - v.zoom) * (1 - Math.exp(-dt / 85)); busy = true; } else v.zoom = zoomTarget;
    }
    const want = autoWanted(now) ? AUTO_SPEED : 0;
    autoSpeed += (want - autoSpeed) * (1 - Math.exp(-dt / (want ? 650 : 240))); // 停转 240ms 内平稳减速到 0，恢复则缓一些
    if (autoSpeed > 0.00002) { v.lng -= autoSpeed * dt; busy = true; } else if (!want) autoSpeed = 0;
    clampView();
    const ambient = hasAmbient();
    if (busy || !ambient || now - lastDraw > 30) { draw(now); lastDraw = now; }
    if (busy || ambient) raf = requestAnimationFrame(frame);
  }

  /* ---------- 绘制 ---------- */
  function rr(x, y, ww, hh, r) {
    ctx.beginPath();
    if (ctx.roundRect) { ctx.roundRect(x, y, ww, hh, r); return; }
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + ww, y, x + ww, y + hh, r);
    ctx.arcTo(x + ww, y + hh, x, y + hh, r);
    ctx.arcTo(x, y + hh, x, y, r);
    ctx.arcTo(x, y, x + ww, y, r);
    ctx.closePath();
  }
  function measure(t, font) {
    const k = `${font}|${t}`;
    let m = textCache.get(k);
    if (m == null) { ctx.font = font; m = ctx.measureText(t).width; textCache.set(k, m); }
    return m;
  }
  const fontOf = (fs, wt) => `${wt} ${fs}px ${pal.font}`;

  function updateBlocks(now) {
    if (now - blocksAt < 400) return;
    blocksAt = now;
    const r = el.getBoundingClientRect();
    blocks = [...el.querySelectorAll(".float")].filter((n) => !n.hidden && n.offsetParent !== null).map((n) => {
      const b = n.getBoundingClientRect();
      return { x: b.left - r.left - 6, y: b.top - r.top - 6, w: b.width + 12, h: b.height + 12 };
    }).filter((b) => b.w > 14 && b.h > 14);
  }

  function nightPaths() {
    if (!nightRings) nightRings = [90, 87, 84, 80].map((r) => d3.geoCircle().center(anti).radius(r).precision(3)());
    return nightRings;
  }

  function groups() {
    if (groupsCache) return groupsCache;
    const m = new Map();
    const add = (key, fill, line, f) => {
      if (!fill) return;
      if (!m.has(key)) m.set(key, { fill, line, list: [] });
      m.get(key).list.push(f);
    };
    const selIso = st.sel != null ? byId.get(st.sel)?.iso3 : null;
    const stocks = stockByIso();
    for (const f of feats) {
      const iso = f.properties.iso;
      if (st.mode === "news") {
        const n = storyIso.get(iso)?.length || 0;
        if (n) add(`h${heatStep(n)}`, pal.heat[heatStep(n)], null, f);
        if (st.region !== "global" && f.properties.region !== st.region) add("dim", pal.landDim, null, f);
        if (threadIso.has(iso)) add("thread", pal.thread, pal.selLine, f);
        if (iso === selIso || iso === st.country) add("sel", pal.sel, pal.selLine, f);
      } else if (st.mode === "stocks") {
        const val = stocks.get(iso)?.change_pct;
        if (Number.isFinite(val)) {
          const a = Math.abs(val);
          const step = a >= 3 ? 4 : a >= 1.5 ? 3 : a >= 0.5 ? 2 : 1;
          add(`${val > 0 ? "u" : "d"}${step}`, pal.fx[val > 0 ? "up" : "down"][step - 1], null, f);
        } else add("nd", pal.nodataPat, null, f); // 无数据：细斜纹，和低涨跌色阶区分开
      }
    }
    const order = ["h0", "h1", "h2", "h3", "h4", "dim", "thread", "nd", "d1", "d2", "d3", "d4", "u1", "u2", "u3", "u4", "sel"];
    groupsCache = order.filter((k) => m.has(k)).map((k) => {
      const g = m.get(k);
      return { fill: g.fill, line: g.line, fc: { type: "FeatureCollection", features: g.list } };
    });
    return groupsCache;
  }

  function draw(now) {
    if (!ed || !LAND || !pal) return;
    updateBlocks(now);
    setup();
    const t = morph;
    const gl = 1 - t;
    const R = proj.scale();
    const [cx, cy] = proj.translate();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    ctx.globalAlpha = 1;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";

    // 星空（深色主题）
    if (pal.stars) {
      ctx.fillStyle = pal.star;
      for (const s of stars) {
        ctx.globalAlpha = s.a;
        ctx.beginPath();
        ctx.arc(s.x * w, s.y * h, s.r, 0, TAU);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    }
    // 球底投影 + 大气光晕（只在地球视角）
    if (gl > 0.01) {
      ctx.globalAlpha = gl;
      if (pal.shadow) {
        ctx.save();
        const rx = R * 0.8;
        ctx.translate(cx, cy + R * 0.97);
        ctx.scale(1, 0.13);
        const gr = ctx.createRadialGradient(0, 0, 0, 0, 0, rx);
        gr.addColorStop(0, pal.shadow);
        gr.addColorStop(1, "rgba(0,0,0,0)");
        ctx.fillStyle = gr;
        ctx.beginPath();
        ctx.arc(0, 0, rx, 0, TAU);
        ctx.fill();
        ctx.restore();
      }
      const ga = ctx.createRadialGradient(cx, cy, R * 0.94, cx, cy, R * 1.17);
      ga.addColorStop(0, pal.atmo);
      ga.addColorStop(0.32, pal.atmoMid);
      ga.addColorStop(1, pal.atmo0);
      ctx.fillStyle = ga;
      ctx.beginPath();
      ctx.arc(cx, cy, R * 1.17, 0, TAU);
      ctx.fill();
      ctx.globalAlpha = 1;
    }
    // 海洋
    ctx.beginPath();
    path(SPHERE);
    if (t < 0.5) {
      const go = ctx.createRadialGradient(cx - R * 0.38, cy - R * 0.42, R * 0.04, cx, cy, R * 1.02);
      go.addColorStop(0, pal.oceanHi);
      go.addColorStop(0.58, pal.oceanMid);
      go.addColorStop(1, pal.oceanLo);
      ctx.fillStyle = go;
    } else {
      const ext = NE_Y * R;
      const go = ctx.createLinearGradient(0, cy - ext, 0, cy + ext);
      go.addColorStop(0, pal.oceanMid);
      go.addColorStop(0.5, pal.oceanHi);
      go.addColorStop(1, pal.oceanMid);
      ctx.fillStyle = go;
    }
    ctx.fill();
    // 经纬网（只露在海面上）
    ctx.beginPath();
    path(GRAT);
    ctx.lineWidth = 0.5;
    ctx.strokeStyle = pal.grat;
    ctx.stroke();
    // 陆地 + 国界：一次几何
    ctx.beginPath();
    path(LAND);
    ctx.fillStyle = pal.land;
    ctx.fill();
    ctx.lineWidth = 0.5;
    ctx.strokeStyle = pal.border;
    ctx.stroke();
    // 冲突国家 / 主线国家 / 选中国家 / 汇率色阶
    for (const g of groups()) {
      ctx.beginPath();
      path(g.fc);
      ctx.fillStyle = g.fill;
      ctx.fill();
      if (g.line) { ctx.lineWidth = 0.8; ctx.strokeStyle = g.line; ctx.stroke(); }
    }
    if (st.hoverIso) {
      const f = feats.find((x) => x.properties.iso === st.hoverIso);
      if (f) { ctx.beginPath(); path(f); ctx.fillStyle = pal.hover; ctx.fill(); ctx.lineWidth = 0.8; ctx.strokeStyle = pal.selLine; ctx.stroke(); }
    }
    // 晨昏线：夜半球由外向内叠几层，边缘柔和
    if (pal.nightA > 0) {
      ctx.fillStyle = pal.night;
      ctx.globalAlpha = pal.nightA / 4;
      for (const ring of nightPaths()) { ctx.beginPath(); path(ring); ctx.fill(); }
      ctx.globalAlpha = 1;
    }
    // 球体明暗：边缘暗角 + 左上高光 + 边缘光
    if (gl > 0.01) {
      ctx.save();
      ctx.beginPath();
      path(SPHERE);
      ctx.clip();
      ctx.globalAlpha = gl * gl;
      let gr = ctx.createRadialGradient(cx, cy, R * 0.5, cx, cy, R);
      gr.addColorStop(0, "rgba(0,0,0,0)");
      gr.addColorStop(1, pal.shade);
      ctx.fillStyle = gr;
      ctx.fillRect(Math.max(0, cx - R), Math.max(0, cy - R), Math.min(w, 2 * R), Math.min(h, 2 * R));
      const sx = cx - R * 0.42;
      const sy = cy - R * 0.5;
      gr = ctx.createRadialGradient(sx, sy, 0, sx, sy, R * 0.95);
      gr.addColorStop(0, pal.spec);
      gr.addColorStop(1, pal.spec0);
      ctx.fillStyle = gr;
      ctx.fillRect(0, 0, w, h);
      ctx.restore();
      ctx.globalAlpha = gl;
      ctx.beginPath();
      path(SPHERE);
      ctx.lineWidth = 1;
      ctx.strokeStyle = pal.rim;
      ctx.stroke();
      ctx.globalAlpha = 1;
    }
    if (t > 0.5) {
      ctx.beginPath();
      path(SPHERE);
      ctx.lineWidth = 0.5;
      ctx.strokeStyle = pal.outline;
      ctx.stroke();
    }

    // 标记层
    hits = [];
    pinPos.clear();
    const obstacles = [];
    const modeItems = [];
    const settled = t === 0 || t === 1;
    if (st.mode === "ships") { if (settled) drawLanes(now); drawShips(obstacles, modeItems, now); }
    if (st.mode === "stocks" && settled) stockItems(modeItems);
    if (st.focusQ) drawDisaster(now, obstacles, modeItems);
    const news = st.mode === "news";
    if (news && settled) drawArcs(now);
    if (news && settled) drawNews(obstacles, true);
    let items = modeItems;
    if (news) {
      const marks = drawMarks(now);
      items = labelItems(marks);
    }
    if (settled) drawLabels(placeLabels(items.sort((a, b) => (b.forced ? 1 : 0) - (a.forced ? 1 : 0) || (b.prio || 0) - (a.prio || 0)), obstacles));
    ctx.globalAlpha = 1;
    placeTip();
  }

  /* ---------- 要闻：国家热度 + 国家件数标签 + 五件大事标题卡 ---------- */
  // 地图上只有一种数字（「美国 14 件」）；五件大事不再编号，直接把标题卡钉在发生地。
  const prio = (s) => (topRank.has(s.id) ? 100 - topRank.get(s.id) : 0) + (Number(s.imp) || 0);
  const box = (x, y, r) => ({ x: x - r, y: y - r, w: r * 2, h: r * 2 });
  const heatStep = (n) => (n >= 8 ? 4 : n >= 5 ? 3 : n >= 3 ? 2 : n >= 2 ? 1 : 0);
  let countryMarks = [];  // [{iso, zh, n, lng, lat, region}]
  let cardIds = new Set(); // 本帧画了标题卡的事件

  function buildCountryMarks() {
    const featBy = new Map(feats.map((f) => [f.properties.iso, f]));
    countryMarks = [...storyIso].map(([iso, ids]) => {
      const list = ids.map((id) => byId.get(id)).filter((s) => s && Number.isFinite(s.lng) && Number.isFinite(s.lat));
      const f = featBy.get(iso);
      if (!f) return null;   // 只给真实国家画件数标签（UNK / 全球这类没有国土的不画）
      // 件数少的国家标在国土中心；件数多的标在新闻发生地的平均位置（美国、俄罗斯的几何中心离新闻太远）
      let ll = list.length >= 3 || !f ? [d3.mean(list, (s) => s.lng), d3.mean(list, (s) => s.lat)] : d3.geoCentroid(f);
      if (!ll.every(Number.isFinite)) ll = [list[0]?.lng, list[0]?.lat];
      const ss = ids.map((id) => byId.get(id)).filter(Boolean);
      return { iso, zh: f?.properties.zh || ss[0]?.country || iso, n: ids.length, lng: ll[0], lat: ll[1], region: f?.properties.region, ids: new Set(ids) };
    }).filter((c) => c && Number.isFinite(c.lng) && Number.isFinite(c.lat)).sort((a, b) => b.n - a.n);
  }
  const countryDim = (c) => (st.region !== "global" && c.region !== st.region) || (st.thread && ![...c.ids].some((id) => st.thread.has(id)));

  const overlapR = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
  const segSeg = (a, b, c, d) => {
    const o = (p, q, r) => (q.x - p.x) * (r.y - p.y) - (q.y - p.y) * (r.x - p.x);
    return o(a, b, c) * o(a, b, d) < 0 && o(c, d, a) * o(c, d, b) < 0;
  };
  const ptInR = (p, r) => p.x > r.x && p.x < r.x + r.w && p.y > r.y && p.y < r.y + r.h;
  // 线段–矩形求交：引线是否穿透标签 / 标题卡矩形用这条，不只看端点
  const segRect = (a, b, r) => {
    if (ptInR(a, r) || ptInR(b, r)) return true;
    const c1 = { x: r.x, y: r.y }, c2 = { x: r.x + r.w, y: r.y }, c3 = { x: r.x + r.w, y: r.y + r.h }, c4 = { x: r.x, y: r.y + r.h };
    return segSeg(a, b, c1, c2) || segSeg(a, b, c2, c3) || segSeg(a, b, c3, c4) || segSeg(a, b, c4, c1);
  };
  // 引线落在卡片上的端点：锚点水平对齐到卡边，垂直取最近的边
  const leadTo = (p, b) => ({ x: clamp(p.x, b.x + 10, b.x + b.w - 10), y: p.y < b.y ? b.y : p.y > b.y + b.h ? b.y + b.h : b.y + b.h / 2 });
  const CHIP_H = 24;
  function chipBox(c, p) {
    const fn = fontOf(13, 600);
    const fc = fontOf(13, 600);
    const tw = measure(c.zh, fn) + 5 + measure(`${c.n} 件`, fc);
    const ww = tw + 20;
    return { x: p.x - ww / 2, y: p.y - CHIP_H / 2, w: ww, h: CHIP_H };
  }
  function drawChip(c, b, a) {
    const on = st.country === c.iso || st.hoverIso === c.iso;
    ctx.globalAlpha = a;
    ctx.save();
    ctx.shadowColor = pal.labelShadow;
    ctx.shadowBlur = 8;
    ctx.shadowOffsetY = 2;
    rr(b.x, b.y, b.w, b.h, b.h / 2);
    ctx.fillStyle = on ? pal.labelInk : pal.labelBg;
    ctx.fill();
    ctx.restore();
    if (!on) { ctx.lineWidth = 0.5; ctx.strokeStyle = pal.labelLine; rr(b.x + 0.25, b.y + 0.25, b.w - 0.5, b.h - 0.5, b.h / 2); ctx.stroke(); }
    const font = fontOf(13, 600);
    ctx.font = font;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillStyle = on ? pal.labelBg : pal.labelInk;
    ctx.fillText(c.zh, b.x + 10, b.y + b.h / 2 + 0.5);
    ctx.fillStyle = on ? pal.labelBg : pal.count;
    ctx.fillText(`${c.n} 件`, b.x + 10 + measure(c.zh, font) + 5, b.y + b.h / 2 + 0.5);
  }

  function cardSize(s, tier) {
    const title = clipTitle(s.title, tier.clip);
    const sub = `${CAT[catOf(s.cat)]} · ${clipText(s.place || s.country || "", 12)}`;
    const ww = Math.max(measure(title, fontOf(tier.fs, 600)), measure(sub, fontOf(tier.sub, 400))) + 30;
    return { title, sub, ww, fs: tier.fs, sfs: tier.sub };
  }
  function drawCard(s, b, anchor, a, info) {
    const c = pal.cat[catOf(s.cat)];
    const hl = st.hover === s.id || st.sel === s.id;
    const at = leadTo(anchor, b);
    ctx.globalAlpha = a * 0.7;
    ctx.beginPath();
    ctx.moveTo(anchor.x, anchor.y);
    ctx.lineTo(at.x, at.y);
    ctx.lineWidth = 1;
    ctx.strokeStyle = pal.labelInk;
    ctx.stroke();
    ctx.globalAlpha = a;
    ctx.save();
    ctx.shadowColor = pal.labelShadow;
    ctx.shadowBlur = 14;
    ctx.shadowOffsetY = 3;
    rr(b.x, b.y, b.w, b.h, 11);
    ctx.fillStyle = pal.labelBg;
    ctx.fill();
    ctx.restore();
    ctx.lineWidth = hl ? 1.5 : 0.5;
    ctx.strokeStyle = hl ? c.c : pal.labelLine;
    rr(b.x + 0.25, b.y + 0.25, b.w - 0.5, b.h - 0.5, 11);
    ctx.stroke();
    rr(b.x + 7, b.y + 9, 4, b.h - 18, 2);
    ctx.fillStyle = c.c;
    ctx.fill();
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.font = fontOf(info.fs, 600);
    ctx.fillStyle = pal.labelInk;
    ctx.fillText(info.title, b.x + 18, b.y + 16);
    ctx.font = fontOf(info.sfs, 400);
    ctx.fillStyle = pal.labelSub;
    ctx.fillText(info.sub, b.x + 18, b.y + b.h - 11);
  }
  function drawAnchor(x, y, cat) {
    const c = pal.cat[catOf(cat)];
    ctx.save();
    ctx.shadowColor = pal.pinShadow;
    ctx.shadowBlur = 4;
    ctx.beginPath();
    ctx.arc(x, y, 6.5, 0, TAU);
    ctx.fillStyle = pal.ring;
    ctx.fill();
    ctx.restore();
    ctx.beginPath();
    ctx.arc(x, y, 4.5, 0, TAU);
    ctx.fillStyle = c.c;
    ctx.fill();
  }

  /* 标题卡布局：外圈槽位只作兜底候选（左右两列、上下补位），主要候选在锚点附近，见 assignCards；
     平面图下逐级缩尺寸，5 张卡全部必现不丢弃。 */
  function genSlots(tier, V, cx, cy) {
    const slots = [];
    const step = tier.h + 9;
    for (let y = V.y0 + tier.h / 2 + 2; y <= V.y1 - tier.h / 2 - 2; y += step) {
      slots.push({ side: 0, x: V.x0, y });
      slots.push({ side: 1, x: V.x1, y });
    }
    for (let x = V.x0 + 64; x <= V.x1 - 64; x += 150) {
      slots.push({ side: 2, x, y: V.y0 });
      slots.push({ side: 3, x, y: V.y1 });
    }
    for (const s of slots) s.ang = Math.atan2(s.y - cy, s.x - cx);
    return slots;
  }
  function slotRect(s, ww, hh, V) {
    if (s.side === 0) return { x: s.x, y: s.y - hh / 2, w: ww, h: hh };
    if (s.side === 1) return { x: s.x - ww, y: s.y - hh / 2, w: ww, h: hh };
    if (s.side === 2) return { x: s.x - ww / 2, y: s.y, w: ww, h: hh };
    return { x: s.x - ww / 2, y: s.y - hh, w: ww, h: hh };
  }
  // 锚点附近的候选位：8 个方向 × 5 档距离，卡片最近的边离锚点 r 像素
  function nearSlots(p, ww, hh) {
    const out = [];
    for (const r of [26, 60, 104, 150, 210]) {
      for (const [dx, dy] of [[1, 0], [-1, 0], [1, -1], [-1, -1], [1, 1], [-1, 1], [0, -1], [0, 1]]) {
        const x = dx > 0 ? p.x + r : dx < 0 ? p.x - r - ww : p.x - ww / 2;
        const y = dy > 0 ? p.y + r * 0.7 : dy < 0 ? p.y - r * 0.7 - hh : p.y - hh / 2;
        out.push({ x, y, w: ww, h: hh });
      }
    }
    return out;
  }
  /* 候选位 = 锚点附近 40 个 + 外圈槽位（兜底）；按重要度顺序做束搜索（宽 48），
     冲突（卡片互压、引线交叉、引线穿卡）计入违规数，违规优先、引线总长其次，取最优一组。 */
  function assignCards(anchors, tier, fixed, V, cx, cy) {
    const outer = genSlots(tier, V, cx, cy);
    const inV = (b) => b.x >= V.x0 && b.y >= V.y0 && b.x + b.w <= V.x1 && b.y + b.h <= V.y1;
    const A = anchors.map((a) => ({ s: a.s, p: a.p, info: cardSize(a.s, tier) }));
    const cands = A.map((a) => {
      const rects = [...nearSlots(a.p, a.info.ww, tier.h), ...outer.map((sl) => slotRect(sl, a.info.ww, tier.h, V))];
      const list = [];
      for (const b of rects) {
        if (!inV(b)) continue;
        const at = leadTo(a.p, b);
        let v = 0;
        for (const r of fixed) {
          if (r.owner === a.s.id) continue;
          if (overlapR(b, r)) v += 2;
          else if (segRect(a.p, at, r)) v += 1;
        }
        list.push({ b, at, v, len: Math.hypot(at.x - a.p.x, at.y - a.p.y) });
      }
      list.sort((x, y) => x.v - y.v || x.len - y.len);
      return list.slice(0, 36);
    });
    const clash = (i, c, j, o) => {
      let v = 0;
      if (overlapR(c.b, o.b)) v += 3;
      if (segSeg(A[i].p, c.at, A[j].p, o.at)) v += 3;
      if (segRect(A[i].p, c.at, o.b) || segRect(A[j].p, o.at, c.b)) v += 3;
      return v;
    };
    let beam = [{ pick: [], v: 0, len: 0 }];
    for (let i = 0; i < A.length; i++) {
      const next = [];
      for (const st0 of beam) {
        for (const c of cands[i]) {
          let v = st0.v + c.v;
          for (let j = 0; j < i; j++) v += clash(i, c, j, st0.pick[j]);
          next.push({ pick: [...st0.pick, c], v, len: st0.len + c.len });
        }
      }
      next.sort((x, y) => x.v - y.v || x.len - y.len);
      beam = next.slice(0, 48);
      if (!beam.length) break;
    }
    const best = beam[0];
    if (!best || best.pick.length !== A.length) return { assign: [], viol: Infinity };
    const assign = A.map((a, i) => ({ a, slot: null, b: best.pick[i].b, seg: { a: a.p, b: best.pick[i].at }, info: a.info }));
    return { assign, viol: best.v };
  }
  function layoutCards(anchors, V, fixed) {
    const cx = (V.x0 + V.x1) / 2, cy = (V.y0 + V.y1) / 2;
    let best = null;
    for (const tier of CTIERS) {
      const lay = assignCards(anchors, tier, fixed, V, cx, cy);
      if (!best || lay.viol < best.viol) best = lay;
      if (!lay.viol) break;
    }
    return best.assign;
  }

  function drawNews(obstacles, interactive) {
    cardIds = new Set();
    dbgLayout = null;
    const V = { x0: 8, y0: 8, x1: w - inset - 8, y1: h - 8 };
    const free = (b) => b.x >= V.x0 && b.y >= V.y0 && b.x + b.w <= V.x1 && b.y + b.h <= V.y1 && !blocks.some((q) => overlapR(q, b));
    const live = (p) => p && p.a > 0.55 && p.x > V.x0 && p.x < V.x1;
    // 主线视图展示本主线自己的事件卡片，地区视图只展示本地区大事，避免半透明无关标签糊在海面上
    const focusList = st.thread
      ? [...st.thread].map((id) => byId.get(id)).filter(Boolean).sort((a, b) => prio(b) - prio(a))
      : [...topRank.keys()].map((id) => byId.get(id)).filter((s) => s && (st.region === "global" || s.region === st.region));
    const tops = focusList.slice(0, 5);
    const extraFocus = st.thread ? focusList.slice(5) : [];
    const anchors = [];
    for (const s of tops) {
      const p = P(s.lng, s.lat, 0);
      if (!live(p)) continue;
      anchors.push({ s, p });
      pinPos.set(s.id, [p.x, p.y]);
    }
    const anchorIds = new Set(anchors.map((a) => a.s.id));
    const countryDots = [];
    const dotSources = st.thread ? extraFocus : (st.country ? (storyIso.get(st.country) || []).map((id) => byId.get(id)) : []);
    for (const s of dotSources) {
      const p = s && !anchorIds.has(s.id) ? P(s.lng, s.lat, 0) : null;
      if (live(p)) { countryDots.push({ s, p }); pinPos.set(s.id, [p.x, p.y]); }
    }
    // 去重：已有标题卡的国家不再画「XX 1 件」；n ≥ 2 的件数标签保留但避开标题卡
    const topIso = new Set(anchors.map((a) => a.s.iso3).filter(Boolean));
    const dots = [...anchors, ...countryDots].map((o) => ({ ...box(o.p.x, o.p.y, 7), owner: o.s.id }));
    const taken = [];
    // 标签放在国家位置；压到发生地的点就往下 / 往上挪半格
    // 欧洲在 1× 全球视图里国家挤成一团：碰撞留白放宽一倍，宁可少标一个也不贴在一起
    const placeChip = (ch, extraRects = [], extraSegs = []) => {
      const g = ch.c.region === "europe" && v.zoom < 1.5 ? 6 : 3;
      for (const dy of [0, 18, -18, 30, -30, 44, -44, 58]) {
        for (const dx of [0, 16, -16]) {
          const b = { ...ch.b, x: ch.b.x + dx, y: ch.b.y + dy };
          const pad = { x: b.x - g, y: b.y - g, w: b.w + 2 * g, h: b.h + 2 * g };
          if (!free(b) || taken.some((q) => overlapR(q, pad)) || dots.some((q) => overlapR(q, b))) continue;
          if (extraRects.some((q) => overlapR(q, pad)) || extraSegs.some((sg) => segRect(sg.a, sg.b, pad))) continue;
          ch.b = b;
          taken.push(b);
          ch.ok = true;
          return;
        }
      }
      if (ch.must) { // 「一定显示」兜底：搜得更远，但仍不压发生地、不压其它标签（宁可不标，不叠字）
        for (const dy of [0, 26, -26, 52, -52]) {
          for (const dx of [0, 40, -40]) {
            const b = { ...ch.b, x: ch.b.x + dx, y: ch.b.y + dy };
            const pad = { x: b.x - 2, y: b.y - 2, w: b.w + 4, h: b.h + 4 };
            if (free(b) && !taken.some((q) => overlapR(q, pad)) && !dots.some((q) => overlapR(q, b))) { ch.b = b; taken.push(b); ch.ok = true; return; }
          }
        }
      }
    };
    // 1) 2 件以上的国家标签先占位：新闻多的国家一定看得见，卡片布局时绕开
    const chips = [];
    for (const c of countryMarks) {
      if (countryDim(c)) continue; // 主线 / 地区筛选下只标相关国家，不画半透明灰糊鬼影
      const p = P(c.lng, c.lat, 0);
      if (!live(p)) continue;
      if (topIso.has(c.iso) && (st.thread || c.n < 2)) continue;
      const ch = { c, p, b: chipBox(c, p), must: c.n >= 2 || c.iso === st.country, ok: false };
      chips.push(ch);
      if (ch.must) placeChip(ch);
    }
    // 2) 五件大事标题卡：槽位法分配（手机屏只留点，标题看右栏）
    const cards = isDesktop() && anchors.length ? layoutCards(anchors, V, [...taken, ...dots, ...blocks]) : [];
    const cardRects = cards.map((cd) => cd.b);
    const leaderSegs = cards.map((cd) => cd.seg);
    // 3) 剩下 1 件的国家：有空位才标，也不能压卡片和引线
    for (const ch of chips) if (!ch.ok && !ch.must) placeChip(ch, cardRects, leaderSegs);
    // 绘制顺序：国家标签 → 连线与卡片 → 发生地的点（全部保持高对比不发灰）
    for (const ch of chips) {
      if (!ch.ok) continue;
      drawChip(ch.c, ch.b, Math.max(ch.p.a, 0.92));
      obstacles.push(ch.b);
      if (interactive) hits.push({ rect: ch.b, type: "country", iso: ch.c.iso, ll: [ch.c.lng, ch.c.lat] });
    }
    for (const cd of cards) {
      drawCard(cd.a.s, cd.b, cd.a.p, Math.max(cd.a.p.a, 0.95), cd.info);
      obstacles.push(cd.b);
      cardIds.add(cd.a.s.id);
      if (interactive) hits.push({ rect: cd.b, type: "story", id: cd.a.s.id });
    }
    dbgLayout = {
      cards: cards.map((cd) => ({ id: cd.a.s.id, rect: { ...cd.b }, leader: { x1: cd.seg.a.x, y1: cd.seg.a.y, x2: cd.seg.b.x, y2: cd.seg.b.y } })),
      chips: chips.filter((ch) => ch.ok).map((ch) => ({ iso: ch.c.iso, rect: { ...ch.b } })),
    };
    // 点开某个国家或主线多于 5 件时，把其余事件画成类别色小点（悬停看标题）
    for (const { s, p } of countryDots) {
      ctx.globalAlpha = Math.max(p.a, 0.9);
      ctx.beginPath();
      ctx.arc(p.x, p.y, 4.5, 0, TAU);
      ctx.fillStyle = pal.cat[catOf(s.cat)].c;
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = pal.ring;
      ctx.stroke();
      if (interactive) hits.push({ x: p.x, y: p.y, r: 10, type: "story", id: s.id });
    }
    for (const { s, p } of anchors) {
      ctx.globalAlpha = Math.max(p.a, 0.9);
      drawAnchor(p.x, p.y, s.cat);
      obstacles.push(box(p.x, p.y, 8));
      if (interactive) hits.push({ x: p.x, y: p.y, r: 12, type: "story", id: s.id });
    }
    ctx.globalAlpha = 1;
  }

  // 选中 / 悬停：在真实位置叠醒目标记，选中的带呼吸光环
  function drawMarks(now) {
    const ids = [st.sel, st.hover].filter((id, i, a) => id != null && a.indexOf(id) === i);
    const marks = [];
    for (const id of ids) {
      const s = byId.get(id);
      if (!s) continue;
      const p = P(s.lng, s.lat);
      if (!p) continue;
      const pos = pinPos.get(s.id) || [p.x, p.y];
      const top = topRank.has(s.id);
      const r = top ? 6 : 7;
      const c = pal.cat[catOf(s.cat)];
      ctx.globalAlpha = p.a;
      if (s.id === st.sel && !reducedMotion()) {
        const ph = (now % 2000) / 2000;
        ctx.globalAlpha = p.a * (1 - ph) * 0.55;
        ctx.beginPath();
        ctx.arc(pos[0], pos[1], r + 5 + ph * 16, 0, TAU);
        ctx.lineWidth = 2;
        ctx.strokeStyle = c.c;
        ctx.stroke();
        ctx.globalAlpha = p.a;
      }
      ctx.beginPath();
      ctx.arc(pos[0], pos[1], r + 5.5, 0, TAU);
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = c.c;
      ctx.globalAlpha = p.a * 0.6;
      ctx.stroke();
      ctx.globalAlpha = p.a;
      {
        ctx.save();
        ctx.shadowColor = pal.pinShadow;
        ctx.shadowBlur = 6;
        ctx.shadowOffsetY = 1;
        ctx.beginPath();
        ctx.arc(pos[0], pos[1], r + 2, 0, TAU);
        ctx.fillStyle = pal.ring;
        ctx.fill();
        ctx.restore();
        ctx.beginPath();
        ctx.arc(pos[0], pos[1], r, 0, TAU);
        ctx.fillStyle = c.pin;
        ctx.fill();
      }
      hits.push({ x: pos[0], y: pos[1], r: r + 7, type: "story", id: s.id });
      marks.push({ s, x: pos[0], y: pos[1], r: r + 6, a: p.a });
    }
    ctx.globalAlpha = 1;
    return marks;
  }

  /* ---------- 关联弧线：沿大圆拱起，带光流 ---------- */
  function arcPoints(a, b) {
    const A = [a.lng, a.lat];
    const B = [b.lng, b.lat];
    if (![...A, ...B].every(Number.isFinite)) return null;
    const dist = d3.geoDistance(A, B);
    if (dist < 0.003) return null;
    const ip = d3.geoInterpolate(A, B);
    const n = clamp(Math.ceil((dist * DEG) / 2.5), 14, 72);
    const pts = [];
    if (morph === 0) {
      const R = proj.scale();
      const [cx, cy] = proj.translate();
      const C = viewCenter();
      const H = Math.min(0.3, 0.05 + dist * 0.2);
      for (let i = 0; i <= n; i++) {
        const t = i / n;
        const ll = ip(t);
        const p = proj(ll);
        const alt = 1 + H * Math.sin(Math.PI * t);
        const dx = (p[0] - cx) * alt;
        const dy = (p[1] - cy) * alt;
        const back = d3.geoDistance(ll, C) > Math.PI / 2;
        pts.push({ x: cx + dx, y: cy + dy, t, hidden: back && dx * dx + dy * dy < R * R });
      }
    } else {
      const s = proj.scale();
      const lift = Math.min(90, dist * s * 0.3);
      let prev = null;
      for (let i = 0; i <= n; i++) {
        const t = i / n;
        const p = proj(ip(t));
        const pt = { x: p[0], y: p[1] - lift * Math.sin(Math.PI * t), t, hidden: false, brk: !!prev && Math.abs(p[0] - prev) > w * 0.45 };
        prev = p[0];
        pts.push(pt);
      }
    }
    return pts;
  }
  function strokeRun(pts, t0, t1, col, lw, alpha) {
    ctx.globalAlpha = alpha;
    ctx.lineWidth = lw;
    ctx.strokeStyle = col;
    ctx.beginPath();
    let pen = false;
    for (const p of pts) {
      const inside = p.t >= t0 && p.t <= t1 && !p.hidden;
      if (!inside || p.brk) pen = false;
      if (!inside) continue;
      if (!pen) { ctx.moveTo(p.x, p.y); pen = true; } else ctx.lineTo(p.x, p.y);
    }
    ctx.stroke();
  }
  function drawArcs(now) {
    const C = viewCenter();
    for (const [ia, ib] of st.arcs) {
      const a = byId.get(ia);
      const b = byId.get(ib);
      if (!a || !b) continue;
      const pts = arcPoints(a, b);
      if (!pts) continue;
      const col = pal.cat[catOf(a.cat)].c;
      if (morph === 0) {
        ctx.save();
        ctx.globalAlpha = 0.4;
        ctx.setLineDash([1.5, 4]);
        ctx.lineWidth = 1;
        ctx.strokeStyle = col;
        ctx.beginPath();
        path({ type: "LineString", coordinates: [[a.lng, a.lat], [b.lng, b.lat]] });
        ctx.stroke();
        ctx.restore();
      }
      strokeRun(pts, 0, 1, col, 1.8, 0.62);
      if (!reducedMotion()) {
        const ph = ((now / 2400) + ((ia * 0.137 + ib * 0.071) % 1)) % 1;
        for (let k = 0; k < 4; k++) strokeRun(pts, ph - 0.2 + k * 0.05, ph - 0.15 + k * 0.05 + 0.01, col, 2.6, 0.22 + k * 0.24);
      }
      // 起点空心环、终点实心点
      const ends = [[pts[0], false], [pts[pts.length - 1], true]];
      for (const [p, solid] of ends) {
        if (p.hidden) continue;
        const ll = solid ? [b.lng, b.lat] : [a.lng, a.lat];
        const vis = morph === 0 ? clamp((Math.cos(d3.geoDistance(ll, C)) - 0.03) / 0.22, 0, 1) : 1;
        if (vis <= 0) continue;
        ctx.globalAlpha = vis;
        ctx.beginPath();
        ctx.arc(p.x, p.y, solid ? 3.5 : 5, 0, TAU);
        if (solid) { ctx.fillStyle = col; ctx.fill(); ctx.lineWidth = 1.25; ctx.strokeStyle = pal.ring; ctx.stroke(); } else { ctx.lineWidth = 1.75; ctx.strokeStyle = col; ctx.stroke(); }
      }
    }
    ctx.globalAlpha = 1;
  }

  /* ---------- 专题图层 ---------- */
  // 航线：底线 + 沿线移动的船点（带短尾迹）；受阻航线画虚线、船更少更慢
  const SHIP_SPEED = 0.00005; // 弧度 / 毫秒
  function drawLanes(now) {
    const still = reducedMotion();
    const zk = Math.sqrt(v.zoom);
    ctx.save();
    ctx.lineCap = "round";
    for (const l of lanes) {
      const col = l.blocked ? pal.shipWarn : pal.lane;
      ctx.beginPath();
      path({ type: "LineString", coordinates: l.line });
      ctx.setLineDash(l.blocked ? [5, 5] : []);
      ctx.globalAlpha = l.blocked ? 0.9 : 0.4;
      ctx.lineWidth = (l.blocked ? 2 : 1.2 + Math.min(l.week, 230) / 110) * zk;
      ctx.strokeStyle = col;
      ctx.stroke();
    }
    ctx.setLineDash([]);
    const tail = 0.022;
    for (const l of lanes) {
      const col = l.blocked ? pal.shipWarn : pal.ship;
      const gap = l.total / l.ships;
      const speed = SHIP_SPEED * (l.blocked ? 0.45 : 1);
      for (let i = 0; i < l.ships; i++) {
        const dir = i % 2 ? -1 : 1;
        const off = (i * gap + l.seed * l.total + (still ? 0 : now * speed * dir)) % l.total;
        const s0 = off < 0 ? off + l.total : off;
        const head = laneAt(l, s0);
        const p = P(head[0], head[1], 10);
        if (!p) continue;
        let prev = p;
        for (let k = 1; k <= 4; k++) {
          const ll = laneAt(l, s0 - dir * tail * k);
          const q = P(ll[0], ll[1], 10);
          if (!q || Math.hypot(q.x - prev.x, q.y - prev.y) > 60) break;
          ctx.globalAlpha = p.a * (0.55 - k * 0.12);
          ctx.lineWidth = (3.2 - k * 0.5) * zk;
          ctx.strokeStyle = col;
          ctx.beginPath();
          ctx.moveTo(prev.x, prev.y);
          ctx.lineTo(q.x, q.y);
          ctx.stroke();
          prev = q;
        }
        ctx.globalAlpha = p.a * 0.22;
        ctx.beginPath();
        ctx.arc(p.x, p.y, 5 * zk, 0, TAU);
        ctx.fillStyle = col;
        ctx.fill();
        ctx.globalAlpha = p.a;
        ctx.beginPath();
        ctx.arc(p.x, p.y, 2.5 * zk, 0, TAU);
        ctx.fill();
      }
    }
    ctx.restore();
    ctx.globalAlpha = 1;
  }

  function drawShips(obstacles, items, now) {
    for (const cp of ed.data?.chokepoints || []) {
      const p = P(cp.lng, cp.lat);
      if (!p) continue;
      const pct = cpPct(cp);
      const major = CP_MAJOR.has(cp.name);
      // 航运语义色：只有「下降」才是警示（≤-15% 橙 / ≤-35% 红），回升与正常都是中性蓝灰
      const warn = pct != null && pct <= -15;
      const danger = pct != null && pct <= -35;
      const col = danger ? pal.shipDanger : warn ? pal.shipWarn : pal.shipOk;
      const s = warn ? 7.5 : 5.5;
      const base = Number.isFinite(cp.base) && cp.base > 0 ? cp.base : 15;
      ctx.globalAlpha = p.a;
      if (warn) {
        ctx.globalAlpha = p.a * (danger ? 0.24 : 0.17);
        ctx.beginPath();
        ctx.arc(p.x, p.y, s + 7, 0, TAU);
        ctx.fillStyle = col;
        ctx.fill();
        ctx.globalAlpha = p.a;
        // 锐减脉冲：base < 15 艘/天的小海峡不画脉冲光圈，免得基数小反而抢镜（主干道除外）
        if (danger && (base >= 15 || major) && !reducedMotion()) {
          const ph = (now % 2400) / 2400;
          ctx.globalAlpha = p.a * (1 - ph) * 0.5;
          ctx.beginPath();
          ctx.arc(p.x, p.y, s + 4 + ph * 15, 0, TAU);
          ctx.lineWidth = 1.6;
          ctx.strokeStyle = col;
          ctx.stroke();
          ctx.globalAlpha = p.a;
        }
      }
      ctx.beginPath();
      ctx.moveTo(p.x, p.y - s);
      ctx.lineTo(p.x + s, p.y);
      ctx.lineTo(p.x, p.y + s);
      ctx.lineTo(p.x - s, p.y);
      ctx.closePath();
      ctx.fillStyle = col;
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = pal.ring;
      ctx.stroke();
      hits.push({ x: p.x, y: p.y, r: 14, type: "cp", cp });
      obstacles.push(box(p.x, p.y, s + 2));
      // 标签：主干道（权重 3）恒标名字；其余只标受阻的，偏离按 base<15 → ×base/15 阻尼后竞争
      if ((major || warn) && p.a >= 0.45) {
        const damped = Math.abs(pct ?? 0) * (base < 15 ? base / 15 : 1);
        const ar = pct == null || Math.abs(pct) < 0.5 ? "" : pct > 0 ? "▲" : "▼";
        items.push({
          key: `cp-${cp.name}`, x: p.x, y: p.y, r: s + 3, a: p.a, fs: 12, wt: major ? 600 : 500,
          parts: [{ t: cpShort(cp) }, ...(ar ? [{ t: ` ${ar}${Math.abs(pct).toFixed(0)}%`, c: warn ? col : null }] : [])],
          prio: (major ? 3 : 1) * damped, forced: major,
        });
      }
    }
    ctx.globalAlpha = 1;
  }

  // 股市短标签：「美 +4.7%」直接标在图上，做碰撞避让，放不下的按 |涨跌| 小的先舍
  function stockItems(items) {
    const featBy = new Map(feats.map((f) => [f.properties.iso, f]));
    for (const x of ed?.data?.markets?.world || []) {
      const iso = x?.iso;
      const val = Number(x?.change_pct);
      if (!iso || !Number.isFinite(val)) continue;
      const lab = x.label || ISO_SHORT[iso];
      if (!lab) continue;
      let ll = STOCK_PT[iso];
      if (!ll) {
        const f = featBy.get(iso);
        if (!f) continue;
        ll = d3.geoCentroid(f);
      }
      const p = P(ll[0], ll[1]);
      if (!p) continue;
      const up = val > 0.049, dn = val < -0.049;
      items.push({
        key: `f-${iso}`, x: p.x, y: p.y, r: 4, a: p.a, fs: 12, wt: 600,
        parts: [{ t: `${lab} ` }, { t: `${up ? "+" : dn ? "-" : ""}${Math.abs(val).toFixed(1)}%`, c: up ? pal.upT : dn ? pal.downT : null }],
        // 核心经济体按权重先占位，其余市场再按 |涨跌| 竞争剩下的空位
        prio: (STOCK_CORE.has(iso) ? 1000 - STOCK_CORE.get(iso) * 10 : 0) + Math.abs(val),
      });
    }
  }

  // 地震 / 灾害不再单独成专题：只在从数据卡点过来时画这一个标记
  function drawDisaster(now, obstacles, items) {
    const f = st.focusQ;
    for (const q of f.mag != null ? [f] : []) {
      const p = P(q.lng, q.lat);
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
      hits.push({ x: p.x, y: p.y, r: Math.max(r, 13), type: "qk", q });
      if (strong) items.push({ key: `q-${q.time}-${q.lng}`, x: p.x, y: p.y, r: r + 2, a: p.a, fs: 12, wt: 500, parts: [{ t: `${q.mag.toFixed(1)}级 ${clipText(quakePlace(q, geo), 8)}` }], prio: q.mag * 10 });
    }
    (f.mag == null ? [f] : []).forEach((d) => {
      const p = P(d.lng, d.lat);
      if (!p) return;
      const z = disasterZh(d, geo);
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
      hits.push({ x: p.x, y: p.y - 1, r: 14, type: "dz", d });
      obstacles.push({ x: p.x - 10, y: p.y - 11, w: 20, h: 18 });
      if (z.rank >= 2) items.push({ key: `d-${d.lng}-${d.lat}`, x: p.x, y: p.y, r: 11, a: p.a, fs: 12, wt: 500, parts: [{ t: clipText(z.name, 10) }], prio: 60 + z.rank });
    });
    ctx.globalAlpha = 1;
  }

  /* ---------- 标签：防碰撞 ---------- */
  function labelItems(marks) {
    // 选中 / 悬停事件的标题；已经有标题卡的大事不再重复
    return marks.filter((m) => !cardIds.has(m.s.id)).map(({ s, x, y, r, a }) => ({
      key: `s-${s.id}`, id: s.id, x, y, r, a, fs: 15, wt: 600, cat: s.cat, forced: true,
      parts: [{ t: clipText(s.title, 18) }], prio: 1000,
    }));
  }
  const overlap = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
  // 两框重叠面积（不重叠为 0），forced 标签无处可放时用它挑「压得最少」的位置
  const overlapArea = (a, b) => Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x))
    * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));
  function placeLabels(items, obstacles) {
    const B = { x0: 8, y0: 8, x1: w - inset - 8, y1: h - 8 };
    const placed = [];
    for (const it of items) {
      const font = fontOf(it.fs, it.wt);
      const tw = it.parts.reduce((s, p) => s + measure(p.t, font), 0);
      const lw = tw + 20 + (it.cat ? 11 : 0);
      const lh = it.fs + 13;
      const r = it.r;
      // 候选位：先右 / 左 / 上 / 下贴着点，再四个斜角，再往外推两圈（仍紧挨着点，读者能对上号）
      const opts = [];
      for (const g of [4, 12, 22]) {
        const R = r + g;
        opts.push(
          [it.x + R, it.y - lh / 2], [it.x - R - lw, it.y - lh / 2],
          [it.x - lw / 2, it.y - R - lh], [it.x - lw / 2, it.y + R],
          [it.x + R * 0.7, it.y - R * 0.7 - lh], [it.x - R * 0.7 - lw, it.y - R * 0.7 - lh],
          [it.x + R * 0.7, it.y + R * 0.7], [it.x - R * 0.7 - lw, it.y + R * 0.7],
        );
      }
      let ok = null, best = null, bestCost = Infinity;
      for (const [x0, y0] of opts) {
        const bx = { x: clamp(x0, B.x0, B.x1 - lw), y: clamp(y0, B.y0, B.y1 - lh), w: lw, h: lh };
        if (bx.x !== x0 || bx.y !== y0) {
          // 出界的候选只留给 forced 兜底
          if (!it.forced) continue;
        } else if (!placed.some((p) => overlap(p, bx)) && !blocks.some((p) => overlap(p, bx)) && !obstacles.some((o) => overlap(o, bx))) {
          ok = bx;
          break;
        }
        if (it.forced) {
          const cost = placed.reduce((s, p) => s + overlapArea(p, bx), 0) * 4
            + blocks.reduce((s, p) => s + overlapArea(p, bx), 0) * 2
            + obstacles.reduce((s, o) => s + overlapArea(o, bx), 0);
          if (cost < bestCost) { bestCost = cost; best = bx; }
        }
      }
      if (!ok && it.forced) ok = best;
      if (ok) placed.push({ ...it, ...ok, font });
    }
    return placed;
  }
  function drawLabels(list) {
    for (const L of list) {
      if (!L.forced && (L.a ?? 1) < 0.45) continue;
      ctx.globalAlpha = Math.max(L.a ?? 1, 0.88);
      ctx.save();
      ctx.shadowColor = pal.labelShadow;
      ctx.shadowBlur = 12;
      ctx.shadowOffsetY = 3;
      rr(L.x, L.y, L.w, L.h, L.h / 2);
      ctx.fillStyle = pal.labelBg;
      ctx.fill();
      ctx.restore();
      ctx.lineWidth = 0.5;
      ctx.strokeStyle = pal.labelLine;
      rr(L.x + 0.25, L.y + 0.25, L.w - 0.5, L.h - 0.5, L.h / 2);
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
        x += measure(p.t, L.font);
      }
      if (L.id != null) hits.push({ rect: L, type: "story", id: L.id });
    }
    ctx.globalAlpha = 1;
  }

  /* ---------- 命中 ---------- */
  function hitAt(x, y) {
    for (let i = hits.length - 1; i >= 0; i--) {
      const it = hits[i];
      if (it.rect) { if (x >= it.rect.x && x <= it.rect.x + it.rect.w && y >= it.rect.y && y <= it.rect.y + it.rect.h) return it; continue; }
      if ((x - it.x) ** 2 + (y - it.y) ** 2 <= it.r * it.r) return it;
    }
    return null;
  }
  function lngLatAt(x, y) {
    if (morph > 0 && morph < 1) return null;
    setup();
    const ll = proj.invert([x, y]);
    if (!ll || !Number.isFinite(ll[0]) || !Number.isFinite(ll[1])) return null;
    if (morph === 0 && d3.geoDistance(ll, viewCenter()) > Math.PI / 2) return null;
    const back = proj(ll);
    if (!back || Math.hypot(back[0] - x, back[1] - y) > 1.5) return null;
    return ll;
  }
  function countryAt(x, y) {
    const ll = lngLatAt(x, y);
    if (!ll) return null;
    for (let i = 0; i < feats.length; i++) {
      const [[w0, s0], [e0, n0]] = bboxes[i];
      if (ll[1] < s0 - 0.5 || ll[1] > n0 + 0.5) continue;
      const inLng = w0 <= e0 ? ll[0] >= w0 - 0.5 && ll[0] <= e0 + 0.5 : ll[0] >= w0 - 0.5 || ll[0] <= e0 + 0.5;
      if (!inLng) continue;
      if (d3.geoContains(feats[i], ll)) return { f: feats[i], ll };
    }
    return null;
  }

  /* ---------- 浮卡 ---------- */
  function showTip(html, anchor, { pinned = false, key = "" } = {}) {
    if (key && tip && tip.key === key && tip.pinned === pinned) { tip.anchor = anchor; placeTip(); return; }
    tip = { anchor, pinned, key, tw: 0, th: 0 };
    tipEl.innerHTML = `${pinned ? `<button class="gt-x" type="button" aria-label="关闭">${icon("x", 14)}</button>` : ""}${html}`;
    tipEl.classList.toggle("is-pinned", pinned);
    tipEl.hidden = false;
    tip.tw = tipEl.offsetWidth;
    tip.th = tipEl.offsetHeight;
    placeTip();
    kick();
  }
  function hideTip(force = false) {
    if (!tip) return;
    if (tip.pinned && !force) return;
    if (tip.pinned && st.focusQ) { st.focusQ = null; invalidate(); }
    tip = null;
    tipEl.hidden = true;
  }
  function placeTip() {
    if (!tip) return;
    const p = P(tip.anchor[0], tip.anchor[1], 0);
    if (!p || p.a < 0.3) { tipEl.style.opacity = "0"; return; }
    tipEl.style.opacity = "";
    const { tw, th } = tip;
    let x = p.x + 16;
    let y = p.y - th - 12;
    const xr = w - inset;
    if (x + tw > xr - 10) x = p.x - 16 - tw;
    if (y < 10) y = p.y + 16;
    x = clamp(x, 10, Math.max(10, xr - tw - 10));
    y = clamp(y, 10, Math.max(10, h - th - 10));
    tipEl.style.transform = `translate3d(${Math.round(x)}px,${Math.round(y)}px,0)`;
  }
  tipEl?.addEventListener("click", (e) => { if (e.target.closest(".gt-x")) { hideTip(true); scheduleAuto(); } });

  const metaRow = (cat, ...bits) => `<div class="gt-meta ${ccls(cat)}"><i class="gt-dot"></i>${bits.filter(Boolean).map((b) => `<span>${esc(b)}</span>`).join("")}</div>`;
  function storyTip(s) {
    return `${metaRow(s.cat, topRank.has(s.id) ? "今日大事" : "", CAT[catOf(s.cat)], s.place)}
      <div class="gt-t">${esc(s.title)}</div>
      ${s.brief ? `<p class="gt-b">${esc(oneSentence(s.brief, 70))}</p>` : ""}`;
  }
  function countryTip(f) {
    const ids = storyIso.get(f.properties.iso) || [];
    const list = ids.map((id) => byId.get(id)).filter(Boolean).sort((a, b) => prio(b) - prio(a));
    return `<div class="gt-t">${esc(f.properties.zh)}<span class="gt-n">${list.length} 件要闻</span></div>
      <ul class="gt-list">${list.slice(0, 3).map((s) => `<li class="${ccls(s.cat)}"><i class="gt-dot"></i>${esc(clipText(s.title, 20))}</li>`).join("")}</ul>`;
  }
  // 航运浮卡里的涨跌也按警示语义着色：下降才是警示色，回升中性
  const cpChg = (pct) => {
    if (!Number.isFinite(pct)) return `<span class="chg flat">—</span>`;
    const c = pct <= -35 ? pal.shipDanger : pct <= -15 ? pal.shipWarn : "var(--ink-2)";
    const ar = pct > 0.05 ? "▲" : pct < -0.05 ? "▼" : "";
    return `<span class="chg" style="color:${c}">${ar ? `<i>${ar}</i>` : ""}${Math.abs(pct).toFixed(2)}%</span>`;
  };
  function cpTip(cp) {
    const pct = cpPct(cp);
    const kv = [
      ["常态", Number.isFinite(cp.base) ? `${fmtNum(cp.base, 1)} 艘/天` : null],
      ["油轮", cp.tanker != null ? `${fmtNum(cp.tanker, 1)} 艘/天` : null],
      ["集装箱船", cp.container != null ? `${fmtNum(cp.container, 1)} 艘/天` : null],
    ].filter(([, x]) => x);
    const sp = (cp.spark || []).filter(Number.isFinite);
    return `<div class="gt-t">${esc(cpName(cp))}</div>
      <div class="gt-big"><b class="num">${fmtNum(cp.week, 1)}</b><small>艘/天</small>${cpChg(pct)}</div>
      ${kv.length ? `<dl class="gt-kv">${kv.map(([k, x]) => `<div><dt>${k}</dt><dd class="num">${x}</dd></div>`).join("")}</dl>` : ""}
      ${sp.length > 1 ? `<svg class="gt-spark" viewBox="0 0 200 36" preserveAspectRatio="none" aria-hidden="true"><path d="${sparkD(sp)}"/></svg>` : ""}
      ${cp.asof ? `<p class="gt-sub">截至 ${dateMD(cp.asof, "zh")}</p>` : ""}`;
  }
  function quakeTip(q) {
    return `<div class="gt-t">${q.mag.toFixed(1)} 级地震</div>
      <p class="gt-b">${esc(quakePlace(q, geo))}</p>
      <dl class="gt-kv">${Number.isFinite(q.depth) ? `<div><dt>震源深度</dt><dd class="num">${Math.round(q.depth)} 公里</dd></div>` : ""}<div><dt>时间</dt><dd>${esc(dayClock(q.time))}</dd></div></dl>`;
  }
  function disasterTip(d) {
    const z = disasterZh(d, geo);
    return `<div class="gt-t">${esc(z.name)}</div>
      <div class="gt-meta"><span class="lvtag lv-${esc(String(d.level || "green").toLowerCase())}">${esc(z.level || "预警")}</span><span>${esc(z.type)}</span>${z.country ? `<span>${esc(z.country)}</span>` : ""}</div>`;
  }
  // 股市专题：国家 ISO3 → 该国代表股指
  function stockByIso() {
    return new Map((ed?.data?.markets?.world || []).filter((x) => x?.iso).map((x) => [x.iso, x]));
  }
  const stockPx = (v) => Number(v).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
  const stockOk = (e) => e && Number.isFinite(Number(e.price)) && Number(e.price) > 0 && Number.isFinite(Number(e.change_pct));
  // 主指数之外的附加指数（如美国的纳斯达克、道琼斯）：新版次走 world 记录的 extra；
  // 旧版次美国项没有 extra 时从 markets.indices 里找纳指、道指补显
  function stockExtras(x, iso) {
    let extras = (Array.isArray(x?.extra) ? x.extra : []).filter((e) => stockOk(e) && e.name !== x?.name);
    if (!extras.length && iso === "USA") {
      const idx = ed?.data?.markets?.indices || [];
      const find = (ids, re) => idx.find((i) => ids.includes(String(i?.id || "").toLowerCase()) || re.test(String(i?.name || "")));
      extras = [find(["ndx", "ixic", "nasdaq"], /纳斯达克|纳指/), find(["dji", "djia"], /道琼斯|道指/)].filter((e) => stockOk(e));
    }
    return extras;
  }
  function stockTip(f) {
    const x = stockByIso().get(f.properties.iso);
    const val = x ? Number(x.change_pct) : NaN;
    if (!x || !Number.isFinite(val)) return `<div class="gt-t">${esc(f.properties.zh)}</div><p class="gt-b">暂无该国股市数据</p>`;
    const day = /^\d{4}-\d{2}-\d{2}$/.test(x.time || "") ? dateMD(x.time, "zh") : x.time ? fmtDay(x.time) : "";
    const extras = stockExtras(x, f.properties.iso);
    return `<div class="gt-t">${esc(f.properties.zh)}</div>
      <div class="gt-big">${chg(val)}</div><p class="gt-sub">${esc(x.name)} ${Number.isFinite(Number(x.price)) ? stockPx(x.price) : ""}${day ? ` · ${day}` : ""}</p>
      ${extras.length ? `<dl class="gt-kv">${extras.map((e) => `<div><dt>${esc(e.name || "指数")}</dt><dd><span class="num">${stockPx(e.price)}</span> ${chg(Number(e.change_pct))}</dd></div>`).join("")}</dl>` : ""}`;
  }

  /* ---------- 指针交互 ---------- */
  const local = (e) => { const r = canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
  function setHover(id) {
    if (st.hover === id) return;
    st.hover = id;
    invalidate();
  }
  function setHoverIso(iso) {
    if (st.hoverIso === iso) return;
    st.hoverIso = iso;
    invalidate();
  }
  function rotateBy(dx, dy) {
    const dpp = degPerPx();
    v.lng -= dx * dpp;
    if (!(viewMode === "flat" && flatLocked())) v.lat += dy * dpp;
    clampView();
  }

  function hoverAt(x, y) {
    if (morph > 0 && morph < 1) return;
    const hit = hitAt(x, y);
    let cursor = "";
    if (hit) {
      cursor = "pointer";
      setHoverIso(hit.type === "country" ? hit.iso : null);
      if (hit.type === "story") {
        setHover(hit.id);
        const s = byId.get(hit.id);
        if (!tip?.pinned) showTip(storyTip(s), [s.lng, s.lat], { key: `s${s.id}` });
      } else {
        setHover(null);
        if (tip?.pinned) { canvas.style.cursor = cursor; return; }
        if (hit.type === "country") { const f = feats.find((x) => x.properties.iso === hit.iso); if (f) showTip(countryTip(f), hit.ll, { key: `k${hit.iso}` }); }
        else if (hit.type === "cp") showTip(cpTip(hit.cp), [hit.cp.lng, hit.cp.lat], { key: `p${hit.cp.name}` });
        else if (hit.type === "qk") showTip(quakeTip(hit.q), [hit.q.lng, hit.q.lat], { key: `q${hit.q.time}${hit.q.lng}` });
        else if (hit.type === "dz") showTip(disasterTip(hit.d), [hit.d.lng, hit.d.lat], { key: `d${hit.d.lng}${hit.d.lat}` });
      }
    } else {
      setHover(null);
      const c = st.mode === "news" || st.mode === "stocks" ? countryAt(x, y) : null;
      const iso = c?.f.properties.iso || null;
      if (c && st.mode === "news" && storyIso.has(iso)) {
        cursor = "pointer";
        setHoverIso(iso);
        if (!tip?.pinned) showTip(countryTip(c.f), tip?.key === `k${iso}` ? tip.anchor : c.ll, { key: `k${iso}` });
      } else if (c && st.mode === "stocks") {
        setHoverIso(iso);
        if (!tip?.pinned) showTip(stockTip(c.f), tip?.key === `f${iso}` ? tip.anchor : c.ll, { key: `f${iso}` });
      } else {
        setHoverIso(null);
        hideTip();
      }
    }
    canvas.style.cursor = cursor;
  }

  function clickAt(x, y) {
    if (morph > 0 && morph < 1) return;
    const hit = hitAt(x, y);
    if (hit) {
      if (hit.type === "story") { hideTip(true); on.story?.(hit.id); return; }
      if (hit.type === "country") {
        const f = feats.find((x) => x.properties.iso === hit.iso);
        hideTip(true);
        on.country?.(storyIso.get(hit.iso) || [], f?.properties.zh || "", hit.iso);
        return;
      }
      if (hit.type === "cp") { showTip(cpTip(hit.cp), [hit.cp.lng, hit.cp.lat], { pinned: true }); return; }
      if (hit.type === "qk") { showTip(quakeTip(hit.q), [hit.q.lng, hit.q.lat], { pinned: true }); return; }
      if (hit.type === "dz") { showTip(disasterTip(hit.d), [hit.d.lng, hit.d.lat], { pinned: true }); return; }
    }
    const c = countryAt(x, y);
    if (!c) { hideTip(true); return; }
    const iso = c.f.properties.iso;
    if (st.mode === "news" && storyIso.has(iso)) { hideTip(true); on.country?.(storyIso.get(iso), c.f.properties.zh, iso); }
    else if (st.mode === "stocks") showTip(stockTip(c.f), c.ll, { pinned: true });
    else hideTip(true);
  }

  canvas.addEventListener("pointerdown", (e) => {
    if (e.button > 0) return;
    canvas.setPointerCapture?.(e.pointerId);
    const p = local(e);
    pointers.set(e.pointerId, p);
    flight = null;
    inertia = null;
    interacted();
    if (pointers.size === 1) drag = { x0: p.x, y0: p.y, x: p.x, y: p.y, t: e.timeStamp, moved: false, vx: 0, vy: 0, touch: e.pointerType !== "mouse" };
    else if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinch = { d0: Math.hypot(a.x - b.x, a.y - b.y) || 1, z0: v.zoom, mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2 };
      if (drag) drag.moved = true;
    }
    kick();
  });
  canvas.addEventListener("pointermove", (e) => {
    const p = local(e);
    if (pointers.has(e.pointerId)) pointers.set(e.pointerId, p);
    if (pinch && pointers.size >= 2) {
      const [a, b] = [...pointers.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y) || 1;
      const [z0, z1] = ZOOM[viewMode];
      v.zoom = zoomTarget = clamp((pinch.z0 * d) / pinch.d0, z0, z1);
      const mx = (a.x + b.x) / 2;
      const my = (a.y + b.y) / 2;
      rotateBy(mx - pinch.mx, my - pinch.my);
      pinch.mx = mx;
      pinch.my = my;
      interacted();
      kick();
      return;
    }
    if (drag && pointers.has(e.pointerId)) {
      const dx = p.x - drag.x;
      const dy = p.y - drag.y;
      if (!drag.moved && Math.hypot(p.x - drag.x0, p.y - drag.y0) > (drag.touch ? 7 : 3)) {
        drag.moved = true;
        hideTip();
        setHover(null);
        canvas.classList.add("is-drag");
      }
      if (drag.moved) {
        const dt = Math.max(1, e.timeStamp - drag.t);
        const dpp = degPerPx();
        rotateBy(dx, dy);
        drag.vx = drag.vx * 0.55 + ((dx * dpp) / dt) * 0.45;
        drag.vy = drag.vy * 0.55 + ((dy * dpp) / dt) * 0.45;
        drag.t = e.timeStamp;
        interacted();
        kick();
      }
      drag.x = p.x;
      drag.y = p.y;
      return;
    }
    if (e.pointerType === "mouse") hoverAt(p.x, p.y);
  });
  function endPointer(e) {
    if (!pointers.delete(e.pointerId)) return;
    if (pinch) {
      if (pointers.size < 2) {
        pinch = null;
        const rest = [...pointers.values()][0];
        drag = rest ? { x0: rest.x, y0: rest.y, x: rest.x, y: rest.y, t: e.timeStamp, moved: true, vx: 0, vy: 0, touch: true } : null;
      }
      interacted();
      return;
    }
    const d = drag;
    drag = null;
    canvas.classList.remove("is-drag");
    if (!d) return;
    if (!d.moved && e.type === "pointerup") {
      // 触屏被动态：无位移的 tap 只是激活地图，不触发点击；激活态恢复正常点击
      if (touchMode === "passive" && e.pointerType === "touch") setTouchMode("active");
      else clickAt(d.x, d.y);
    } else if (d.moved && e.timeStamp - d.t < 90) {
      const sp = Math.hypot(d.vx, d.vy);
      if (sp > 0.006) { const k = Math.min(1, 0.7 / sp); inertia = { vx: d.vx * k, vy: d.vy * k }; }
    }
    interacted();
    kick();
  }
  canvas.addEventListener("pointerup", endPointer);
  canvas.addEventListener("pointercancel", endPointer);
  canvas.addEventListener("pointerleave", (e) => {
    if (e.pointerType !== "mouse") return;
    if (!drag) { setHover(null); setHoverIso(null); hideTip(); canvas.style.cursor = ""; }
  });
  // 自转暂停看整个舞台（含悬浮右栏）：鼠标进入即平稳减速到 0，离开 2.6s 后恢复
  const stageEl = el.closest("#stage") || el.parentElement || el;
  stageEl.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") { hovering = true; kick(); } });
  stageEl.addEventListener("pointerleave", (e) => {
    if (e.pointerType !== "mouse") return;
    hovering = false;
    interacted();
  });

  /* ---------- 触屏两态：被动（竖滑让页面）/ 激活（地图接管手势） ---------- */
  const coarse = matchMedia("(pointer: coarse)").matches;
  let touchMode = null;
  let touchIdleT = 0;
  let hintEl = null;
  function setTouchMode(m) {
    if (!coarse || touchMode === m) return;
    touchMode = m;
    stageEl.dataset.touch = m;
    canvas.style.touchAction = m === "passive" ? "pan-y" : "none";
    if (hintEl) {
      if (m === "active") { hintEl.dataset.act = "touch-done"; hintEl.textContent = "完成"; }
      else { delete hintEl.dataset.act; hintEl.textContent = "点按地图后可自由拖动"; }
    }
    document.dispatchEvent(new CustomEvent("jw:touchmode", { bubbles: true, detail: { mode: m } }));
    armTouchIdle();
  }
  function armTouchIdle() {
    clearTimeout(touchIdleT);
    if (coarse && touchMode === "active") touchIdleT = setTimeout(() => setTouchMode("passive"), 8000);
  }
  if (coarse) {
    hintEl = document.createElement("button");
    hintEl.type = "button";
    hintEl.className = "g-touch-hint float";
    hintEl.addEventListener("click", () => setTouchMode(touchMode === "active" ? "passive" : "active"));
    el.appendChild(hintEl);
    setTouchMode("passive");
    // 舞台滚出视口一半以上 → 回被动，不拦页面滚动
    new IntersectionObserver((en) => {
      if (touchMode === "active" && (en[0]?.intersectionRatio ?? 1) < 0.5) setTouchMode("passive");
    }, { threshold: [0, 0.5] }).observe(stageEl);
  }
  const touchTic = (e) => { if (coarse && e.pointerType === "touch") armTouchIdle(); };
  canvas.addEventListener("pointerdown", touchTic);
  canvas.addEventListener("pointermove", touchTic);
  canvas.addEventListener("pointerup", touchTic);
  addEventListener("scroll", () => { lastScroll = performance.now(); }, { passive: true });
  canvas.addEventListener("wheel", (e) => {
    const now = performance.now();
    if (now - lastScroll < 320) return;  // 页面正在滚动：别抢滚动
    const dy = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1);
    const [z0, z1] = ZOOM[viewMode];
    // 在最小缩放继续往外滚：交还给页面滚动；在最大缩放继续放大同理
    if ((dy > 0 && zoomTarget <= z0 + 1e-3) || (dy < 0 && zoomTarget >= z1 - 1e-3)) return;
    e.preventDefault();
    flight = null;
    zoomTarget = clamp(zoomTarget * Math.exp(-dy * (e.ctrlKey ? 0.012 : 0.0019)), z0, z1);
    hideTip();
    interacted();
    kick();
  }, { passive: false });
  canvas.addEventListener("dblclick", (e) => {
    const p = local(e);
    if (hitAt(p.x, p.y)) return;
    const ll = lngLatAt(p.x, p.y);
    if (ll) flyTo({ lng: ll[0], lat: ll[1], zoom: v.zoom * 1.8 });
  });

  /* ---------- 飞行与视野拟合 ---------- */
  function flyTo(target, { done } = {}) {
    const [z0, z1] = ZOOM[viewMode];
    const to = { lng: wrap(target.lng), lat: clamp(target.lat, -75, 75), zoom: clamp(target.zoom ?? v.zoom, z0, z1) };
    inertia = null;
    const from = { ...v };
    const dist = d3.geoDistance([from.lng, from.lat], [to.lng, to.lat]);
    const dz = Math.abs(Math.log(to.zoom / from.zoom));
    zoomTarget = to.zoom;
    if (reducedMotion() || (dist < 1e-4 && dz < 1e-3)) { Object.assign(v, to); clampView(); invalidate(); done?.(); return; }
    const dur = clamp(640 + (dist / Math.PI) * 1000 + dz * 260, 640, 1800);
    const ip = d3.geoInterpolate([from.lng, from.lat], [to.lng, to.lat]);
    const dip = viewMode === "globe" ? Math.min(0.26, (dist / Math.PI) * 0.5) : 0;
    const l0 = Math.log(from.zoom);
    const l1 = Math.log(to.zoom);
    const dl = wrap(to.lng - from.lng);
    flight = {
      start: performance.now(), dur, done, to,
      step(e) {
        if (viewMode === "globe") { const c = ip(e); v.lng = c[0]; v.lat = c[1]; } else { v.lng = from.lng + dl * e; v.lat = from.lat + (to.lat - from.lat) * e; }
        v.zoom = Math.exp(l0 + (l1 - l0) * e) * (1 - dip * Math.sin(Math.PI * e));
      },
    };
    kick();
  }

  function lonSpan(lngs, pref) {
    let best = { c: pref, span: 360, cost: Infinity };
    for (let c = -180; c < 180; c += 2.5) {
      const span = 2 * Math.max(...lngs.map((l) => Math.abs(wrap(l - c))));
      const cost = span + 0.02 * Math.abs(wrap(c - pref));
      if (cost < best.cost) best = { c, span, cost };
    }
    return best;
  }
  function fitTarget(pts, { maxZ = 3, single = 2.2 } = {}) {
    const list = pts.filter((p) => Number.isFinite(p[0]) && Number.isFinite(p[1]));
    if (!list.length) return null;
    if (viewMode === "globe") {
      if (list.length === 1) return { lng: list[0][0], lat: list[0][1], zoom: clamp(Math.max(v.zoom, single), 1, maxZ) };
      let c = d3.geoCentroid({ type: "MultiPoint", coordinates: list });
      if (!c.every(Number.isFinite)) c = list[0];
      const a = Math.max(...list.map((p) => d3.geoDistance(p, c)));
      const half = (Math.min(w - inset, h) / 2) * 0.72;
      const z = a > 1.3 ? 1 : clamp(half / (Math.sin(Math.max(a, 0.04)) * baseR), 1, maxZ);
      return { lng: c[0], lat: clamp(c[1], -60, 66), zoom: z };
    }
    const { c, span } = lonSpan(list.map((p) => p[0]), v.lng);
    const lats = list.map((p) => p[1]);
    const lo = Math.min(...lats);
    const hi = Math.max(...lats);
    const zx = ((w - inset) * 0.74) / (Math.max(span, list.length === 1 ? 40 : 8) * RAD * 0.8707 * baseF);
    const zy = (h * 0.66) / (Math.max(hi - lo, list.length === 1 ? 25 : 5) * RAD * baseF);
    return { lng: c, lat: (lo + hi) / 2, zoom: clamp(Math.min(zx, zy), 1, maxZ + 1) };
  }
  function regionTarget(id) {
    if (id === "global" || !REGION_BOX[id]) return viewMode === "globe" ? { ...REGION_VIEW.global } : { lng: FLAT_LNG, lat: 10, zoom: 1 };
    if (viewMode === "globe") return { ...REGION_VIEW[id] };
    const [W0, S0, E0, N0] = REGION_BOX[id];
    const zx = ((w - inset) * 0.86) / ((E0 - W0) * RAD * 0.8707 * baseF);
    const zy = (h * 0.8) / ((N0 - S0) * RAD * baseF);
    return { lng: (W0 + E0) / 2, lat: (S0 + N0) / 2, zoom: clamp(Math.min(zx, zy), 1, 6) };
  }
  function countryTarget(iso) {
    const i = feats.findIndex((f) => f.properties.iso === iso);
    if (i < 0) return null;
    const f = feats[i];
    const c = d3.geoCentroid(f);
    const [[w0, s0], [e0, n0]] = bboxes[i];
    const span = Math.max(((e0 - w0 + 360) % 360) || 1, n0 - s0, 4);
    if (viewMode === "globe") return { lng: c[0], lat: c[1], zoom: clamp(80 / span, 1.2, 4) };
    return fitTarget([[w0, s0], [e0, n0], c], { maxZ: 5 });
  }

  /* ---------- 尺寸 / 可见性 ---------- */
  function resize() {
    const r = el.getBoundingClientRect();
    const nw = Math.max(1, Math.round(r.width));
    const nh = Math.max(1, Math.round(r.height));
    const nd = Math.min(window.devicePixelRatio || 1, 2.5);
    if (nw !== w || nh !== h || nd !== dpr) {
      w = nw;
      h = nh;
      dpr = nd;
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      canvas.style.width = `${w}px`;
      canvas.style.height = `${h}px`;
    }
    // data-inset 指向的元素若悬浮压在地球右侧（桌面端的右栏），把它压住的宽度扣掉
    const ov = el.dataset.inset ? document.querySelector(el.dataset.inset) : null;
    inset = ov && getComputedStyle(ov).position === "absolute" ? clamp(Math.round(r.right - ov.getBoundingClientRect().left), 0, w * 0.6) : 0;
    baseR = Math.min(w - inset, h) * (isDesktop() ? 0.425 : 0.45);
    baseF = ((w - inset) * 0.96) / (2 * NE_X);
    blocksAt = 0;
    clampView();
    draw(performance.now());
  }
  new ResizeObserver(() => resize()).observe(el);
  new IntersectionObserver((en) => { inView = en[0]?.isIntersecting ?? true; if (inView) kick(); }, { threshold: 0.02 }).observe(el);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) kick(); });
  setInterval(() => { anti = antisolar(); nightRings = null; invalidate(); }, 60e3);

  const api = {
    mount(edition, countries) {
      ed = edition;
      const all = (ed.stories || []).filter((s) => s && s.id != null);
      byId = new Map(all.map((s) => [s.id, s]));
      topRank = new Map((ed.top || []).filter((id) => byId.has(id)).slice(0, 5).map((id, i) => [id, i]));
      stories = all.filter((s) => Number.isFinite(s.lat) && Number.isFinite(s.lng));
      storyIso = new Map();
      for (const s of all) if (s.iso3) { if (!storyIso.has(s.iso3)) storyIso.set(s.iso3, []); storyIso.get(s.iso3).push(s.id); }
      lanes = (ed.data?.chokepoints || []).length ? buildLanes(ed.data.chokepoints) : [];
      st.focusQ = null;
      if (countries !== mountedCountries) {
        feats = (countries?.features || []).filter((f) => f.properties?.iso);
        LAND = { type: "FeatureCollection", features: feats };
        bboxes = feats.map((f) => d3.geoBounds(f));
        geo = makeGeo(countries);
        mountedCountries = countries;
      }
      buildCountryMarks();
      Object.assign(st, { mode: "news", region: "global", thread: null, sel: null, hover: null, arcs: [], country: null, hoverIso: null });
      threadIso = new Set();
      groupsCache = null;
      flight = null;
      inertia = null;
      hideTip(true);
      Object.assign(v, viewMode === "globe" ? { lng: HOME.lng, lat: HOME.lat, zoom: 1 } : { lng: FLAT_LNG, lat: 10, zoom: 1 });
      zoomTarget = 1;
      lastInteract = performance.now() - AUTO_IDLE + 1400;
      scheduleAuto(1460);
      resize();
    },
    geo: () => geo,
    setMode(m) { st.mode = m; st.focusQ = null; st.hoverIso = null; groupsCache = null; hideTip(true); blocksAt = 0; invalidate(); },
    // 地区状态以 main.js 为准：fly:false 也同步 st.region（以前主线等处只改 main，地图留在旧地区）。
    // 不再对同地区短路：已放大或选中国家后再点同一地区（尤其「全球」）要能飞回该地区默认视角。
    setRegion(id, { fly = true } = {}) {
      const r = REGION_BOX[id] ? id : "global";
      st.region = r;
      groupsCache = null;
      if (r === "global") { st.country = null; st.hoverIso = null; st.focusQ = null; hideTip(true); }
      if (fly) flyTo(regionTarget(r));
      if (r === "global") interacted();
      invalidate();
    },
    setThread(ids, arcs = []) {
      st.thread = ids ? new Set(ids) : null;
      st.arcs = arcs;
      threadIso = new Set((ids || []).map((id) => byId.get(id)?.iso3).filter(Boolean));
      groupsCache = null;
      hideTip(true);
      if (ids?.length) {
        const t = fitTarget(ids.map((id) => byId.get(id)).filter(Boolean).map((s) => [s.lng, s.lat]), { maxZ: 3 });
        if (t) flyTo(t);
      } else interacted();
      blocksAt = 0;
      invalidate();
    },
    select(id, arcs = [], { fly = true } = {}) {
      st.sel = id;
      st.arcs = arcs;
      st.country = null;
      groupsCache = null;
      hideTip(true);
      const s = byId.get(id);
      if (s && fly) {
        const pts = [[s.lng, s.lat], ...arcs.flat().filter((x) => x !== id).map((x) => byId.get(x)).filter(Boolean).map((o) => [o.lng, o.lat])];
        const t = fitTarget(pts, { maxZ: 3.2, single: 2.4 });
        if (t) flyTo(t);
      }
      invalidate();
    },
    clearSel() {
      st.sel = null;
      st.arcs = st.thread ? st.arcs : [];
      groupsCache = null;
      interacted();
      invalidate();
    },
    setArcs(arcs) { st.arcs = arcs; invalidate(); },
    setCountry(iso, { fly = true } = {}) {
      st.country = iso || null;
      groupsCache = null;
      if (iso && fly) { const t = countryTarget(iso); if (t) flyTo(t); }
      if (!iso) interacted();
      invalidate();
    },
    hover(id) { setHover(id); },
    flyTo(lng, lat, zoomMul = 2) { flyTo({ lng, lat, zoom: Math.max(v.zoom * zoomMul, 2) }); },
    zoomBy(f) { flight = null; zoomTarget = clamp(zoomTarget * f, ...ZOOM[viewMode]); interacted(); kick(); },
    // 回到全球默认视角（zoom 1 + 默认中心）：清国家高亮、悬停与固定提示；选中 / 主线由 main.js 清
    home() {
      Object.assign(st, { region: "global", country: null, hoverIso: null, focusQ: null });
      groupsCache = null;
      hideTip(true);
      flyTo(regionTarget("global"));
      interacted();
      invalidate();
      dispatchRegion("global", "reset");
    },
    focusChoke(name) {
      const cp = (ed?.data?.chokepoints || []).find((c) => c.name === name);
      if (!cp) return;
      flyTo({ lng: cp.lng, lat: cp.lat, zoom: Math.max(v.zoom, viewMode === "globe" ? 2.6 : 3) }, { done: () => showTip(cpTip(cp), [cp.lng, cp.lat], { pinned: true }) });
    },
    focusQuake(q) {
      if (!q) return;
      const tipHtml = q.mag != null ? quakeTip(q) : disasterTip(q);
      flyTo({ lng: q.lng, lat: q.lat, zoom: Math.max(v.zoom, viewMode === "globe" ? 2.6 : 3) }, { done: () => { st.focusQ = q; showTip(tipHtml, [q.lng, q.lat], { pinned: true }); invalidate(); } });
    },
    hideTip: () => hideTip(true),
    lanesBlocked: () => lanes.some((l) => l.blocked),
    setView(mode) {
      const next = mode === "flat" ? "flat" : "globe";
      if (next === viewMode && !morphAnim) return;
      viewMode = next;
      store.set(VIEW_KEY, next);
      flight = null;
      inertia = null;
      hideTip(true);
      const [z0, z1] = ZOOM[next];
      v.zoom = zoomTarget = clamp(v.zoom, z0, z1);
      const to = next === "flat" ? 1 : 0;
      if (reducedMotion()) { morph = to; morphAnim = null; refreshAfterSettle(); } else morphAnim = { from: morph, to, start: performance.now(), dur: MORPH_MS };
      // 全球视野下切换：平面图转到东经 150°，地球转回亚洲
      if (st.region === "global" && st.sel == null && !st.country && !st.thread) flyTo(regionTarget("global"));
      groupsCache = null;
      interacted();
      kick();
    },
    view: () => viewMode,
    setAuto(onOff) {
      autoOn = !!onOff;
      store.set(AUTO_KEY, autoOn ? "on" : "off");
      if (autoOn) lastInteract = 0;
      kick();
    },
    autoOn: () => autoOn,
    holdAuto(on) { autoHold = !!on; kick(); }, // main.js 在右栏详情期间按住自转
    refresh() { blocksAt = 0; invalidate(); },
    // 仅调试用：本帧标题卡矩形与引线段，供验收脚本检查交叉 / 穿透
    _debugLayout: () => dbgLayout,
    _debugState: () => ({ zoom: v.zoom, zoomTarget, lng: v.lng, lat: v.lat, region: st.region, country: st.country, thread: !!st.thread, sel: st.sel, view: viewMode, morph, flying: !!flight }),
    resize,
  };
  globalThis.__jwMap = api; // 验收脚本用：_debugLayout() 等调试口
  return api;
}

function sparkD(vals) {
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  return vals.map((x, i) => `${i ? "L" : "M"}${((i / (vals.length - 1)) * 200).toFixed(1)},${(33 - ((x - lo) / (hi - lo || 1)) * 30).toFixed(1)}`).join("");
}
function dayClock(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const f = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  return `北京时间 ${f.format(d)}`;
}
