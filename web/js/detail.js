// 事件详情：桌面在地图右侧浮层，手机是底部抽屉（可上拉、下拉关闭）。
import { CAT, esc, sev, color, fmtClock, fmtDay } from "./util.js";

export function createDetail(el, { onPick, onClose }) {
  let open = false;
  let lastDrag = 0;

  el.addEventListener("click", (e) => {
    if (e.target.closest(".d-close, .d-back")) { onClose(); return; }
    const b = e.target.closest("[data-rel]");
    if (b) onPick(Number(b.dataset.rel));
  });

  function show(s, { links, threads, byId }) {
    const [sv, sc] = sev(s.imp);
    const related = (links || [])
      .filter((l) => l.a === s.id || l.b === s.id)
      .map((l) => ({ other: byId.get(l.a === s.id ? l.b : l.a), reason: l.reason }))
      .filter((r) => r.other);
    const thread = (threads || []).find((t) => t.id === s.thread);
    const srcs = (s.sources || []).map((x) =>
      `<a class="${x.zh ? "zh" : ""}" href="${esc(x.url)}" target="_blank" rel="noopener noreferrer" title="${esc(x.title)}">${esc(x.name)}${x.zh ? " · 中文全文" : ""}</a>`).join("");
    const firstSeen = s.first_seen ? `${fmtDay(s.first_seen)} ${fmtClock(s.first_seen)}` : "";

    el.innerHTML = `
      <div class="drawer-handle" aria-hidden="true"><i></i></div>
      <button class="d-close" type="button" aria-label="关闭详情">×</button>
      <div class="d-scroll">
        <button class="d-back" type="button">← 返回</button>
        <div class="d-kicker">
          <span class="sev" style="background:${sc}">${sv}</span>
          <span class="cat" style="color:${color(s.cat)}">${esc(CAT[s.cat] || "")}</span>
          <span class="place">${esc(s.place)}</span>
        </div>
        <h2 class="d-title">${esc(s.title)}</h2>
        <p class="d-brief">${esc(s.brief)}</p>
        ${s.why ? `<div class="d-why"><span class="d-label">跟我们的关系</span><span>${esc(s.why)}</span></div>` : ""}
        ${thread ? `<div class="d-thread">主线：<b>${esc(thread.name)}</b><div>${esc(thread.note)}</div></div>` : ""}
        ${related.length ? `<div class="d-rel"><span class="d-label">连在一起的事</span>${related.map((r) =>
          `<button type="button" data-rel="${r.other.id}"><em>${esc(r.reason)}</em><span>${esc(r.other.title)}</span></button>`).join("")}</div>` : ""}
        ${srcs ? `<div class="d-src"><span class="d-label">报道来源${s.n && s.n > (s.sources || []).length ? ` · 共 ${s.n} 篇` : ""}</span><div class="srcs">${srcs}</div></div>` : ""}
        ${firstSeen ? `<div class="d-count mono">第一次出现在 ${firstSeen} 这一版</div>` : ""}
      </div>`;

    el.hidden = false;
    el.classList.remove("expanded");
    el.style.transform = "";
    el.querySelector(".d-scroll").scrollTop = 0;
    open = true;
    lockScroll();
    bindDrag();
  }

  function hide() {
    el.hidden = true;
    el.style.transform = "";
    el.classList.remove("expanded");
    open = false;
    lockScroll();
  }

  function lockScroll() {
    const narrow = window.matchMedia("(max-width: 760px)").matches;
    document.body.classList.toggle("no-scroll", open && narrow);
  }

  function bindDrag() {
    const handle = el.querySelector(".drawer-handle");
    if (!handle) return;
    let drag = null;
    let moved = false;

    handle.addEventListener("pointerdown", (e) => {
      if (window.innerWidth > 760) return;
      drag = { y0: e.clientY, dy: 0, id: e.pointerId };
      moved = false;
      handle.setPointerCapture?.(e.pointerId);
      el.classList.add("dragging");
    });
    handle.addEventListener("pointermove", (e) => {
      if (!drag) return;
      drag.dy = e.clientY - drag.y0;
      if (Math.abs(drag.dy) > 8) moved = true;
      if (drag.dy > 0) el.style.transform = `translateY(${drag.dy}px)`;
    });
    const end = () => {
      if (!drag) return;
      const dy = drag.dy;
      drag = null;
      el.classList.remove("dragging");
      el.style.transform = "";
      if (dy > 120 || (dy > 45 && !moved)) onClose();
      else if (dy < -70) el.classList.toggle("expanded");
      if (moved) lastDrag = Date.now();
    };
    handle.addEventListener("pointerup", end);
    handle.addEventListener("pointercancel", end);
    handle.addEventListener("click", () => {
      if (Date.now() - lastDrag < 350) return;
      if (window.innerWidth <= 760) el.classList.toggle("expanded");
    });
  }

  window.addEventListener("resize", () => { if (open) lockScroll(); });

  return { show, hide, get isOpen() { return open; } };
}
