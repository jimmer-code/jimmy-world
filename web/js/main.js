// 入口：加载数据，串起地球、抽屉控制器、下方 Bento、快轨与往期；全局点击走声明式路由。
// 入口：加载数据，串起地球、右侧栏 / 手机抽屉、下方 Bento 各区；版次前后翻页与往期弹窗；维护 URL 状态。
import { parseHash, editionSortKey, bjParts, esc, statusMap, isDesktop, dateMD, REGIONS, REGION_ZH, reducedMotion, editionKind, icon, makeGeo, LENS_SPEC, lensOf, topLimitOf, lensTopIds, lensHeadline } from "./util.js";
import { bootEdition, registerSW, trackUmami, yieldToMain } from "./data-cache.js";
import { LIVE_URL } from "./livecal.js";
import { MARKET_LIVE_URL } from "./marketlive.js";
import { initTheme } from "./theme.js";
import { createMap } from "./map.js";
import { createPanels, TABS } from "./panels.js";
import { renderPulse, renderBarometer, marketTab, fitShips, watchShipsFit, ashareCard, calendarCard, hasPmUsCalendar, libraryNav, briefingLayoutMode } from "./barometer.js";
import { fedCard } from "./fedwatch.js"; import { usMacroCard } from "./usmacro.js"; import { coreAssetsCard } from "./core-assets.js";
import { createDrawer } from "./drawer.js";
import { createLiveSync } from "./live-sync.js";
import { createArchive } from "./archive.js";
import { initChangelog } from "./changelog.js";
import { initSponsor } from "./sponsor.js"; import { initPicView } from "./picview.js"; import { initShare } from "./share.js"; import { initXmas } from "./xmas/index.js";
import { createMobileTabs, renderHeadline } from "./mobile-tabs.js";
import { bindRouter } from "./router.js";

const $ = (id) => document.getElementById(id);
const railEl = $("rail"), sheetEl = $("sheet"), sheetBody = $("sheetBody"), scrim = $("scrim");
const readerEl = $("reader"), readerBody = $("readerBody"), readerScrim = $("readerScrim");
const pulseWrap = $("pulseWrap"), pulseEl = $("pulse"), jumpPill = $("jumpPill"), archiveModal = $("archiveModal");
const wideMq = matchMedia("(min-width: 1200px)");
const countriesUrl = () => document.documentElement.dataset.countriesSrc || "data/countries.json";
// 页脚来源：版次带 data.sources_used（本版真实生效的数据层）就照它列，旧版次回退 index.html 的静态清单
const FOOT_SOURCES = $("footSources")?.textContent || "";
const LIMIT_KEY = "jworld.topLimit"; const readLimit = () => { try { return topLimitOf(localStorage.getItem(LIMIT_KEY)); } catch { return 5; } };
const state = {
  // 视角每次打开都回到「世界大事」；前 5 / 前 10 是读者偏好，记在 localStorage
  lens: "world", topLimit: readLimit(), index: [], countries: null, geo: null, ed: null, keepE: false, ctx: null, mode: "news", region: "global", thread: null,
  // 宽阅读抽屉：开的时候把右栏视图暂存，关上原样归还
  view: { kind: "tabs" }, stack: [], tab: "news", sel: null, seq: [], marketHtml: "", reader: { open: false, stash: null, trigger: null },
}; initTheme(document.body); initChangelog({ getEl: $ }); initSponsor({ getEl: $ }); initPicView({ getEl: $ }); initShare({ getEl: $, state });

const map = createMap({ el: $("map"), on: {
  story: (id) => drawer.openStory(id, { seq: state.ctx.topRank.has(id) ? state.ctx.top : null }),
  country: (ids, zh, iso) => drawer.openList({ title: zh, ids: drawer.sortIds(ids), country: iso }),
  hover: (id) => railEl.querySelectorAll("[data-story]").forEach((b) => b.classList.toggle("is-hover", id != null && b.dataset.story === String(id))),
} }); initXmas(); const panels = createPanels({ threadsEl: $("threads"), modalEl: $("threadModal"), catalogEl: $("catalog"), catalogCountEl: $("catN") });
const drawer = createDrawer({
  state, map, panels, els: { railEl, sheetEl, sheetBody, scrim, readerEl, readerBody, readerScrim, archiveModal },
  onThreadClear: (opts) => setThread(null, opts), onModeNews: () => setMode("news"), onStoryStep: (id) => mobileTabs.syncCardToStory(id),
}); drawer.bindResponsiveHandoff(); const { sortIds, linksOf, threadById, threadIds, threadArcs } = drawer;
const liveSync = createLiveSync({
  state, getEl: $,
  onCalendarUpdated: ({ marketChanged = true } = {}) => { if (marketChanged && state.view.kind === "tabs" && state.tab === "market") drawer.renderRail(); syncBriefingLayout(); },
  onMarketUpdated: () => { syncBriefingLayout(); mobileTabs.syncBar(); },
});
const mobileTabs = createMobileTabs({
  state, getEl: $, map, drawer,
  onResetGlobal: resetGlobal, onSyncPulse: syncPulse, onFitStage: fitStage, onPillCheck: pillCheck,
});
const archive = createArchive({
  state, getEl: $, onFail: fail,
  onResetUi: (keepE) => {
    drawer.sheetClose({ silent: true }); drawer.closeReader({ silent: true });
    if (keepE) { liveSync.live.doc = null; liveSync.mkt.doc = null; }  // 往期版次：丢掉快轨，严格隔离
  },
  onRender: (prefetched) => { renderAll(); liveSync.liveSync({ prefetched: prefetched?.calP }); liveSync.mktFetch({ prefetched: prefetched?.mktP }); },
});

const MODES = [["news", "要闻", () => true], ["ships", "航运", (d) => d.chokepoints?.length], ["stocks", "股市", (d) => d.markets?.world?.length]];
function scrollToStage() {
  if (!isDesktop()) { mobileTabs.ensureGlobe(); return; }
  const r = $("stage").getBoundingClientRect();
  if (r.top < -40 || r.top > innerHeight * 0.4) $("stage").scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });
}

function setThread(tid, { keepView = false, scroll = false } = {}) {
  const t = tid ? threadById(tid) : null; state.thread = t ? t.id : null;
  if (t) {
    if (state.mode !== "news") setMode("news"); if (state.region !== "global") setRegion("global", { fly: false });
    const ids = threadIds(t); if (scroll) scrollToStage(); drawer.clearSelection(); map.setCountry(null, { fly: false });
    map.setThread(ids, threadArcs(ids)); if (!keepView) drawer.openList({ title: t.name, note: t.note, ids: sortIds(ids), thread: t.id });
  } else {
    // 直接退出主线时（没有选中单条事件）视角也退出主线，平滑回到全球默认视野；
    // keepView 的内部路径（改看别的事件、返回上一层）仍保持当前构图。
    map.setThread(null, state.sel != null ? linksOf(state.sel) : []); if (!keepView && state.sel == null) map.home();
    if (!keepView && state.view.kind === "list" && state.view.thread) { state.view = state.stack.pop() || { kind: "tabs" }; drawer.renderRail(); }
  }
  renderCap(); mobileTabs.renderCards();
}

/* ---------- 专题 / 视角 / 地区 / 图例 ---------- */
function renderModes() {
  const d = state.ed.data || {}; const list = MODES.filter(([, , ok]) => ok(d));
  const i = Math.max(0, list.findIndex(([id]) => id === state.mode)); const el = $("modes"); el.style.setProperty("--n", list.length);
  el.style.setProperty("--i", i);
  el.innerHTML = `<i class="seg-thumb" aria-hidden="true"></i>${list.map(([id, zh]) =>
    `<button type="button" role="tab" data-mode="${id}" aria-selected="${id === state.mode}">${zh}</button>`).join("")}`;
}
function setMode(m) {
  state.mode = m; map.setMode(m); const el = $("modes"); const btns = [...el.querySelectorAll("[data-mode]")];
  btns.forEach((b, i) => { const on = b.dataset.mode === m; b.setAttribute("aria-selected", String(on)); if (on) el.style.setProperty("--i", i); });
  renderCap(); renderLegend(); mobileTabs.renderCards(); map.refresh();
}
function renderView() {
  const v = map.view(); const el = $("viewSeg"); el.style.setProperty("--i", v === "flat" ? 1 : 0);
  el.querySelectorAll("[data-view]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === v)));
  $("stage").dataset.proj = v; const auto = $("autoBtn"); auto.hidden = v === "flat";
  auto.setAttribute("aria-pressed", String(map.autoOn())); auto.setAttribute("aria-label", map.autoOn() ? "关闭自转" : "打开自转");
  auto.title = map.autoOn() ? "自转：开" : "自转：关";
}
function renderCap() {
  const cap = $("mapCap"); const d = state.ed?.data || {}; let html = "";
  if (state.mode === "news" && state.thread) {
    const t = threadById(state.thread);
    html = `<span class="cap-k">主线</span><b>${esc(t?.name || "")}</b><button type="button" class="cap-x" data-act="thread-off" aria-label="退出主线">${icon("x", 14)}</button>`;
  } else if (state.mode === "ships") {
    const asof = (d.chokepoints || []).map((c) => c.asof).filter(Boolean).sort().pop();
    html = `<b>海上咽喉</b>${asof ? `<span class="cap-sub num">截至 ${dateMD(asof, "zh")}</span>` : ""}`;
  } else if (state.mode === "stocks") {
    const n = d.markets?.world?.length || 0; html = `<b>全球股市</b><span class="cap-sub">各国主要股指最近一个交易日涨跌${n ? ` · ${n} 个市场` : ""}</span>`;
  }
  cap.innerHTML = html; cap.hidden = !html; map.refresh();
}
function renderLegend() {
  const lg = $("mapLegend"); const m = state.mode; let html = "";
  if (m === "news") {
    const steps = [1, 2, 3, 4, 5].map((i) => `<b style="background:var(--g-heat-${i})"></b>`).join("");
    const n = state.topLimit; html = `<span class="grad"><em>新闻少</em><i>${steps}</i><em>多</em></span><span><i class="sw card"></i>${LENS_SPEC[state.lens].zh}前 ${n} · ${n > 5 && isDesktop() ? "前 5 标标题卡" : "编号按重要度"}</span>`;
  } else if (m === "ships") html = `<span><i class="sw lane"></i>主要航线与船流</span>${map.lanesBlocked() ? `<span><i class="sw lane blocked"></i>航线受阻</span>` : ""}<span><i class="sw dia up"></i>通航增加</span><span><i class="sw dia down"></i>通航减少</span>`;
  else if (m === "stocks") {
    const steps = ["down-4", "down-3", "down-2", "down-1", "up-1", "up-2", "up-3", "up-4"].map((k) => `<b style="background:var(--fx-${k})"></b>`).join("");
    html = `<span class="grad"><em>跌</em><i>${steps}</i><em>涨</em></span>`;
  }
  lg.innerHTML = html; lg.hidden = !html;
}
function renderRegions() {
  $("regions").innerHTML = REGIONS.map((r) =>
    `<button type="button" class="rg" data-region="${r.id}" aria-pressed="${r.id === state.region}">${r.zh}</button>`).join("");
}
// 地区联动契约：main.js 是地区状态的所有者。按钮改地区 → 更新状态 → 调 map.setRegion → 派发 jw:regionchange；
// map.js 自己改地区时（home / 缩放复位 / 回到全球）派 source:"map"|"reset"，main 只同步、不回调，避免循环。
function setRegion(id, { fly = true, source = "button" } = {}) {
  // 地区只是视角：股市、海上咽喉等专题下点地区保持当前专题，只飞过去
  // fly:false 也同步地图的地区状态，避免主线等处改了 main 而地图没跟上
  if (!REGION_ZH[id]) id = "global"; const changed = id !== state.region; state.region = id; map.setRegion(id, { fly });
  // 右栏榜单只列本地区（tabs 视图出现筛选条）
  panels.setRegion(id); renderRegions(); drawer.renderRail(); mobileTabs.renderCards();
  if (changed) document.dispatchEvent(new CustomEvent("jw:regionchange", { bubbles: true, detail: { region: id, source } }));
}
// 「全球」按钮、右栏「回到全球」、右下角靶心统一走这里：清选中 / 国家 / 主线，右栏退回全球榜单，地图强制飞回全球默认视角
function resetGlobal() {
  if (state.reader.open) drawer.closeReader({ silent: true }); drawer.clearSelection();
  if (state.thread) setThread(null, { keepView: true }); map.setCountry(null, { fly: false });
  if (state.view.kind !== "tabs") { state.view = { kind: "tabs" }; state.stack = []; }
  drawer.sheetClose({ silent: true }); setRegion("global", { fly: false }); map.home();
}
document.addEventListener("jw:regionchange", (e) => {
  const { region, source } = e.detail || {}; if (!region || !REGION_ZH[region] || region === state.region || source === "button") return;
  setRegion(region, { fly: false, source: source || "map" });
});

// 视角 / 条数联动契约：只重算 ctx.top / topRank，再同步总述、地球编号、右栏、手机卡片与图例；不动镜头和地区
function applyTop() { const old = state.ctx.top; const top = lensTopIds(state.ed, state.lens, state.topLimit);
  Object.assign(state.ctx, { lens: state.lens, topLimit: state.topLimit, top, topRank: new Map(top.map((id, i) => [id, i])) }); if (state.seq === old) state.seq = top;
}
function setTopView({ lens = state.lens, limit = state.topLimit } = {}) {
  state.lens = lensOf(lens); state.topLimit = topLimitOf(limit); try { localStorage.setItem(LIMIT_KEY, String(state.topLimit)); } catch { /* 无痕模式不记 */ }
  if (!state.ctx) return; applyTop(); renderHeadline($("headline"), lensHeadline(state.ed, state.lens)); fitStage(); map.setTop(state.ctx.top, state.lens); map.resize();
  panels.setRank(); if (state.view.kind === "tabs") drawer.renderRail(); mobileTabs.renderCards(); renderLegend();
}
bindRouter({ state, $, map, drawer, panels, mobileTabs, setMode, setRegion, setThread, resetGlobal, renderView, scrollToStage, pulseWrap,
  setLens: (lens) => setTopView({ lens }), setTopLimit: (limit) => setTopView({ limit }) });
railEl.addEventListener("pointerover", (e) => {
  if (!isDesktop()) return; const b = e.target.closest("[data-story]"); map.hover(b ? Number(b.dataset.story) : null);
}); railEl.addEventListener("pointerleave", () => map.hover(null));

// 舞台高度 = 视口剩余高度：量出舞台顶端位置写进 --stage-top，CSS 用它算高度，保证地球整块落在首屏
function fitStage() {
  const top = $("stage").getBoundingClientRect().top + scrollY;
  document.documentElement.style.setProperty("--stage-top", `${Math.round(top)}px`);
}
addEventListener("resize", () => { clearTimeout(fitStage.t); fitStage.t = setTimeout(() => { fitStage(); syncPulse(); }, 80); }); watchShipsFit($("baro"));
wideMq.addEventListener("change", () => { syncBriefingLayout(); fitShips(); });
// 脉搏条无缝横向滚动：按首组实际像素宽克隆足量副本并计算匀速时长（46px/s），避免任何尺寸出现空段或跳帧
const PULSE_SPEED = 46; let lastPulseHtml = "";
function makePulseClone(setEl) {
  const clone = setEl.cloneNode(true); clone.setAttribute("aria-hidden", "true");
  clone.querySelectorAll("button, a").forEach((el) => el.setAttribute("tabindex", "-1")); return clone;
}
function syncPulse() {
  if (pulseWrap.hidden) return; const track = pulseEl.querySelector(".pulse-track"); const first = track?.firstElementChild;
  if (!track || !first) return; const setW = first.getBoundingClientRect().width; const viewW = pulseEl.clientWidth; if (setW <= 1) return;
  const needClones = Math.max(1, Math.ceil(viewW / setW));
  while (track.children.length - 1 < needClones) track.append(makePulseClone(first));
  while (track.children.length - 1 > needClones) track.lastElementChild.remove();
  track.style.setProperty("--pulse-shift", `-${setW.toFixed(2)}px`);
  track.style.setProperty("--pulse-dur", `${Math.max(12, setW / PULSE_SPEED).toFixed(2)}s`);
}
function setPulse(html) {
  if (html === lastPulseHtml && pulseEl.firstElementChild) return; lastPulseHtml = html; pulseWrap.hidden = !html;
  if (!html) { pulseEl.innerHTML = ""; return; }
  pulseEl.innerHTML = `<div class="pulse-viewport"><div class="pulse-track"><div class="pulse-set">${html}</div></div></div>`; syncPulse();
}
pulseEl.addEventListener("focusout", (e) => {
  if (!pulseEl.contains(e.relatedTarget)) {
    const vp = pulseEl.querySelector(".pulse-viewport"); if (vp) vp.scrollLeft = 0;
  }
}); document.fonts?.ready?.then(syncPulse);

function renderJump() {
  if (!jumpPill) return; const on = (id) => !$(id).hidden;
  const mkt = on("sec-briefing") ? "sec-briefing" : on("sec-baro") ? "sec-baro" : null;
  const cal = $("baro-calendar"); const paired = cal?.parentElement === $("briefing") && on("sec-briefing");
  const calJump = cal && (paired || on("sec-upcoming")) ? [paired ? "baro-calendar" : "sec-upcoming", "今晚盯什么", false] : null;
  const items = [
    ["top", `<span class="jp-i">${icon("arrowUp", 14)}</span>回顶`, true],
    ["rail", "要闻", false],
    ...(mkt ? [[mkt, "市场", false]] : []),
    ...(calJump ? [calJump] : []),
    ...(on("sec-library") ? [["sec-library", "资料库", false]] : []),
    ["sec-all", "全部", false],
  ];
  jumpPill.innerHTML = items.map(([id, label, act]) =>
    act ? `<button type="button" data-act="to-top">${label}</button>` : `<button type="button" data-jump="${id}">${label}</button>`).join("");
}
function syncBriefingLayout() {
  const cal = $("baro-calendar"), ash = $("baro-ashare"), briefing = $("briefing"), upcoming = $("upcoming"), secUpcoming = $("sec-upcoming");
  if (!briefing || !upcoming || !secUpcoming) return;
  const mode = briefingLayoutMode({ hasAshare: !!ash, calCount: Number(cal?.dataset.calCount || 0), isWide: wideMq.matches });
  if (mode === "paired" && cal) {
    if (ash && cal.previousElementSibling !== ash) ash.insertAdjacentElement("afterend", cal);
    briefing.dataset.pairedCal = "1"; secUpcoming.hidden = true;
  } else {
    delete briefing.dataset.pairedCal; if (cal && cal.parentElement !== upcoming) upcoming.appendChild(cal);
    secUpcoming.hidden = !cal;
  }
  $("sec-briefing").hidden = !briefing.children.length; renderJump();
}
let pillOn = null;
function pillCheck() {
  const on = isDesktop() && scrollY > innerHeight * 0.9;
  if (on !== pillOn) { pillOn = on; jumpPill.hidden = !on; }
}
addEventListener("scroll", pillCheck, { passive: true });

/* ---------- 渲染整版（首屏优先，首屏以下让出一帧再构建） ---------- */
let renderSeq = 0;
function syncIndexUi() {
  if (!state.ed) return;
  const pub = archive.pubList(); const key = editionSortKey(state.ed.id);
  $("edLabel").textContent = archive.edLabel(state.ed.id); $("edPick").disabled = pub.length < 2;
  $("edPrev").disabled = !pub.some((x) => editionSortKey(x.id) < key); $("edNext").disabled = !pub.some((x) => editionSortKey(x.id) > key);
}
function renderAll() {
  const seq = ++renderSeq, ed = state.ed, stories = (ed.stories || []).filter((s) => s && s.id != null);
  const byId = new Map(stories.map((s) => [s.id, s])), d = ed.data || {}, p = bjParts(ed.generated);
  state.ctx = { stories, byId, top: [], links: ed.links || [], threads: (ed.threads || []).filter((t) => t && t.id), status: statusMap(ed), isLatest: !state.keepE }; applyTop();
  Object.assign(state, { mode: "news", region: "global", thread: null, view: { kind: "tabs" }, stack: [], sel: null, seq: [] });
  if (!TABS.some(([id]) => id === state.tab)) state.tab = "news";

  // 顶栏 + 首屏控件在 map.mount 前一次性落定，避免首屏重复 drawScene 与多次回流
  syncIndexUi(); $("editionBadge").hidden = true;
  $("edTime").innerHTML = p ? `<span class="upd-full"><span class="num">${p.hh}:${p.mm}</span> 更新</span><span class="upd-short num">${p.hh}:${p.mm}</span>` : "";
  renderHeadline($("headline"), lensHeadline(ed, state.lens)); $("mapSkeleton").hidden = true; document.documentElement.classList.add("jw-hydrated");
  if (!state.geo && state.countries) state.geo = makeGeo(state.countries);
  setPulse(renderPulse(ed, state.geo)); renderModes(); renderRegions(); $("mapCap").hidden = true; $("mapCap").innerHTML = ""; renderLegend();
  fitStage(); map.mount(ed, state.countries, { isLatest: !state.keepE, top: state.ctx.top, lens: state.lens }); renderView();

  const hasBrief = !!(d.ashare || d.markets || d.fx || liveSync.marketLiveHtml());
  const hasBaro = !!(d.markets || d.fx || d.chokepoints?.length || d.yields || d.quakes?.length || d.disasters?.length);
  $("sec-briefing").hidden = !hasBrief; $("sec-threads").hidden = !state.ctx.threads.length; $("sec-baro").hidden = !hasBaro; $("sec-all").hidden = !stories.length;
  state.marketHtml = marketTab(liveSync.liveEd(), { hasBriefing: hasBrief, live: liveSync.liveOpt() });
  panels.setContext(state.ctx, { deferBelowFold: true }); drawer.renderRail(); mobileTabs.resetForEdition();
  $("footTime").textContent = p ? `${p.month}月${p.day}日 ${p.hh}:${p.mm} 更新` : "";
  $("footSources").textContent = Array.isArray(d.sources_used) && d.sources_used.length ? `数据来源：${d.sources_used.join("、")}` : FOOT_SOURCES;

  yieldToMain().then(() => {
    if (seq !== renderSeq || state.ed !== ed) return;
    liveSync.mkt.coverKey = JSON.stringify(liveSync.mktCover());
    const led = liveSync.liveEd(), opt = liveSync.liveOpt();
    $("briefing").innerHTML = liveSync.marketLiveHtml() + coreAssetsCard(ed, liveSync.mktDoc(), opt.nowMs) + ashareCard(ed, liveSync.mktCover());
    $("sec-briefing").hidden = !$("briefing").children.length; liveSync.syncNowPill();
    $("briefingTitle").textContent = editionKind(ed) === "pm" ? "今日收盘与盘面" : "今日市场";
    const cal = calendarCard(led, opt); $("upcoming").innerHTML = cal; $("sec-upcoming").hidden = !cal;
    $("upcomingTitle").textContent = hasPmUsCalendar(led) ? "今晚和明天盯什么" : "今日全球与市场日程"; syncBriefingLayout();
    const fed = fedCard(led, opt) + usMacroCard(ed); $("fedSec").innerHTML = fed; $("sec-fed").hidden = !fed;
    panels.renderBelowFold(); const baro = renderBarometer(ed, map.geo() || state.geo);
    $("baro").innerHTML = baro; $("sec-baro").hidden = !baro; fitShips(); renderLibrary(); renderJump(); mobileTabs.syncBar(); syncPulse();
  });
}
function renderLibrary() {
  const has = (id) => { const el = $(id); return !!el && !el.hidden && !el.closest(".sec[hidden]"); };
  const html = libraryNav(state.ed, { threads: state.ctx.threads.length, stories: state.ctx.stories.length, has });
  $("libNav").innerHTML = html; $("sec-library").hidden = !html;
}
function fail(err) {
  console.error(err); $("bootError").hidden = false; $("stage").hidden = true; renderHeadline($("headline"), ""); setPulse("");
}
async function boot() {
  $("bootError").hidden = true; $("stage").hidden = false; const h = parseHash();
  try {
    await bootEdition({
      hash: h, countries: state.countries, countriesUrl: countriesUrl(), sortKey: editionSortKey,
      marketUrl: MARKET_LIVE_URL, calendarUrl: LIVE_URL, loadEdition: archive.loadEdition, isStaleView: () => state.keepE,
      onIndex: (sorted, opts) => { if (!opts?.fromSnap || !state.index.length) { state.index = sorted; syncIndexUi(); } },
      onPaint: ({ countries, ed, keepE, mktSnap, calSnap, prefetched, initial }) => {
        state.countries = countries; if (mktSnap) liveSync.mkt.doc = mktSnap; if (calSnap) liveSync.live.doc = calSnap;
        archive.applyEdition(ed, { keepE, prefetched });
        if (initial && h.s != null && state.ctx.byId.has(h.s)) drawer.openStory(h.s);
      },
    });
  } catch (err) { fail(err); }
}
$("retryBtn").addEventListener("click", boot);
window.addEventListener("hashchange", () => {
  const h = parseHash(); if (!state.ed) return;
  if (h.e && h.e !== state.ed.id) { archive.loadAndApply(h.e); return; }
  if (h.s != null && h.s !== state.sel && state.ctx.byId.has(h.s)) drawer.openStory(h.s);
}); boot(); registerSW(); trackUmami();
