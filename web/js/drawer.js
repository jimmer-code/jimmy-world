// 右栏 / 宽阅读抽屉 / 手机底部抽屉：三容器详情栈、手势与响应式交接。
import { isDesktop, reducedMotion, writeHash } from "./util.js";
import { renderDetail, renderList } from "./detail.js";

export function createDrawer({ state, map, panels, els, onThreadClear, onModeNews, onStoryStep }) {
  const { railEl, sheetEl, sheetBody, scrim, readerEl, readerBody, readerScrim, archiveModal } = els;
  const ctxFor = (host) => ({ ...state.ctx, host });
  const linksOf = (id) => (state.ed.links || []).filter((l) => l.a === id || l.b === id).map((l) => [id, l.a === id ? l.b : l.a]);
  const threadById = (tid) => (state.ed.threads || []).find((t) => t.id === tid);
  const threadIds = (t) => (t?.story_ids || []).filter((id) => state.ctx.byId.has(id));
  /* ---------- 工具 ---------- */
  function sortIds(ids) {
    const { byId, topRank } = state.ctx;
    return [...ids].sort((a, b) => {
      const ra = topRank.has(a) ? topRank.get(a) : 99;
      const rb = topRank.has(b) ? topRank.get(b) : 99;
      return ra - rb || (byId.get(b)?.imp || 0) - (byId.get(a)?.imp || 0);
    });
  }
  // 主线弧线：主线内部的关联；主线内没有关联时，从最重要的那件连到其余各件
  function threadArcs(ids) {
    const set = new Set(ids);
    const arcs = (state.ed.links || []).filter((l) => set.has(l.a) && set.has(l.b)).map((l) => [l.a, l.b]);
    if (arcs.length || ids.length < 2) return arcs;
    const [lead, ...rest] = sortIds(ids);
    return rest.map((id) => [lead, id]);
  }

  /* ---------- 右侧栏 / 抽屉 ---------- */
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
    sheetBody.querySelector(".v-body")?.scrollTo?.(0, 0);
    if (!was) { sheetEl.classList.remove("open"); requestAnimationFrame(() => requestAnimationFrame(() => sheetEl.classList.add("open"))); }
    document.body.classList.add("sheet-on");
  }
  function sheetClose({ silent = false } = {}) {
    if (sheetEl.hidden) return;
    sheetEl.classList.remove("open");
    sheetEl.hidden = true;
    scrim.hidden = true;
    document.body.classList.remove("sheet-on");
    if (!silent) {
      const leaving = state.view;
      state.view = { kind: "tabs" };
      state.stack = [];
      if (leaving.kind === "list" && leaving.country) map.setCountry(null);
      if (leaving.kind === "list" && leaving.thread) onThreadClear?.({ keepView: true });
      clearSelection();
    }
  }
  sheetEl.querySelector(".sheet-x").addEventListener("click", () => sheetClose());
  scrim.addEventListener("click", () => sheetClose());
  // 全屏阅读页顶部下拉关闭：在顶栏空白处或正文滚动到顶部时向下拖出阈值即可平滑收起
  (function bindSheetDrag() {
    let drag = null;
    sheetEl.addEventListener("pointerdown", (e) => {
      if (e.button > 0 || e.target.closest("button, a, input, summary, details")) return;
      const inBar = !!e.target.closest(".v-bar");
      const vBody = sheetBody.querySelector(".v-body");
      if (!inBar && (!vBody || vBody.scrollTop > 2)) return;
      drag = { id: e.pointerId, x0: e.clientX, y0: e.clientY, dy: 0, t: e.timeStamp, active: false, inBar };
    });
    sheetEl.addEventListener("pointermove", (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const dy = e.clientY - drag.y0;
      const dx = Math.abs(e.clientX - drag.x0);
      if (!drag.active) {
        if (dy < 10) return;
        if (!drag.inBar && dy < dx * 1.4) { drag = null; return; }
        drag.active = true;
        sheetEl.classList.add("dragging");
      }
      drag.dy = Math.max(0, dy);
      sheetEl.style.transform = `translateY(${drag.dy}px)`;
    });
    const end = (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const d = drag;
      drag = null;
      if (!d.active) return;
      const fast = d.dy / Math.max(1, e.timeStamp - d.t) > 0.55;
      sheetEl.classList.remove("dragging");
      sheetEl.style.transform = "";
      if (d.dy > 105 || (fast && d.dy > 32)) sheetClose();
    };
    sheetEl.addEventListener("pointerup", end);
    sheetEl.addEventListener("pointercancel", end);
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
    map.select(id, linksOf(id), { fly: false });  // 标出位置但地球不飞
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
    if (state.mode !== "news") onModeNews?.();
    if (state.thread && !threadIds(threadById(state.thread)).includes(id)) onThreadClear?.({ keepView: true });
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
        openReader(id, trigger);  // sel / 栈在 openReader 里处理（先暂存再改）
        return;
      } else {
        state.sel = id;
        map.select(id, linksOf(id));
        if (state.view.kind !== "detail") state.stack.push(state.view);
        state.view = { kind: "detail", id, container: "rail" };
        renderRail();
      }
    } else {
      const fromSheet = !sheetEl.hidden;
      if (fromSheet && state.view.kind !== "detail") state.stack.push(state.view);
      else if (!fromSheet) state.stack = [];
      state.sel = id;
      map.select(id, linksOf(id), { fly: document.body.dataset.mtab === "globe" });
      state.view = { kind: "detail", id, container: "sheet" };
      sheetOpen(renderDetail(s, { ...ctxFor("sheet"), pos: seqPos(id), hasBack: state.stack.length > 0 }));
      onStoryStep?.(id);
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
      const fromSheet = !sheetEl.hidden;
      if (fromSheet && (state.view.kind !== "list" || state.view.thread !== v.thread || state.view.country !== v.country)) state.stack.push(state.view);
      else if (!fromSheet) state.stack = [];
      v.container = "sheet";
      state.view = v;
      clearSelection();
      sheetOpen(renderList(v, { ...ctxFor("sheet"), hasBack: state.stack.length > 0 }));
    }
  }

  function back() {
    // 手机抽屉返回：弹一层回列表 / 上一详情；栈空关抽屉
    if (!isDesktop()) {
      if (!state.stack.length) { sheetClose(); return; }
      const leaving = state.view;
      state.view = state.stack.pop() || { kind: "tabs" };
      if (leaving.kind === "detail") clearSelection();
      if (leaving.kind === "list" && leaving.country && !(state.view.kind === "list" && state.view.country)) map.setCountry(null);
      if (leaving.kind === "list" && leaving.thread && state.view.kind !== "detail") onThreadClear?.({ keepView: true });
      if (state.view.kind === "detail") {
        const s = state.ctx.byId.get(state.view.id);
        if (s) {
          state.sel = s.id;
          map.select(s.id, linksOf(s.id), { fly: false });
          sheetOpen(renderDetail(s, { ...ctxFor("sheet"), pos: seqPos(s.id), hasBack: state.stack.length > 0 }));
          return;
        }
      } else if (state.view.kind === "list") {
        sheetOpen(renderList(state.view, { ...ctxFor("sheet"), hasBack: state.stack.length > 0 }));
        return;
      }
      sheetClose();
      return;
    }
    // 宽抽屉里返回：弹一层；栈空就关抽屉、还回右栏
    if (state.reader.open && !state.stack.length) { closeReader(); return; }
    const leaving = state.view;
    state.view = state.stack.pop() || { kind: "tabs" };
    if (state.reader.open && state.view.kind === "tabs") { closeReader(); return; }
    if (leaving.kind === "detail") clearSelection();
    if (leaving.kind === "list" && leaving.country && !(state.view.kind === "list" && state.view.country)) map.setCountry(null);
    if (leaving.kind === "list" && leaving.thread && state.view.kind !== "detail") onThreadClear?.({ keepView: true });
    if (state.view.kind === "detail") { const id = state.view.id; state.view = state.stack.pop() || { kind: "tabs" }; openStory(id); return; }
    if (state.reader.open) renderReader(); else renderRail();
  }

  document.addEventListener("keydown", (e) => {
    if (archiveModal.open || document.querySelector("dialog[open]") || e.target.closest?.("input, select, textarea")) return;
    if (e.key === "Escape") {
      if (state.reader.open) back();
      else if (!sheetEl.hidden) sheetClose();
      else if (state.view.kind !== "tabs") back();
      else if (state.thread) onThreadClear?.();
      map.hideTip();
    } else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && state.sel != null) {
      const p = seqPos(state.sel);
      const j = p ? p.i + (e.key === "ArrowRight" ? 1 : -1) : -1;
      if (p && j >= 0 && j < p.n) openStory(state.seq[j]);
    }
  });

  let wasDesk = isDesktop();
  function bindResponsiveHandoff() {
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
  }

  return { renderRail, renderReader, openReader, closeReader, sheetOpen, sheetClose, clearSelection, openStory, openList, back, seqPos, bindResponsiveHandoff, ctxFor, sortIds, linksOf, threadById, threadIds, threadArcs };
}
