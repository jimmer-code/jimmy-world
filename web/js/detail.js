// 事件详情与地点列表：只产出 HTML，桌面放进右侧栏，手机放进底部抽屉；点击由 main.js 统一委托处理。
import { CAT, STATUS, esc, sev, ccls, catOf, usefulWhy, oneSentence } from "./util.js";

const KIND_ZH = { cause: "因果相关", same_thread: "同一主线", market: "市场联动", response: "回应" };

export function badges(s, status, { place = true } = {}) {
  const sv = sev(s.imp);
  const stt = status?.get(s.id);
  return `<div class="badges">
    ${sv ? `<span class="b-sev ${sv.cls}">${sv.zh}</span>` : ""}
    <span class="b-cat ${ccls(s.cat)}">${esc(CAT[catOf(s.cat)])}</span>
    ${stt ? `<span class="b-st st-${stt}">${STATUS[stt]}</span>` : ""}
    ${place && s.place ? `<span class="b-place">${esc(s.place)}</span>` : ""}
  </div>`;
}

export function relatedOf(s, links, byId) {
  return (links || [])
    .filter((l) => l.a === s.id || l.b === s.id)
    .map((l) => ({ other: byId.get(l.a === s.id ? l.b : l.a), reason: l.reason, kind: l.kind }))
    .filter((r) => r.other);
}

export function renderDetail(s, ctx) {
  const { byId, links, threads, status, pos, host, topRank } = ctx;
  const related = relatedOf(s, links, byId);
  const thread = (threads || []).find((t) => t.id === s.thread);
  const why = usefulWhy(s.why);
  const srcs = [...(s.sources || [])].filter((x) => x && (x.url || x.name))
    .sort((a, b) => Number(!!b.zh) - Number(!!a.zh));
  const more = Number(s.n) > srcs.length ? Number(s.n) : 0;
  const rank = topRank?.has(s.id) ? topRank.get(s.id) + 1 : null;

  const nav = pos && pos.n > 1 ? `
    <div class="nav-pn">
      <button type="button" class="ib" data-act="prev" aria-label="上一件"${pos.i <= 0 ? " disabled" : ""}>‹</button>
      <span class="mono">${pos.i + 1}/${pos.n}</span>
      <button type="button" class="ib" data-act="next" aria-label="下一件"${pos.i >= pos.n - 1 ? " disabled" : ""}>›</button>
    </div>` : "";

  return `
  <div class="v-bar">
    ${host === "rail" ? `<button type="button" class="back" data-act="back"><span aria-hidden="true">←</span>返回</button>` : "<span></span>"}
    ${nav}
  </div>
  <article class="v-body detail ${ccls(s.cat)}">
    ${badges(s, status)}
    <h2 class="d-title">${rank ? `<span class="d-rank">${rank}</span>` : ""}${esc(s.title)}</h2>
    <p class="d-brief">${esc(s.brief)}</p>
    ${why ? `<section class="d-why"><h3 class="d-k">影响</h3><p>${esc(why)}</p></section>` : ""}
    ${thread ? `<button type="button" class="d-thread" data-thread="${esc(thread.id)}">
        <span class="d-k">所属主线</span><span class="d-tn">${esc(thread.name)}</span><span class="d-tnote">${esc(thread.note || "")}</span></button>` : ""}
    ${related.length ? `<div class="d-sec"><h3 class="d-k">相关事件</h3><ul class="d-rel">${related.map((r) => `
        <li><button type="button" class="${ccls(r.other.cat)}" data-story="${r.other.id}">
          <i class="dotc" aria-hidden="true"></i>
          <span class="rel-why">${esc(r.reason || KIND_ZH[r.kind] || "相关")}</span>
          <span class="rel-t">${esc(r.other.title)}</span>
          <span class="rel-p">${esc(r.other.place || "")}</span>
        </button></li>`).join("")}</ul></div>` : ""}
    ${srcs.length ? `<div class="d-sec"><h3 class="d-k">报道来源${more ? `<span class="d-n">共 ${more} 篇</span>` : ""}</h3><ul class="d-src">${srcs.map((x) => `
        <li><a href="${esc(x.url || "#")}" target="_blank" rel="noopener noreferrer" class="${x.zh ? "zh" : ""}">
          <span class="src-m">${esc(x.name || "来源")}${x.zh ? `<i>中文</i>` : ""}</span>
          <span class="src-t">${esc(x.title || x.name || "")}</span>
        </a></li>`).join("")}</ul></div>` : ""}
  </article>`;
}

// 次要信息行：类别、地点、演进态并列，靠间距分组
export function metaBits(s, stt) {
  return `<span class="cat">${esc(CAT[catOf(s.cat)])}</span>${s.place ? `<span>${esc(s.place)}</span>` : ""}${stt ? `<em class="b-st st-${stt}">${STATUS[stt]}</em>` : ""}`;
}

export function storyRow(s, { status, topRank, cls = "" } = {}) {
  const rank = topRank?.has(s.id) ? topRank.get(s.id) + 1 : null;
  const stt = status?.get(s.id);
  return `<li><button type="button" class="row ${ccls(s.cat)} ${cls}" data-story="${s.id}">
    <span class="row-mark">${rank ? `<b>${rank}</b>` : "<i></i>"}</span>
    <span class="row-main">
      <span class="row-t">${esc(s.title)}</span>
      <span class="meta">${metaBits(s, stt)}</span>
    </span>
  </button></li>`;
}

export function renderList(view, ctx) {
  const { byId, status, topRank, host } = ctx;
  const items = view.ids.map((id) => byId.get(id)).filter(Boolean);
  return `
  <div class="v-bar">
    ${host === "rail" ? `<button type="button" class="back" data-act="back"><span aria-hidden="true">←</span>返回</button>` : "<span></span>"}
    ${view.zoom ? `<button type="button" class="btn" data-act="spread">放大查看</button>` : ""}
  </div>
  <div class="v-body">
    <h2 class="l-title">${esc(view.title)}<span class="l-n">${items.length} 件</span></h2>
    ${view.note ? `<p class="l-note">${esc(view.note)}</p>` : ""}
    <ul class="rows">${items.map((s) => storyRow(s, { status, topRank })).join("")}</ul>
  </div>`;
}

export function topCard(s, i, { status }) {
  const stt = status?.get(s.id);
  return `<li><button type="button" class="tcard ${ccls(s.cat)}" data-story="${s.id}">
    <span class="tc-n">${i + 1}</span>
    <span class="tc-main">
      <span class="meta">${metaBits(s, stt)}</span>
      <span class="tc-t">${esc(s.title)}</span>
      <span class="tc-b">${esc(oneSentence(s.brief, 64))}</span>
    </span>
  </button></li>`;
}
