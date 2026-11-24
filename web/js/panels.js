// 右侧栏两个页签（五件大事 / 主线）、下方「主线进展」和「全部要闻」。
// 全部要闻只在页面下方出现一次；它的地区跟随地图上的地区选择，不再单设地区筛选。
// 故事和主线的点击（data-story / data-thread）由 main.js 统一处理；这里只管筛选控件。
import { CAT, CAT_KEYS, REGION_ZH, esc, ccls, catOf, editionLabel, oneSentence } from "./util.js";
import { topCard, metaBits } from "./detail.js";

const TABS = [["top", "五件大事"], ["threads", "主线"]];
const CATALOG_FIRST = 16;

function filterStories(stories, f) {
  const q = f.q.trim().toLowerCase();
  return stories.filter((s) =>
    (!f.china || s.is_china) &&
    (f.cat === "all" || catOf(s.cat) === f.cat) &&
    (f.region === "all" || s.region === f.region) &&
    (!q || `${s.title} ${s.brief} ${s.place} ${s.country}`.toLowerCase().includes(q)));
}

export function createPanels({ threadsEl, catalogEl, catalogCountEl }) {
  let ctx = null;
  let sorted = [];
  const catF = { china: false, cat: "all", region: "all", q: "", all: false };

  const cats = () => CAT_KEYS.filter((c) => sorted.some((s) => catOf(s.cat) === c));
  const hasChina = () => sorted.some((s) => s.is_china);

  /* ---------- 右侧栏页签 ---------- */
  function railTabs(tab) {
    const body = tab === "threads" ? threadTab() : topTab();
    const n = { top: ctx.top.length, threads: ctx.threads.length };
    return `
    <div class="tabs"><div class="tabs-seg" role="tablist" aria-label="今日要闻">${TABS.map(([id, zh]) =>
      `<button type="button" role="tab" data-tab="${id}" aria-selected="${id === tab}">${zh}${id === "threads" && n.threads ? `<span class="tab-n">${n.threads}</span>` : ""}</button>`).join("")}</div></div>
    <h2 class="rail-mtitle">五件大事</h2>
    <div class="v-body tab-body">${body}</div>`;
  }

  function topTab() {
    const tops = ctx.top.map((id) => ctx.byId.get(id)).filter(Boolean);
    if (!tops.length) return `<p class="empty">本期暂无五件大事。</p>`;
    return `<ol class="tcards">${tops.map((s, i) => topCard(s, i, ctx)).join("")}</ol>`;
  }

  function threadTab() {
    const ts = ctx.threads;
    if (!ts.length) return `<p class="empty">本期暂无主线。</p>`;
    return `<ul class="tlist">${ts.map((t) => {
      const ids = (t.story_ids || []).filter((id) => ctx.byId.has(id));
      const lead = ctx.byId.get(ids[0]);
      return `<li><button type="button" class="titem ${ccls(lead ? lead.cat : null)}" data-thread="${esc(t.id)}">
        <span class="ti-h"><b><i class="dotc" aria-hidden="true"></i>${esc(t.name)}</b><span class="ti-n mono">${ids.length} 件</span></span>
        <span class="ti-note">${esc(t.note || "")}</span>
      </button></li>`;
    }).join("")}</ul>`;
  }

  /* ---------- 主线进展 ---------- */
  function renderThreads() {
    const ts = ctx.threads;
    threadsEl.closest(".sec").hidden = !ts.length;
    threadsEl.innerHTML = ts.map((t) => {
      const ids = (t.story_ids || []).filter((id) => ctx.byId.has(id));
      const items = ids.map((id) => ctx.byId.get(id)).sort((a, b) => (b.imp || 0) - (a.imp || 0));
      const lead = items[0];
      const seen = new Set([String(t.note || "").trim()]);
      const hist = (t.history || []).filter((h) => {
        const n = String(h?.note || "").trim();
        if (!n || seen.has(n)) return false;
        seen.add(n);
        return true;
      });
      return `<article class="thread ${ccls(lead ? lead.cat : null)}">
        <button type="button" class="th-h" data-thread="${esc(t.id)}" aria-label="在地图上查看主线：${esc(t.name)}"><b><i class="dotc" aria-hidden="true"></i>${esc(t.name)}</b><span class="mono">${ids.length} 件</span></button>
        <p class="th-note">${esc(t.note || "")}</p>
        <ul class="th-chips">${items.slice(0, 8).map((s) =>
          `<li><button type="button" class="schip ${ccls(s.cat)}" data-story="${s.id}"><i class="dotc" aria-hidden="true"></i>${esc(s.title)}</button></li>`).join("")}
          ${items.length > 8 ? `<li><button type="button" class="schip more" data-thread="${esc(t.id)}">+${items.length - 8}</button></li>` : ""}</ul>
        ${hist.length ? `<ol class="th-hist">${hist.map((h) =>
          `<li><span class="mono">${esc(editionLabel(h.edition))}</span><span>${esc(h.note)}</span></li>`).join("")}</ol>` : ""}
      </article>`;
    }).join("");
  }

  /* ---------- 全部要闻 ---------- */
  function catalogTools() {
    const seg = (v, label, on) => `<button type="button" data-cf="china" data-v="${v}" aria-pressed="${on}">${label}</button>`;
    const chip = (k, v, label, on) => `<button type="button" class="chip" data-cf="${k}" data-v="${v}" aria-pressed="${on}">${label}</button>`;
    return `<div class="ctools">
      ${hasChina() ? `<div class="seg" role="group" aria-label="范围">${seg("0", "全部", !catF.china)}${seg("1", "涉华", catF.china)}</div>` : ""}
      <div class="chips">${chip("cat", "all", "全部类别", catF.cat === "all")}${cats().map((c) => chip("cat", c, CAT[c], catF.cat === c)).join("")}</div>
      <input type="search" data-cf="q" placeholder="搜索标题或地点" value="${esc(catF.q)}" aria-label="搜索要闻">
    </div>`;
  }
  function catalogList() {
    const list = filterStories(sorted, catF);
    const shown = catF.all ? list : list.slice(0, CATALOG_FIRST);
    return `<ul class="cgrid">${shown.map((s) => {
      const rank = ctx.topRank.has(s.id) ? ctx.topRank.get(s.id) + 1 : null;
      const stt = ctx.status.get(s.id);
      return `<li><button type="button" class="ccard ${ccls(s.cat)}" data-story="${s.id}">
        <span class="meta">${rank ? `<b class="cc-rank">${rank}</b>` : ""}${metaBits(s, stt)}</span>
        <span class="cc-t">${esc(s.title)}</span>
        <span class="cc-b">${esc(oneSentence(s.brief, 80))}</span>
      </button></li>`;
    }).join("") || `<li class="empty">没有符合条件的要闻。</li>`}</ul>
    ${list.length > CATALOG_FIRST ? `<button type="button" class="btn more-btn" data-cf="all">${catF.all ? "收起" : `展开全部 ${list.length} 件`}</button>` : ""}`;
  }
  function renderCatalog() {
    catalogEl.closest(".sec").hidden = !sorted.length;
    renderCount();
    catalogEl.innerHTML = `${catalogTools()}<div id="catList">${catalogList()}</div>`;
  }
  catalogEl.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-cf]");
    if (!b) return;
    const k = b.dataset.cf;
    if (k === "all") catF.all = !catF.all;
    else if (k === "china") catF.china = b.dataset.v === "1";
    else catF[k] = b.dataset.v;
    if (k === "all") catalogEl.querySelector("#catList").innerHTML = catalogList();
    else renderCatalog();
  });
  catalogEl.addEventListener("input", (e) => {
    if (e.target.dataset?.cf !== "q") return;
    catF.q = e.target.value;
    catalogEl.querySelector("#catList").innerHTML = catalogList();
    renderCount();
  });
  function renderCount() {
    if (!catalogCountEl) return;
    const n = filterStories(sorted, catF).length;
    catalogCountEl.textContent = `${catF.region !== "all" ? `${REGION_ZH[catF.region]} ` : ""}${n} 件`;
  }

  return {
    setContext(c) {
      ctx = c;
      sorted = [...c.stories].sort((a, b) => {
        const ra = c.topRank.has(a.id) ? c.topRank.get(a.id) : 99;
        const rb = c.topRank.has(b.id) ? c.topRank.get(b.id) : 99;
        return ra - rb || (b.imp || 0) - (a.imp || 0);
      });
      Object.assign(catF, { china: false, cat: "all", region: "all", q: "", all: false });
      renderThreads();
      renderCatalog();
    },
    railTabs,
    // 地图上选了地区，全部要闻跟着只列该地区
    setRegion(id) {
      catF.region = id && id !== "global" ? id : "all";
      catF.all = false;
      if (ctx) renderCatalog();
    },
    sortedIds: () => sorted.map((s) => s.id),
    catalogIds: () => filterStories(sorted, catF).map((s) => s.id),
  };
}
