// 全局点击路由：data-act 优先，其次按声明式选择器规则分发；地图画布上的手势交给 map.js 自己处理。
import { isDesktop, reducedMotion } from "./util.js"; import { FX_KEY, renderBarometer, fitShips } from "./barometer.js";

export function bindRouter({ state, $, map, drawer, panels, mobileTabs, setMode, setRegion, setThread, resetGlobal, renderView, scrollToStage, pulseWrap, setLens, setTopLimit }) {
  const stepStory = (dir) => { const p = drawer.seqPos(state.sel); if (p) drawer.openStory(state.seq[p.i + dir]); };
  const actions = { "touch-done": () => {}, // 地图触屏「完成」由 map.js 自己的监听处理，全局委托忽略
    back: () => drawer.back(),
    prev: () => stepStory(-1),
    next: () => stepStory(1),
    spread: () => { if (state.view.zoom) map.flyTo(state.view.zoom[0], state.view.zoom[1], 2.6); },
    "thread-off": () => setThread(null),
    expand: (el) => { if (state.view.kind === "detail") drawer.openReader(state.view.id, el); },
    "reader-close": () => drawer.closeReader(),
    "locate-story": (el) => mobileTabs.locateStory(Number(el.dataset.id), () => setMode("news")),
    "to-top": () => window.scrollTo({ top: 0, behavior: reducedMotion() ? "auto" : "smooth" }),
  }; const rules = [
    ["[data-tab]", (el) => { state.tab = el.dataset.tab; drawer.renderRail(); }],
    ["[data-lens]", (el) => setLens(el.dataset.lens)],
    ["[data-top-limit]", (el) => setTopLimit(el.dataset.topLimit)],
    ["[data-story]", (el) => {
      // 首屏以下点开（判定：触发元素不在 #stage 内）→ 宽抽屉 / 手机抽屉，页面不滚动
      const id = Number(el.dataset.story); const via = el.closest("#stage") ? "stage" : "page"; let seq = null; const tc = el.closest(".tcards, .rx");
      if (el.closest("#globeCards")) seq = mobileTabs.getCardIds(); else if (tc) seq = [...new Set([...tc.querySelectorAll("[data-story]")].map((b) => Number(b.dataset.story)))];
      else if (el.closest("#catalog")) seq = panels.catalogIds(); else if (el.closest(".th-chips")) seq = drawer.sortIds(drawer.threadIds(drawer.threadById(el.closest(".thread")?.querySelector("[data-thread]")?.dataset.thread)));
      else if (state.view.kind === "list" && el.closest(".rows")) seq = state.view.ids; drawer.openStory(id, { seq, via, trigger: el });
    }],
    ["[data-thread]", (el) => { const onGlobeBtn = !isDesktop() && !!el.closest(".th-h");
      setThread(el.dataset.thread, { scroll: !!el.closest(".sec"), keepView: onGlobeBtn });
    }],
    ["[data-mode]", (el) => { setMode(el.dataset.mode); if (state.region !== "global") setRegion("global"); }],
    ["button[data-view]", (el) => { map.setView(el.dataset.view); renderView(); }],
    ["#autoBtn", () => { map.setAuto(!map.autoOn()); renderView(); }],
    ["[data-region]", (el) => { if (el.dataset.region === "global") resetGlobal(); else setRegion(el.dataset.region); }],
    ["[data-zoom]", (el) => { const z = el.dataset.zoom; if (z === "reset") resetGlobal(); else map.zoomBy(z === "in" ? 1.6 : 1 / 1.6); }],
    ["[data-jump]", (el) => mobileTabs.jumpTo(el.dataset.jump)],
    ["[data-cp]", (el) => { setMode("ships"); scrollToStage(); map.focusChoke(el.dataset.cp); }],
    ["[data-qk]", (el) => { setMode("news"); scrollToStage(); map.focusQuake(state.ed.data.quakes[Number(el.dataset.qk)]); }],
    ["[data-dz]", (el) => { setMode("news"); scrollToStage(); map.focusQuake(state.ed.data.disasters[Number(el.dataset.dz)]); }],
    ["[data-fx]", (el) => { try { localStorage.setItem(FX_KEY, el.dataset.fx === "usd" ? "usd" : "cny"); } catch { /* 忽略 */ }
      // 只重渲染汇率卡，保住其它卡的展开状态
      const tmp = document.createElement("div"); tmp.innerHTML = renderBarometer(state.ed, map.geo()); const next = tmp.querySelector("#baro-fx"), cur = $("baro-fx"); if (next && cur) cur.replaceWith(next); fitShips();
    }],
    ["#pulseToggle", (el) => { const paused = pulseWrap.classList.toggle("is-paused"); const label = paused ? "继续行情滚动" : "暂停行情滚动";
      el.setAttribute("aria-label", label); el.title = label;
    }],
    ["[data-expand]", (el) => { const card = el.closest(".tile"); const open = card.classList.toggle("open"); el.dataset.label ??= el.textContent;
      el.textContent = open ? "收起" : el.dataset.label; if (!open && card.id === "baro-ships") fitShips();
    }],
  ];
  document.addEventListener("click", (e) => { const t = e.target; if (t.closest(".globe-cv")) return;
    const act = t.closest("[data-act]"); if (act) { actions[act.dataset.act]?.(act, e); return; }
    for (const [sel, fn] of rules) { const el = t.closest(sel);
      if (el) { fn(el, e); return; }
    }
  });
}
