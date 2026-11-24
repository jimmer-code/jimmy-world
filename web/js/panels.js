// 右侧栏三个页签（五件大事 / 主线 / 全部）、下方「主线脉络」和「全部要闻」。
// 故事和主线的点击（data-story / data-thread）由 main.js 统一处理；这里只管筛选控件。
import { CAT, CAT_KEYS, REGIONS, esc, color, catOf, editionLabel, oneSentence, STATUS } from "./util.js";
import { storyRow, topCard } from "./detail.js";

const TABS = [["top", "五件大事"], ["threads", "主线"], ["all", "全部"]];
const CATALOG_FIRST = 16;

function filterStories(stories, f) {
  const q = f.q.trim().toLowerCase();
  return stories.filter((s) =>
    (!f.china || s.is_china) &&
    (f.cat === "all" || catOf(s.cat) === f.cat) &&
    (f.region === "all" || s.region === f.region) &&
    (!q || `${s.title} ${s.brief} ${s.place} ${s.country}`.toLowerCase().includes(q)));
}

export function createPanels({ railEl, threadsEl, catalogEl }) {
  let ctx = null;
  let sorted = [];
  const railF = { china: false, cat: "all", region: "all", q: "" };
  const catF = { china: false, cat: "all", region: "all", q: "", all: false };

  const cats = () => CAT_KEYS.filter((c) => sorted.some((s) => catOf(s.cat) === c));
  const regs = () => REGIONS.filter((r) => r.id !== "global" && sorted.some((s) => s.region === r.id));
  const hasChina = () => sorted.some((s) => s.is_china);

  /* ---------- 右侧栏页签 ---------- */
  function railTabs(tab) {
    const body = tab === "threads" ? threadTab() : tab === "all" ? allTab() : topTab();
    return `
    <div class="tabs" role="tablist">${TABS.map(([id, zh]) =>
      `<button type="button" role="tab" data-tab="${id}" aria-selected="${id === tab}">${zh}${id === "all" ? `<span class="tab-n">${sorted.length}</span>` : ""}</button>`).join("")}</div>
    <h2 class="rail-mtitle">今日五件大事</h2>
    <div class="v-body tab-body">${body}</div>`;
  }

  function topTab() {
    const tops = ctx.top.map((id) => ctx.byId.get(id)).filter(Boolean);
    if (!tops.length) return `<p class="empty">这一版没有排出五件大事。</p>`;
    return `<ol class="tcards">${tops.map((s, i) => topCard(s, i, ctx)).join("")}</ol>`;
  }

  function threadTab() {
    const ts = ctx.threads;
    if (!ts.length) return `<p class="empty">这一版没有主线。</p>`;
    return `<ul class="tlist">${ts.map((t) => {
      const ids = (t.story_ids || []).filter((id) => ctx.byId.has(id));
      const lead = ctx.byId.get(ids[0]);
      return `<li><button type="button" class="titem" data-thread="${esc(t.id)}" style="--cc:${lead ? color(lead.cat) : "var(--ink-3)"}">
        <span class="ti-h"><b>${esc(t.name)}</b><span class="ti-n mono">${ids.length} 件</span></span>
        <span class="ti-note">${esc(t.note || "")}</span>
      </button></li>`;
    }).join("")}</ul>`;
  }

  function toolbar(f, scope) {
    return `<div class="tools" data-scope="${scope}">
      ${hasChina() ? `<button type="button" class="chip" data-f="china" aria-pressed="${f.china}">涉华</button>` : ""}
      <select data-f="cat" aria-label="类别"><option value="all">全部类别</option>${cats().map((c) =>
        `<option value="${c}"${f.cat === c ? " selected" : ""}>${CAT[c]}</option>`).join("")}</select>
      <select data-f="region" aria-label="地区"><option value="all">全部地区</option>${regs().map((r) =>
        `<option value="${r.id}"${f.region === r.id ? " selected" : ""}>${r.zh}</option>`).join("")}</select>
      <input type="search" data-f="q" placeholder="搜索" value="${esc(f.q)}" aria-label="搜索要闻">
    </div>`;
  }

  function allTab() {
    return `${toolbar(railF, "rail")}<ul class="rows" id="railAll">${allRows()}</ul>`;
  }
  function allRows() {
    const list = filterStories(sorted, railF);
    return list.length ? list.map((s) => storyRow(s, ctx)).join("") : `<li class="empty">没有符合条件的事。</li>`;
  }

  railEl.addEventListener("input", (e) => {
    const k = e.target.dataset?.f;
    if (!k || !e.target.closest('[data-scope="rail"]')) return;
    railF[k] = e.target.value;
    const ul = railEl.querySelector("#railAll");
    if (ul) ul.innerHTML = allRows();
  });
  railEl.addEventListener("click", (e) => {
    const b = e.target.closest('[data-scope="rail"] [data-f="china"]');
    if (!b) return;
    railF.china = !railF.china;
    b.setAttribute("aria-pressed", String(railF.china));
    const ul = railEl.querySelector("#railAll");
    if (ul) ul.innerHTML = allRows();
  });

  /* ---------- 主线脉络 ---------- */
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
      return `<article class="thread" style="--cc:${lead ? color(lead.cat) : "var(--ink-3)"}">
        <button type="button" class="th-h" data-thread="${esc(t.id)}"><b>${esc(t.name)}</b><span class="mono">${ids.length} 件 · 看地图</span></button>
        <p class="th-note">${esc(t.note || "")}</p>
        <ul class="th-chips">${items.slice(0, 8).map((s) =>
          `<li><button type="button" class="schip" data-story="${s.id}" style="--cc:${color(s.cat)}">${esc(s.title)}</button></li>`).join("")}
          ${items.length > 8 ? `<li><button type="button" class="schip more" data-thread="${esc(t.id)}">+${items.length - 8}</button></li>` : ""}</ul>
        ${hist.length ? `<ol class="th-hist">${hist.map((h) =>
          `<li><span class="mono">${esc(editionLabel(h.edition))}</span><span>${esc(h.note)}</span></li>`).join("")}</ol>` : ""}
      </article>`;
    }).join("");
  }

  /* ---------- 全部要闻 ---------- */
  function catalogTools() {
    const chip = (k, v, label, on) => `<button type="button" class="chip" data-cf="${k}" data-v="${v}" aria-pressed="${on}">${label}</button>`;
    return `<div class="ctools">
      <div class="seg">${chip("china", "0", "全部", !catF.china)}${hasChina() ? chip("china", "1", "涉华", catF.china) : ""}</div>
      <div class="chips">${chip("cat", "all", "全部类别", catF.cat === "all")}${cats().map((c) => chip("cat", c, CAT[c], catF.cat === c)).join("")}</div>
      <div class="chips">${chip("region", "all", "全部地区", catF.region === "all")}${regs().map((r) => chip("region", r.id, r.zh, catF.region === r.id)).join("")}</div>
      <input type="search" data-cf="q" placeholder="搜索标题、地点" value="${esc(catF.q)}" aria-label="搜索要闻">
    </div>`;
  }
  function catalogList() {
    const list = filterStories(sorted, catF);
    const shown = catF.all ? list : list.slice(0, CATALOG_FIRST);
    return `<ul class="cgrid">${shown.map((s) => {
      const rank = ctx.topRank.has(s.id) ? ctx.topRank.get(s.id) + 1 : null;
      const stt = ctx.status.get(s.id);
      return `<li><button type="button" class="ccard" data-story="${s.id}" style="--cc:${color(s.cat)}">
        <span class="cc-meta">${rank ? `<b class="cc-rank">${rank}</b>` : ""}${esc(CAT[catOf(s.cat)])} · ${esc(s.place || "")}${stt ? ` <em class="b-st st-${stt}">${STATUS[stt]}</em>` : ""}</span>
        <span class="cc-t">${esc(s.title)}</span>
        <span class="cc-b">${esc(oneSentence(s.brief, 80))}</span>
      </button></li>`;
    }).join("") || `<li class="empty">没有符合条件的事。</li>`}</ul>
    ${list.length > CATALOG_FIRST ? `<button type="button" class="btn more-btn" data-cf="all">${catF.all ? "收起" : `展开全部 ${list.length} 件`}</button>` : ""}`;
  }
  function renderCatalog() {
    catalogEl.closest(".sec").hidden = !sorted.length;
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
  });

  return {
    setContext(c) {
      ctx = c;
      sorted = [...c.stories].sort((a, b) => {
        const ra = c.topRank.has(a.id) ? c.topRank.get(a.id) : 99;
        const rb = c.topRank.has(b.id) ? c.topRank.get(b.id) : 99;
        return ra - rb || (b.imp || 0) - (a.imp || 0);
      });
      Object.assign(railF, { china: false, cat: "all", region: "all", q: "" });
      Object.assign(catF, { china: false, cat: "all", region: "all", q: "", all: false });
      renderThreads();
      renderCatalog();
    },
    railTabs,
    sortedIds: () => sorted.map((s) => s.id),
    railAllIds: () => filterStories(sorted, railF).map((s) => s.id),
    catalogIds: () => filterStories(sorted, catF).map((s) => s.id),
  };
}
