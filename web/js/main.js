// 入口：状态、渲染编排、路由（#s=<事件> / #e=<版次>）、版次切换、快轨叠加与交互绑定。

import { $, esc, editionLabel, track, bjDateTime, reducedMotion, flashTo } from "./util.js";
import { loadLatest, loadIndex, loadEdition, getJSON, createPoller, marketWait, calendarWait } from "./data.js";
import { createGlobe } from "./globe.js";
import { heroHTML, deltaHTML, filtersHTML, gridHTML, detailHTML, threadsHTML, storyMap, filterStories, topIds, editionMeta } from "./stories.js";
import { tickerHTML, bindTicker, ashareHTML, ashareSectorsHTML, usHTML, worldHTML, commoditiesHTML, fxHTML, worldFills, worldTip, marketIsLive } from "./markets.js";
import { bindChartTips } from "./charts.js";
import { fedHTML, hawkHTML, usMacroHTML, yieldsHTML, calendarHTML } from "./macro.js";
import { MODES, layerFor, legendHTML, chokeHTML, quakeHTML } from "./layers.js";
import { bindDialog, open, archiveHTML, drawPoster, changelogHTML, openLightbox, bindNav } from "./panels.js";

const LS = { lens: "jw.lens", theme: "jw.theme" };
const store = {
  get: (k) => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* 隐私模式 */ } },
};

const state = {
  ed: null, latest: null, index: [], lens: store.get(LS.lens) === "china" ? "china" : "world",
  filter: "all", mode: "news", sel: null, seq: [], countries: null,
};
const isLatest = () => !!state.ed && !!state.latest && state.ed.id === state.latest.id;

const root = document.documentElement;
const DEFAULT_FOOT_SRC = $("footSrc")?.textContent || "";
let globe = null; // d3 就绪后在 start() 里创建
const ticker = bindTicker($("tickerBox"));

/* ---------- 快轨 ---------- */
const market = createPoller("data/market-live.json", marketWait, () => renderLive());
const calendar = createPoller("data/calendar-live.json", calendarWait, () => renderCalendar());

function syncPollers() {
  if (isLatest()) { market.start(); calendar.start(); } else { market.stop(); calendar.stop(); }
  renderLive();
  renderCalendar();
}

/* ---------- 渲染 ---------- */
function renderHeader() {
  const ed = state.ed;
  const [d, slot] = editionLabel(ed).split(" ");
  $("edLabel").innerHTML = `<span class="l-long">${esc(d)} ${esc(slot || "")}</span><span class="l-short">${esc(d.replace(/(\d+)月(\d+)日/, "$1/$2"))} ${esc((slot || "").replace("版", ""))}</span>`;
  const i = state.index.findIndex((e) => e.id === ed.id);
  $("edPrev").disabled = i < 0 || i >= state.index.length - 1;
  $("edNext").disabled = i <= 0;
  $("edPick").disabled = !state.index.length;
  const arch = !isLatest();
  $("archivedBar").hidden = !arch;
  if (arch) $("archivedText").textContent = `正在查看往期：${editionLabel(ed)}（${bjDateTime(ed.generated)} 发布），实时行情不叠加到往期。`;
}

function renderHero() {
  const ed = state.ed;
  const h = heroHTML(ed, state.lens);
  $("edMeta").textContent = editionMeta(ed);
  $("headline").innerHTML = h.headline;
  $("topList").innerHTML = h.items;
  $("delta").innerHTML = deltaHTML(ed, isLatest());
  $("moreLink").textContent = `全部 ${ed.stories.length} 条要闻 · ${(ed.threads || []).length} 条主线 ↓`;
  for (const b of document.querySelectorAll("[data-lens]")) b.setAttribute("aria-selected", String(b.dataset.lens === state.lens));
}

function renderModes() {
  const ed = state.ed;
  const has = { news: true, stocks: !!ed.data?.markets?.world?.length, ships: !!ed.data?.chokepoints?.length, quakes: !!ed.data?.quakes?.length };
  if (!has[state.mode]) state.mode = "news";
  $("modes").innerHTML = MODES.filter(([k]) => has[k]).map(([k, label]) =>
    `<button type="button" role="tab" data-mode="${k}" aria-selected="${k === state.mode}">${label}</button>`).join("");
  $("legend").innerHTML = legendHTML(state.mode, ed);
  $("legend").dataset.mode = state.mode;
}

function renderGlobe() {
  if (!state.ed) return;
  const { items, fills } = layerFor(state.mode, state.ed, state.lens, globe.colors());
  globe.setLayer(state.mode, items, fills);
  globe.select(state.mode === "news" ? state.sel : null);
}

function renderNews() {
  const ed = state.ed;
  $("filters").innerHTML = filtersHTML(ed, state.filter);
  $("grid").innerHTML = gridHTML(ed, state.filter);
  const deep = ed.stats?.deep_stories;
  $("newsSub").textContent = `${ed.stories.length} 条事件${deep ? `，其中 ${deep} 条深度` : ""} · 来自 ${ed.stats?.feeds || "多"} 个信源的 ${ed.stats?.headlines || ""} 条报道 · 按重要度排序`;
}

function setPane(id, html) {
  const el = $(id);
  el.innerHTML = html;
  el.hidden = !html;
}

function renderLive() {
  if (!state.ed) return;
  const live = isLatest() ? market.doc : null;
  ticker.update(tickerHTML(state.ed, live));
  setPane("paneA", ashareHTML(state.ed, live));
  setPane("paneUS", usHTML(state.ed, live));
  const pill = $("livePill");
  const on = isLatest() && marketIsLive(live);
  pill.hidden = !on;
  if (on) pill.textContent = "实时";
}

function renderCalendar() {
  if (!state.ed) return;
  setPane("paneCal", calendarHTML(state.ed, isLatest() ? calendar.doc : null));
}

function renderData() {
  const ed = state.ed;
  setPane("paneA2", ashareSectorsHTML(ed));
  setPane("paneG", worldHTML(ed));
  setPane("paneCom", commoditiesHTML(ed));
  setPane("paneFX", fxHTML(ed));
  setPane("paneFed", fedHTML(ed));
  setPane("paneHD", hawkHTML(ed));
  setPane("paneYC", yieldsHTML(ed));
  setPane("paneMac", usMacroHTML(ed));
  setPane("paneCP", chokeHTML(ed));
  setPane("paneQK", quakeHTML(ed));
  $("threads").hidden = !(ed.threads || []).length;
  $("threadList").innerHTML = threadsHTML(ed);
  $("planet").hidden = !ed.data?.chokepoints?.length && !ed.data?.quakes?.length;
  const s = ed.stats || {};
  $("footStats").textContent = `本期 ${bjDateTime(ed.generated)} 生成 · 扫描 ${s.feeds || "—"} 个信源 ${s.headlines || "—"} 条标题，聚合为 ${ed.stories.length} 条事件${ed.model ? ` · 模型 ${ed.model}` : ""}`;
  const src = ed.data?.sources_used;
  $("footSrc").textContent = src?.length ? `数据来源：${src.join("、")}` : DEFAULT_FOOT_SRC;
}

function render() {
  renderHeader();
  renderHero();
  renderModes();
  renderGlobe();
  renderNews();
  renderData();
  syncPollers();
  root.classList.add("ready");
}

/* ---------- 版次 ---------- */
async function showEdition(id, { push = true } = {}) {
  if (state.ed?.id === id) return;
  closeStory({ silent: true });
  try {
    const ed = id === state.latest?.id ? state.latest : await loadEdition(id);
    state.ed = ed;
    state.filter = "all";
    render();
    if (push) setHash();
    track("switch-edition", { id, latest: isLatest() });
  } catch {
    toast("这一期加载失败，请稍后重试");
  }
}

function stepEdition(dir) {
  const i = state.index.findIndex((e) => e.id === state.ed.id);
  const next = state.index[i + dir];
  if (next) showEdition(next.id);
}

/* ---------- 详情 ---------- */
const detail = $("detail"), scrim = $("scrim");
let lastFocus = null;

function openStory(id, { seq = null, from = "" } = {}) {
  const s = storyMap(state.ed).get(id);
  if (!s) return;
  if (seq) state.seq = seq;
  if (!state.seq.includes(id)) state.seq = filterStories(state.ed, "all").map((x) => x.id);
  state.sel = id;
  if (detail.hidden) lastFocus = document.activeElement;
  detail.innerHTML = detailHTML(state.ed, s, state.seq);
  detail.hidden = false;
  scrim.hidden = false;
  root.classList.add("detail-open");
  detail.querySelector(".d-scroll").scrollTop = 0;
  if (from !== "link") detail.querySelector('[data-act="close-detail"]').focus({ preventScroll: true });
  if (state.mode !== "news") setMode("news", { silent: true });
  globe.select(id);
  if (s.lat != null && s.lng != null) globe.flyTo(s.lng, s.lat, 1.8);
  setHash();
  track("open-story", { id, cat: s.cat, from });
}

function closeStory({ silent = false } = {}) {
  if (detail.hidden) return;
  detail.hidden = true;
  scrim.hidden = true;
  root.classList.remove("detail-open");
  state.sel = null;
  globe.select(null);
  if (!silent) {
    setHash();
    lastFocus?.focus?.({ preventScroll: true });
  }
}

function stepStory(dir) {
  const i = state.seq.indexOf(state.sel);
  const id = state.seq[i + dir];
  if (id != null) openStory(id, { from: "step" });
}

/* ---------- 路由 ---------- */
function parseHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  const s = p.get("s");
  return { e: p.get("e"), s: s != null && /^\d+$/.test(s) ? Number(s) : null };
}

function setHash() {
  const parts = [];
  if (state.ed && !isLatest()) parts.push(`e=${encodeURIComponent(state.ed.id)}`);
  if (state.sel != null) parts.push(`s=${state.sel}`);
  const h = parts.length ? `#${parts.join("&")}` : "";
  if (location.hash !== h) history.replaceState(null, "", h || location.pathname + location.search);
}

async function applyHash() {
  const { e, s } = parseHash();
  const want = e || state.latest?.id;
  if (want && state.ed?.id !== want) await showEdition(want, { push: false });
  if (s != null && s !== state.sel) openStory(s, { from: "link" });
  if (s == null) closeStory({ silent: true });
}

/* ---------- 地球控制 ---------- */
function setMode(mode, { silent = false } = {}) {
  if (state.mode === mode) return;
  state.mode = mode;
  renderModes();
  renderGlobe();
  if (!silent) track("globe-mode", { mode });
}

function scrollToGlobe() {
  const g = $("globe");
  const r = g.getBoundingClientRect();
  if (r.top < 0 || r.bottom > innerHeight) g.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "center" });
}

/* ---------- 主题 ---------- */
function applyTheme(t) {
  if (t) root.dataset.theme = t;
  globe.refreshTheme();
}
const prefersDark = matchMedia("(prefers-color-scheme: dark)");
prefersDark.addEventListener("change", () => { if (!root.dataset.theme) applyTheme(); });
const isDark = () => (root.dataset.theme ? root.dataset.theme === "dark" : prefersDark.matches);

/* ---------- 提示 ---------- */
let toastTimer = 0;
function toast(msg, { action = null, ms = 2600 } = {}) {
  const t = $("toast");
  t.innerHTML = `<span>${esc(msg)}</span>${action ? `<button type="button" class="btn primary">${esc(action.label)}</button>` : ""}`;
  t.hidden = false;
  if (action) t.querySelector("button").onclick = () => { t.hidden = true; action.fn(); };
  clearTimeout(toastTimer);
  if (ms) toastTimer = setTimeout(() => { t.hidden = true; }, ms);
}

async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast("链接已复制"); } catch { toast(text, { ms: 6000 }); }
}

const shareUrl = (withStory) => {
  const u = new URL(location.href);
  u.hash = "";
  const parts = [];
  if (!isLatest()) parts.push(`e=${encodeURIComponent(state.ed.id)}`);
  if (withStory && state.sel != null) parts.push(`s=${state.sel}`);
  return `${u.origin}${u.pathname}${parts.length ? `#${parts.join("&")}` : ""}`;
};

/* ---------- 事件绑定 ---------- */
document.addEventListener("click", (e) => {
  const t = e.target;
  if (t.closest(".d-pic img")) { openLightbox($("lightDlg"), t.closest(".d-pic img")); return; }
  const jump = t.closest("[data-jump]");
  if (jump) { flashTo(document.querySelector(jump.dataset.jump) || document.querySelector(jump.dataset.jump.split(" ")[0])); return; }
  const act = t.closest("[data-act]");
  if (act) {
    const a = act.dataset.act;
    if (a === "close-detail") closeStory();
    else if (a === "prev") stepStory(-1);
    else if (a === "next") stepStory(1);
    else if (a === "copy-story") copy(shareUrl(true));
    return;
  }
  const story = t.closest("[data-story]");
  if (story) {
    const id = Number(story.dataset.story);
    let seq = null;
    if (story.closest("#topList")) seq = topIds(state.ed, state.lens);
    else if (story.closest("#grid")) seq = filterStories(state.ed, state.filter).map((s) => s.id);
    else if (story.closest(".thread")) seq = [...story.closest(".thread").querySelectorAll("[data-story]")].map((b) => Number(b.dataset.story));
    openStory(id, { seq, from: story.closest("#topList") ? "top" : story.closest("#grid") ? "grid" : story.closest(".thread") ? "thread" : "detail" });
    return;
  }
  const lens = t.closest("[data-lens]");
  if (lens && lens.dataset.lens !== state.lens) {
    state.lens = lens.dataset.lens;
    store.set(LS.lens, state.lens);
    renderHero();
    renderGlobe();
    track("lens", { lens: state.lens });
    return;
  }
  const filter = t.closest("[data-filter]");
  if (filter) {
    state.filter = filter.dataset.filter;
    renderNews();
    if (filter.closest("#delta")) $("news").scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth" });
    track("filter", { f: state.filter });
    return;
  }
  const thread = t.closest("[data-thread]");
  if (thread) {
    closeStory();
    flashTo(document.getElementById(`th-${thread.dataset.thread}`), { block: "start" });
    return;
  }
  const mode = t.closest("[data-mode]");
  if (mode) { setMode(mode.dataset.mode); return; }
  const zoom = t.closest("[data-zoom]");
  if (zoom) {
    const z = zoom.dataset.zoom;
    if (z === "reset") globe.reset(); else globe.zoom(z === "in" ? 1.5 : 1 / 1.5);
    return;
  }
  const cp = t.closest("[data-choke]");
  if (cp) {
    const c = state.ed.data.chokepoints[Number(cp.dataset.choke)];
    setMode("ships");
    scrollToGlobe();
    globe.flyTo(c.lng, c.lat, 3);
    track("focus-choke", { name: c.name });
    return;
  }
  const qk = t.closest("[data-quake]");
  if (qk) {
    const q = state.ed.data.quakes[Number(qk.dataset.quake)];
    setMode("quakes");
    scrollToGlobe();
    globe.flyTo(q.lng, q.lat, 3);
    return;
  }
  const edBtn = t.closest("[data-edition]");
  if (edBtn) {
    $("archiveDlg").close();
    showEdition(edBtn.dataset.edition);
  }
});

// 悬停五件大事 → 地球高亮对应圆点
$("topList").addEventListener("pointerover", (e) => {
  const b = e.target.closest("[data-hl]");
  globe.highlight(b ? Number(b.dataset.hl) : null);
});
$("topList").addEventListener("pointerleave", () => globe.highlight(null));

scrim.addEventListener("click", () => closeStory());
document.addEventListener("keydown", (e) => {
  if (detail.hidden || e.target.closest("input, textarea, dialog")) return;
  if (e.key === "Escape") closeStory();
  else if (e.key === "Enter" && e.target.matches(".d-img")) openLightbox($("lightDlg"), e.target);
  else if (e.key === "ArrowDown" || e.key === "j") { e.preventDefault(); stepStory(1); }
  else if (e.key === "ArrowUp" || e.key === "k") { e.preventDefault(); stepStory(-1); }
});

$("viewBtn").addEventListener("click", () => {
  const next = globe.view === "globe" ? "flat" : "globe";
  globe.setView(next);
  $("viewBtn").setAttribute("aria-label", next === "globe" ? "切换平面图" : "切换 3D 地球");
  $("viewBtn").classList.toggle("on", next === "flat");
  track("globe-view", { view: next });
});
$("autoBtn").addEventListener("click", () => {
  globe.setAuto(!globe.auto);
  $("autoBtn").setAttribute("aria-pressed", String(globe.auto));
});
$("edPrev").addEventListener("click", () => stepEdition(1));
$("edNext").addEventListener("click", () => stepEdition(-1));
$("toLatest").addEventListener("click", () => showEdition(state.latest.id));

for (const id of ["archiveDlg", "shareDlg", "sponsorDlg", "changelogDlg", "lightDlg"]) bindDialog($(id));
bindChartTips($("macro"));
bindNav(document.querySelector(".hero"), $("toTop"), [...document.querySelectorAll(".secnav a")]);

$("edPick").addEventListener("click", () => {
  $("archiveBody").innerHTML = archiveHTML(state.index, state.ed?.id, state.latest?.id);
  open($("archiveDlg"), "archive");
  $("archiveBody").querySelector(".on")?.scrollIntoView({ block: "center" });
});

$("shareBtn").addEventListener("click", async () => {
  if (!state.ed) return;
  await document.fonts?.ready;
  const cv = $("poster");
  drawPoster(cv, state.ed, state.lens, isDark());
  // 微信 WebView 长按 <canvas> 不出「保存图片」，所以把海报放进 <img> 展示
  $("posterImg").src = $("posterDl").href = cv.toDataURL("image/png");
  $("posterDl").download = `今日世界-${state.ed.id}.png`;
  $("nativeShare").hidden = !navigator.share;
  open($("shareDlg"), "share");
});
$("copyLink").addEventListener("click", () => { copy(shareUrl(false)); track("share-copy"); });
$("nativeShare").addEventListener("click", () => {
  navigator.share?.({ title: "今日世界", text: state.ed.headline, url: shareUrl(false) }).catch(() => {});
  track("share-native");
});
$("posterDl").addEventListener("click", () => track("share-poster"));

const warmSponsor = () => { const img = $("sponsorQr"); if (!img.src) img.src = "img/qr-alipay.jpg"; return img; };
// 收款码解码完成再弹出，避免空白一闪（最多等 800ms）
const openSponsor = async () => {
  const img = warmSponsor();
  await Promise.race([img.decode().catch(() => {}), new Promise((r) => setTimeout(r, 800))]);
  open($("sponsorDlg"), "sponsor");
};
for (const id of ["sponsorBtn", "sponsorBtn2"]) $(id).addEventListener("pointerenter", warmSponsor, { once: true });
$("sponsorBtn").addEventListener("click", openSponsor);
$("sponsorBtn2").addEventListener("click", openSponsor);
const openChangelog = () => { $("changelogBody").innerHTML = changelogHTML(); open($("changelogDlg"), "changelog"); };
$("changelogBtn").addEventListener("click", openChangelog);
$("changelogBtn2").addEventListener("click", openChangelog);

$("themeBtn").addEventListener("click", () => {
  const next = isDark() ? "light" : "dark";
  store.set(LS.theme, next);
  applyTheme(next);
  track("theme", { theme: next });
});

// 图片加载失败（CDN 过期等）就收起图位，不留破图
document.addEventListener("error", (e) => {
  const img = e.target;
  if (img?.tagName === "IMG" && (img.classList.contains("s-img") || img.classList.contains("d-img"))) {
    (img.closest(".card-pic, .d-pic, .top-pic") || img).remove();
    img.closest(".card")?.classList.remove("card-img");
  }
}, true);

window.addEventListener("hashchange", applyHash);

/* ---------- 新一期提醒 ---------- */
async function checkNewEdition() {
  if (document.hidden || !state.latest) return;
  try {
    const next = await loadLatest(true);
    if (next.id !== state.latest.id) {
      const wasLatest = isLatest();
      state.latest = next;
      loadIndex().then((idx) => { state.index = idx; renderHeader(); }).catch(() => {});
      toast(`新一期已发布：${editionLabel(next)}`, { action: wasLatest ? { label: "查看", fn: () => { state.ed = null; showEdition(next.id); } } : null, ms: 0 });
    }
  } catch { /* 网络抖动忽略 */ }
}
setInterval(checkNewEdition, 5 * 60e3);
document.addEventListener("visibilitychange", () => { if (!document.hidden) checkNewEdition(); });

/* ---------- 启动 ---------- */
async function waitD3() {
  for (let i = 0; i < 200 && !window.d3; i++) await new Promise((r) => setTimeout(r, 25));
}

async function boot() {
  $("bootError").hidden = true;
  const countriesSrc = root.dataset.countriesSrc || "data/countries.json";
  const geoP = getJSON(countriesSrc, { memo: true });
  const indexP = loadIndex().catch(() => []);
  try {
    state.latest = await loadLatest();
  } catch {
    $("bootError").hidden = false;
    return;
  }
  const { e } = parseHash();
  state.ed = state.latest;
  if (e && e !== state.latest.id) {
    try { state.ed = await loadEdition(e); } catch { state.ed = state.latest; }
  }
  state.index = await indexP;
  render();
  const { s } = parseHash();
  if (s != null) openStory(s, { from: "link" });
  geoP.then((geo) => { globe.setGeo(geo); }).catch(() => {});
  // 等深面与城市不阻塞首屏
  const bathySrc = root.dataset.bathySrc || "data/bathy.json";
  const idle = (fn) => (window.requestIdleCallback ? requestIdleCallback(fn, { timeout: 2500 }) : setTimeout(fn, 600));
  idle(() => getJSON(bathySrc, { memo: true }).then((b) => globe.setBathy(b)).catch(() => {}));
  idle(() => getJSON(root.dataset.citiesSrc || "data/cities.json", { memo: true }).then((d) => globe.setCities(d)).catch(() => {}));
}

$("retryBtn").addEventListener("click", boot);

if ("serviceWorker" in navigator && location.protocol === "https:") {
  addEventListener("load", () => navigator.serviceWorker.register("sw.js").catch(() => {}));
}

function start() {
  globe = createGlobe($("globe"), {
    onPick(it) {
      if (it.kind === "story") openStory(it.id, { from: "globe" });
      const list = it.kind === "choke" ? ["paneCP", "choke", "航运"] : it.kind === "quake" ? ["paneQK", "quake", "地震"] : null;
      if (list) return `<button type="button" class="gtip-act" data-jump="#${list[0]} [data-${list[1]}='${it.idx}']">在${list[2]}列表中查看 ↓</button>`;
    },
    onHover(kind, props) {
      if (kind !== "country" || !state.ed) return "";
      return worldTip(worldFills(state.ed).byIso.get(props.iso), props.zh);
    },
  });
  $("autoBtn").setAttribute("aria-pressed", String(globe.auto));
  boot();
}

waitD3().then(start);

// Umami 手动埋点（data-auto-track="false"）：每次真实加载只记一次 pageview，站内 replaceState 不重复计数
(function trackUmami() {
  let n = 0;
  const tryTrack = () => {
    if (window.umami?.track) window.umami.track();
    else if (++n < 20) setTimeout(tryTrack, 500);
  };
  tryTrack();
})();
