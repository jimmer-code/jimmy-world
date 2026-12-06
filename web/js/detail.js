// 事件详情（四段式）与地点列表：只产出 HTML，桌面放进右侧栏，手机放进底部抽屉；点击由 main.js 统一委托处理。
import { CAT, STATUS, esc, sev, ccls, catOf, usefulWhy, oneSentence, icon, num, clamp, LENS_SPEC, lensScore } from "./util.js";
import { storyDetailHTML, storyTimeHTML, sourceTimeHTML } from "./timefmt.js";

const KIND_ZH = { cause: "因果相关", same_thread: "同一主线", market: "市场联动", response: "回应" };

export function picHTML(s, { size = "sm", cls = "", eager = false } = {}) {
  const im = s.img;
  if (!im) return "";
  const lg = size === "lg";
  const img = `<img src="${esc(lg ? im.src : im.sm)}" ${lg ? `srcset="${esc(im.sm)} 320w, ${esc(im.src)} 640w" sizes="(max-width: 700px) 100vw, 420px"` : ""} width="${im.w}" height="${im.h}" alt="${esc(im.alt || s.title)}" loading="${eager ? "eager" : "lazy"}" decoding="async">`;
  if (!lg) return `<span class="pic ${cls}">${img}</span>`;
  return `<button type="button" class="pic ${cls}" data-act="zoom-pic" data-full="${esc(im.lg || im.src)}" data-credit="${esc(im.credit)}" aria-label="放大查看图片">${img}<small class="pic-cr">图 · ${esc(im.credit)}</small></button>`;
}

export function badges(s, status, { place = true } = {}) {
  const sv = sev(s);
  const stt = status?.get(s.id);
  return `<div class="badges"> ${sv ? `<span class="b-sev ${sv.cls}">${sv.zh}</span>` : ""} <span class="b-cat ${ccls(s.cat)}"><i class="dotc" aria-hidden="true"></i>${esc(CAT[catOf(s.cat)])}</span> ${s.tier === "deep" ? `<span class="b-deep">深度</span>` : ""} ${s.pinned === true ? `<span class="b-pin">编辑置顶</span>` : ""} ${stt ? `<span class="b-st st-${stt}">${STATUS[stt]}</span>` : ""} ${place && s.place ? `<span class="b-place">${esc(s.place)}</span>` : ""} </div>`;
}

// 极简评分条：新版次有 scores 才渲染；默认收起一行（重要度 / 关注度，都带 /10 量纲；有中国视角分时世界与中国两个重要度并列），
// 展开看各维度（1–5 分，每条标 /5 并配一句白话说明）；旧版次整块不出现
const DIMS = [["impact", "影响多大"], ["materiality", "是否真有行动"], ["durability", "会不会持续"], ["market", "对市场影响"], ["china_investor", "对中国投资者"]];
function scoreBlock(s) {
  const sc = s?.scores;
  if (!sc || typeof sc !== "object") return "";
  const imp = num(sc.importance), impCn = num(sc.importance_china), heat = num(sc.heat);
  if (imp == null && heat == null) return "";
  // 悬停看精确百分制分：两件都显示 8.3 时，排序看的是 83.2 和 82.6
  const pair = (k, v) => `<span class="ds-p" title="${k}精确分 ${v.toFixed(1)} / 100"><em>${k}</em><b class="num">${(v / 10).toFixed(1)}</b><small class="ds-u">/ 10</small></span>`;
  const dims = DIMS.map(([k, zh]) => ({ zh, v: num(sc[k]) })).filter((d) => d.v != null);
  const notes = impCn != null
    ? `<p class="ds-note">世界重要度：事件影响 55%＋持续性 25%＋实质性 20%（先按 1.2–4.7 映射到 0–84 分，预留 16 分给独立媒体与国际报道共识加分；单一官方阵营通稿扣分，不含涉华加成、不为国内保留席位）。中国视角重要度：对中国投资者传导 54%＋实质性 25%＋持续性 21%，涉华实质事件最高加 8 分，前五保留国内大事保底一席。两套分数均经成对校准、单家媒体上限 56 分（纯评论 45 分）及旧闻按龄衰减。</p> <p class="ds-note">关注度算法：按独立媒体数（主权重）与报道篇数对数汇总，再按事件状态与新鲜度指数衰减（新事件半衰期 24h、进展 36h、持续 14h）。</p> <p class="ds-note">首页双视角各自独立排序：「世界大事」按世界重要度排序${imp != null ? `（本条 <span class="num">${imp.toFixed(1)}</span> / 100）` : ""}，「中国视角」按中国视角重要度排序（本条 <span class="num">${impCn.toFixed(1)}</span> / 100）；同分按关注度高者优先，前五优先多家媒体报道且同一条主线最多占 1 席，可切换看前 5 或前 10。</p>`
    : `<p class="ds-note">重要度算法：核心影响占 45%（事件影响与市场影响取较高一项，两项都高只略加分，非财经大事不因市场分低被扣分）＋持续性 30%＋实质性 25%；加权分先按 1.2–4.35 区间平滑映射为 0–100，实质性低于 2.6 会打折，涉华实质事件最高加 4 分，头部事件再经成对校准；单家媒体报道上限 56 分（纯评论 45 分），超 24/36 小时或长期持续未更新的旧闻会按龄衰减。</p> <p class="ds-note">关注度算法：按独立媒体数（主权重）与报道篇数对数汇总，再按事件状态与新鲜度指数衰减（新事件半衰期 24h、进展 36h、持续 14h）。列表与「五件大事」按重要度精确分排序${imp != null ? `（本条 <span class="num">${imp.toFixed(1)}</span> / 100）` : ""}，同分按关注度高者优先；「五件大事」优先多家媒体报道的事件，同一条主线最多占 1 席；前五没有国内事件时，重要度 75 分以上的最强国内大事替换第五名。</p>`;
  return `<details class="d-score"> <summary>${imp != null ? pair(impCn != null ? "世界重要度" : "重要度", imp) : ""}${impCn != null ? pair("中国视角重要度", impCn) : ""}${heat != null ? pair("关注度", heat) : ""}<span class="ds-more">评分依据${icon("chevD", 14)}</span></summary> ${dims.length ? `<div class="ds-dims">${dims.map((d) => `<div class="ds-d"><span class="ds-k">${d.zh}</span><i class="ds-bar"><i style="width:${Math.round(clamp(d.v, 0, 5) * 20)}%"></i></i><span class="ds-v"><b class="num">${d.v.toFixed(1)}</b><small class="ds-u">/ 5</small></span></div>`).join("")}</div>` : ""} ${notes} </details>`;
}

// 报道来源计数：始终标数。归并多于展示时拆开讲清（精选 / 共归并 / 家媒体），否则一枚「共 N 篇」
function srcCount(s, nShown) {
  const nAll = num(s.n), nMedia = num(s.sources_unique);
  if (nAll != null && nAll > nShown) {
    return `<span class="d-n num">精选 ${nShown} 篇</span><span class="d-n num">共归并 ${nAll} 篇</span>${nMedia != null && nMedia > 0 ? `<span class="d-n num">${nMedia} 家媒体</span>` : ""}`;
  }
  return `<span class="d-n num">共 ${nShown} 篇</span>`;
}

// 热榜 / 最热排序卡上的报道规模提示：优先「N 篇」，没有篇数但有 heat 分数时给「关注度 X.X」
export function heatBit(s, { brief = false } = {}) {
  const n = num(s?.n);
  if (n != null && n >= 2) return `<span class="m-heat num">${n} ${brief ? "篇" : "篇报道"}</span>`;
  const h = num(s?.scores?.heat);
  if (h != null) return `<span class="m-heat">关注度 <b class="num">${(h / 10).toFixed(1)}</b></span>`;
  return "";
}

export function relatedOf(s, links, byId) {
  return (links || [])
    .filter((l) => l.a === s.id || l.b === s.id)
    .map((l) => ({ other: byId.get(l.a === s.id ? l.b : l.a), reason: l.reason, kind: l.kind }))
    .filter((r) => r.other);
}

function bar(host, right = "", { hasBack = false, title = "" } = {}) {
  const showBack = host === "rail" || host === "reader" || host === "sheet";
  const back = showBack
    ? `<button type="button" class="back" data-act="back">${icon("chevL", 18)}<span>返回</span></button>` : "<span></span>";
  const mid = host === "sheet" && title ? `<span class="v-bar-mid">${title}</span>` : "";
  // 右栏详情给「展开阅读」，把当前事件移到宽抽屉里看（main.js 只在桌面响应）
  const expand = host === "rail" ? `<button type="button" class="d-expand" data-act="expand">展开阅读</button>` : "";
  return `<div class="v-bar">${back}${mid}<span class="v-bar-r">${expand}${right}</span></div>`;
}

export function renderDetail(s, ctx) {
  const { byId, links, threads, status, pos, host, topRank, hasBack = false } = ctx;
  const related = relatedOf(s, links, byId);
  const thread = (threads || []).find((t) => t.id === s.thread);
  // 四段式：核心事实 → 为什么重要 → 市场怎么反应 → 后续看点；后三段空或套话就不出
  const deep = [["why", "为什么重要", usefulWhy(s.why)], ["mkt", "市场怎么反应", usefulWhy(s.market_reaction)], ["next", "后续看点", usefulWhy(s.watch_next)]]
    .filter(([, , t]) => t);
  const srcs = [...(s.sources || [])].filter((x) => x && (x.url || x.name))
    .sort((a, b) => Number(!!b.zh) - Number(!!a.zh));
  const rank = topRank?.has(s.id) ? topRank.get(s.id) + 1 : null;
  const isSheet = host === "sheet";

  const nav = !isSheet && pos && pos.n > 1 ? ` <div class="nav-pn" role="group" aria-label="切换事件"> <button type="button" class="ib" data-act="prev" aria-label="上一件"${pos.i <= 0 ? " disabled" : ""}>${icon("chevL", 18)}</button> <span class="num">${pos.i + 1} / ${pos.n}</span> <button type="button" class="ib" data-act="next" aria-label="下一件"${pos.i >= pos.n - 1 ? " disabled" : ""}>${icon("chevR", 18)}</button> </div>` : "";
  const locateBtn = isSheet && Number.isFinite(s.lat) && Number.isFinite(s.lng)
    ? `<button type="button" class="d-locate" data-act="locate-story" data-id="${s.id}" aria-label="在地球上定位">${icon("locate", 15)}<span>地图</span></button>` : "";
  const shareBtn = `<button type="button" class="d-share" data-act="share-story" data-id="${s.id}" aria-label="生成分享卡片" title="生成分享卡片">${icon("share", 16)}</button>`;
  const sheetTitle = isSheet ? "要闻详情" : "";
  const sheetFoot = isSheet && pos && pos.n > 1 ? ` <nav class="sheet-pn" aria-label="切换要闻"> <button type="button" class="spn-b" data-act="prev"${pos.i <= 0 ? " disabled" : ""}>${icon("chevL", 17)}<span>上一件</span></button> <span class="spn-n num">${pos.i + 1} / ${pos.n}</span> <button type="button" class="spn-b" data-act="next"${pos.i >= pos.n - 1 ? " disabled" : ""}><span>下一件</span>${icon("chevR", 17)}</button> </nav>` : "";

  return `${bar(host, isSheet ? `${shareBtn}${locateBtn}` : `${shareBtn}${nav}`, { hasBack, title: sheetTitle })} <article class="v-body detail ${ccls(s.cat)}"> ${picHTML(s, { size: "lg", cls: "d-pic", eager: true })} ${badges(s, status)} <h2 class="d-title">${rank ? `<span class="d-rank">${rank}</span>` : ""}<span>${esc(s.title)}</span></h2> ${storyDetailHTML(s)} ${scoreBlock(s)} ${s.brief ? `<section class="d-fact"><h3 class="d-k">核心事实</h3><p class="d-brief">${esc(s.brief)}</p></section>` : ""} ${deep.length ? `<div class="d-deep">${deep.map(([k, label, t]) => `<section class="d-card k-${k}"><h3 class="d-k">${label}</h3><p>${esc(t)}</p></section>`).join("")}</div>` : ""} ${thread ? `<button type="button" class="d-thread" data-thread="${esc(thread.id)}">
        <span class="d-k">所属主线</span><span class="d-tn">${esc(thread.name)}${icon("chevR", 16)}</span>${thread.note ? `<span class="d-tnote">${esc(thread.note)}</span>` : ""}</button>` : ""} ${related.length ? `<section class="d-sec"><h3 class="d-k">相关事件</h3><ul class="d-rel">${related.map((r) => ` <li><button type="button" class="${ccls(r.other.cat)}" data-story="${r.other.id}"> <i class="dotc" aria-hidden="true"></i> <span class="rel-main"><span class="rel-why">${esc(r.reason || KIND_ZH[r.kind] || "相关")}</span><span class="rel-t">${esc(r.other.title)}</span></span> <span class="rel-p">${esc(r.other.place || "")}</span> </button></li>`).join("")}</ul></section>` : ""} ${srcs.length ? `<section class="d-sec"><h3 class="d-k">报道来源${srcCount(s, srcs.length)}</h3><ul class="d-src">${srcs.map((x) => ` <li><a href="${esc(x.url || "#")}" target="_blank" rel="noopener noreferrer" class="${x.zh ? "zh" : ""}"> <span class="src-m"><span>${esc(x.name || "来源")}${x.zh ? `<i>中文</i>` : ""}</span>${sourceTimeHTML(x.published_at)}</span> <span class="src-t">${esc(x.title || x.name || "")}</span> ${icon("external", 14, "src-ic")} </a></li>`).join("")}</ul></section>` : ""} <button type="button" class="d-tip" data-act="open-sponsor">${icon("coffee", 17)}<span>觉得今天这期有用？请作者喝杯咖啡，给今日世界续点 Token</span>${icon("chevR", 15)}</button> </article>${sheetFoot}`;
}

// 次要信息行：类别、地点、演进态、深度并列，靠间距分组
// 首页榜单本身都是深度要闻，卡片上不再重复「深度」
export function metaBits(s, stt, { deep = true, latestEdition = false, time = true } = {}) {
  return `<span class="cat"><i class="dotc" aria-hidden="true"></i>${esc(CAT[catOf(s.cat)])}</span>${s.place ? `<span>${esc(s.place)}</span>` : ""}${stt ? `<em class="b-st st-${stt}">${STATUS[stt]}</em>` : ""}${deep && s.tier === "deep" ? `<span class="m-deep">深度</span>` : ""}${time ? storyTimeHTML(s, { latestEdition }) : ""}`;
}

export function storyRow(s, { status, topRank, cls = "", latestEdition = false } = {}) {
  const rank = topRank?.has(s.id) ? topRank.get(s.id) + 1 : null;
  const stt = status?.get(s.id);
  return `<li><button type="button" class="row ${ccls(s.cat)}${cls ? ` ${cls}` : ""}" data-story="${s.id}"> <span class="row-mark">${rank ? `<b>${rank}</b>` : "<i></i>"}</span> <span class="row-main"> <span class="row-t">${esc(s.title)}</span> <span class="meta">${metaBits(s, stt, { latestEdition })}</span> </span> ${icon("chevR", 16, "row-ch")} </button></li>`;
}

export function renderList(view, ctx) {
  const { byId, status, topRank, host, isLatest = false, hasBack = false } = ctx;
  const items = view.ids.map((id) => byId.get(id)).filter(Boolean);
  return `${bar(host, view.zoom ? `<button type="button" class="btn-tint" data-act="spread">${icon("plus", 14)}放大查看</button>` : "", { hasBack, title: host === "sheet" ? esc(view.title) : "" })} <div class="v-body"> <h2 class="l-title">${esc(view.title)}<span class="l-n num">${items.length} 件</span></h2> ${view.note ? `<p class="l-note">${esc(view.note)}</p>` : ""} <ul class="rows">${items.map((s) => storyRow(s, { status, topRank, latestEdition: isLatest })).join("")}</ul> </div>`;
}

export function topCard(s, i, { status, lens = "world", latestEdition = false } = {}) {
  const stt = status?.get(s.id); const imp = lensScore(s, lens); const why = usefulWhy(s.why); const brief = oneSentence(s.brief, 56);
  const impHtml = imp != null ? `<span class="tc-imp num" title="${lens === "china" ? LENS_SPEC.china.zh : ""}重要度 ${imp.toFixed(1)} / 100">重要度 ${(imp / 10).toFixed(1)}</span>` : "";
  return `<li><button type="button" class="tcard ${ccls(s.cat)}${s.img ? " has-pic" : ""}" data-story="${s.id}"> <span class="tc-n">${i + 1}</span> <span class="tc-main"> <span class="tc-t">${esc(s.title)}</span> ${brief ? `<span class="tc-b">${esc(brief)}</span>` : ""} ${why ? `<span class="tc-why"><em>影响</em>${esc(oneSentence(why, 52))}</span>` : ""} <span class="meta">${impHtml}${metaBits(s, stt, { deep: false, latestEdition, time: false })}${storyTimeHTML(s, { latestEdition })}</span> </span> ${picHTML(s, { cls: "tc-pic" })} </button></li>`;
}
