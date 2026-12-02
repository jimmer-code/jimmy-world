// 交互式地球门面：装配投影、相机、专题策略与浮卡；对外 API 与跨模块契约保持不变。
// 交互式地球：HiDPI canvas + 本地 d3 v7。
// 两种视角共用一套视野状态 {lng, lat, zoom}：
//   3D 地球 = d3.geoOrthographic，平面图 = d3.geoNaturalEarth1；切换时用 geoProjectionMutator 把两种投影逐帧插值，地球平滑摊开成平面。
// 画面：星空 / 球底投影 / 大气光晕 / 径向渐变海洋 / 经纬网 / 陆地与国界 / 晨昏线 / 球体明暗与边缘光，颜色全部读 CSS 变量（--g-*）。
// 交互：拖拽旋转带惯性、滚轮与双指缩放（有阻尼和上下限）、闲置极缓自转、沿球面大圆飞行、悬停毛玻璃浮卡、点国家开该国事件列表。
// 标记：只画正面可见的点并在球缘渐隐；当前视角前 5 / 前 10 编号图钉、同城聚合气泡、防碰撞标签、拱起的大圆关联弧线与光流、专题图层。
import { clamp, isDesktop, reducedMotion, CAT_KEYS, makeGeo, mapIso, REGION_BOX } from "./util.js"; import { buildLanes } from "./lanes.js";
import { HOME, FLAT_LNG, ZOOM, NE_X, antisolar, makeStars, createProjection } from "./map/projection.js"; import { AUTO_SPEED, AUTO_IDLE, INERTIA_TAU, createCamera, dispatchRegion } from "./map/camera.js";
import { createTooltip } from "./map/tooltip.js"; import { createThemes } from "./map/themes/index.js";

const MORPH_MS = 900; const VIEW_KEY = "jworld.view"; const AUTO_KEY = "jworld.autorotate";
const store = { get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, val) { try { localStorage.setItem(k, val); } catch { /* 无痕模式不记 */ } },
};

export function createMap({ el, on }) { const canvas = document.createElement("canvas"); canvas.className = "globe-cv"; canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", "交互式地球：拖动旋转，滚轮或双指缩放，点标记查看事件"); el.prepend(canvas); const viewMode0 = store.get(VIEW_KEY) === "flat" ? "flat" : "globe";
  const rc = { el, on, canvas, ctx: canvas.getContext("2d"), tipEl: el.querySelector("#maptip"),
    // 右侧悬浮栏压住的宽度：球心、缩放、标签都只用左边这块
    // oy：手机端球心相对画布中线的下移量（避开上下浮动控件）
    w: 1, h: 1, inset: 0, oy: 0, dpr: 1, baseR: 1, baseF: 1,
    v: { lng: HOME.lng, lat: HOME.lat, zoom: 1 }, zoomTarget: 1, viewMode: viewMode0, morph: viewMode0 === "flat" ? 1 : 0,
    morphAnim: null, flight: null, inertia: null, drag: null, pinch: null, pointers: new Map(), hovering: false,
    // main.js 通过 holdAuto() 在右栏详情期间按住自转
    autoHold: false, lastInteract: 0, autoOn: store.get(AUTO_KEY) ? store.get(AUTO_KEY) === "on" : !reducedMotion(), autoSpeed: 0, autoTimer: 0,
    raf: 0, settleTimer: 0, last: 0, lastDraw: 0, inView: true, pal: null, stars: makeStars(240), anti: antisolar(), nightRings: null,
    blocks: [], blocksAt: 0, dbgLayout: null, hits: [], pinPos: new Map(), tip: null, lastScroll: 0, textCache: new Map(),
    ed: null, isLatest: true, lens: "world", stories: [], byId: new Map(), topRank: new Map(), feats: [], LAND: null, bboxes: [], storyIso: new Map(), threadIso: new Set(),
    // countryMarks：[{iso, zh, n, lng, lat, region}]
    // cardIds：本帧画了标题卡的事件
    lanes: [], geo: null, mountedCountries: null, groupsCache: null, countryMarks: [], cardIds: new Set(), cardLayoutCache: null,
    st: { focusQ: null, mode: "news", region: "global", thread: null, sel: null, hover: null, arcs: [], country: null, hoverIso: null },
  }; const { ctx } = rc;

  /* ---------- 绘制 ---------- */
  function rr(x, y, ww, hh, r) { ctx.beginPath();
    if (ctx.roundRect) { ctx.roundRect(x, y, ww, hh, r); return; }
    ctx.moveTo(x + r, y); ctx.arcTo(x + ww, y, x + ww, y + hh, r); ctx.arcTo(x + ww, y + hh, x, y + hh, r); ctx.arcTo(x, y + hh, x, y, r); ctx.arcTo(x, y, x + ww, y, r); ctx.closePath();
  }
  function measure(t, font) {
    const k = `${font}|${t}`; let m = rc.textCache.get(k); if (m == null) { ctx.font = font; m = ctx.measureText(t).width; rc.textCache.set(k, m); }
    return m;
  }
  const fontOf = (fs, wt) => `${wt} ${fs}px ${rc.pal.font}`;
  function updateBlocks(now) { if (now - rc.blocksAt < 400) return; rc.blocksAt = now; const r = el.getBoundingClientRect();
    rc.blocks = [...el.querySelectorAll(".float")].filter((n) => !n.hidden && n.offsetParent !== null).map((n) => { const b = n.getBoundingClientRect(); return { x: b.left - r.left - 6, y: b.top - r.top - 6, w: b.width + 12, h: b.height + 12 };
    }).filter((b) => b.w > 14 && b.h > 14);
  }
  Object.assign(rc, { rr, measure, fontOf, updateBlocks, invalidate, kick });

  /* ---------- 调色板（CSS 变量） ---------- */
  // 细斜纹（股市专题无数据国家底色）：8px 对角线平铺
  function hatch(color) { const c = document.createElement("canvas"); c.width = c.height = 8; const g2 = c.getContext("2d"); g2.strokeStyle = color;
    g2.lineWidth = 1; g2.beginPath(); g2.moveTo(-2, 10); g2.lineTo(10, -2); g2.stroke(); return ctx.createPattern(c, "repeat");
  }
  function readPalette() { const cs = getComputedStyle(document.documentElement); const g = (k, fb = "") => cs.getPropertyValue(k).trim() || fb;
    const dark = document.documentElement.dataset.theme === "dark";
    rc.pal = { font: g("--font-ui", "sans-serif"),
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
      // 表面质感（map/surface.js）：变量缺省即关闭对应效果
      depth: [1, 2].map((i) => g(`--g-depth-${i}`)), lat: g("--g-lat"), landLift: g("--g-land-lift"), ice: g("--g-ice"), fresnel: g("--g-fresnel"),
      city: g("--g-city"), cityA: Number(g("--g-city-a", "0")) || 0, dusk: g("--g-dusk"),
      lv: { red: g("--lv-red"), orange: g("--lv-orange"), green: g("--lv-green") }, qk: g("--qk"),
      cat: Object.fromEntries(CAT_KEYS.map((k) => [k, { c: g(`--c-${k}`), pin: g(`--c-${k}-pin`), on: g(`--c-${k}-on`, "#fff") }])),
    }; rc.pal.nodataPat = hatch(rc.pal.nodata); rc.textCache.clear(); rc.groupsCache = null; rc.cardLayoutCache = null;
  }

  rc.projection = createProjection(rc); rc.tt = createTooltip(rc); rc.camera = createCamera(rc); rc.themes = createThemes(rc); readPalette();
  new MutationObserver(() => { readPalette(); invalidate(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  /* ---------- 动画循环 ---------- */
  function invalidate() { kick(); }
  function kick() { if (rc.raf) return; rc.last = performance.now(); rc.raf = requestAnimationFrame(frame);
  }
  function refreshAfterSettle() {
    // 投影变形刚结束时再补一帧：平面图没有自转兜底，控件/字体布局若在末帧后稳定，
    // 不能把这帧的碰撞结果冻住；下一帧重算障碍物后空闲仍会自动停画。
    clearTimeout(rc.settleTimer); rc.blocksAt = 0; rc.cardLayoutCache = null; rc.settleTimer = setTimeout(() => { rc.blocksAt = 0; rc.groupsCache = null; invalidate(); }, 80);
  }
  function hasAmbient() { if (reducedMotion() || !rc.inView || document.hidden || !rc.ed) return false; return rc.themes.active().hasAmbient(rc);
  }
  function frame(now) { rc.raf = 0; const dt = clamp(now - rc.last, 0, 50); rc.last = now; let busy = false;
    if (rc.morphAnim) { const e = clamp((now - rc.morphAnim.start) / rc.morphAnim.dur, 0, 1);
      rc.morph = rc.morphAnim.from + (rc.morphAnim.to - rc.morphAnim.from) * d3.easeCubicInOut(e); if (e >= 1) { rc.morph = rc.morphAnim.to; rc.morphAnim = null; rc.groupsCache = null; rc.blocksAt = 0; refreshAfterSettle(); }
      busy = true;
    }
    if (rc.flight) { const e = clamp((now - rc.flight.start) / rc.flight.dur, 0, 1); rc.flight.step(d3.easeCubicInOut(e));
      if (e >= 1) { const f = rc.flight; rc.flight = null; Object.assign(rc.v, f.to); f.done?.(); }
      busy = true;
    } else if (rc.inertia) { const k = Math.exp(-dt / INERTIA_TAU); rc.inertia.vx *= k; rc.inertia.vy *= k; rc.v.lng -= rc.inertia.vx * dt;
      if (!(rc.viewMode === "flat" && rc.projection.flatLocked())) rc.v.lat += rc.inertia.vy * dt; if (Math.hypot(rc.inertia.vx, rc.inertia.vy) < 0.0003) rc.inertia = null; busy = true;
    }
    if (rc.camera.dampenZoom(dt)) busy = true; const want = rc.camera.autoWanted(now) ? AUTO_SPEED : 0;
    rc.autoSpeed += (want - rc.autoSpeed) * (1 - Math.exp(-dt / (want ? 650 : 240)));  // 停转 240ms 内平稳减速到 0，恢复则缓一些
    if (rc.autoSpeed > 0.00002) { rc.v.lng -= rc.autoSpeed * dt; busy = true; } else if (!want) rc.autoSpeed = 0; rc.projection.clampView(); const ambient = hasAmbient();
    if (busy || !ambient || now - rc.lastDraw > 30) { rc.themes.drawScene(now); rc.lastDraw = now; }
    if (busy || ambient) rc.raf = requestAnimationFrame(frame);
  }

  /* ---------- 尺寸 / 可见性 ---------- */
  function resize() { const r = el.getBoundingClientRect(); const nw = Math.max(1, Math.round(r.width)); const nh = Math.max(1, Math.round(r.height));
    const nd = Math.min(window.devicePixelRatio || 1, 2.5);
    if (nw !== rc.w || nh !== rc.h || nd !== rc.dpr) { rc.w = nw; rc.h = nh; rc.dpr = nd; canvas.width = Math.round(rc.w * rc.dpr); canvas.height = Math.round(rc.h * rc.dpr);
      canvas.style.width = `${rc.w}px`; canvas.style.height = `${rc.h}px`;
    }
    // data-inset 指向的元素若悬浮压在地球右侧（桌面端的右栏），把它压住的宽度扣掉。
    // 只在桌面且该元素真实可见时才算：手机分页里右栏 display:none 但 position 仍是 absolute，
    // 其 rect.left === 0 会把 inset 误算成 0.6w，地球被挤到左边一小块（2026-11-25 真机反馈）。
    const desk = isDesktop(); const ov = desk && el.dataset.inset ? document.querySelector(el.dataset.inset) : null; const ob = ov && getComputedStyle(ov).position === "absolute" ? ov.getBoundingClientRect() : null;
    rc.inset = ob && ob.width > 0 && ob.height > 0 ? clamp(Math.round(r.right - ob.left), 0, rc.w * 0.6) : 0;
    if (desk) { rc.oy = 0; rc.baseR = Math.min(rc.w - rc.inset, rc.h) * 0.425; } else {
      // 手机：球心落在顶部专题条与底部地区栏之间的可用带中央；半径取满宽度，允许球缘轻压玻璃控件
      const edge = (id, top) => { const b = el.querySelector(id)?.getBoundingClientRect(); return b?.height ? (top ? b.bottom - r.top : r.bottom - b.top) : 0; };
      const padT = Math.max(edge("#modes", true), edge("#viewSeg", true)); const padB = edge("#regions", false); rc.oy = (padT - padB) / 2; rc.baseR = Math.max(60, Math.min(rc.w * 0.47, (rc.h - 0.55 * (padT + padB)) / 2 - 4));
    }
    rc.baseF = ((rc.w - rc.inset) * 0.96) / (2 * NE_X); rc.blocksAt = 0; rc.cardLayoutCache = null; rc.projection.clampView(); rc.themes.drawScene(performance.now());
  }
  // 手机端球心 / 半径依赖专题条与地区栏的高度：它们晚于地球渲染或换字体时也要重算
  const ro = new ResizeObserver(() => resize()); ro.observe(el); for (const id of ["#modes", "#viewSeg", "#regions"]) { const n = el.querySelector(id); if (n) ro.observe(n); }
  new IntersectionObserver((en) => { rc.inView = en[0]?.isIntersecting ?? true; if (rc.inView) kick(); }, { threshold: 0.02 }).observe(el); document.addEventListener("visibilitychange", () => { if (!document.hidden) kick(); });
  setInterval(() => { rc.anti = antisolar(); rc.nightRings = null; invalidate(); }, 60e3);

  const api = {
    mount(edition, countries, { isLatest = true, top = edition.top, lens = "world" } = {}) { rc.ed = edition; rc.isLatest = isLatest; rc.lens = lens; const all = (edition.stories || []).filter((s) => s && s.id != null); rc.byId = new Map(all.map((s) => [s.id, s]));
      rc.topRank = new Map((top || []).filter((id) => rc.byId.has(id)).map((id, i) => [id, i])); rc.stories = all.filter((s) => Number.isFinite(s.lat) && Number.isFinite(s.lng)); rc.storyIso = new Map();
      for (const s of all) { const iso = mapIso(s.iso3); if (iso) { if (!rc.storyIso.has(iso)) rc.storyIso.set(iso, []); rc.storyIso.get(iso).push(s.id); } }
      rc.lanes = (edition.data?.chokepoints || []).length ? buildLanes(edition.data.chokepoints) : []; rc.st.focusQ = null;
      if (countries !== rc.mountedCountries) { rc.feats = (countries?.features || []).filter((f) => f.properties?.iso);
        rc.LAND = { type: "FeatureCollection", features: rc.feats }; rc.bboxes = null; rc.geo = makeGeo(countries); rc.mountedCountries = countries;
      }
      rc.themes.news.buildCountryMarks(); Object.assign(rc.st, { mode: "news", region: "global", thread: null, sel: null, hover: null, arcs: [], country: null, hoverIso: null });
      rc.threadIso = new Set(); rc.groupsCache = null; rc.cardLayoutCache = null; rc.flight = null; rc.inertia = null; rc.tt.hideTip(true);
      Object.assign(rc.v, rc.viewMode === "globe" ? { lng: HOME.lng, lat: HOME.lat, zoom: 1 } : { lng: FLAT_LNG, lat: 10, zoom: 1 }); rc.zoomTarget = 1; rc.lastInteract = performance.now() - AUTO_IDLE + 1400; rc.camera.scheduleAuto(1460); resize();
    },
    geo: () => rc.geo,
    // 切换视角 / 前 5·前 10：只换编号与标题卡，不动镜头
    setTop(ids, lens = rc.lens) { rc.lens = lens; rc.topRank = new Map((ids || []).filter((id) => rc.byId.has(id)).map((id, i) => [id, i])); rc.groupsCache = null; rc.cardLayoutCache = null; rc.tt.hideTip(true); invalidate(); },
    setMode(m) { rc.st.mode = m; rc.st.focusQ = null; rc.st.hoverIso = null; rc.groupsCache = null; rc.cardLayoutCache = null; rc.tt.hideTip(true); rc.blocksAt = 0; invalidate(); },
    // 地区状态以 main.js 为准：fly:false 也同步 rc.st.region（以前主线等处只改 main，地图留在旧地区）。
    // 不再对同地区短路：已放大或选中国家后再点同一地区（尤其「全球」）要能飞回该地区默认视角。
    setRegion(id, { fly = true } = {}) { const region = REGION_BOX[id] ? id : "global"; rc.st.region = region; rc.groupsCache = null;
      if (region === "global") { rc.st.country = null; rc.st.hoverIso = null; rc.st.focusQ = null; rc.tt.hideTip(true); }
      if (fly) rc.camera.flyTo(rc.camera.regionTarget(region)); if (region === "global") rc.camera.interacted(); invalidate();
    },
    setThread(ids, arcs = []) { rc.st.thread = ids ? new Set(ids) : null; rc.st.arcs = arcs;
      rc.threadIso = new Set((ids || []).map((id) => mapIso(rc.byId.get(id)?.iso3)).filter(Boolean)); rc.groupsCache = null; rc.tt.hideTip(true);
      if (ids?.length) { const t = rc.camera.fitTarget(ids.map((id) => rc.byId.get(id)).filter(Boolean).map((s) => [s.lng, s.lat]), { maxZ: 3 });
        if (t) rc.camera.flyTo(t);
      } else rc.camera.interacted(); rc.blocksAt = 0; invalidate();
    },
    select(id, arcs = [], { fly = true } = {}) { rc.st.sel = id; rc.st.arcs = arcs; rc.st.country = null; rc.groupsCache = null; rc.tt.hideTip(true); const s = rc.byId.get(id);
      if (s && fly) { const pts = [[s.lng, s.lat], ...arcs.flat().filter((x) => x !== id).map((x) => rc.byId.get(x)).filter(Boolean).map((o) => [o.lng, o.lat])];
        const t = rc.camera.fitTarget(pts, { maxZ: 3.2, single: 2.4 }); if (t) rc.camera.flyTo(t);
      }
      invalidate();
    },
    clearSel() { rc.st.sel = null; rc.st.arcs = rc.st.thread ? rc.st.arcs : []; rc.groupsCache = null; rc.camera.interacted(); invalidate(); },
    setArcs(arcs) { rc.st.arcs = arcs; invalidate(); },
    setCountry(iso, { fly = true } = {}) { rc.st.country = iso || null; rc.groupsCache = null;
      if (iso && fly) { const t = rc.camera.countryTarget(iso); if (t) rc.camera.flyTo(t); }
      if (!iso) rc.camera.interacted(); invalidate();
    },
    hover(id) { rc.camera.setHover(id); },
    flyTo(lng, lat, zoomMul = 2) { rc.camera.flyTo({ lng, lat, zoom: Math.max(rc.v.zoom * zoomMul, 2) }); },
    zoomBy(f) { rc.flight = null; rc.zoomTarget = clamp(rc.zoomTarget * f, ...ZOOM[rc.viewMode]); rc.camera.interacted(); kick(); },
    // 回到全球默认视角（zoom 1 + 默认中心）：清国家高亮、悬停与固定提示；选中 / 主线由 main.js 清
    home() { Object.assign(rc.st, { region: "global", country: null, hoverIso: null, focusQ: null }); rc.groupsCache = null; rc.tt.hideTip(true);
      rc.camera.flyTo(rc.camera.regionTarget("global")); rc.camera.interacted(); invalidate(); dispatchRegion("global", "reset");
    },
    focusChoke(name) { const cp = (rc.ed?.data?.chokepoints || []).find((c) => c.name === name); if (!cp) return;
      rc.camera.flyTo({ lng: cp.lng, lat: cp.lat, zoom: Math.max(rc.v.zoom, rc.viewMode === "globe" ? 2.6 : 3) }, { done: () => rc.tt.showTip(rc.tt.cpTip(cp), [cp.lng, cp.lat], { pinned: true }) });
    },
    focusQuake(q) { if (!q) return; const html = q.mag != null ? rc.tt.quakeTip(q) : rc.tt.disasterTip(q);
      rc.camera.flyTo({ lng: q.lng, lat: q.lat, zoom: Math.max(rc.v.zoom, rc.viewMode === "globe" ? 2.6 : 3) }, { done: () => { rc.st.focusQ = q; rc.tt.showTip(html, [q.lng, q.lat], { pinned: true }); invalidate(); } });
    },
    hideTip: () => rc.tt.hideTip(true),
    lanesBlocked: () => rc.lanes.some((l) => l.blocked),
    setView(mode) { const next = mode === "flat" ? "flat" : "globe"; if (next === rc.viewMode && !rc.morphAnim) return; rc.viewMode = next;
      store.set(VIEW_KEY, next); rc.flight = null; rc.inertia = null; rc.tt.hideTip(true); const [z0, z1] = ZOOM[next]; rc.v.zoom = rc.zoomTarget = clamp(rc.v.zoom, z0, z1); const to = next === "flat" ? 1 : 0;
      if (reducedMotion()) { rc.morph = to; rc.morphAnim = null; refreshAfterSettle(); } else rc.morphAnim = { from: rc.morph, to, start: performance.now(), dur: MORPH_MS };
      // 全球视野下切换：平面图转到东经 150°，地球转回亚洲
      if (rc.st.region === "global" && rc.st.sel == null && !rc.st.country && !rc.st.thread) rc.camera.flyTo(rc.camera.regionTarget("global")); rc.groupsCache = null; rc.cardLayoutCache = null; rc.camera.interacted(); kick();
    },
    view: () => rc.viewMode,
    setAuto(onOff) { rc.autoOn = !!onOff; store.set(AUTO_KEY, rc.autoOn ? "on" : "off"); if (rc.autoOn) rc.lastInteract = 0; kick(); },
    autoOn: () => rc.autoOn,
    holdAuto(onOff) { rc.autoHold = !!onOff; kick(); },  // main.js 在右栏详情期间按住自转
    refresh() { rc.blocksAt = 0; invalidate(); },
    // 仅调试用：本帧标题卡矩形与引线段，供验收脚本检查交叉 / 穿透
    _debugLayout: () => rc.dbgLayout,
    _debugState: () => ({ zoom: rc.v.zoom, zoomTarget: rc.zoomTarget, lng: rc.v.lng, lat: rc.v.lat, region: rc.st.region, country: rc.st.country, thread: !!rc.st.thread, sel: rc.st.sel, view: rc.viewMode, morph: rc.morph, flying: !!rc.flight }),
    resize,
  }; globalThis.__jwMap = api; return api;  // 验收脚本用：_debugLayout() 等调试口
}
