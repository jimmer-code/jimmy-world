// 手机端底部 Tab Bar 分页控制器（仅 <960px 生效；≥960px 桌面长页完全不变）。
// 五格分页：地球（默认首屏，满屏 100dvh 不滚动）/ 要闻 / 市场 / 主线 / 数据。
import { isDesktop, reducedMotion, esc, icon, REGION_ZH } from "./util.js";

export const MOBILE_TABS = [
  { id: "globe", zh: "地球", ic: "globe" },
  { id: "news", zh: "要闻", ic: "news" },
  { id: "market", zh: "市场", ic: "trend" },
  { id: "threads", zh: "主线", ic: "branch" },
  { id: "data", zh: "数据", ic: "layers" },
];

// 站内跳转目标 ID → 归属手机 Tab；供脉搏条、右栏跳转按钮统一复用
export function tabForTarget(id) {
  if (!id) return "globe";
  if (id === "stage" || id === "map") return "globe";
  if (id === "rail" || id === "sec-all") return "news";
  if (id === "sec-briefing" || id === "mkt-live" || id === "baro-ashare" || id === "baro-calendar" || id === "baro-fed") return "market";
  if (id === "sec-threads") return "threads";
  if (id === "sec-baro" || id.startsWith("baro-")) return "data";
  return "globe";
}

// 总述切成「首句 + 其余」：手机地球页只露完整首句 + 「全文」按钮，避免两行截断出半截省略号。
// 桌面（≥960px）仍写纯文本（span 边界会改变中文标点挤压，差 1px 也不要），跨断点时重渲染。返回 [首句, 分隔标点, 其余]。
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
  el.closest(".lead")?.classList.remove("is-open");
  if (isDesktop()) { el.textContent = text || ""; return; }
  el.innerHTML = b
    ? `<span class="hl-a">${esc(a)}</span><span class="hl-p">${esc(p)}</span><span class="hl-b">${esc(b)}</span>`
      + `<button type="button" class="hl-more" data-act="hl-toggle" aria-expanded="false"><span class="hl-more-l">全文</span>${icon("chevD", 13)}</button>`
    : esc(a);
}

export function createMobileTabs({
  state, getEl, map, drawer, onResetGlobal, onSyncPulse, onFitStage, onPillCheck,
}) {
  const barEl = getEl("mtabBar");
  const peekEl = getEl("globePeek");
  const wrapEl = document.querySelector("main.wrap");
  const scrollPos = new Map();
  let active = "globe";

  const tabVisible = (id) => {
    if (id === "globe" || id === "news") return true;
    if (id === "market") return !getEl("sec-briefing")?.hidden;
    if (id === "threads") return !getEl("sec-threads")?.hidden;
    if (id === "data") return !getEl("sec-baro")?.hidden;
    return false;
  };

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
  }

  // 地球首屏底部「今日要闻」把手：显示当前主线 / 地区 / 头条摘要，点按或上拉直接打开底部抽屉
  function renderPeek() {
    if (!peekEl || !state.ctx) return;
    const { byId, top, stories } = state.ctx;
    let label = "今日五件大事";
    let title = "";
    let count = top.length;
    if (state.thread) {
      const th = drawer.threadById(state.thread);
      const ids = th ? drawer.threadIds(th) : [];
      if (th && ids.length) {
        label = "当前主线";
        title = th.name;
        count = ids.length;
      }
    } else if (state.region !== "global") {
      const rg = REGION_ZH[state.region] || state.region;
      const inRg = stories.filter((s) => s.region === state.region);
      label = `${rg}要闻`;
      title = inRg[0]?.title || "这一地区今天没有大事";
      count = inRg.length;
    } else {
      const lead = byId.get(top[0]) || stories[0];
      title = lead?.title || "查看今日五件大事";
      count = top.length || stories.length;
    }
    // 两行：上行「标签 · N 件」小字，下行标题占满整宽，不再被标签和件数挤成半截
    peekEl.innerHTML = `<span class="gp-grip" aria-hidden="true"></span>
      <span class="gp-row">
        <span class="gp-txt">
          <span class="gp-cap"><span class="gp-tag">${esc(label)}</span><span class="gp-n"><span class="num">${count}</span> 件</span></span>
          <span class="gp-title">${esc(title)}</span>
        </span>
        ${icon("chevR", 16, "gp-ic")}
      </span>`;
    peekEl.setAttribute("aria-label", `${label}，${count} 件：${title}。点按或上滑展开`);
    peekEl.hidden = !stories.length;
  }

  function openPeekSheet() {
    if (!state.ctx || isDesktop()) return;
    if (state.thread) {
      const th = drawer.threadById(state.thread);
      const ids = th ? drawer.threadIds(th) : [];
      if (th && ids.length) {
        drawer.openList({ title: th.name, note: th.note, ids: drawer.sortIds(ids), thread: th.id });
        return;
      }
    }
    if (state.region !== "global") {
      const rg = REGION_ZH[state.region] || state.region;
      const ids = drawer.sortIds(state.ctx.stories.filter((s) => s.region === state.region).map((s) => s.id));
      if (ids.length) { drawer.openList({ title: `${rg}要闻`, ids }); return; }
    }
    const ids = state.ctx.top.length ? state.ctx.top : state.ctx.stories.slice(0, 5).map((s) => s.id);
    if (ids.length) drawer.openList({ title: "今日五件大事", ids });
  }

  function setTab(id, { scrollTop = null } = {}) {
    if (!tabVisible(id)) id = "globe";
    const same = id === active;
    if (same) {
      if (!isDesktop()) {
        if (id === "globe") onResetGlobal?.();
        else wrapEl?.scrollTo({ top: 0, behavior: reducedMotion() ? "auto" : "smooth" });
      }
      return;
    }
    if (!isDesktop() && wrapEl && active !== "globe") scrollPos.set(active, wrapEl.scrollTop);
    // 切换 Tab 时顺手收起手机抽屉，避免详情压在新分页上
    if (!isDesktop()) drawer.sheetClose({ silent: true });
    // 手机「要闻」页签固定展示「要闻」榜单（市场/主线已有独立 Tab）
    if (!isDesktop() && id === "news" && state.tab !== "news") {
      state.tab = "news";
      drawer.renderRail();
    }
    active = id;
    syncBar();
    if (!isDesktop()) {
      if (id === "globe") {
        if (wrapEl) wrapEl.scrollTop = 0;
        map.resize();
        requestAnimationFrame(() => { map.resize(); onSyncPulse?.(); });
      } else if (wrapEl) {
        wrapEl.scrollTop = scrollTop != null ? scrollTop : (scrollPos.get(id) || 0);
      }
    }
  }

  function ensureGlobe() {
    if (isDesktop()) return false;
    if (active !== "globe") {
      setTab("globe");
      return true;
    }
    return false;
  }

  function jumpTo(targetId) {
    const el = getEl(targetId);
    if (!el) return;
    drawer.sheetClose({ silent: true });
    if (isDesktop()) {
      el.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });
      return;
    }
    const dest = tabForTarget(targetId);
    if (dest !== active) setTab(dest, { scrollTop: 0 });
    if (dest !== "globe") {
      requestAnimationFrame(() => {
        if (targetId === "rail" || targetId === "sec-briefing" || targetId === "sec-threads" || targetId === "sec-baro") {
          wrapEl?.scrollTo({ top: 0, behavior: reducedMotion() ? "auto" : "smooth" });
        } else {
          el.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });
        }
      });
    }
  }

  function resetForEdition() {
    scrollPos.clear();
    if (!isDesktop() && state.tab !== "news") state.tab = "news";
    syncBar();
    renderPeek();
  }

  // 把手交互：点击或向上轻滑 22px 以上即可拉起「今日五件大事」底部抽屉
  if (peekEl) {
    let drag = null;
    let skipClick = false;
    peekEl.addEventListener("pointerdown", (e) => {
      if (e.button > 0) return;
      drag = { y0: e.clientY, fired: false };
    });
    peekEl.addEventListener("pointermove", (e) => {
      if (!drag || drag.fired) return;
      if (drag.y0 - e.clientY > 22) {
        drag.fired = true;
        skipClick = true;
        openPeekSheet();
      }
    });
    peekEl.addEventListener("pointerup", () => { drag = null; });
    peekEl.addEventListener("pointercancel", () => { drag = null; });
    peekEl.addEventListener("click", () => {
      if (skipClick) { skipClick = false; return; }
      openPeekSheet();
    });
  }

  // 地区栏放不下时加 is-overflow（右缘渐隐提示可横滑），滑到底去掉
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

  // 总述「全文 / 收起」：只在手机地球页可见，展开后地球按剩余高度自动缩放
  document.querySelector(".lead")?.addEventListener("click", (e) => {
    const btn = e.target.closest('[data-act="hl-toggle"]');
    if (!btn) return;
    const open = btn.closest(".lead").classList.toggle("is-open");
    btn.setAttribute("aria-expanded", String(open));
    btn.querySelector(".hl-more-l").textContent = open ? "收起" : "全文";
  });

  if (barEl) {
    barEl.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-mtab]");
      if (btn) setTab(btn.dataset.mtab);
    });
  }

  // 跨 960px 断点切换时恢复布局与地球尺寸
  matchMedia("(min-width: 960px)").addEventListener("change", () => {
    const hl = getEl("headline");
    if (hl?.dataset.text != null) renderHeadline(hl, hl.dataset.text);
    if (isDesktop()) {
      onFitStage?.();
      requestAnimationFrame(() => { map.resize(); onSyncPulse?.(); onPillCheck?.(); });
    } else {
      if (state.tab !== "news") { state.tab = "news"; drawer.renderRail(); }
      syncBar();
      renderPeek();
      if (active === "globe") requestAnimationFrame(() => { map.resize(); onSyncPulse?.(); });
      onPillCheck?.();
    }
  });

  document.body.dataset.mtab = active;
  return {
    getTab: () => active,
    setTab,
    syncBar,
    renderPeek,
    ensureGlobe,
    jumpTo,
    resetForEdition,
  };
}
