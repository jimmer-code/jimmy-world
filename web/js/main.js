// 入口：加载数据，串起地图、右侧栏 / 手机抽屉、下方各区，维护 URL 状态。
import {
  getJSON, parseHash, writeHash, editionLabel, bjParts, esc, statusMap, isDesktop, dateMD, REGIONS, reducedMotion,
} from "./util.js";
import { initTheme } from "./theme.js";
import { createMap } from "./map.js";
import { renderDetail, renderList } from "./detail.js";
import { createPanels } from "./panels.js";
import { renderPulse, renderBarometer, yieldMini } from "./barometer.js";

const $ = (id) => document.getElementById(id);
const railEl = $("rail");
const sheetEl = $("sheet");
const sheetBody = $("sheetBody");
const scrim = $("scrim");

const state = {
  index: [], countries: null, ed: null, keepE: false,
  ctx: null, mode: "news", region: "global", thread: null,
  view: { kind: "tabs" }, stack: [], tab: "top", sel: null, seq: [],
};

initTheme($("themeSw"));

const map = createMap({
  el: $("map"),
  on: {
    story: (id) => openStory(id, { seq: state.ctx.topRank.has(id) ? state.ctx.top : null }),
    cluster: (ids, title, ll) => openList({ title, ids: sortIds(ids), zoom: ll }),
    country: (ids, zh, ll) => openList({ title: zh, ids: sortIds(ids), zoom: ll }),
  },
});
const panels = createPanels({ threadsEl: $("threads"), catalogEl: $("catalog"), catalogCountEl: $("catN") });

const MODES = [
  ["news", "要闻", () => true],
  ["ships", "航运", (d) => d.chokepoints?.length],
  ["fx", "金融", (d) => (d.fx && Object.keys(d.fx.change || {}).length) || (d.yields && Object.keys(d.yields).length)],
  ["disaster", "灾害", (d) => d.quakes?.length || d.disasters?.length],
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
function threadArcs(ids) {
  const set = new Set(ids);
  return (state.ed.links || []).filter((l) => set.has(l.a) && set.has(l.b)).map((l) => [l.a, l.b]);
}
function scrollToStage() {
  const r = $("stage").getBoundingClientRect();
  if (r.top < -40 || r.top > innerHeight * 0.4) {
    $("stage").scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });
  }
}

/* ---------- 右侧栏 / 抽屉 ---------- */
function ctxFor(host) { return { ...state.ctx, host }; }

function renderRail() {
  const v = isDesktop() ? state.view : { kind: "tabs" };
  const tab = isDesktop() ? state.tab : "top";
  let html;
  if (v.kind === "detail") {
    const s = state.ctx.byId.get(v.id);
    html = renderDetail(s, { ...ctxFor("rail"), pos: seqPos(v.id) });
  } else if (v.kind === "list") html = renderList(v, ctxFor("rail"));
  else html = panels.railTabs(tab);
  railEl.dataset.view = v.kind;
  railEl.innerHTML = html;
  railEl.querySelector(".v-body")?.scrollTo?.(0, 0);
}

function seqPos(id) {
  const i = state.seq.indexOf(id);
  return i < 0 ? null : { i, n: state.seq.length };
}

function sheetOpen(html) {
  sheetBody.innerHTML = html;
  sheetEl.hidden = false;
  scrim.hidden = false;
  sheetEl.classList.remove("full");
  sheetEl.style.transform = "";
  sheetBody.scrollTop = 0;
  requestAnimationFrame(() => sheetEl.classList.add("open"));
  document.body.classList.add("sheet-on");
}
function sheetClose({ silent = false } = {}) {
  if (sheetEl.hidden) return;
  sheetEl.classList.remove("open", "full");
  sheetEl.hidden = true;
  scrim.hidden = true;
  document.body.classList.remove("sheet-on");
  if (!silent) { state.view = { kind: "tabs" }; state.stack = []; clearSelection(); }
}
sheetEl.querySelector(".sheet-x").addEventListener("click", () => sheetClose());
scrim.addEventListener("click", () => sheetClose());
(function bindSheetDrag() {
  const handle = sheetEl.querySelector(".sheet-handle");
  let drag = null;
  handle.addEventListener("pointerdown", (e) => {
    drag = { y0: e.clientY, dy: 0 };
    handle.setPointerCapture?.(e.pointerId);
    sheetEl.classList.add("dragging");
  });
  handle.addEventListener("pointermove", (e) => {
    if (!drag) return;
    drag.dy = e.clientY - drag.y0;
    if (drag.dy > 0) sheetEl.style.transform = `translateY(${drag.dy}px)`;
  });
  const end = () => {
    if (!drag) return;
    sheetEl.classList.remove("dragging");
    sheetEl.style.transform = "";
    if (drag.dy > 90) sheetClose();
    else if (drag.dy < -40) sheetEl.classList.add("full");
    else if (Math.abs(drag.dy) < 4) sheetEl.classList.toggle("full");
    drag = null;
  };
  handle.addEventListener("pointerup", end);
  handle.addEventListener("pointercancel", end);
})();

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
function openStory(id, { seq = null, scroll = false } = {}) {
  const s = state.ctx.byId.get(id);
  if (!s) return;
  if (state.mode !== "news") setMode("news");
  if (state.thread && !threadIds(threadById(state.thread)).includes(id)) setThread(null, { keepView: true });
  if (seq && seq.includes(id)) state.seq = seq;
  else if (!state.seq.includes(id)) state.seq = state.ctx.topRank.has(id) ? state.ctx.top : panels.sortedIds();
  state.sel = id;
  if (scroll) scrollToStage();
  map.select(id, linksOf(id));
  if (isDesktop()) {
    if (state.view.kind !== "detail") state.stack.push(state.view);
    state.view = { kind: "detail", id };
    renderRail();
  } else {
    state.view = { kind: "detail", id };
    sheetOpen(renderDetail(s, { ...ctxFor("sheet"), pos: seqPos(id) }));
  }
  writeHash({ e: state.keepE ? state.ed.id : null, s: id });
}

function openList(view) {
  const v = { kind: "list", ...view };
  if (isDesktop()) {
    if (state.view.kind === "detail") clearSelection();
    if (state.view.kind !== "list" || state.view.thread !== v.thread) state.stack.push(state.view);
    state.view = v;
    renderRail();
  } else {
    state.view = v;
    clearSelection();
    sheetOpen(renderList(v, ctxFor("sheet")));
  }
}

function back() {
  const leaving = state.view;
  state.view = state.stack.pop() || { kind: "tabs" };
  if (leaving.kind === "detail") clearSelection();
  if (leaving.kind === "list" && leaving.thread && state.view.kind !== "detail") setThread(null, { keepView: true });
  if (state.view.kind === "detail") { const id = state.view.id; state.view = state.stack.pop() || { kind: "tabs" }; openStory(id); return; }
  renderRail();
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
    map.setThread(ids, threadArcs(ids));
    if (!keepView) openList({ title: t.name, note: t.note, ids: sortIds(ids), thread: t.id });
  } else {
    map.setThread(null, state.sel != null ? linksOf(state.sel) : []);
    if (!keepView && state.view.kind === "list" && state.view.thread) { state.view = state.stack.pop() || { kind: "tabs" }; renderRail(); }
  }
  renderCap();
}

/* ---------- 模式 / 地区 / 图例 ---------- */
function renderModes() {
  const d = state.ed.data || {};
  $("modes").innerHTML = MODES.filter(([, , ok]) => ok(d)).map(([id, zh]) =>
    `<button type="button" role="tab" data-mode="${id}" aria-selected="${id === state.mode}">${zh}</button>`).join("");
}
function setMode(m) {
  state.mode = m;
  map.setMode(m);
  $("modes").querySelectorAll("[data-mode]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.mode === m)));
  const yc = $("yieldCards");
  yc.innerHTML = m === "fx" ? yieldMini(state.ed) : "";
  yc.hidden = m !== "fx" || !yc.innerHTML;
  renderCap();
  renderLegend();
}
function renderCap() {
  const cap = $("mapCap");
  const d = state.ed?.data || {};
  let html = "";
  if (state.mode === "news" && state.thread) {
    const t = threadById(state.thread);
    html = `<span class="cap-k">主线</span><b>${esc(t?.name || "")}</b><button type="button" class="cap-x" data-act="thread-off" aria-label="退出主线">×</button>`;
  } else if (state.mode === "ships") {
    const asof = (d.chokepoints || []).map((c) => c.asof).filter(Boolean).sort().pop();
    html = `<b>海上咽喉</b>${asof ? `<span class="pill mono">截至 ${dateMD(asof, "zh")}</span>` : ""}`;
  } else if (state.mode === "fx") {
    html = `<b>汇率与国债</b>${d.fx?.from ? `<span class="pill mono">${dateMD(d.fx.from)}–${dateMD(d.fx.to)}</span>` : ""}`;
  } else if (state.mode === "disaster") {
    html = `<b>地震与灾害</b>`;
  }
  cap.innerHTML = html;
  cap.hidden = !html;
}
function renderLegend() {
  const lg = $("mapLegend");
  const m = state.mode;
  let html = "";
  if (m === "news") {
    const hasWar = (state.ed.stories || []).some((s) => s.cat === "conflict");
    html = hasWar ? `<span><i class="sw war"></i>冲突国家</span>` : "";
  } else if (m === "ships") html = `<span><i class="sw dia up"></i>通行增加</span><span><i class="sw dia down"></i>通行减少</span>`;
  else if (m === "fx") {
    const steps = ["down-4", "down-3", "down-2", "down-1", "up-1", "up-2", "up-3", "up-4"].map((k) => `<b style="background:var(--${k})"></b>`).join("");
    html = `<span class="grad"><em>贬值</em><i>${steps}</i><em>升值</em></span>`;
  }
  else if (m === "disaster") {
    const lv = new Set((state.ed.data?.disasters || []).map((d) => d.level));
    html = `${state.ed.data?.quakes?.length ? `<span><i class="sw qk"></i>地震</span>` : ""}${lv.has("Red") ? `<span><i class="sw tri red"></i>红色预警</span>` : ""}${lv.has("Orange") ? `<span><i class="sw tri orange"></i>橙色预警</span>` : ""}${lv.has("Green") ? `<span><i class="sw tri green"></i>绿色预警</span>` : ""}`;
  }
  lg.innerHTML = html;
  lg.hidden = !html;
}
function renderRegions() {
  $("regions").innerHTML = REGIONS.map((r) =>
    `<button type="button" class="chip" data-region="${r.id}" aria-pressed="${r.id === state.region}">${r.zh}</button>`).join("");
}
function setRegion(id, { fly = true } = {}) {
  state.region = id;
  if (state.mode !== "news" && id !== "global") setMode("news");
  if (fly) map.setRegion(id);
  panels.setRegion(id);
  renderRegions();
}

/* ---------- 全局点击 ---------- */
document.addEventListener("click", (e) => {
  const t = e.target;
  if (t.closest(".mapsvg")) return;
  const act = t.closest("[data-act]");
  if (act) {
    const a = act.dataset.act;
    if (a === "back") back();
    else if (a === "prev" || a === "next") {
      const p = seqPos(state.sel);
      if (p) openStory(state.seq[p.i + (a === "next" ? 1 : -1)]);
    } else if (a === "spread" && state.view.zoom) map.flyTo(state.view.zoom[0], state.view.zoom[1], 5);
    else if (a === "thread-off") setThread(null);
    return;
  }
  const tab = t.closest("[data-tab]");
  if (tab) { state.tab = tab.dataset.tab; renderRail(); return; }
  const st = t.closest("[data-story]");
  if (st) {
    const id = Number(st.dataset.story);
    const inDeep = !!st.closest(".sec");
    let seq = null;
    if (st.closest(".tcards")) seq = state.ctx.top;
    else if (st.closest("#catalog")) seq = panels.catalogIds();
    else if (st.closest(".th-chips")) seq = sortIds(threadIds(threadById(st.closest(".thread")?.querySelector("[data-thread]")?.dataset.thread)));
    else if (state.view.kind === "list" && st.closest(".rows")) seq = state.view.ids;
    openStory(id, { seq, scroll: inDeep });
    return;
  }
  const th = t.closest("[data-thread]");
  if (th) { setThread(th.dataset.thread, { scroll: !!th.closest(".sec") }); return; }
  const mode = t.closest("[data-mode]");
  if (mode) { setMode(mode.dataset.mode); map.home(); return; }
  const rg = t.closest("[data-region]");
  if (rg) { setRegion(rg.dataset.region); return; }
  const zm = t.closest("[data-zoom]");
  if (zm) { const z = zm.dataset.zoom; if (z === "reset") { setRegion("global"); } else map.zoomBy(z === "in" ? 1.6 : 1 / 1.6); return; }
  const jump = t.closest("[data-jump]");
  if (jump) { $(jump.dataset.jump)?.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" }); return; }
  const cp = t.closest("[data-cp]");
  if (cp) { setMode("ships"); scrollToStage(); map.focusChoke(cp.dataset.cp); return; }
  const qk = t.closest("[data-qk]");
  if (qk) { setMode("disaster"); scrollToStage(); map.focusQuake(state.ed.data.quakes[Number(qk.dataset.qk)]); return; }
  const dz = t.closest("[data-dz]");
  if (dz) { setMode("disaster"); scrollToStage(); map.focusQuake(state.ed.data.disasters[Number(dz.dataset.dz)]); return; }
  const ex = t.closest("[data-expand]");
  if (ex) {
    const card = ex.closest(".bcard");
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
  if (e.target.closest?.("input, select, textarea")) return;
  if (e.key === "Escape") {
    if (!sheetEl.hidden) sheetClose();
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
  sheetClose({ silent: true });
  if (state.view.kind === "detail" && nowDesk) state.stack = [{ kind: "tabs" }];
  if (!nowDesk && state.view.kind === "detail") {
    const s = state.ctx.byId.get(state.view.id);
    sheetOpen(renderDetail(s, { ...ctxFor("sheet"), pos: seqPos(s.id) }));
  } else if (!nowDesk && state.view.kind === "list") sheetOpen(renderList(state.view, ctxFor("sheet")));
  renderRail();
});

/* ---------- 渲染整版 ---------- */
function renderAll() {
  const ed = state.ed;
  const stories = (ed.stories || []).filter((s) => s && s.id != null);
  const byId = new Map(stories.map((s) => [s.id, s]));
  const top = (ed.top || []).filter((id) => byId.has(id)).slice(0, 5);
  state.ctx = {
    stories, byId, top, topRank: new Map(top.map((id, i) => [id, i])),
    links: ed.links || [], threads: (ed.threads || []).filter((t) => t && t.id), status: statusMap(ed),
  };
  Object.assign(state, { mode: "news", region: "global", thread: null, view: { kind: "tabs" }, stack: [], tab: "top", sel: null, seq: [] });

  const sel = $("edSel");
  const opts = state.index.length ? [...state.index] : [{ id: ed.id }];
  if (!opts.some((x) => x.id === ed.id)) opts.unshift({ id: ed.id });
  sel.innerHTML = opts.map((x) => `<option value="${esc(x.id)}">${esc(editionLabel(x.id))}</option>`).join("");
  sel.value = ed.id;
  sel.disabled = false;
  const p = bjParts(ed.generated);
  $("edTime").textContent = p ? `${p.hh}:${p.mm}` : "";

  $("headline").textContent = ed.headline || "";
  $("pulse").innerHTML = renderPulse(ed, null);

  $("mapSkeleton").hidden = true;
  map.mount(ed, state.countries);
  const geo = map.geo();
  $("pulse").innerHTML = renderPulse(ed, geo);
  renderModes();
  renderRegions();
  setMode("news");

  panels.setContext(state.ctx);
  renderRail();
  const baro = renderBarometer(ed, geo);
  $("baro").innerHTML = baro;
  $("sec-baro").hidden = !baro;

  $("footTime").textContent = p ? `${p.month}月${p.day}日 ${p.hh}:${p.mm} 更新` : "";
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
  renderAll();
}

function fail(err) {
  console.error(err);
  $("bootError").hidden = false;
  $("stage").hidden = true;
  $("headline").textContent = "";
  $("pulse").innerHTML = "";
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
    state.index = Array.isArray(index) ? index : [];
    state.countries = countries;
    const latestId = state.index[0]?.id;
    const ed = await loadEdition(h.e, latestId);
    applyEdition(ed, { keepE: !!h.e && ed.id === h.e && ed.id !== latestId });
    if (h.s != null && state.ctx.byId.has(h.s)) openStory(h.s);
  } catch (err) { fail(err); }
}

$("edSel").addEventListener("change", async (e) => {
  const id = e.target.value;
  const latestId = state.index[0]?.id;
  try {
    const ed = await loadEdition(id, latestId);
    applyEdition(ed, { keepE: ed.id !== latestId });
    writeHash({ e: state.keepE ? ed.id : null });
  } catch (err) { fail(err); }
});
$("retryBtn").addEventListener("click", boot);
window.addEventListener("hashchange", () => {
  const h = parseHash();
  if (!state.ed) return;
  if (h.s != null && h.s !== state.sel && state.ctx.byId.has(h.s)) openStory(h.s);
});

boot();
