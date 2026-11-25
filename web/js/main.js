// 入口：加载数据，串起地球、右侧栏 / 手机抽屉、下方 Bento 各区；版次前后翻页与往期弹窗；维护 URL 状态。
import {
  getJSON, parseHash, writeHash, editionLabel, editionSortKey, publicEditions, publicRole, publicLabel, bjParts, esc, statusMap, isDesktop,
  dateMD, REGIONS, REGION_ZH, reducedMotion, editionKind, fmtClock, icon, hotIds,
} from "./util.js";
import { initTheme } from "./theme.js";
import { createMap } from "./map.js";
import { renderDetail, renderList } from "./detail.js";
import { createPanels, TABS } from "./panels.js";
import { renderPulse, renderBarometer, renderBriefing, ashareCard, calendarCard, marketTab, FX_KEY } from "./barometer.js";
import { LIVE_URL, TICK_MS, REFRESH_MS, mergeCalendar, pollPlan } from "./livecal.js";
import { MARKET_LIVE_URL, marketPlan, marketLiveCard, cnCover } from "./marketlive.js";

const $ = (id) => document.getElementById(id);
const railEl = $("rail");
const sheetEl = $("sheet");
const sheetBody = $("sheetBody");
const scrim = $("scrim");
const readerEl = $("reader");
const readerBody = $("readerBody");
const readerScrim = $("readerScrim");
const pulseWrap = $("pulseWrap");
const pulseEl = $("pulse");
const jumpPill = $("jumpPill");
const archiveModal = $("archiveModal");

const state = {
  index: [], countries: null, ed: null, keepE: false,
  ctx: null, mode: "news", region: "global", thread: null,
  view: { kind: "tabs" }, stack: [], tab: "news", sel: null, seq: [], marketHtml: "",
  // 宽阅读抽屉：开的时候把右栏视图暂存，关上原样归还
  reader: { open: false, stash: null, trigger: null },
};

initTheme(document.body);

const map = createMap({
  el: $("map"),
  on: {
    story: (id) => openStory(id, { seq: state.ctx.topRank.has(id) ? state.ctx.top : null }),
    country: (ids, zh, iso) => openList({ title: zh, ids: sortIds(ids), country: iso }),
  },
});
const panels = createPanels({ threadsEl: $("threads"), catalogEl: $("catalog"), catalogCountEl: $("catN") });

const MODES = [
  ["news", "要闻", () => true],
  ["ships", "航运", (d) => d.chokepoints?.length],
  ["stocks", "股市", (d) => d.markets?.world?.length],
];

/* ---------- 工具 ---------- */
function sortIds(ids) {
  const { byId, topRank } = state.ctx;
  return [...ids].sort((a, b) => {
    const ra = topRank.has(a) ? topRank.get(a) : 99;
    const rb = topRank.has(b) ? topRank.get(b) : 99;
    return ra - rb || (byId.get(b)?.imp || 0) - (byId.get(a)?.imp || 0);
  });
}
const linksOf = (id) => (state.ed.links || []).filter((l) => l.a === id || l.b === id).map((l) => [id, l.a === id ? l.b : l.a]);
const threadById = (tid) => (state.ed.threads || []).find((t) => t.id === tid);
const threadIds = (t) => (t?.story_ids || []).filter((id) => state.ctx.byId.has(id));
// 主线弧线：主线内部的关联；主线内没有关联时，从最重要的那件连到其余各件
function threadArcs(ids) {
  const set = new Set(ids);
  const arcs = (state.ed.links || []).filter((l) => set.has(l.a) && set.has(l.b)).map((l) => [l.a, l.b]);
  if (arcs.length || ids.length < 2) return arcs;
  const [lead, ...rest] = sortIds(ids);
  return rest.map((id) => [lead, id]);
}
function scrollToStage() {
  const r = $("stage").getBoundingClientRect();
  if (r.top < -40 || r.top > innerHeight * 0.4) {
    $("stage").scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });
  }
}
const smoothTo = (el) => el?.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });

/* ---------- 右侧栏 / 抽屉 ---------- */
function ctxFor(host) { return { ...state.ctx, host }; }

function renderRail() {
  const v = isDesktop() ? state.view : { kind: "tabs" };
  let html;
  if (v.kind === "detail") {
    const s = state.ctx.byId.get(v.id);
    html = renderDetail(s, { ...ctxFor("rail"), pos: seqPos(v.id) });
  } else if (v.kind === "list") html = renderList(v, ctxFor("rail"));
  else html = panels.railTabs(state.tab, state.marketHtml);
  railEl.dataset.pane = v.kind;
  railEl.innerHTML = html;
  railEl.querySelector(".v-body")?.scrollTo?.(0, 0);
  // 跨模块契约：右栏进入详情暂停自转，回到页签恢复（map.js 未实现时安全跳过）
  map.holdAuto?.(isDesktop() && v.kind === "detail");
}

function seqPos(id) {
  const i = state.seq.indexOf(id);
  return i < 0 ? null : { i, n: state.seq.length };
}

function sheetOpen(html) {
  sheetBody.innerHTML = html;
  const was = !sheetEl.hidden;
  sheetEl.hidden = false;
  scrim.hidden = false;
  sheetEl.style.transform = "";
  sheetBody.scrollTop = 0;
  if (!was) { sheetEl.classList.remove("full", "open"); requestAnimationFrame(() => requestAnimationFrame(() => sheetEl.classList.add("open"))); }
  document.body.classList.add("sheet-on");
}
function sheetClose({ silent = false } = {}) {
  if (sheetEl.hidden) return;
  sheetEl.classList.remove("open", "full");
  sheetEl.hidden = true;
  scrim.hidden = true;
  document.body.classList.remove("sheet-on");
  if (!silent) {
    const leaving = state.view;
    state.view = { kind: "tabs" };
    state.stack = [];
    if (leaving.kind === "list" && leaving.country) map.setCountry(null);
    if (leaving.kind === "list" && leaving.thread) setThread(null, { keepView: true });
    clearSelection();
  }
}
sheetEl.querySelector(".sheet-x").addEventListener("click", () => sheetClose());
scrim.addEventListener("click", () => sheetClose());
(function bindSheetDrag() {
  const handle = sheetEl.querySelector(".sheet-handle");
  let drag = null;
  handle.addEventListener("pointerdown", (e) => {
    drag = { y0: e.clientY, dy: 0, t: e.timeStamp };
    handle.setPointerCapture?.(e.pointerId);
    sheetEl.classList.add("dragging");
  });
  handle.addEventListener("pointermove", (e) => {
    if (!drag) return;
    drag.dy = e.clientY - drag.y0;
    sheetEl.style.transform = `translateY(${Math.max(drag.dy, -60)}px)`;
  });
  const end = (e) => {
    if (!drag) return;
    const fast = drag.dy / Math.max(1, e.timeStamp - drag.t) > 0.6;
    sheetEl.classList.remove("dragging");
    sheetEl.style.transform = "";
    if (drag.dy > 110 || (fast && drag.dy > 30)) sheetClose();
    else if (drag.dy < -36) sheetEl.classList.add("full");
    else if (Math.abs(drag.dy) < 4) sheetEl.classList.toggle("full");
    drag = null;
  };
  handle.addEventListener("pointerup", end);
  handle.addEventListener("pointercancel", end);
})();

/* ---------- 宽阅读抽屉（桌面，首屏以下点开详情） ----------
   从右侧滑出 520–600px 玻璃抽屉；打开时暂存右栏视图与栈，关闭原样归还。
   背景用 overflow:hidden 锁滚动（scrollY 不动），关闭后焦点还给触发元素。 */
function renderReader() {
  const v = state.view;
  let html = "";
  if (v.kind === "detail") {
    const s = state.ctx.byId.get(v.id);
    html = renderDetail(s, { ...ctxFor("reader"), pos: seqPos(v.id) });
  } else if (v.kind === "list") html = renderList(v, ctxFor("reader"));
  readerBody.innerHTML = html;
  readerBody.scrollTop = 0;
}

function openReader(id, trigger) {
  const s = state.ctx.byId.get(id);
  if (!s || !isDesktop()) return;
  // 契约：打开时记录 scrollY 与触发元素（body overflow:hidden 不改 scrollY，这里留档供核对与兜底）
  state.reader.stash = { view: state.view, stack: state.stack, sel: state.sel, y: scrollY };
  state.reader.trigger = trigger || document.activeElement;
  state.stack = [];
  state.view = { kind: "detail", id, container: "reader" };
  state.sel = id;
  map.select(id, linksOf(id), { fly: false }); // 标出位置但地球不飞
  state.reader.open = true;
  readerBody.innerHTML = "";
  readerScrim.hidden = false;
  readerEl.hidden = false;
  document.body.dataset.reader = "open";
  renderReader();
  readerEl.dataset.state = "opening";
  requestAnimationFrame(() => { if (state.reader.open) readerEl.dataset.state = "open"; });
  readerEl.querySelector(".reader-x")?.focus({ preventScroll: true });
  writeHash({ e: state.keepE ? state.ed.id : null, s: id });
}

function closeReader({ silent = false } = {}) {
  if (!state.reader.open) return;
  state.reader.open = false;
  readerEl.dataset.state = "closing";
  delete document.body.dataset.reader;
  readerScrim.hidden = true;
  const stash = state.reader.stash;
  state.reader.stash = null;
  const trigger = state.reader.trigger;
  state.reader.trigger = null;
  if (stash) {
    state.view = stash.view;
    state.stack = stash.stack;
    state.sel = stash.sel;
    if (state.sel != null) map.select(state.sel, linksOf(state.sel), { fly: false });
    else map.clearSel();
    renderRail();
  }
  writeHash({ e: state.keepE ? state.ed.id : null, s: stash?.sel ?? null });
  const done = () => { if (!state.reader.open) { readerEl.hidden = true; readerEl.dataset.state = ""; readerBody.innerHTML = ""; } };
  if (silent || reducedMotion()) done(); else setTimeout(done, 420);
  if (!silent) trigger?.focus?.({ preventScroll: true });
}
readerEl.querySelector(".reader-x").addEventListener("click", () => closeReader());
readerScrim.addEventListener("click", () => closeReader());

function clearSelection() {
  if (state.sel == null) return;
  state.sel = null;
  map.clearSel();
  if (state.thread) {
    const t = threadById(state.thread);
    map.setArcs(threadArcs(threadIds(t)));
  }
  writeHash({ e: state.keepE ? state.ed.id : null });
}

/* ---------- 打开事件 / 列表 / 主线 ---------- */
// via：stage＝首屏舞台内（右栏原位切换，地球飞过去）；page＝首屏以下（桌面弹宽抽屉、手机弹底部抽屉，页面不滚动）
function openStory(id, { seq = null, via = "stage", trigger = null } = {}) {
  const s = state.ctx.byId.get(id);
  if (!s) return;
  if (state.mode !== "news") setMode("news");
  if (state.thread && !threadIds(threadById(state.thread)).includes(id)) setThread(null, { keepView: true });
  if (seq && seq.includes(id)) state.seq = seq;
  else if (!state.seq.includes(id)) state.seq = state.ctx.topRank.has(id) ? state.ctx.top : panels.sortedIds();
  if (isDesktop()) {
    if (state.reader.open) {
      // 已在宽抽屉里：压栈、详情原地替换，地球不飞
      state.sel = id;
      map.select(id, linksOf(id), { fly: false });
      if (state.view.kind !== "detail") state.stack.push(state.view);
      state.view = { kind: "detail", id, container: "reader" };
      renderReader();
    } else if (via === "page") {
      openReader(id, trigger); // sel / 栈在 openReader 里处理（先暂存再改）
      return;
    } else {
      state.sel = id;
      map.select(id, linksOf(id));
      if (state.view.kind !== "detail") state.stack.push(state.view);
      state.view = { kind: "detail", id, container: "rail" };
      renderRail();
    }
  } else {
    state.sel = id;
    map.select(id, linksOf(id));
    state.view = { kind: "detail", id, container: "sheet" };
    sheetOpen(renderDetail(s, { ...ctxFor("sheet"), pos: seqPos(id) }));
  }
  writeHash({ e: state.keepE ? state.ed.id : null, s: id });
}

function openList(view) {
  const v = { kind: "list", ...view };
  if (v.country) map.setCountry(v.country);
  if (isDesktop()) {
    if (state.reader.open) {
      v.container = "reader";
      if (state.view.kind === "detail") clearSelection();
      if (state.view.kind !== "list" || state.view.thread !== v.thread) state.stack.push(state.view);
      state.view = v;
      renderReader();
      return;
    }
    v.container = "rail";
    if (state.view.kind === "detail") clearSelection();
    if (state.view.kind === "list" && state.view.country && state.view.country !== v.country) state.view = state.stack.pop() || { kind: "tabs" };
    if (state.view.kind !== "list" || state.view.thread !== v.thread) state.stack.push(state.view);
    state.view = v;
    renderRail();
  } else {
    v.container = "sheet";
    state.view = v;
    clearSelection();
    sheetOpen(renderList(v, ctxFor("sheet")));
  }
}

function back() {
  // 宽抽屉里返回：弹一层；栈空就关抽屉、还回右栏
  if (state.reader.open && !state.stack.length) { closeReader(); return; }
  const leaving = state.view;
  state.view = state.stack.pop() || { kind: "tabs" };
  if (state.reader.open && state.view.kind === "tabs") { closeReader(); return; }
  if (leaving.kind === "detail") clearSelection();
  if (leaving.kind === "list" && leaving.country && !(state.view.kind === "list" && state.view.country)) map.setCountry(null);
  if (leaving.kind === "list" && leaving.thread && state.view.kind !== "detail") setThread(null, { keepView: true });
  if (state.view.kind === "detail") { const id = state.view.id; state.view = state.stack.pop() || { kind: "tabs" }; openStory(id); return; }
  if (state.reader.open) renderReader(); else renderRail();
}

function setThread(tid, { keepView = false, scroll = false } = {}) {
  const t = tid ? threadById(tid) : null;
  state.thread = t ? t.id : null;
  if (t) {
    if (state.mode !== "news") setMode("news");
    if (state.region !== "global") setRegion("global", { fly: false });
    const ids = threadIds(t);
    if (scroll) scrollToStage();
    clearSelection();
    map.setCountry(null, { fly: false });
    map.setThread(ids, threadArcs(ids));
    if (!keepView) openList({ title: t.name, note: t.note, ids: sortIds(ids), thread: t.id });
  } else {
    map.setThread(null, state.sel != null ? linksOf(state.sel) : []);
    // 直接退出主线时（没有选中单条事件）视角也退出主线，平滑回到全球默认视野；
    // keepView 的内部路径（改看别的事件、返回上一层）仍保持当前构图。
    if (!keepView && state.sel == null) map.home();
    if (!keepView && state.view.kind === "list" && state.view.thread) { state.view = state.stack.pop() || { kind: "tabs" }; renderRail(); }
  }
  renderCap();
}

/* ---------- 专题 / 视角 / 地区 / 图例 ---------- */
function renderModes() {
  const d = state.ed.data || {};
  const list = MODES.filter(([, , ok]) => ok(d));
  const i = Math.max(0, list.findIndex(([id]) => id === state.mode));
  const el = $("modes");
  el.style.setProperty("--n", list.length);
  el.style.setProperty("--i", i);
  el.innerHTML = `<i class="seg-thumb" aria-hidden="true"></i>${list.map(([id, zh]) =>
    `<button type="button" role="tab" data-mode="${id}" aria-selected="${id === state.mode}">${zh}</button>`).join("")}`;
}
function setMode(m) {
  state.mode = m;
  map.setMode(m);
  const el = $("modes");
  const btns = [...el.querySelectorAll("[data-mode]")];
  btns.forEach((b, i) => { const on = b.dataset.mode === m; b.setAttribute("aria-selected", String(on)); if (on) el.style.setProperty("--i", i); });
  renderCap();
  renderLegend();
  map.refresh();
}
function renderView() {
  const v = map.view();
  const el = $("viewSeg");
  el.style.setProperty("--i", v === "flat" ? 1 : 0);
  el.querySelectorAll("[data-view]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === v)));
  $("stage").dataset.proj = v;
  const auto = $("autoBtn");
  auto.hidden = v === "flat";
  auto.setAttribute("aria-pressed", String(map.autoOn()));
  auto.setAttribute("aria-label", map.autoOn() ? "关闭自转" : "打开自转");
  auto.title = map.autoOn() ? "自转：开" : "自转：关";
}
function renderCap() {
  const cap = $("mapCap");
  const d = state.ed?.data || {};
  let html = "";
  if (state.mode === "news" && state.thread) {
    const t = threadById(state.thread);
    html = `<span class="cap-k">主线</span><b>${esc(t?.name || "")}</b><button type="button" class="cap-x" data-act="thread-off" aria-label="退出主线">${icon("x", 14)}</button>`;
  } else if (state.mode === "ships") {
    const asof = (d.chokepoints || []).map((c) => c.asof).filter(Boolean).sort().pop();
    html = `<b>海上咽喉</b>${asof ? `<span class="cap-sub num">截至 ${dateMD(asof, "zh")}</span>` : ""}`;
  } else if (state.mode === "stocks") {
    const n = d.markets?.world?.length || 0;
    html = `<b>全球股市</b><span class="cap-sub">各国主要股指最近一个交易日涨跌${n ? ` · ${n} 个市场` : ""}</span>`;
  }
  cap.innerHTML = html;
  cap.hidden = !html;
  map.refresh();
}
function renderLegend() {
  const lg = $("mapLegend");
  const m = state.mode;
  let html = "";
  if (m === "news") {
    const steps = [1, 2, 3, 4, 5].map((i) => `<b style="background:var(--g-heat-${i})"></b>`).join("");
    html = `<span class="grad"><em>新闻少</em><i>${steps}</i><em>多</em></span><span><i class="sw card"></i>今日五件大事</span>`;
  } else if (m === "ships") html = `<span><i class="sw lane"></i>主要航线与船流</span>${map.lanesBlocked() ? `<span><i class="sw lane blocked"></i>航线受阻</span>` : ""}<span><i class="sw dia danger"></i>通航锐减</span><span><i class="sw dia warn"></i>通航偏少</span><span><i class="sw dia ok"></i>基本正常·回升</span>`;
  else if (m === "stocks") {
    const steps = ["down-4", "down-3", "down-2", "down-1", "up-1", "up-2", "up-3", "up-4"].map((k) => `<b style="background:var(--fx-${k})"></b>`).join("");
    html = `<span class="grad"><em>跌</em><i>${steps}</i><em>涨</em></span>`;

  }
  lg.innerHTML = html;
  lg.hidden = !html;
}
function renderRegions() {
  $("regions").innerHTML = REGIONS.map((r) =>
    `<button type="button" class="rg" data-region="${r.id}" aria-pressed="${r.id === state.region}">${r.zh}</button>`).join("");
}
// 地区联动契约：main.js 是地区状态的所有者。按钮改地区 → 更新状态 → 调 map.setRegion → 派发 jw:regionchange；
// map.js 自己改地区时（home / 缩放复位 / 回到全球）派 source:"map"|"reset"，main 只同步、不回调，避免循环。
function setRegion(id, { fly = true, source = "button" } = {}) {
  if (!REGION_ZH[id]) id = "global";
  const changed = id !== state.region;
  state.region = id;
  // 地区只是视角：股市、海上咽喉等专题下点地区保持当前专题，只飞过去
  map.setRegion(id, { fly }); // fly:false 也同步地图的地区状态，避免主线等处改了 main 而地图没跟上
  panels.setRegion(id);
  renderRegions();
  renderRail(); // 右栏榜单只列本地区（tabs 视图出现筛选条）
  if (changed) document.dispatchEvent(new CustomEvent("jw:regionchange", { bubbles: true, detail: { region: id, source } }));
}
// 「全球」按钮、右栏「回到全球」、右下角靶心统一走这里：清选中 / 国家 / 主线，右栏退回全球榜单，地图强制飞回全球默认视角
function resetGlobal() {
  if (state.reader.open) closeReader({ silent: true });
  clearSelection();
  if (state.thread) setThread(null, { keepView: true });
  map.setCountry(null, { fly: false });
  if (state.view.kind !== "tabs") { state.view = { kind: "tabs" }; state.stack = []; }
  sheetClose({ silent: true });
  setRegion("global", { fly: false });
  map.home();
}
document.addEventListener("jw:regionchange", (e) => {
  const { region, source } = e.detail || {};
  if (!region || !REGION_ZH[region] || region === state.region || source === "button") return;
  setRegion(region, { fly: false, source: source || "map" });
});

/* ---------- 全局点击 ---------- */
document.addEventListener("click", (e) => {
  const t = e.target;
  if (t.closest(".globe-cv")) return;
  const act = t.closest("[data-act]");
  if (act) {
    const a = act.dataset.act;
    if (a === "touch-done") return; // 地图触屏「完成」由 map.js 自己的监听处理，全局委托忽略
    if (a === "back") back();
    else if (a === "prev" || a === "next") {
      const p = seqPos(state.sel);
      if (p) openStory(state.seq[p.i + (a === "next" ? 1 : -1)]);
    } else if (a === "spread" && state.view.zoom) map.flyTo(state.view.zoom[0], state.view.zoom[1], 2.6);
    else if (a === "thread-off") setThread(null);
    else if (a === "expand") { if (state.view.kind === "detail") openReader(state.view.id, act); }
    else if (a === "reader-close") closeReader();
    else if (a === "to-top") window.scrollTo({ top: 0, behavior: reducedMotion() ? "auto" : "smooth" });
    return;
  }
  const tab = t.closest("[data-tab]");
  if (tab) { state.tab = tab.dataset.tab; renderRail(); return; }
  const rk = t.closest("[data-rank]");
  if (rk) { panels.setRank(rk.dataset.rank); renderRail(); return; }
  const st = t.closest("[data-story]");
  if (st) {
    const id = Number(st.dataset.story);
    // 首屏以下点开（判定：触发元素不在 #stage 内）→ 宽抽屉 / 手机抽屉，页面不滚动
    const via = st.closest("#stage") ? "stage" : "page";
    let seq = null;
    const tc = st.closest(".tcards");
    if (tc) seq = [...new Set([...tc.querySelectorAll("[data-story]")].map((b) => Number(b.dataset.story)))];   // 跟随当前显示的榜单（含地区筛选）
    else if (st.closest("#catalog")) seq = panels.catalogIds();
    else if (st.closest(".th-chips")) seq = sortIds(threadIds(threadById(st.closest(".thread")?.querySelector("[data-thread]")?.dataset.thread)));
    else if (state.view.kind === "list" && st.closest(".rows")) seq = state.view.ids;
    openStory(id, { seq, via, trigger: st });
    return;
  }
  const th = t.closest("[data-thread]");
  if (th) { setThread(th.dataset.thread, { scroll: !!th.closest(".sec") }); return; }
  const mode = t.closest("[data-mode]");
  if (mode) { setMode(mode.dataset.mode); if (state.region !== "global") setRegion("global"); return; }
  const vw = t.closest("button[data-view]");
  if (vw) { map.setView(vw.dataset.view); renderView(); return; }
  if (t.closest("#autoBtn")) { map.setAuto(!map.autoOn()); renderView(); return; }
  const rg = t.closest("[data-region]");
  if (rg) { if (rg.dataset.region === "global") resetGlobal(); else setRegion(rg.dataset.region); return; }
  const zm = t.closest("[data-zoom]");
  if (zm) { const z = zm.dataset.zoom; if (z === "reset") resetGlobal(); else map.zoomBy(z === "in" ? 1.6 : 1 / 1.6); return; }
  const jump = t.closest("[data-jump]");
  if (jump) { sheetClose({ silent: true }); smoothTo($(jump.dataset.jump)); return; }
  const cp = t.closest("[data-cp]");
  if (cp) { setMode("ships"); scrollToStage(); map.focusChoke(cp.dataset.cp); return; }
  const qk = t.closest("[data-qk]");
  if (qk) { setMode("news"); scrollToStage(); map.focusQuake(state.ed.data.quakes[Number(qk.dataset.qk)]); return; }
  const dz = t.closest("[data-dz]");
  if (dz) { setMode("news"); scrollToStage(); map.focusQuake(state.ed.data.disasters[Number(dz.dataset.dz)]); return; }
  const fx = t.closest("[data-fx]");
  if (fx) {
    try { localStorage.setItem(FX_KEY, fx.dataset.fx === "usd" ? "usd" : "cny"); } catch { /* 忽略 */ }
    // 只重渲染汇率卡，保住其它卡的展开状态
    const tmp = document.createElement("div");
    tmp.innerHTML = renderBarometer(state.ed, map.geo());
    const next = tmp.querySelector("#baro-fx"), cur = $("baro-fx");
    if (next && cur) cur.replaceWith(next);
    return;
  }
  const pt = t.closest("#pulseToggle");
  if (pt) {
    const paused = pulseWrap.classList.toggle("is-paused");
    const label = paused ? "继续行情滚动" : "暂停行情滚动";
    pt.setAttribute("aria-label", label);
    pt.title = label;
    return;
  }
  const ex = t.closest("[data-expand]");
  if (ex) {
    const card = ex.closest(".tile");
    const open = card.classList.toggle("open");
    ex.dataset.label ??= ex.textContent;
    ex.textContent = open ? "收起" : ex.dataset.label;
  }
});

railEl.addEventListener("pointerover", (e) => {
  if (!isDesktop()) return;
  const b = e.target.closest("[data-story]");
  map.hover(b ? Number(b.dataset.story) : null);
});
railEl.addEventListener("pointerleave", () => map.hover(null));

document.addEventListener("keydown", (e) => {
  if (archiveModal.open || e.target.closest?.("input, select, textarea")) return;
  if (e.key === "Escape") {
    if (state.reader.open) back();
    else if (!sheetEl.hidden) sheetClose();
    else if (state.view.kind !== "tabs") back();
    else if (state.thread) setThread(null);
    map.hideTip();
  } else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && state.sel != null) {
    const p = seqPos(state.sel);
    const j = p ? p.i + (e.key === "ArrowRight" ? 1 : -1) : -1;
    if (p && j >= 0 && j < p.n) openStory(state.seq[j]);
  }
});

let wasDesk = isDesktop();
matchMedia("(min-width: 960px)").addEventListener("change", () => {
  const nowDesk = isDesktop();
  if (nowDesk === wasDesk || !state.ed) return;
  wasDesk = nowDesk;
  if (state.reader.open && !nowDesk) {
    // 桌面缩成窄屏：宽抽屉换算成底部抽屉
    const v = state.view;
    closeReader({ silent: true });
    if (v.kind === "detail") {
      const s = state.ctx.byId.get(v.id);
      state.view = v;
      sheetOpen(renderDetail(s, { ...ctxFor("sheet"), pos: seqPos(s.id) }));
    } else if (v.kind === "list") { state.view = v; sheetOpen(renderList(v, ctxFor("sheet"))); }
    renderRail();
    return;
  }
  sheetClose({ silent: true });
  if (state.view.kind === "detail" && nowDesk) state.stack = [{ kind: "tabs" }];
  if (!nowDesk && state.view.kind === "detail") {
    const s = state.ctx.byId.get(state.view.id);
    sheetOpen(renderDetail(s, { ...ctxFor("sheet"), pos: seqPos(s.id) }));
  } else if (!nowDesk && state.view.kind === "list") sheetOpen(renderList(state.view, ctxFor("sheet")));
  renderRail();
});

// 窄屏顶栏放不下「11月24日 15:00 收盘」，换成紧凑的「11/24 收盘」
const narrow = matchMedia("(max-width: 420px)");
// 观众只看每天早报 / 晚报两期（加最新一版）：翻页、往期弹层都走这份列表
const pubList = () => publicEditions(state.index.length ? state.index : state.ed ? [{ id: state.ed.id }] : []);
const latestId = () => state.index[0]?.id ?? state.ed?.id;
const edLabel = (id) => publicLabel(id, latestId(), { compact: narrow.matches });
narrow.addEventListener("change", () => { if (state.ed) $("edLabel").textContent = edLabel(state.ed.id); });

// 舞台高度 = 视口剩余高度：量出舞台顶端位置写进 --stage-top，CSS 用它算高度，保证地球整块落在首屏
function fitStage() {
  const top = $("stage").getBoundingClientRect().top + scrollY;
  document.documentElement.style.setProperty("--stage-top", `${Math.round(top)}px`);
}
addEventListener("resize", () => { clearTimeout(fitStage.t); fitStage.t = setTimeout(() => { fitStage(); syncPulse(); }, 80); });

// 脉搏条无缝横向滚动：按首组实际像素宽克隆足量副本并计算匀速时长（46px/s），避免任何尺寸出现空段或跳帧
const PULSE_SPEED = 46;
let lastPulseHtml = "";
function makePulseClone(setEl) {
  const clone = setEl.cloneNode(true);
  clone.setAttribute("aria-hidden", "true");
  clone.querySelectorAll("button, a").forEach((el) => el.setAttribute("tabindex", "-1"));
  return clone;
}
function syncPulse() {
  if (pulseWrap.hidden) return;
  const track = pulseEl.querySelector(".pulse-track");
  const first = track?.firstElementChild;
  if (!track || !first) return;
  const setW = first.getBoundingClientRect().width;
  const viewW = pulseEl.clientWidth;
  if (setW <= 1) return;
  const needClones = Math.max(1, Math.ceil(viewW / setW));
  while (track.children.length - 1 < needClones) track.append(makePulseClone(first));
  while (track.children.length - 1 > needClones) track.lastElementChild.remove();
  track.style.setProperty("--pulse-shift", `-${setW.toFixed(2)}px`);
  track.style.setProperty("--pulse-dur", `${Math.max(12, setW / PULSE_SPEED).toFixed(2)}s`);
}
function setPulse(html) {
  if (html === lastPulseHtml && pulseEl.firstElementChild) return;
  lastPulseHtml = html;
  pulseWrap.hidden = !html;
  if (!html) { pulseEl.innerHTML = ""; return; }
  pulseEl.innerHTML = `<div class="pulse-viewport"><div class="pulse-track"><div class="pulse-set">${html}</div></div></div>`;
  syncPulse();
}
pulseEl.addEventListener("focusout", (e) => {
  if (!pulseEl.contains(e.relatedTarget)) {
    const vp = pulseEl.querySelector(".pulse-viewport");
    if (vp) vp.scrollLeft = 0;
  }
});
document.fonts?.ready?.then(syncPulse);

// 区块快跳药丸：滚过一屏后浮出，回顶 / 要闻 / 市场 / 数据 / 全部
function renderJump() {
  if (!jumpPill) return;
  const items = [
    ["top", `<span class="jp-i">${icon("arrowUp", 14)}</span>回顶`, true],
    ["rail", "要闻", false],
    [$("sec-briefing").hidden ? "sec-baro" : "sec-briefing", "市场", false],
    [$("sec-briefing").hidden || $("sec-baro").hidden ? "sec-all" : "sec-baro", "数据", false],
    ["sec-all", "全部", false],
  ];
  jumpPill.innerHTML = items.map(([id, label, act]) =>
    act ? `<button type="button" data-act="to-top">${label}</button>` : `<button type="button" data-jump="${id}">${label}</button>`).join("");
}
let pillOn = null;
function pillCheck() {
  const on = scrollY > innerHeight * 0.9;
  if (on !== pillOn) { pillOn = on; jumpPill.hidden = !on; }
}
addEventListener("scroll", pillCheck, { passive: true });

/* ---------- 渲染整版 ---------- */
function renderAll() {
  const ed = state.ed;
  const stories = (ed.stories || []).filter((s) => s && s.id != null);
  const byId = new Map(stories.map((s) => [s.id, s]));
  const top = (ed.top || []).filter((id) => byId.has(id)).slice(0, 5);
  state.ctx = {
    stories, byId, top, topRank: new Map(top.map((id, i) => [id, i])), hot: hotIds(ed),
    links: ed.links || [], threads: (ed.threads || []).filter((t) => t && t.id), status: statusMap(ed),
  };
  Object.assign(state, { mode: "news", region: "global", thread: null, view: { kind: "tabs" }, stack: [], sel: null, seq: [] });
  if (!TABS.some(([id]) => id === state.tab)) state.tab = "news";

  const pub = pubList();
  $("edLabel").textContent = edLabel(ed.id);
  $("edPick").disabled = pub.length < 2;
  // 版次名已在中间的版次按钮里（早报 / 晚报 / 最新），品牌旁的时段徽章不再重复显示
  $("editionBadge").hidden = true;
  // 旧链接打开的非早晚版次不在列表里：按时间先后找左右邻居
  const key = editionSortKey(ed.id);
  $("edPrev").disabled = !pub.some((x) => editionSortKey(x.id) < key);
  $("edNext").disabled = !pub.some((x) => editionSortKey(x.id) > key);
  const p = bjParts(ed.generated);
  // 顶栏右侧更新时间：桌面完整「15:00 更新」，手机上 .upd-short 只留「15:00」（样式里切换）
  $("edTime").innerHTML = p ? `<span class="upd-full"><span class="num">${p.hh}:${p.mm}</span> 更新</span><span class="upd-short num">${p.hh}:${p.mm}</span>` : "";

  $("headline").textContent = ed.headline || "";
  $("mapSkeleton").hidden = true;
  setPulse(renderPulse(ed, null));
  fitStage();
  map.mount(ed, state.countries);
  const geo = map.geo();
  setPulse(renderPulse(ed, geo));
  renderModes();
  renderRegions();
  setMode("news");
  renderView();

  // 市场焦点：首屏正下方的双栏大卡（早报晚报都放这里，标题随早晚报变化）；日程在最新版次叠加快轨
  const opt = liveOpt();
  const calView = liveEd();
  mkt.coverKey = JSON.stringify(mktCover());
  const briefing = renderBriefing(calView, opt, mktCover());
  $("briefing").innerHTML = (isLatest() ? marketLiveCard(mkt.doc, Date.now()) : "") + briefing;
  $("sec-briefing").hidden = !$("briefing").children.length;
  $("briefingTitle").textContent = editionKind(ed) === "pm" ? "收盘与今晚" : "今日市场";
  state.marketHtml = marketTab(calView, { hasBriefing: !!briefing, live: opt });

  panels.setContext(state.ctx);
  renderRail();
  const baro = renderBarometer(ed, geo);
  $("baro").innerHTML = baro;
  $("sec-baro").hidden = !baro;

  renderJump();
  requestAnimationFrame(syncPulse);
  $("footTime").textContent = p ? `${p.month}月${p.day}日 ${p.hh}:${p.mm} 更新` : "";
}

/* ---------- 日程快轨（data/calendar-live.json，只叠加到最新版次） ---------- */
const live = { doc: null, timer: 0, lastFetch: 0, busy: false };
const isLatest = () => !!state.ed && !state.keepE;
const liveOpt = () => ({ latest: isLatest(), nowMs: Date.now() });
// 往期版次 mergeCalendar 原样返回，严格不读快轨
function liveEd() {
  const ed = state.ed;
  const cal = ed?.data?.calendar;
  const merged = mergeCalendar(cal, live.doc, liveOpt());
  return merged === cal ? ed : { ...ed, data: { ...ed.data, calendar: merged } };
}
// 局部重渲染：只换日程卡和右栏「市场」页，不动地球和其它卡
function renderCalendar() {
  if (!state.ed) return;
  const ed = liveEd();
  const opt = liveOpt();
  const card = $("baro-calendar");
  const html = calendarCard(ed, { ...opt, earnOpen: !!card?.querySelector(".cal-more")?.open });
  if (card && html) card.outerHTML = html;
  const market = marketTab(ed, { hasBriefing: !$("sec-briefing").hidden, live: opt });
  if (market !== state.marketHtml) {
    state.marketHtml = market;
    if (state.view.kind === "tabs" && state.tab === "market") renderRail();
  }
}
async function fetchLive() {
  if (live.busy || !isLatest()) return;
  live.busy = true;
  const edId = state.ed.id;
  try {
    const doc = await getJSON(LIVE_URL);
    if (state.ed?.id === edId && isLatest()) live.doc = doc;
  } catch { /* 快轨缺失或失败：静默退回版次数据 */ }
  live.lastFetch = Date.now();
  live.busy = false;
  if (isLatest()) renderCalendar();
}
// 60 秒一拍：有待公布或 5 分钟内到点的条目就拉快轨；1 小时内有条目就本地刷新倒计时；否则 10 分钟兜底拉一次
function liveTick() {
  if (!isLatest() || document.hidden) return;
  const plan = pollPlan(liveEd().data?.calendar, liveOpt());
  if (plan.fetch || Date.now() - live.lastFetch >= REFRESH_MS) fetchLive();
  else if (plan.tick) renderCalendar();
}
function liveSync() {
  clearInterval(live.timer);
  live.timer = 0;
  if (!isLatest()) { live.doc = null; return; }
  if (!state.ed?.data?.calendar) return;
  live.timer = setInterval(liveTick, TICK_MS);
  if (!document.hidden) fetchLive();
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && live.timer) fetchLive(); // 切回页面立即拉一次
  if (!document.hidden && isLatest()) mktFetch();
});

/* ---------- 实时大盘（data/market-live.json，只叠加到最新版次） ---------- */
const mkt = { doc: null, timer: 0, busy: false, coverKey: "null" };
// 实时卡与版次 A 股数据是同一交易日时，A 股复盘卡去掉重复的指数 / 成交额 / 国家队
const mktCover = () => (isLatest() ? cnCover(mkt.doc, Date.now(), state.ed?.data?.ashare?.trade_date) : null);
// 局部重渲染：只换 #mkt-live，不动其它卡；卡出现 / 消失时连带「今日市场」整段显隐
function renderMarketLive() {
  const html = isLatest() ? marketLiveCard(mkt.doc, Date.now()) : "";
  const card = $("mkt-live");
  if (card) { if (html) card.outerHTML = html; else card.remove(); }
  else if (html) $("briefing").insertAdjacentHTML("afterbegin", html);
  const cover = mktCover();
  const key = JSON.stringify(cover);
  const ash = $("baro-ashare");
  if (key !== mkt.coverKey && ash) { mkt.coverKey = key; ash.outerHTML = ashareCard(state.ed, cover); }
  $("sec-briefing").hidden = !$("briefing").children.length;
}
async function mktFetch() {
  clearTimeout(mkt.timer);
  if (!isLatest()) { mkt.doc = null; renderMarketLive(); return; }
  if (!document.hidden && !mkt.busy) {
    mkt.busy = true;
    try { mkt.doc = await getJSON(MARKET_LIVE_URL); } catch { /* 实时缺失：静默不出卡 */ }
    mkt.busy = false;
    renderMarketLive();
  }
  mkt.timer = setTimeout(mktFetch, marketPlan(mkt.doc, Date.now()).wait);
}

/* ---------- 版次翻页与往期 ---------- */
const WEEK = "日一二三四五六";
const bjToday = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai" }).format(new Date());

function renderArchive() {
  // 弹层说明写在 index.html 的静态文案里，按现行 7 档排期就地纠正
  const entries = pubList();
  if (state.ed?.id && !entries.some((x) => x.id === state.ed.id)) {
    entries.push({ id: state.ed.id, generated: state.ed.generated, headline: state.ed.headline, stories: state.ed.stats?.stories ?? state.ed.stories?.length });
  }
  const days = new Map();
  for (const x of entries.sort((a, b) => editionSortKey(b.id) - editionSortKey(a.id) || String(b.id).localeCompare(String(a.id)))) {
    const day = String(x.id).slice(0, 10);
    if (!days.has(day)) days.set(day, []);
    days.get(day).push(x);
  }
  const today = bjToday();
  $("archiveList").innerHTML = days.size ? [...days].map(([day, rows]) => {
    const [y, m, d] = day.split("-").map(Number);
    const wd = Number.isFinite(y) ? `周${WEEK[new Date(Date.UTC(y, m - 1, d)).getUTCDay()]}` : "";
    return `<section class="ar-day"><h3><span>${dateMD(day, "zh") || esc(day)}</span>${wd ? `<em>${wd}</em>` : ""}${day === today ? `<em class="ar-today">今天</em>` : ""}</h3>
      <div class="ar-row">${rows.map((x) => {
        const role = publicRole(x.id, latestId());
        const kind = role.kind || editionKind(x);
        const isCur = x.id === state.ed?.id;
        const isNew = x.id === latestId();
        const n = Number(x.stories);
        return `<button type="button" class="ar-item k-${kind}${isCur ? " is-cur" : ""}" data-archive-id="${esc(x.id)}"${isCur ? ` aria-current="true"` : ""}>
          <span class="ar-top"><span class="ed-kind" data-kind="${kind}">${esc(role.zh)}</span>${isNew && role.zh !== "最新" ? `<span class="ar-cur">最新</span>` : ""}${x.generated ? `<span class="num">${fmtClock(x.generated)} 更新</span>` : ""}${Number.isFinite(n) && n > 0 ? `<span class="num">${n} 件</span>` : ""}${isCur ? `<span class="ar-cur">正在看</span>` : ""}</span>
          <span class="ar-hl">${esc(x.headline || editionLabel(x.id))}</span>
        </button>`;
      }).join("")}</div></section>`;
  }).join("") : `<p class="empty">暂无往期版次。</p>`;
}

function openArchive() {
  renderArchive();
  if (!archiveModal.open) archiveModal.showModal();
  document.body.classList.add("modal-on");
  archiveModal.querySelector(".is-cur")?.scrollIntoView({ block: "nearest" });
}
function closeArchive() {
  if (archiveModal.open) archiveModal.close();
}
archiveModal.addEventListener("close", () => document.body.classList.remove("modal-on"));

// step = 1 往更早，-1 往更新；只在早晚两期（+最新）之间翻
function switchEditionBy(step) {
  const key = editionSortKey(state.ed?.id);
  const pub = pubList();
  const next = step > 0 ? pub.find((x) => editionSortKey(x.id) < key) : [...pub].reverse().find((x) => editionSortKey(x.id) > key);
  if (next) loadAndApply(next.id);
}
// 切到某一版：最新版不写 #e=，往期写 #e=<id> 方便分享
async function loadAndApply(id) {
  const latestId = state.index[0]?.id;
  try {
    const ed = await loadEdition(id, latestId);
    const keepE = ed.id !== latestId;
    applyEdition(ed, { keepE });
    writeHash({ e: keepE ? ed.id : null });
    closeArchive();
  } catch (err) { fail(err); }
}

/* ---------- 载入 ---------- */
async function loadEdition(id, latestId) {
  if (!id || (latestId && id === latestId)) return getJSON("data/latest.json");
  try { return await getJSON(`data/editions/${encodeURIComponent(id)}.json`); }
  catch (err) { if (latestId) return getJSON("data/latest.json"); throw err; }
}

function applyEdition(ed, { keepE = false } = {}) {
  state.ed = ed;
  state.keepE = keepE;
  sheetClose({ silent: true });
  closeReader({ silent: true });
  if (keepE) live.doc = null; // 往期版次：丢掉快轨，严格隔离
  if (keepE) mkt.doc = null;
  renderAll();
  liveSync();
  mktFetch();
}

function fail(err) {
  console.error(err);
  $("bootError").hidden = false;
  $("stage").hidden = true;
  $("headline").textContent = "";
  setPulse("");
}

async function boot() {
  $("bootError").hidden = true;
  $("stage").hidden = false;
  const h = parseHash();
  try {
    const [index, countries] = await Promise.all([
      getJSON("data/index.json").catch(() => []),
      state.countries ? Promise.resolve(state.countries) : getJSON("data/countries.json"),
    ]);
    state.index = (Array.isArray(index) ? index : []).slice()
      .sort((a, b) => editionSortKey(b?.id) - editionSortKey(a?.id) || String(b?.id).localeCompare(String(a?.id)));
    state.countries = countries;
    const latestId = state.index[0]?.id;
    const ed = await loadEdition(h.e, latestId);
    applyEdition(ed, { keepE: !!h.e && ed.id === h.e && ed.id !== latestId });
    if (h.s != null && state.ctx.byId.has(h.s)) openStory(h.s);
  } catch (err) { fail(err); }
}

document.addEventListener("click", (e) => {
  const t = e.target;
  const nav = t.closest("[data-ed-nav]");
  if (nav) { switchEditionBy(nav.dataset.edNav === "prev" ? 1 : -1); return; }
  if (t.closest("#edPick")) { openArchive(); return; }
  // 点遮罩（dialog 自身，内容区之外）或关闭键收起
  if (t === archiveModal || t.closest("#archiveClose")) { closeArchive(); return; }
  const item = t.closest("[data-archive-id]");
  if (item) {
    if (item.dataset.archiveId === state.ed?.id) closeArchive();
    else loadAndApply(item.dataset.archiveId);
  }
});
$("retryBtn").addEventListener("click", boot);
window.addEventListener("hashchange", () => {
  const h = parseHash();
  if (!state.ed) return;
  if (h.e && h.e !== state.ed.id) { loadAndApply(h.e); return; }
  if (h.s != null && h.s !== state.sel && state.ctx.byId.has(h.s)) openStory(h.s);
});

boot();

// Umami 手动埋点（script 标签 data-auto-track="false"）：一次真实加载只记一个 pageview，站内 hash 导航不计数
(function trackUmami() {
  let n = 0;
  const tryTrack = () => {
    if (window.umami?.track) window.umami.track();
    else if (++n < 20) setTimeout(tryTrack, 500);
  };
  tryTrack();
})();
