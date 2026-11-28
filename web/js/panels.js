// 右侧栏三个页签（要闻 / 市场 / 主线）、下方「主线进展」和「全部要闻」。
// 全部要闻只在页面下方出现一次；它的地区跟随地球上的地区选择，不再单设地区筛选。
// 故事和主线的点击（data-story / data-thread）由 main.js 统一处理；这里只管筛选控件。
import { CAT, CAT_KEYS, REGION_ZH, esc, ccls, catOf, editionLabel, oneSentence, icon, impScore, heatScore, num } from "./util.js";
import { topCard, metaBits, heatBit } from "./detail.js";
import { sortStoriesByLatest, storyTimeHTML } from "./timefmt.js";
import { bindLightDismissFallback } from "./changelog.js";

export const TABS = [["news", "要闻"], ["market", "市场"], ["threads", "主线"]];
const CATALOG_FIRST = 12;
const n0 = (v) => num(v) ?? 0;

function filterStories(stories, f) {
  const q = f.q.trim().toLowerCase();
  return stories.filter((s) =>
    (!f.china || s.is_china) &&
    (f.cat === "all" || catOf(s.cat) === f.cat) &&
    (f.region === "all" || s.region === f.region) &&
    (!q || `${s.title} ${s.brief} ${s.place} ${s.country}`.toLowerCase().includes(q)));
}

export function createPanels({ threadsEl, modalEl, catalogEl, catalogCountEl }) {
  let ctx = null;
  let sorted = [];
  let rankView = "top"; // 要闻页签里的榜：top 五件大事 | hot 最热关注
  let region = "global"; // 地区联动：跟随地球上的地区选择，要闻榜单只列本区事件
  const catF = { china: false, cat: "all", region: "all", q: "", all: false, sort: "imp" };

  const cats = () => CAT_KEYS.filter((c) => sorted.some((s) => catOf(s.cat) === c));
  const hasChina = () => sorted.some((s) => s.is_china);

  /* ---------- 右侧栏页签 ---------- */
  function railTabs(tab, marketHtml) {
    const ids = TABS.filter(([id]) => id !== "market" || marketHtml).map(([id]) => id);
    const cur = ids.includes(tab) ? tab : "news";
    const body = cur === "threads" ? threadTab() : cur === "market" ? marketHtml : topTab();
    const n = { threads: ctx.threads.length };
    const i = ids.indexOf(cur);
    return `
    <div class="rail-tabs"><div class="seg seg-fill" role="tablist" aria-label="今日要闻" style="--n:${ids.length};--i:${i}">
      <i class="seg-thumb" aria-hidden="true"></i>
      ${TABS.filter(([id]) => ids.includes(id)).map(([id, zh]) =>
        `<button type="button" role="tab" data-tab="${id}" aria-selected="${id === cur}">${zh}${id === "threads" && n.threads ? `<span class="tab-n num">${n.threads}</span>` : ""}</button>`).join("")}
    </div></div>
    <div class="v-body tab-body" data-tab-body="${cur}">${body}</div>`;
  }

  function topTab() {
    const hot = rankView === "hot";
    // 二级分段：五件大事（重要度）/ 最热关注（热度）；data-seq 让上一件 / 下一件跟随当前榜单
    const seg = `<div class="seg seg-sm rail-rank" role="group" aria-label="要闻榜单">
      <button type="button" data-rank="top" aria-pressed="${!hot}">五件大事</button>
      <button type="button" data-rank="hot" aria-pressed="${hot}">最热关注</button></div>`;
    // 地区联动：地区不是 global 时栏顶出现筛选条，榜单只列该地区事件，不足 5 件有几件列几件
    const rg = region !== "global" ? region : null;
    const rN = rg ? ctx.stories.filter((s) => s.region === rg).length : 0;
    const rbar = rg ? `<div class="rail-region"><span class="rr-i">${esc(REGION_ZH[rg] || rg)} · <b class="num">${rN} 件</b></span>
      <button type="button" class="rr-x" data-region="global">回到全球</button></div>` : "";
    let tops = ((hot ? ctx.hot : ctx.top) || []).map((id) => ctx.byId.get(id)).filter(Boolean);
    const key = hot ? (s) => (s.scores?.heat ?? s.n ?? 0) : (s) => (s.scores?.importance ?? (s.imp || 0) * 10);
    if (rg) {
      // 本区事件按当前榜单口径重排取前 5：先按全局榜单顺序，再补本区其余事件（重要度 / 热度降序）
      const inRg = tops.filter((s) => s.region === rg);
      const extra = ctx.stories.filter((s) => s.region === rg && !inRg.includes(s)).sort((a, b) => key(b) - key(a));
      tops = [...inRg, ...extra].slice(0, 5);
    }
    if (!tops.length) {
      return `${rbar}${seg}<p class="empty">${rg ? "这一地区今天没有大事" : "本期暂无要闻。"}</p>`;
    }
    const rest = (rg ? rN : ctx.stories.length) - tops.length;
    // 其他要闻：前五之后按同一榜单口径续排的单行标题，桌面端只露出栏内放得下的整行，填满五件大事下方的留白
    const more = (hot ? [...ctx.stories].sort((a, b) => key(b) - key(a)) : sorted)
      .filter((s) => (!rg || s.region === rg) && !tops.includes(s)).slice(0, 12);
    return `${rbar}${seg}
      <ol class="tcards" data-seq="${hot ? "hot" : "top"}">${tops.map((s, i) => topCard(s, i, { status: ctx.status, heat: hot, latestEdition: ctx.isLatest })).join("")}</ol>
      ${more.length ? `<ul class="rx" aria-label="其他要闻">${more.map((s) => `<li><button type="button" class="rx-i ${ccls(s.cat)}" data-story="${s.id}"><i class="dotc" aria-hidden="true"></i><span>${esc(s.title)}</span>${storyTimeHTML(s, { latestEdition: ctx.isLatest, className: "rx-time story-time num" })}</button></li>`).join("")}</ul>` : ""}
      ${rest > 0 ? `<button type="button" class="rail-more" data-jump="sec-all"><span>全部要闻</span><span class="num">${rg ? rN : ctx.stories.length} 件</span>${icon("chevR", 16)}</button>` : ""}`;
  }

  function threadTab() {
    const ts = ctx.threads;
    if (!ts.length) return `<p class="empty">本期暂无主线。</p>`;
    return `<h2 class="rail-h">今日主线</h2><ul class="tlist">${ts.map((t) => {
      const ids = (t.story_ids || []).filter((id) => ctx.byId.has(id));
      const lead = ctx.byId.get(ids[0]);
      return `<li><button type="button" class="titem ${ccls(lead ? lead.cat : null)}" data-thread="${esc(t.id)}">
        <span class="ti-h"><b><i class="dotc" aria-hidden="true"></i>${esc(t.name)}</b><span class="ti-n num">${ids.length} 件</span>${icon("chevR", 16)}</span>
        ${t.note ? `<span class="ti-note">${esc(t.note)}</span>` : ""}
      </button></li>`;
    }).join("")}</ul>`;
  }

  /* ---------- 主线进展 ---------- */
  // 页面上是统一高度的摘要卡（导语截 3 行），点开在画面中间弹出详情浮层：完整导语、全部相关事件、往期回顾、在地球上看
  function threadParts(t) {
    const ids = (t.story_ids || []).filter((id) => ctx.byId.has(id));
    const items = ids.map((id) => ctx.byId.get(id)).sort((a, b) => (impScore(b) ?? 0) - (impScore(a) ?? 0));
    const seen = new Set([String(t.note || "").trim()]);
    const hist = (t.history || []).filter((h) => {
      const n = String(h?.note || "").trim();
      if (!n || seen.has(n)) return false;
      seen.add(n);
      return true;
    });
    return { ids, items, lead: items[0], hist };
  }

  function renderThreads() {
    const ts = ctx.threads;
    threadsEl.closest(".sec").hidden = !ts.length;
    threadsEl.innerHTML = ts.map((t) => {
      const { ids, lead, hist } = threadParts(t);
      return `<button type="button" class="tile thcard ${ccls(lead ? lead.cat : null)}" data-thread-open="${esc(t.id)}" aria-haspopup="dialog">
        <span class="thc-h"><i class="dotc" aria-hidden="true"></i><b>${esc(t.name)}</b></span>
        <span class="thc-note">${esc(t.note || (lead ? lead.title : ""))}</span>
        <span class="thc-f"><span class="num">${ids.length} 件事件${hist.length ? ` · 往期 ${hist.length} 版` : ""}</span><span class="thc-go">详情${icon("chevR", 14)}</span></span>
      </button>`;
    }).join("");
    if (modalEl?.open) {
      const t = ts.find((x) => x.id === modalEl.dataset.tid);
      if (t) fillModal(t); else modalEl.close();
    }
  }

  function fillModal(t) {
    const { ids, items, lead, hist } = threadParts(t);
    modalEl.dataset.tid = t.id;
    modalEl.querySelector(".thm-in").innerHTML = `<div class="thread ${ccls(lead ? lead.cat : null)}">
      <header class="ar-h thm-h">
        <div><h2 id="threadModalTitle"><i class="dotc" aria-hidden="true"></i>${esc(t.name)}</h2><p class="ar-note num">${ids.length} 件相关事件${hist.length ? ` · 已跟踪 ${hist.length} 版` : ""}</p></div>
        <form method="dialog"><button type="submit" class="ib ar-x" aria-label="关闭">${icon("x", 18)}</button></form>
      </header>
      <div class="thm-body">
        ${t.note ? `<p class="th-note">${esc(t.note)}</p>` : ""}
        <section><h4>相关事件</h4><ul class="th-chips thm-list">${sortStoriesByLatest(items).map((s) =>
          `<li><button type="button" class="thm-row ${ccls(s.cat)}" data-story="${s.id}"><i class="dotc" aria-hidden="true"></i><span>${esc(s.title)}</span>${storyTimeHTML(s, { latestEdition: ctx.isLatest, className: "thm-time story-time num" })}${icon("chevR", 14)}</button></li>`).join("")}</ul></section>
        ${hist.length ? `<section class="th-past"><h4>往期回顾<small>各版当时的写法，后续可能已更正，以本版为准</small></h4><ol class="th-hist">${hist.map((h) =>
          `<li><span class="th-ed">${esc(editionLabel(h.edition, { clock: true }))}</span><span>${esc(h.note)}</span></li>`).join("")}</ol></section>` : ""}
      </div>
      <footer class="th-h thm-f"><button type="button" class="btn-tint" data-thread="${esc(t.id)}">${icon("globe", 14)}在地球上看这条主线</button></footer>
    </div>`;
  }

  function openThreadModal(tid) {
    const t = ctx?.threads.find((x) => x.id === tid);
    if (!t || !modalEl) return;
    fillModal(t);
    if (!modalEl.open) modalEl.showModal();
    modalEl.querySelector(".thm-body").scrollTop = 0;
  }

  threadsEl.addEventListener("click", (e) => {
    const b = e.target.closest("[data-thread-open]");
    if (b) openThreadModal(b.dataset.threadOpen);
  });
  if (modalEl) {
    bindLightDismissFallback(modalEl);
    // 浮层里点事件 / 在地球上看：先收起浮层，再交给 main.js 的全局点击打开抽屉或进入主线
    modalEl.addEventListener("click", (e) => { if (e.target.closest(".thm-in [data-story], .thm-in [data-thread]")) modalEl.close(); });
  }

  /* ---------- 全部要闻 ---------- */
  // 当前视图顺序：按重要度＝topRank 在前再按 impScore；按最热＝heatScore 降序（同分按 n、再按 impScore）
  function viewList() {
    if (catF.sort === "time") return sortStoriesByLatest(sorted);
    if (catF.sort !== "hot") return sorted;
    return [...sorted].sort((a, b) => heatScore(b) - heatScore(a) || n0(b.n) - n0(a.n) || (impScore(b) ?? 0) - (impScore(a) ?? 0));
  }
  function catalogTools() {
    const segBtn = (k, v, label, on) => `<button type="button" data-cf="${k}" data-v="${v}" aria-pressed="${on}">${label}</button>`;
    const chip = (k, v, label, on, cat) => `<button type="button" class="chip${cat ? ` ${ccls(cat)}` : ""}" data-cf="${k}" data-v="${v}" aria-pressed="${on}">${cat ? `<i class="dotc" aria-hidden="true"></i>` : ""}${label}</button>`;
    return `<div class="ctools">
      <div class="seg seg-sm" role="group" aria-label="排序">${segBtn("sort", "imp", "按重要度", catF.sort === "imp")}${segBtn("sort", "hot", "按最热", catF.sort === "hot")}${segBtn("sort", "time", "按时间", catF.sort === "time")}</div>
      ${hasChina() ? `<div class="seg seg-sm" role="group" aria-label="范围">${segBtn("china", "0", "全部", !catF.china)}${segBtn("china", "1", "涉华", catF.china)}</div>` : ""}
      <div class="chips">${chip("cat", "all", "全部类别", catF.cat === "all")}${cats().map((c) => chip("cat", c, CAT[c], catF.cat === c, c)).join("")}</div>
      <label class="search">${icon("search", 16)}<input type="search" data-cf="q" placeholder="搜索标题或地点" value="${esc(catF.q)}" aria-label="搜索要闻"></label>
    </div>`;
  }
  function catalogList() {
    const list = filterStories(viewList(), catF);
    const shown = catF.all ? list : list.slice(0, CATALOG_FIRST);
    const hot = catF.sort === "hot";
    return `<ul class="cgrid">${shown.map((s) => {
      const rank = !hot && ctx.topRank.has(s.id) ? ctx.topRank.get(s.id) + 1 : null;
      const stt = ctx.status.get(s.id);
      return `<li><button type="button" class="ccard ${ccls(s.cat)}" data-story="${s.id}">
        <span class="meta">${rank ? `<b class="cc-rank">${rank}</b>` : ""}${metaBits(s, stt, { latestEdition: ctx.isLatest, time: false })}${hot ? heatBit(s, { brief: true }) : ""}${storyTimeHTML(s, { latestEdition: ctx.isLatest })}</span>
        <span class="cc-t">${esc(s.title)}</span>
        <span class="cc-b">${esc(oneSentence(s.brief, 80))}</span>
      </button></li>`;
    }).join("") || `<li class="empty">没有符合条件的要闻。</li>`}</ul>
    ${list.length > CATALOG_FIRST ? `<button type="button" class="btn-tint more-btn" data-cf="all">${catF.all ? "收起" : `展开全部 ${list.length} 件`}</button>` : ""}`;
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
    setContext(c, { deferBelowFold = false } = {}) {
      ctx = c;
      sorted = [...c.stories].sort((a, b) => {
        const ra = c.topRank.has(a.id) ? c.topRank.get(a.id) : 99;
        const rb = c.topRank.has(b.id) ? c.topRank.get(b.id) : 99;
        return ra - rb || (impScore(b) ?? 0) - (impScore(a) ?? 0);
      });
      rankView = "top";
      region = "global";
      Object.assign(catF, { china: false, cat: "all", region: "all", q: "", all: false, sort: "imp" });
      if (!deferBelowFold) {
        renderThreads();
        renderCatalog();
      }
    },
    renderBelowFold() {
      if (!ctx) return;
      renderThreads();
      renderCatalog();
    },
    railTabs,
    // 「要闻」页签里的双榜切换
    setRank(v) {
      rankView = v === "hot" ? "hot" : "top";
    },
    // 地球上选了地区，右栏榜单与全部要闻跟着只列该地区
    setRegion(id) {
      region = id && REGION_ZH[id] && id !== "global" ? id : "global";
      catF.region = region !== "global" ? region : "all";
      catF.all = false;
      if (ctx) renderCatalog();
    },
    sortedIds: () => sorted.map((s) => s.id),
    catalogIds: () => filterStories(viewList(), catF).map((s) => s.id),
  };
}
