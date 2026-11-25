// 相机与手势：拖拽惯性、双指 / 滚轮缩放、自转节奏、飞行拟合与触屏手势适配。
import { clamp, isDesktop, reducedMotion, REGION_BOX } from "../util.js";
import { ZOOM, REGION_VIEW, FLAT_LNG, RAD, wrap } from "./projection.js";

export const AUTO_SPEED = 0.0011;  // 自转：度 / 毫秒，约 5.5 分钟一圈
export const AUTO_IDLE = 2600;  // 交互结束多久后恢复自转
export const INERTIA_TAU = 380;  // 惯性衰减时间常数（毫秒）

// 跨模块契约：map.js 自己把地区改回全球时派发（main.js 是地区状态的所有者，不在此直接改它的状态）
export const dispatchRegion = (region, source) =>
  document.dispatchEvent(new CustomEvent("jw:regionchange", { bubbles: true, detail: { region, source } }));

export function createCamera(rc) {
  const { canvas, el, on } = rc;
  const pr = () => rc.projection;
  const tt = () => rc.tt;

  function interacted() {
    rc.lastInteract = performance.now();
    scheduleAuto();
  }
  function scheduleAuto(ms = AUTO_IDLE + 60) {
    clearTimeout(rc.autoTimer);
    rc.autoTimer = setTimeout(rc.kick, ms);
  }
  function autoWanted(now) {
    return rc.autoOn && rc.inView && !document.hidden && rc.viewMode === "globe" && rc.morph === 0 && !reducedMotion()
      && !rc.drag && !rc.pinch && !rc.flight && !rc.inertia && !rc.hovering && !rc.autoHold && rc.st.hover == null
      && rc.st.sel == null && !rc.st.thread && !rc.st.country && rc.st.region === "global" && !(rc.tip && rc.tip.pinned)
      && now - rc.lastInteract > AUTO_IDLE;
  }

  /* ---------- 指针交互 ---------- */
  const local = (e) => { const r = canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top } ; };
  function setHover(id) {
    if (rc.st.hover === id) return;
    rc.st.hover = id;
    rc.invalidate();
  }
  function setHoverIso(iso) {
    if (rc.st.hoverIso === iso) return;
    rc.st.hoverIso = iso;
    rc.invalidate();
  }
  function rotateBy(dx, dy) {
    const dpp = pr().degPerPx();
    rc.v.lng -= dx * dpp;
    if (!(rc.viewMode === "flat" && pr().flatLocked())) rc.v.lat += dy * dpp;
    pr().clampView();
  }
  /* ---------- 命中 ---------- */
  function hitAt(x, y) {
    for (let i = rc.hits.length - 1; i >= 0; i--) {
      const it = rc.hits[i];
      if (it.rect) { if (x >= it.rect.x && x <= it.rect.x + it.rect.w && y >= it.rect.y && y <= it.rect.y + it.rect.h) return it; continue; }
      if ((x - it.x) ** 2 + (y - it.y) ** 2 <= it.r * it.r) return it;
    }
    return null;
  }

  function hoverAt(x, y) {
    if (rc.morph > 0 && rc.morph < 1) return;
    const hit = hitAt(x, y);
    let cursor = "";
    if (hit) {
      cursor = "pointer";
      setHoverIso(hit.type === "country" ? hit.iso : null);
      if (hit.type === "story") {
        setHover(hit.id);
        const s = rc.byId.get(hit.id);
        if (!rc.tip?.pinned) tt().showTip(tt().storyTip(s), [s.lng, s.lat], { key: `s${s.id}` });
      } else {
        setHover(null);
        if (rc.tip?.pinned) { canvas.style.cursor = cursor; return; }
        if (hit.type === "country") { const f = rc.feats.find((x) => x.properties.iso === hit.iso); if (f) tt().showTip(tt().countryTip(f), hit.ll, { key: `k${hit.iso}` }); }
        else if (hit.type === "cp") tt().showTip(tt().cpTip(hit.cp), [hit.cp.lng, hit.cp.lat], { key: `p${hit.cp.name}` });
        else if (hit.type === "qk") tt().showTip(tt().quakeTip(hit.q), [hit.q.lng, hit.q.lat], { key: `q${hit.q.time}${hit.q.lng}` });
        else if (hit.type === "dz") tt().showTip(tt().disasterTip(hit.d), [hit.d.lng, hit.d.lat], { key: `d${hit.d.lng}${hit.d.lat}` });
      }
    } else {
      setHover(null);
      const c = rc.st.mode === "news" || rc.st.mode === "stocks" ? pr().countryAt(x, y) : null;
      const iso = c?.f.properties.iso || null;
      if (c && rc.st.mode === "news" && rc.storyIso.has(iso)) {
        cursor = "pointer";
        setHoverIso(iso);
        if (!rc.tip?.pinned) tt().showTip(tt().countryTip(c.f), rc.tip?.key === `k${iso}` ? rc.tip.anchor : c.ll, { key: `k${iso}` });
      } else if (c && rc.st.mode === "stocks") {
        setHoverIso(iso);
        if (!rc.tip?.pinned) tt().showTip(tt().stockTip(c.f), rc.tip?.key === `f${iso}` ? rc.tip.anchor : c.ll, { key: `f${iso}` });
      } else {
        setHoverIso(null);
        tt().hideTip();
      }
    }
    canvas.style.cursor = cursor;
  }

  function clickAt(x, y) {
    if (rc.morph > 0 && rc.morph < 1) return;
    const hit = hitAt(x, y);
    if (hit) {
      if (hit.type === "story") { tt().hideTip(true); on.story?.(hit.id); return; }
      if (hit.type === "country") {
        const f = rc.feats.find((x) => x.properties.iso === hit.iso);
        tt().hideTip(true);
        on.country?.(rc.storyIso.get(hit.iso) || [], f?.properties.zh || "", hit.iso);
        return;
      }
      if (hit.type === "cp") { tt().showTip(tt().cpTip(hit.cp), [hit.cp.lng, hit.cp.lat], { pinned: true }); return; }
      if (hit.type === "qk") { tt().showTip(tt().quakeTip(hit.q), [hit.q.lng, hit.q.lat], { pinned: true }); return; }
      if (hit.type === "dz") { tt().showTip(tt().disasterTip(hit.d), [hit.d.lng, hit.d.lat], { pinned: true }); return; }
    }
    const c = pr().countryAt(x, y);
    if (!c) { tt().hideTip(true); return; }
    const iso = c.f.properties.iso;
    if (rc.st.mode === "news" && rc.storyIso.has(iso)) { tt().hideTip(true); on.country?.(rc.storyIso.get(iso), c.f.properties.zh, iso); }
    else if (rc.st.mode === "stocks") tt().showTip(tt().stockTip(c.f), c.ll, { pinned: true });
    else tt().hideTip(true);
  }

  canvas.addEventListener("pointerdown", (e) => {
    if (e.button > 0) return;
    const passiveTouch = touchMode === "passive" && e.pointerType !== "mouse";
    // 平板横屏等可滚长页的被动态不提前 capture，避免劫持页面竖滑
    if (!passiveTouch) canvas.setPointerCapture?.(e.pointerId);
    const p = local(e);
    rc.pointers.set(e.pointerId, p);
    rc.flight = null;
    rc.inertia = null;
    interacted();
    if (rc.pointers.size === 1) rc.drag = { x0: p.x, y0: p.y, x: p.x, y: p.y, t: e.timeStamp, moved: false, vx: 0, vy: 0, touch: e.pointerType !== "mouse", passive: passiveTouch };
    else if (rc.pointers.size === 2) {
      const [a, b] = [...rc.pointers.values()];
      rc.pinch = { d0: Math.hypot(a.x - b.x, a.y - b.y) || 1, z0: rc.v.zoom, mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2 };
      if (rc.drag) rc.drag.moved = true;
    }
    rc.kick();
  });
  canvas.addEventListener("pointermove", (e) => {
    const p = local(e);
    if (rc.pointers.has(e.pointerId)) rc.pointers.set(e.pointerId, p);
    if (rc.pinch && rc.pointers.size >= 2) {
      const [a, b] = [...rc.pointers.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y) || 1;
      const [z0, z1] = ZOOM[rc.viewMode];
      rc.v.zoom = rc.zoomTarget = clamp((rc.pinch.z0 * d) / rc.pinch.d0, z0, z1);
      const mx = (a.x + b.x) / 2;
      const my = (a.y + b.y) / 2;
      rotateBy(mx - rc.pinch.mx, my - rc.pinch.my);
      rc.pinch.mx = mx;
      rc.pinch.my = my;
      interacted();
      rc.kick();
      return;
    }
    if (rc.drag && rc.pointers.has(e.pointerId)) {
      const dx = p.x - rc.drag.x;
      const dy = p.y - rc.drag.y;
      const tx = p.x - rc.drag.x0;
      const ty = p.y - rc.drag.y0;
      if (!rc.drag.moved && Math.hypot(tx, ty) > (rc.drag.touch ? 7 : 3)) {
        // 被动态遇竖向主导滑动立即放手给页面滚动，绝不让地球抖动
        if (rc.drag.passive && Math.abs(ty) >= Math.abs(tx)) {
          rc.drag = null;
          rc.pointers.delete(e.pointerId);
          return;
        }
        rc.drag.moved = true;
        tt().hideTip();
        setHover(null);
        canvas.classList.add("is-drag");
      }
      if (rc.drag.moved) {
        const dt = Math.max(1, e.timeStamp - rc.drag.t);
        const dpp = pr().degPerPx();
        const effDy = rc.drag.passive ? 0 : dy;
        rotateBy(dx, effDy);
        rc.drag.vx = rc.drag.vx * 0.55 + ((dx * dpp) / dt) * 0.45;
        rc.drag.vy = rc.drag.passive ? 0 : rc.drag.vy * 0.55 + ((effDy * dpp) / dt) * 0.45;
        rc.drag.t = e.timeStamp;
        interacted();
        rc.kick();
      }
      rc.drag.x = p.x;
      rc.drag.y = p.y;
      return;
    }
    if (e.pointerType === "mouse") hoverAt(p.x, p.y);
  });
  function endPointer(e) {
    if (!rc.pointers.delete(e.pointerId)) return;
    if (rc.pinch) {
      if (rc.pointers.size < 2) {
        rc.pinch = null;
        const rest = [...rc.pointers.values()][0];
        rc.drag = rest ? { x0: rest.x, y0: rest.y, x: rest.x, y: rest.y, t: e.timeStamp, moved: true, vx: 0, vy: 0, touch: true } : null;
      }
      interacted();
      return;
    }
    const d = rc.drag;
    rc.drag = null;
    canvas.classList.remove("is-drag");
    if (!d) return;
    if (!d.moved && e.type === "pointerup") {
      clickAt(d.x, d.y);
    } else if (d.moved && e.timeStamp - d.t < 90) {
      const sp = Math.hypot(d.vx, d.vy);
      if (sp > 0.006) { const k = Math.min(1, 0.7 / sp); rc.inertia = { vx: d.vx * k, vy: d.vy * k }; }
    }
    interacted();
    rc.kick();
  }
  canvas.addEventListener("pointerup", endPointer);
  canvas.addEventListener("pointercancel", endPointer);
  canvas.addEventListener("pointerleave", (e) => {
    if (e.pointerType !== "mouse") return;
    if (!rc.drag) { setHover(null); setHoverIso(null); tt().hideTip(); canvas.style.cursor = ""; }
  });
  // 自转暂停看整个舞台（含悬浮右栏）：鼠标进入即平稳减速到 0，离开 2.6s 后恢复
  const stageEl = el.closest("#stage") || el.parentElement || el;
  rc.stageEl = stageEl;
  stageEl.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") { rc.hovering = true; rc.kick(); } });
  stageEl.addEventListener("pointerleave", (e) => {
    if (e.pointerType !== "mouse") return;
    rc.hovering = false;
    interacted();
  });

  /* ---------- 触屏手势：手机分页屏 (<960px) 直操全向拖动；大屏触控设备 (≥960px) 保留显式开关防长页冲突 ---------- */
  const coarse = matchMedia("(pointer: coarse)").matches;
  let touchMode = null;
  let touchIdleT = 0;
  let hintEl = null;
  function setTouchMode(m) {
    if (!coarse) return;
    if (m === null) {
      touchMode = null;
      clearTimeout(touchIdleT);
      delete stageEl.dataset.touch;
      canvas.style.touchAction = "none";
      if (hintEl) hintEl.hidden = true;
      return;
    }
    if (touchMode === m) return;
    touchMode = m;
    stageEl.dataset.touch = m;
    canvas.style.touchAction = m === "passive" ? "pan-y" : "none";
    if (hintEl) {
      hintEl.hidden = false;
      if (m === "active") { hintEl.dataset.act = "touch-done"; hintEl.textContent = "完成"; }
      else { delete hintEl.dataset.act; hintEl.textContent = "自由拖动"; }
    }
    document.dispatchEvent(new CustomEvent("jw:touchmode", { bubbles: true, detail: { mode: m } }));
    armTouchIdle();
  }
  function armTouchIdle() {
    clearTimeout(touchIdleT);
    if (coarse && touchMode === "active") touchIdleT = setTimeout(() => setTouchMode("passive"), 8000);
  }
  function syncTouchPolicy() {
    if (!coarse) return;
    if (!isDesktop()) { setTouchMode(null); return; }
    if (!hintEl) {
      hintEl = document.createElement("button");
      hintEl.type = "button";
      hintEl.className = "g-touch-hint float";
      hintEl.addEventListener("click", () => setTouchMode(touchMode === "active" ? "passive" : "active"));
      el.appendChild(hintEl);
    }
    setTouchMode("passive");
  }
  if (coarse) {
    syncTouchPolicy();
    matchMedia("(min-width: 960px)").addEventListener("change", syncTouchPolicy);
    // 观察地球容器本身（非 #stage），滚出视口一半以上自动退回被动
    new IntersectionObserver((en) => {
      if (touchMode === "active" && (en[0]?.intersectionRatio ?? 1) < 0.5) setTouchMode("passive");
    }, { threshold: [0, 0.5] }).observe(el);
  }
  const touchTic = (e) => { if (coarse && e.pointerType === "touch") armTouchIdle(); };
  canvas.addEventListener("pointerdown", touchTic);
  canvas.addEventListener("pointermove", touchTic);
  canvas.addEventListener("pointerup", touchTic);
  addEventListener("scroll", () => { rc.lastScroll = performance.now(); }, { passive: true });
  canvas.addEventListener("wheel", (e) => {
    const now = performance.now();
    if (now - rc.lastScroll < 320) return;  // 页面正在滚动：别抢滚动
    const dy = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1);
    const [z0, z1] = ZOOM[rc.viewMode];
    // 在最小缩放继续往外滚：交还给页面滚动；在最大缩放继续放大同理
    if ((dy > 0 && rc.zoomTarget <= z0 + 1e-3) || (dy < 0 && rc.zoomTarget >= z1 - 1e-3)) return;
    e.preventDefault();
    rc.flight = null;
    rc.zoomTarget = clamp(rc.zoomTarget * Math.exp(-dy * (e.ctrlKey ? 0.012 : 0.0019)), z0, z1);
    tt().hideTip();
    interacted();
    rc.kick();
  }, { passive: false });
  canvas.addEventListener("dblclick", (e) => {
    const p = local(e);
    if (hitAt(p.x, p.y)) return;
    const ll = pr().lngLatAt(p.x, p.y);
    if (ll) flyTo({ lng: ll[0], lat: ll[1], zoom: rc.v.zoom * 1.8 });
  });

  function dampenZoom(dt) {
    if (rc.flight) return;
    if (Math.abs(rc.zoomTarget - rc.v.zoom) > 0.0004) { rc.v.zoom += (rc.zoomTarget - rc.v.zoom) * (1 - Math.exp(-dt / 85)); return true; }
    rc.v.zoom = rc.zoomTarget;
    return false;
  }

  /* ---------- 飞行与视野拟合 ---------- */
  function flyTo(target, { done } = {}) {
    const [z0, z1] = ZOOM[rc.viewMode];
    const to = { lng: wrap(target.lng), lat: clamp(target.lat, -75, 75), zoom: clamp(target.zoom ?? rc.v.zoom, z0, z1) };
    rc.inertia = null;
    const from = { ...rc.v };
    const dist = d3.geoDistance([from.lng, from.lat], [to.lng, to.lat]);
    const dz = Math.abs(Math.log(to.zoom / from.zoom));
    rc.zoomTarget = to.zoom;
    if (reducedMotion() || (dist < 1e-4 && dz < 1e-3)) { Object.assign(rc.v, to); pr().clampView(); rc.invalidate(); done?.(); return; }
    const dur = clamp(640 + (dist / Math.PI) * 1000 + dz * 260, 640, 1800);
    const ip = d3.geoInterpolate([from.lng, from.lat], [to.lng, to.lat]);
    const dip = rc.viewMode === "globe" ? Math.min(0.26, (dist / Math.PI) * 0.5) : 0;
    const l0 = Math.log(from.zoom);
    const l1 = Math.log(to.zoom);
    const dl = wrap(to.lng - from.lng);
    rc.flight = {
      start: performance.now(), dur, done, to,
      step(e) {
        if (rc.viewMode === "globe") { const c = ip(e); rc.v.lng = c[0]; rc.v.lat = c[1]; } else { rc.v.lng = from.lng + dl * e; rc.v.lat = from.lat + (to.lat - from.lat) * e; }
        rc.v.zoom = Math.exp(l0 + (l1 - l0) * e) * (1 - dip * Math.sin(Math.PI * e));
      },
    };
    rc.kick();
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
    if (rc.viewMode === "globe") {
      if (list.length === 1) return { lng: list[0][0], lat: list[0][1], zoom: clamp(Math.max(rc.v.zoom, single), 1, maxZ) };
      let c = d3.geoCentroid({ type: "MultiPoint", coordinates: list });
      if (!c.every(Number.isFinite)) c = list[0];
      const a = Math.max(...list.map((p) => d3.geoDistance(p, c)));
      const half = (Math.min(rc.w - rc.inset, rc.h) / 2) * 0.72;
      const z = a > 1.3 ? 1 : clamp(half / (Math.sin(Math.max(a, 0.04)) * rc.baseR), 1, maxZ);
      return { lng: c[0], lat: clamp(c[1], -60, 66), zoom: z };
    }
    const { c, span } = lonSpan(list.map((p) => p[0]), rc.v.lng);
    const lats = list.map((p) => p[1]);
    const lo = Math.min(...lats);
    const hi = Math.max(...lats);
    const zx = ((rc.w - rc.inset) * 0.74) / (Math.max(span, list.length === 1 ? 40 : 8) * RAD * 0.8707 * rc.baseF);
    const zy = (rc.h * 0.66) / (Math.max(hi - lo, list.length === 1 ? 25 : 5) * RAD * rc.baseF);
    return { lng: c, lat: (lo + hi) / 2, zoom: clamp(Math.min(zx, zy), 1, maxZ + 1) };
  }
  function regionTarget(id) {
    if (id === "global" || !REGION_BOX[id]) return rc.viewMode === "globe" ? { ...REGION_VIEW.global } : { lng: FLAT_LNG, lat: 10, zoom: 1 };
    if (rc.viewMode === "globe") return { ...REGION_VIEW[id] };
    const [W0, S0, E0, N0] = REGION_BOX[id];
    const zx = ((rc.w - rc.inset) * 0.86) / ((E0 - W0) * RAD * 0.8707 * rc.baseF);
    const zy = (rc.h * 0.8) / ((N0 - S0) * RAD * rc.baseF);
    return { lng: (W0 + E0) / 2, lat: (S0 + N0) / 2, zoom: clamp(Math.min(zx, zy), 1, 6) };
  }
  function countryTarget(iso) {
    const i = rc.feats.findIndex((f) => f.properties.iso === iso);
    if (i < 0) return null;
    const f = rc.feats[i];
    const c = d3.geoCentroid(f);
    const [[w0, s0], [e0, n0]] = rc.bboxes[i];
    const span = Math.max(((e0 - w0 + 360) % 360) || 1, n0 - s0, 4);
    if (rc.viewMode === "globe") return { lng: c[0], lat: c[1], zoom: clamp(80 / span, 1.2, 4) };
    return fitTarget([[w0, s0], [e0, n0], c], { maxZ: 5 });
  }

  return { interacted, scheduleAuto, autoWanted, dampenZoom, setHover, setHoverIso, hitAt, hoverAt, clickAt, flyTo, fitTarget, lonSpan, regionTarget, countryTarget, setTouchMode };
}
