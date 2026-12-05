// 手机地球首屏底部横向联动要闻卡（当前视角前 5 / 前 10）：原生 CSS Scroll Snap 滑轨 + 滑卡实时飞转地球 + 点卡直达全屏详情。
import { picHTML } from "./detail.js";
import { CAT, REGION_ZH, ccls, catOf, esc, icon, isDesktop, oneSentence, scrollBehavior, usefulWhy, LENS_SPEC, lensOf, topLimitOf, lensScore, lensControls } from "./util.js";
import { storyTimeHTML } from "./timefmt.js";

// 纯函数：按当前主线 / 地区 / 全局状态产出卡片列表，供组件与 Node 回归测试共用。
// 全局取 ctx.top（main.js 已按视角与条数算好），topLimit 再兜一次上限。
export function buildCardDeck({ ctx, region = "global", thread = null, lens = ctx?.lens, topLimit = ctx?.topLimit, sortIds, threadById, threadIds } = {}) {
  const zh = LENS_SPEC[lensOf(lens)].zh, n = topLimitOf(topLimit);
  if (!ctx?.stories?.length) return { label: zh, items: [], total: 0, kind: "top" };
  const { byId, top, stories } = ctx;
  if (thread && threadById && threadIds) {
    const th = threadById(thread);
    const ids = th ? (sortIds ? sortIds(threadIds(th)) : threadIds(th)) : [];
    if (th && ids.length) {
      return {
        label: th.name,
        items: ids.slice(0, 6).map((id) => byId.get(id)).filter(Boolean),
        total: ids.length,
        kind: "thread",
        threadId: th.id,
      };
    }
  }
  if (region && region !== "global") {
    const rg = REGION_ZH[region] || region;
    const inRg = stories.filter((s) => s.region === region);
    const ids = sortIds ? sortIds(inRg.map((s) => s.id)) : inRg.map((s) => s.id);
    return {
      label: `${rg}要闻`,
      items: ids.slice(0, n).map((id) => byId.get(id)).filter(Boolean),
      total: inRg.length,
      kind: "region",
    };
  }
  const leadIds = top?.length ? top : stories.map((s) => s.id);
  const items = leadIds.slice(0, n).map((id) => byId.get(id)).filter(Boolean);
  return {
    label: `${zh}前 ${items.length}`,
    items,
    total: stories.length,
    kind: "top",
  };
}

export function createMobileCards({ el, state, map, drawer, onOpenAll, onOpenThreads }) {
  if (!el) return { render() {}, syncToStory() {} };
  let slides = [];
  let deck = null;
  let activeIdx = 0;
  let settledIdx = 0;
  let pendingIdx = null;
  let rafId = 0;
  let settleTimer = 0;
  let programmatic = false;
  let progTimer = 0;

  const trackEl = () => el.querySelector(".gc-track");
  const statusEl = () => el.querySelector("[data-gc-status]");
  const dotEls = () => [...el.querySelectorAll("[data-gc-dot]")];

  function markActive(idx) {
    activeIdx = idx;
    dotEls().forEach((b, i) => b.setAttribute("aria-current", String(i === idx)));
  }

  function nearestIdx(track) {
    if (!track || !slides.length) return 0;
    const pad = parseFloat(getComputedStyle(track).paddingLeft) || 0;
    const x = track.scrollLeft + pad;
    let best = 0;
    let dist = Infinity;
    for (let i = 0; i < slides.length; i++) {
      const d = Math.abs(slides[i].offsetLeft - x);
      if (d < dist) { dist = d; best = i; }
    }
    return best;
  }

  function focusGlobeForSlide(idx) {
    if (isDesktop() || document.body.dataset.mtab !== "globe" || state.mode !== "news") return;
    const item = deck?.items?.[idx];
    if (!item) return;
    map.select(item.id, drawer.linksOf(item.id), { fly: true });
  }

  function announce(idx) {
    const st = statusEl();
    if (!st || !deck?.items?.length) return;
    const item = deck.items[idx];
    st.textContent = item
      ? `第 ${idx + 1} 件，共 ${deck.items.length} 件：${item.title}`
      : `查看全部 ${deck.total} 件要闻`;
  }

  function handleSettle(explicitSlide = null) {
    const track = trackEl();
    if (!track || !slides.length) return;
    const idx = explicitSlide ? slides.indexOf(explicitSlide) : nearestIdx(track);
    if (idx < 0) return;
    const wasProgrammatic = programmatic;
    pendingIdx = null;
    markActive(idx);
    if (idx !== settledIdx) {
      settledIdx = idx;
      if (!wasProgrammatic) {
        announce(idx);
        focusGlobeForSlide(idx);
      }
    }
  }

  function scrollToIdx(idx, { silent = false, fly = false } = {}) {
    const track = trackEl();
    const slide = slides[idx];
    if (!track || !slide) return;
    const pad = parseFloat(getComputedStyle(track).paddingLeft) || 0;
    const left = Math.max(0, slide.offsetLeft - pad);
    pendingIdx = idx;
    markActive(idx);
    programmatic = silent;
    clearTimeout(progTimer);
    if (silent) progTimer = setTimeout(() => { programmatic = false; }, 420);
    track.scrollTo({ left, behavior: silent ? "auto" : scrollBehavior() });
    settledIdx = idx;
    if (!silent) announce(idx);
    if (fly) focusGlobeForSlide(idx);
  }

  function bindTrack(track) {
    const hasSnapChange = "onscrollsnapchange" in HTMLElement.prototype;
    const hasScrollEnd = "onscrollend" in window;

    track.addEventListener("scroll", () => {
      if (pendingIdx != null) return;
      if (!rafId) {
        rafId = requestAnimationFrame(() => {
          rafId = 0;
          const idx = nearestIdx(track);
          if (idx !== activeIdx) markActive(idx);
        });
      }
      if (!hasSnapChange && !hasScrollEnd) {
        clearTimeout(settleTimer);
        settleTimer = setTimeout(() => handleSettle(), 140);
      }
    }, { passive: true });

    if (hasSnapChange) {
      track.addEventListener("scrollsnapchange", (e) => handleSettle(e.snapTargetInline || null));
    } else if (hasScrollEnd) {
      track.addEventListener("scrollend", () => handleSettle());
    }
  }

  function render() {
    if (!state.ctx || state.mode !== "news") {
      el.hidden = true;
      el.innerHTML = "";
      slides = [];
      deck = null;
      return;
    }
    deck = buildCardDeck({
      ctx: state.ctx,
      region: state.region,
      thread: state.thread,
      lens: state.lens,
      topLimit: state.topLimit,
      sortIds: drawer.sortIds,
      threadById: drawer.threadById,
      threadIds: drawer.threadIds,
    });
    if (!deck.items.length) {
      el.hidden = true;
      el.innerHTML = "";
      slides = [];
      return;
    }
    const { items, total, kind, label } = deck;
    const isTop = kind === "top";
    const cardsHtml = items.map((s, i) => {
      const cat = CAT[catOf(s.cat)];
      const rank = isTop ? `<span class="gc-rank">${i + 1}</span>` : `<i class="dotc" aria-hidden="true"></i>`;
      const lead = oneSentence(s.brief, 52); const imp = lensScore(s, state.lens); const why = usefulWhy(s.why);
      return `<article class="gc-slide" role="group" aria-roledescription="slide" aria-label="第 ${i + 1} 件，共 ${items.length} 件" data-idx="${i}" data-story-id="${s.id}">
        <button type="button" class="gc-card ${ccls(s.cat)}" data-story="${s.id}">
          <span class="gc-top">${rank}<span class="gc-cat">${esc(cat)}</span>${imp != null ? `<span class="gc-imp num">重要度 ${(imp / 10).toFixed(1)}</span>` : ""}${s.place ? `<span class="gc-place">${esc(s.place)}</span>` : ""}${storyTimeHTML(s, { latestEdition: state.ctx.isLatest, className: "gc-time story-time num" })}<span class="gc-pos num">${i + 1} / ${items.length}</span></span>
          <span class="gc-row"><span class="gc-t">${esc(s.title)}</span>${picHTML(s, { cls: "gc-pic" })}</span>
          ${lead ? `<span class="gc-b">${esc(lead)}</span>` : ""}
          ${why ? `<span class="gc-why"><em>影响</em>${esc(oneSentence(why, 40))}</span>` : ""}
        </button>
      </article>`;
    }).join("");

    const moreSub = kind === "thread" ? "查看主线进展与往期回顾" : `浏览${kind === "region" ? label : "全部要闻"}、热榜与搜索`;
    const moreCard = `<article class="gc-slide gc-slide-more" role="group" aria-roledescription="slide" aria-label="查看全部要闻" data-idx="${items.length}">
      <button type="button" class="gc-card gc-more" data-gc-all="${kind === "thread" ? "threads" : "feed"}">
        <span class="gc-more-h"><b>${kind === "thread" ? "全部主线" : "全部要闻"}</b><span class="num">${total} 件</span></span>
        <span class="gc-more-s">${esc(moreSub)}</span>
        <span class="gc-more-cta">全屏浏览${icon("chevR", 15)}</span>
      </button>
    </article>`;

    const dotsHtml = items.map((s, i) =>
      `<button type="button" class="gc-dot" data-gc-dot="${i}" aria-label="第 ${i + 1} 件：${esc(s.title)}" aria-current="${i === 0}"></button>`).join("");

    el.setAttribute("aria-label", label);
    // 视角 / 条数切换只在全局与地区卡片流出现；主线卡片流与它无关
    const ctl = kind === "thread" ? "" : lensControls(state.lens, state.topLimit, "gc-ctl");
    el.innerHTML = `${ctl}<div class="gc-track" tabindex="0" role="group" aria-label="${esc(label)}卡片">${cardsHtml}${moreCard}</div>
      <div class="gc-foot">
        <span class="gc-ctx">${isTop ? "" : esc(label)}</span>
        <nav class="gc-dots${items.length > 6 ? " is-dense" : ""}" aria-label="选择要闻卡片">${dotsHtml}</nav>
        <button type="button" class="gc-all-btn" data-gc-all="${kind === "thread" ? "threads" : "feed"}">全部 <span class="num">${total}</span>${icon("chevR", 14)}</button>
      </div>
      <p class="sr" role="status" aria-live="polite" data-gc-status></p>`;
    el.hidden = false;
    activeIdx = 0;
    settledIdx = 0;
    pendingIdx = null;
    const track = trackEl();
    slides = [...track.querySelectorAll(".gc-slide")];
    bindTrack(track);
  }

  function syncToStory(id) {
    if (!deck?.items?.length || el.hidden) return;
    const idx = deck.items.findIndex((s) => s.id === id);
    if (idx >= 0 && idx !== activeIdx) scrollToIdx(idx, { silent: true, fly: false });
  }

  el.addEventListener("click", (e) => {
    const dot = e.target.closest("[data-gc-dot]");
    if (dot) {
      const idx = Number(dot.dataset.gcDot);
      if (Number.isInteger(idx)) scrollToIdx(idx, { silent: false, fly: true });
      return;
    }
    const all = e.target.closest("[data-gc-all]");
    if (all) {
      if (all.dataset.gcAll === "threads") onOpenThreads?.();
      else onOpenAll?.();
    }
  });

  return { render, syncToStory, getIds: () => deck?.items?.map((s) => s.id) || [] };
}
