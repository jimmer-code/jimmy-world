// 手机端底部 4 格 Tab Bar 分页控制器（仅 <960px 生效；≥960px 桌面长页完全不变）。
// 四格分页：地球（满屏 100dvh + 底部横向五件大事联动卡）/ 要闻（顶部分段：要闻 / 主线）/ 市场 / 数据。
import { isDesktop, scrollBehavior, esc, icon } from "./util.js";
import { createMobileCards } from "./mobile-cards.js";

export const MOBILE_TABS = [
  { id: "globe", zh: "地球", ic: "globe" },
  { id: "news", zh: "要闻", ic: "news" },
  { id: "market", zh: "市场", ic: "trend" },
  { id: "data", zh: "数据", ic: "layers" },
];

// 站内跳转目标 ID → 归属手机 Tab；主线并入「要闻」顶部分段；时间轴三层里「现在 / 未来 / 美联储」都归「市场」，
// 资料库导航条手机上不显示（底部 Tab Bar 已是总开关），跳过去落在「数据」
const TARGET_TAB = {
  stage: "globe", map: "globe", rail: "news", "sec-all": "news", "sec-threads": "news",
  ...Object.fromEntries(["sec-briefing", "mkt-live", "baro-assets", "baro-ashare", "sec-upcoming", "baro-calendar", "sec-fed", "baro-fed", "baro-usmacro"].map((id) => [id, "market"])),
  "sec-baro": "data", "sec-library": "data",
};
export function tabForTarget(id) {
  if (!id) return "globe";
  return TARGET_TAB[id] || (id.startsWith("baro-") ? "data" : "globe");
}

// 总述切成「首句 + 其余」：手机地球页点击总述本身展开/收起全文，桌面保持纯文本。
export function splitHeadline(text) {
  const t = String(text || "").trim();
  const i = t.search(/[；;。]/);
  if (i <= 0 || i >= t.length - 1) return [t, "", ""];
  return [t.slice(0, i), t[i], t.slice(i + 1)];
}

export function renderHeadline(el, text) {
  if (!el) return;
  el.dataset.text = text || "";
  const [a, p, b] = splitHeadline(text);
  const lead = el.closest(".lead");
  lead?.classList.remove("is-open");
  if (isDesktop() || !b) {
    el.removeAttribute("data-hl-expand");
    el.textContent = text || "";
    return;
  }
  el.dataset.hlExpand = "1";
  el.innerHTML = `<button type="button" class="hl-btn" data-act="hl-toggle" aria-expanded="false">`
    + `<span class="hl-a">${esc(a)}</span><span class="hl-p">${esc(p)}</span><span class="hl-b">${esc(b)}</span>`
    + `<span class="hl-cue" aria-hidden="true">${icon("chevD", 14)}</span></button>`;
}

export function createMobileTabs({
  state, getEl, map, drawer, onResetGlobal, onSyncPulse, onFitStage, onPillCheck,
}) {
  const barEl = getEl("mtabBar");
  const newsSegEl = getEl("mNewsSeg");
  const wrapEl = document.querySelector("main.wrap");
  const scrollPos = new Map();
  let active = "globe";
  let newsSub = "feed"; // 要闻分页二级分段：feed（榜单+全部）| threads（主线进展）

  const cards = createMobileCards({
    el: getEl("globeCards"),
    state,
    map,
    drawer,
    onOpenAll: () => setTab("news", { newsSub: "feed", scrollTop: 0 }),
    onOpenThreads: () => setTab("news", { newsSub: "threads", scrollTop: 0 }),
  });

  const scrollKey = (tab = active, sub = newsSub) => (tab === "news" ? `news:${sub}` : tab);
  const hasThreads = () => !getEl("sec-threads")?.hidden && (state.ctx?.threads?.length || 0) > 0;
  const tabVisible = (id) => {
    if (id === "globe" || id === "news") return true;
    if (id === "market") return ["sec-briefing", "sec-upcoming", "sec-fed"].some((x) => !getEl(x)?.hidden);
    if (id === "data") return !getEl("sec-baro")?.hidden;
    return false;
  };

  function syncNewsSeg() {
    if (!newsSegEl) return;
    const threadsOk = hasThreads();
    if (!threadsOk) newsSub = "feed";
    document.body.dataset.mnews = newsSub;
    newsSegEl.hidden = !threadsOk;
    if (!threadsOk) { newsSegEl.innerHTML = ""; return; }
    const n = state.ctx?.threads?.length || 0;
    const i = newsSub === "threads" ? 1 : 0;
    newsSegEl.innerHTML = `<div class="seg seg-fill" role="tablist" aria-label="要闻与主线" style="--n:2;--i:${i}">
      <i class="seg-thumb" aria-hidden="true"></i>
      <button type="button" role="tab" data-mnews="feed" aria-selected="${newsSub === "feed"}">要闻</button>
      <button type="button" role="tab" data-mnews="threads" aria-selected="${newsSub === "threads"}">主线<span class="tab-n num">${n}</span></button>
    </div>`;
  }

  function syncBar() {
    if (!barEl) return;
    const list = MOBILE_TABS.filter((t) => tabVisible(t.id));
    if (!list.some((t) => t.id === active)) active = "globe";
    document.body.dataset.mtab = active;
    barEl.innerHTML = list.map((t) => {
      const on = t.id === active;
      return `<button type="button" class="mtab" role="tab" data-mtab="${t.id}" aria-selected="${on}">
        <span class="mtab-ic">${icon(t.ic, 21)}</span><span class="mtab-l">${t.zh}</span>
      </button>`;
    }).join("");
    syncNewsSeg();
  }

  function setNewsSub(sub, { scrollTop = null } = {}) {
    const next = sub === "threads" && hasThreads() ? "threads" : "feed";
    if (next === newsSub) {
      if (!isDesktop() && active === "news") wrapEl?.scrollTo({ top: 0, behavior: scrollBehavior() });
      return;
    }
    if (!isDesktop() && wrapEl && active === "news") scrollPos.set(scrollKey("news", newsSub), wrapEl.scrollTop);
    newsSub = next;
    syncNewsSeg();
    if (!isDesktop() && wrapEl && active === "news") {
      wrapEl.scrollTop = scrollTop != null ? scrollTop : (scrollPos.get(scrollKey("news", newsSub)) || 0);
    }
  }

  function setTab(id, { scrollTop = null, newsSub: nextSub = null } = {}) {
    if (!tabVisible(id)) id = "globe";
    const subChange = id === "news" && nextSub && nextSub !== newsSub;
    const same = id === active;
    if (same && !subChange) {
      if (!isDesktop()) {
        if (id === "globe") onResetGlobal?.();
        else wrapEl?.scrollTo({ top: 0, behavior: scrollBehavior() });
      }
      return;
    }
    if (!isDesktop() && wrapEl && active !== "globe") scrollPos.set(scrollKey(), wrapEl.scrollTop);
    if (!isDesktop()) drawer.sheetClose({ silent: true });
    if (!isDesktop() && id === "news" && state.tab !== "news") {
      state.tab = "news";
      drawer.renderRail();
    }
    if (id === "news" && nextSub) newsSub = nextSub === "threads" && hasThreads() ? "threads" : "feed";
    active = id;
    syncBar();
    if (!isDesktop()) {
      if (id === "globe") {
        if (wrapEl) wrapEl.scrollTop = 0;
        map.resize();
        requestAnimationFrame(() => { map.resize(); onSyncPulse?.(); });
      } else if (wrapEl) {
        wrapEl.scrollTop = scrollTop != null ? scrollTop : (scrollPos.get(scrollKey()) || 0);
      }
    }
  }

  function ensureGlobe() {
    if (isDesktop()) return false;
    if (active !== "globe") { setTab("globe"); return true; }
    return false;
  }

  function jumpTo(targetId) {
    const el = getEl(targetId);
    if (!el) return;
    drawer.sheetClose({ silent: true });
    if (isDesktop()) {
      el.scrollIntoView({ behavior: scrollBehavior(), block: "start" });
      return;
    }
    const dest = tabForTarget(targetId);
    const sub = targetId === "sec-threads" ? "threads" : dest === "news" ? "feed" : null;
    if (dest !== active || (sub && sub !== newsSub)) setTab(dest, { scrollTop: 0, newsSub: sub });
    if (dest !== "globe") {
      requestAnimationFrame(() => {
        if (targetId === "rail" || targetId === "sec-briefing" || targetId === "sec-threads" || targetId === "sec-baro") {
          wrapEl?.scrollTo({ top: 0, behavior: scrollBehavior() });
        } else {
          el.scrollIntoView({ behavior: scrollBehavior(), block: "start" });
        }
      });
    }
  }

  function resetForEdition() {
    scrollPos.clear();
    newsSub = "feed";
    if (!isDesktop() && state.tab !== "news") state.tab = "news";
    syncBar();
    cards.render();
  }

  const regionsEl = getEl("regions");
  const syncRegionFade = () => {
    if (!regionsEl) return;
    const more = regionsEl.scrollWidth - regionsEl.clientWidth - regionsEl.scrollLeft > 2;
    regionsEl.classList.toggle("is-overflow", more);
  };
  if (regionsEl) {
    new ResizeObserver(syncRegionFade).observe(regionsEl);
    regionsEl.addEventListener("scroll", syncRegionFade, { passive: true });
  }

  document.querySelector(".lead")?.addEventListener("click", (e) => {
    const btn = e.target.closest('[data-act="hl-toggle"]');
    if (!btn) return;
    const open = btn.closest(".lead").classList.toggle("is-open");
    btn.setAttribute("aria-expanded", String(open));
    requestAnimationFrame(() => map.resize());
  });

  barEl?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-mtab]");
    if (btn) setTab(btn.dataset.mtab);
  });
  newsSegEl?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-mnews]");
    if (btn) setNewsSub(btn.dataset.mnews);
  });

  matchMedia("(min-width: 960px)").addEventListener("change", () => {
    const hl = getEl("headline");
    if (hl?.dataset.text != null) renderHeadline(hl, hl.dataset.text);
    if (isDesktop()) {
      onFitStage?.();
      requestAnimationFrame(() => { map.resize(); onSyncPulse?.(); onPillCheck?.(); });
    } else {
      if (state.tab !== "news") { state.tab = "news"; drawer.renderRail(); }
      syncBar();
      cards.render();
      if (active === "globe") requestAnimationFrame(() => { map.resize(); onSyncPulse?.(); });
      onPillCheck?.();
    }
  });

  function locateStory(id, onModeNews) {
    if (!state.ctx?.byId.has(id)) return;
    drawer.sheetClose({ silent: true });
    ensureGlobe();
    if (state.mode !== "news") onModeNews?.();
    state.sel = id;
    map.select(id, drawer.linksOf(id), { fly: true });
    cards.syncToStory(id);
  }

  document.body.dataset.mtab = active;
  document.body.dataset.mnews = newsSub;
  return {
    getTab: () => active,
    setTab,
    syncBar,
    renderCards: () => { cards.render(); if (!isDesktop() && active === "globe") requestAnimationFrame(() => map.resize()); },
    syncCardToStory: (id) => cards.syncToStory(id),
    getCardIds: () => cards.getIds(),
    locateStory,
    ensureGlobe,
    jumpTo,
    resetForEdition,
  };
}
