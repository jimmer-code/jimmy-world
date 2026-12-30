// 要闻：首屏五件大事、全部要闻网格、事件详情、主线。全部是纯函数，输出 HTML 字符串。

import { esc, num, pct, CAT, STATUS, STATUS_LONG, trendIcon, ago, bjDateTime, editionLabel, sentence, editionSlot, bjDate } from "./util.js";

export const storyMap = (ed) => new Map((ed?.stories || []).map((s) => [s.id, s]));

export function topIds(ed, lens, limit = 5) {
  const ids = lens === "china" ? ed.top_china : ed.top_world;
  const base = (ids?.length ? ids : ed.top) || [];
  const map = storyMap(ed);
  const out = [...new Set(base.filter((id) => map.has(id)))].slice(0, limit);
  if (out.length < limit) {
    for (const s of [...ed.stories].sort((a, b) => b.imp - a.imp)) {
      if (out.length >= limit) break;
      if (!out.includes(s.id)) out.push(s.id);
    }
  }
  return out;
}

// 较上一期的变化：优先用流水线的 stats.delta，旧版次回退到按 status 计数
export function delta(ed) {
  const d = ed?.stats?.delta;
  if (d && typeof d === "object") return { new: d.new || 0, developing: d.developing || 0, ongoing: d.ongoing || 0 };
  const out = { new: 0, developing: 0, ongoing: 0 };
  let any = false;
  for (const s of ed?.stories || []) if (s.status in out) { out[s.status]++; any = true; }
  return any ? out : null;
}

const statusTag = (s) => (s.status ? `<span class="st st-${esc(s.status)}" title="${STATUS_LONG[s.status] || ""}">${STATUS[s.status] || ""}</span>` : "");
const catTag = (s) => `<span class="cat c-${esc(s.cat)}">${CAT[s.cat] || ""}</span>`;
const trend = (s) => {
  const t = s.scores?.heat_trend;
  const p = s.scores?.heat_delta_pct;
  if (t !== "up" && t !== "down") return "";
  return `<span class="heat heat-${t}" title="热度${t === "up" ? "上升" : "回落"}${typeof p === "number" ? ` ${Math.abs(p).toFixed(0)}%` : ""}">${trendIcon(t)}热度</span>`;
};

function imgTag(img, sizes, cls = "s-img") {
  if (!img?.src) return "";
  const set = [img.sm && `${esc(img.sm)} 320w`, `${esc(img.src)} 640w`, img.lg && `${esc(img.lg)} 1280w`].filter(Boolean).join(", ");
  const lg = cls === "d-img" ? ` data-lg="${esc(img.lg || img.src)}" data-credit="${esc(img.credit || "")}" tabindex="0" role="button" aria-label="查看大图"` : "";
  return `<img class="${cls}"${lg} src="${esc(img.src)}" srcset="${set}" sizes="${sizes}" width="${img.w || 640}" height="${img.h || 400}" alt="${esc(img.alt || "")}" loading="lazy" decoding="async">`;
}

function locateButton(s, label = "") {
  if (!Number.isInteger(s.id) || num(s.lat) == null || num(s.lng) == null) return "";
  const place = s.place || s.country || s.title;
  return `<button type="button" class="story-locate" data-locate="${s.id}" aria-label="在地图上定位${esc(place)}" title="在地图上定位${esc(place)}">${ICON.pin}${esc(label)}</button>`;
}

export function briefContent(ed, lens) {
  const ids = topIds(ed, lens);
  const map = storyMap(ed);
  const headline = lens === "china" && ed.headline_china ? ed.headline_china : ed.headline;
  return { headline: headline || "", top: ids.map((id) => map.get(id)) };
}

export function heroHTML(ed, lens) {
  const { headline, top } = briefContent(ed, lens);
  const items = top.map((s, i) => {
    return `<li><button type="button" class="top-item" data-story="${s.id}" data-hl="${s.id}">
      <span class="top-n">${i + 1}</span>
      <span class="top-body"><span class="top-t">${esc(s.title)}</span>
      <span class="top-m">${statusTag(s)}${catTag(s)}<span>${esc(s.place || s.country || "")}</span>${trend(s)}</span></span>
      ${s.img?.src ? `<span class="top-pic">${imgTag(s.img, "88px")}</span>` : ""}
    </button>${locateButton(s)}</li>`;
  }).join("");
  return { headline: esc(headline), items };
}

export function deltaHTML(ed, isLatest, hasPrevious) {
  const d = delta(ed);
  const compare = hasPrevious ? `<button type="button" id="diffBtn" aria-haspopup="dialog">较上期变化${ICON.down}</button>` : "";
  if (!d) return compare;
  const prev = isLatest ? "较上一期" : "相对其上一期";
  return `${compare || `<span class="dl-lbl">${prev}</span>`}
    <button type="button" class="dl dl-new" data-filter="new"><b>${d.new}</b> 新增</button>
    <button type="button" class="dl dl-developing" data-filter="developing"><b>${d.developing}</b> 有进展</button>
    <button type="button" class="dl dl-ongoing" data-filter="ongoing"><b>${d.ongoing}</b> 持续</button>`;
}

export function editionDiffHTML(ed, previous) {
  // id 只在版内有效。同一个 event_key 也可能对应多条报道，逐条配对以保留差额。
  const remaining = [...previous.stories];
  const added = [], rising = [];
  for (const story of ed.stories) {
    const index = remaining.findIndex((old) => story.event_key && old.event_key
      ? story.event_key === old.event_key : story.title.trim() === old.title.trim());
    if (index < 0) {
      added.push(story);
      continue;
    }
    const [old] = remaining.splice(index, 1);
    const trend = story.scores?.heat_trend;
    const before = num(old.scores?.heat), after = num(story.scores?.heat);
    const increased = before != null && after != null && after > before;
    if (trend === "up" || (!trend && increased)) rising.push(story);
  }

  const groups = [["new", "本期新增", added], ["up", "热度升温", rising], ["out", "退出本期", remaining]];
  return groups.map(([kind, label, stories]) => {
    const rows = stories.map((s) => {
      const title = `${catTag(s)}<b>${esc(s.title)}</b>`;
      if (kind === "out") return `<li class="diff-row">${title}</li>`;
      const change = kind === "up" ? num(s.scores?.heat_delta_pct) : null;
      const heat = change > 0 ? `<span class="num">${pct(change, 1)}</span>` : "";
      return `<li><button type="button" class="diff-row" data-diff-story="${s.id}">${title}${heat}${ICON.down}</button></li>`;
    }).join("");
    return `<section data-diff="${kind}"><h3>${label}<span class="num">${stories.length}</span></h3>${rows ? `<ul>${rows}</ul>` : ""}</section>`;
  }).join("");
}

export const FILTERS = [
  ["all", "全部"], ["new", "新增"], ["developing", "有进展"], ["ongoing", "持续"], ["china", "中国相关"],
  ["conflict", "冲突"], ["politics", "政治"], ["economy", "经济"], ["tech", "科技"], ["society", "社会"], ["science", "科学"], ["disaster", "灾害"],
];

export function filterStories(ed, f) {
  const list = [...(ed.stories || [])].sort((a, b) => (b.scores?.importance ?? b.imp * 10) - (a.scores?.importance ?? a.imp * 10));
  if (f === "all") return list;
  if (f === "new" || f === "developing" || f === "ongoing") return list.filter((s) => s.status === f);
  if (f === "china") return list.filter((s) => s.is_china);
  if (f?.startsWith("thread:")) {
    const thread = ed.threads?.find((t) => t.id === f.slice(7));
    const ids = new Set(thread?.story_ids);
    return list.filter((s) => ids.has(s.id));
  }
  if (f?.startsWith("country:")) return list.filter((s) => s.iso3 === f.slice(8));
  return list.filter((s) => s.cat === f);
}

export function filtersHTML(ed, active) {
  if (active?.startsWith("thread:") || active?.startsWith("country:")) {
    const list = filterStories(ed, active);
    const id = active.slice(active.indexOf(":") + 1);
    const name = active.startsWith("thread:") ? ed.threads?.find((t) => t.id === id)?.name : list[0]?.country;
    const label = esc(name || id);
    return `<button type="button" class="chip" data-filter="all">全部<i>${ed.stories.length}</i></button>
      <button type="button" class="chip on chip-clear" data-filter="all" aria-label="清除筛选：${label}（${list.length} 条）">${label}<i>${list.length}</i>${ICON.x}</button>`;
  }
  const counts = new Map(FILTERS.map(([k]) => [k, filterStories(ed, k).length]));
  return FILTERS.filter(([k]) => k === "all" || counts.get(k)).map(([k, label]) =>
    `<button type="button" class="chip${k === active ? " on" : ""}" data-filter="${k}" aria-pressed="${k === active}">${label}<i>${counts.get(k)}</i></button>`,
  ).join("");
}

export function cardHTML(s, now) {
  const wide = s.tier === "deep" && s.img;
  return `<article class="card${wide ? " card-img" : ""}${s.severity === "urgent" ? " urgent" : ""}">
    <button type="button" class="card-hit" data-story="${s.id}" aria-label="${esc(s.title)}"></button>
    ${wide ? `<div class="card-pic">${imgTag(s.img, "(max-width: 640px) 100vw, 360px")}</div>` : ""}
    <div class="card-in">
      <div class="card-m">${statusTag(s)}${catTag(s)}<span class="pl">${esc(s.place || s.country || "全球")}</span>${locateButton(s)}</div>
      <h3>${esc(s.title)}</h3>
      <p>${esc(sentence(s.brief, wide ? 90 : 64))}</p>
      <div class="card-f"><span>${s.sources_unique || 1} 家媒体 · ${s.n || 1} 篇</span>${trend(s)}<span class="tm">${ago(s.published_at || s.first_seen, now)}</span></div>
    </div>
  </article>`;
}

// 深度事件用卡片，简讯压成紧凑行：层级清楚，页面不拖长
export function gridHTML(ed, f, now = Date.now()) {
  const list = filterStories(ed, f);
  if (!list.length) return `<p class="empty">这一类本期没有事件。</p>`;
  const deep = list.filter((s) => s.tier === "deep" || s.severity === "urgent");
  const brief = list.filter((s) => !deep.includes(s));
  const rows = brief.map((s) => `<li><button type="button" data-story="${s.id}">
      <span class="br-m">${statusTag(s)}${catTag(s)}<span class="pl">${esc(s.place || s.country || "全球")}</span>${trend(s)}</span>
      <b>${esc(s.title)}</b><span class="br-s">${esc(sentence(s.brief, 46))}</span></button>${locateButton(s)}</li>`).join("");
  return `${deep.length ? `<div class="grid">${deep.map((s) => cardHTML(s, now)).join("")}</div>` : ""}
    ${brief.length ? `<h3 class="sub-h">简讯 <small>${brief.length} 条</small></h3><ul class="briefs">${rows}</ul>` : ""}`;
}

function block(title, text, cls = "") {
  return text ? `<section class="d-blk ${cls}"><h3>${title}</h3><p>${esc(text)}</p></section>` : "";
}

function readMinutes(report) {
  if (!report?.sections?.length) return 0;
  const n = report.chars || (report.lead || "").length + report.sections.reduce((a, x) => a + (x.heading || "").length + (x.body || "").length, 0);
  return Math.max(1, Math.round(n / 450));
}

function reportHTML(report) {
  if (!report?.sections?.length) return "";
  const paras = (t) => String(t || "").split(/\n{2,}/).map((p) => p.trim()).filter(Boolean).map((p) => `<p>${esc(p)}</p>`).join("");
  const lead = report.lead ? `<div class="d-lead">${paras(report.lead)}</div>` : "";
  const secs = report.sections.map((sec) => `<section class="d-sec"><h3>${esc(sec.heading)}</h3>${paras(sec.body)}</section>`).join("");
  return `<div class="d-report">${lead}${secs}</div>`;
}

export function detailHTML(ed, s, seq) {
  const map = storyMap(ed);
  const th = s.thread ? (ed.threads || []).find((t) => t.id === s.thread) : null;
  const rel = (ed.links || []).filter((l) => l.a === s.id || l.b === s.id).map((l) => ({ o: map.get(l.a === s.id ? l.b : l.a), l })).filter((x) => x.o);
  const KIND = { cause: "因果", same_thread: "同一主线", market: "市场联动", response: "回应" };
  const pos = seq.indexOf(s.id);
  const mins = readMinutes(s.report);
  const sources = (s.sources || []).map((x) => `<li><a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer nofollow"><b>${esc(x.name)}</b><span>${esc(x.title)}</span></a>${x.published_at ? `<time>${bjDateTime(x.published_at)}</time>` : ""}</li>`).join("");
  return `<div class="d-top">
      <button type="button" class="ib" data-act="close-detail" aria-label="关闭">${ICON.x}</button>
      <div class="d-nav">
        <button type="button" class="ib" data-act="prev" ${pos > 0 ? "" : "disabled"} aria-label="上一条">${ICON.up}</button>
        <span class="d-pos">${pos + 1} / ${seq.length}</span>
        <button type="button" class="ib" data-act="next" ${pos >= 0 && pos < seq.length - 1 ? "" : "disabled"} aria-label="下一条">${ICON.down}</button>
      </div>
      <button type="button" class="ib" data-act="copy-story" aria-label="复制链接">${ICON.link}</button>
    </div>
    <div class="d-scroll">
      ${s.img?.src ? `<figure class="d-pic">${imgTag(s.img, "(max-width: 640px) 100vw, 660px", "d-img")}${s.img.credit ? `<figcaption>图源 ${esc(s.img.credit)}</figcaption>` : ""}</figure>` : ""}
      <div class="d-body">
        <div class="d-m">${statusTag(s)}${catTag(s)}<span>${esc(s.place || s.country || "全球")}</span>${mins ? `<span class="d-rt">深度 · 约 ${mins} 分钟</span>` : ""}${trend(s)}${locateButton(s, "地图定位")}</div>
        <h2 id="detailTitle">${esc(s.title)}</h2>
        ${mins ? reportHTML(s.report) : `<p class="d-brief">${esc(s.brief)}</p>`}
        ${block("为什么重要", s.why, "why")}
        ${block("市场反应", s.market_reaction, "mkt")}
        ${block("接下来看", s.watch_next, "next")}
        ${th ? `<section class="d-blk d-th"><h3>所属主线</h3><button type="button" class="d-thb" data-thread="${esc(th.id)}"><b>${esc(th.name)}</b><span>${esc(sentence(th.note, 90))}</span></button></section>` : ""}
        ${rel.length ? `<section class="d-blk"><h3>关联事件</h3><ul class="d-rel">${rel.map(({ o, l }) => `<li><button type="button" data-story="${o.id}"><i>${KIND[l.kind] || "关联"}</i><b>${esc(o.title)}</b><span>${esc(l.reason || "")}</span></button></li>`).join("")}</ul></section>` : ""}
        <section class="d-blk"><h3>报道来源 <small>${s.sources_unique || (s.sources || []).length} 家媒体 · 共 ${s.n || (s.sources || []).length} 篇</small></h3><ul class="d-src">${sources}</ul></section>
        <p class="d-foot">首次出现 ${bjDateTime(s.first_seen || s.first_published_at)} · 最近更新 ${bjDateTime(s.published_at)}（北京时间）</p>
      </div>
    </div>`;
}

export function threadDetailHTML(ed, t) {
  const map = storyMap(ed);
  const stories = (t.story_ids || []).map((id) => map.get(id)).filter(Boolean);
  const history = (t.history || []).filter((h) => h?.edition && h.edition !== ed.id && h.note?.trim());
  const mins = readMinutes(t.report);
  const rel = stories.map((s) => `<li><button type="button" data-story="${s.id}"><i>${CAT[s.cat] || "要闻"}</i><b>${esc(s.title)}</b><span>${esc(sentence(s.brief, 80))}</span></button></li>`).join("");
  const hist = history.map((h) => `<li><time>${histLabel(h.edition)}</time><p>${esc(h.note)}</p></li>`).join("");
  return `<div class="d-top">
      <button type="button" class="ib" data-act="close-detail" aria-label="关闭">${ICON.x}</button>
      <span class="d-pos">主线深度专题</span>
      <span style="width:34px"></span>
    </div>
    <div class="d-scroll">
      <div class="d-body">
        <div class="d-m"><span>事件主线</span><span>${stories.length} 条关联要闻</span>${mins ? `<span class="d-rt">约 ${mins} 分钟</span>` : ""}</div>
        <h2 id="detailTitle">${esc(t.name)}</h2>
        ${mins ? reportHTML(t.report) : `<p class="d-brief">${esc(t.note)}</p>`}
        ${rel ? `<section class="d-blk"><h3>本期关联要闻</h3><ul class="d-rel">${rel}</ul></section>` : ""}
        ${hist ? `<section class="d-blk"><h3>往期演化</h3><ol class="d-hist">${hist}</ol></section>` : ""}
      </div>
    </div>`;
}

export function threadsHTML(ed) {
  const map = storyMap(ed);
  return (ed.threads || []).map((t) => {
    const stories = (t.story_ids || []).map((id) => map.get(id)).filter(Boolean);
    const history = (t.history || []).filter((h) => h?.edition && h.edition !== ed.id && h.note?.trim());
    const rows = stories.map((s) => `<li>
      <button type="button" data-story="${s.id}">${statusTag(s)}<span>${esc(s.title)}</span></button>
      ${locateButton(s, s.place || s.country)}
    </li>`).join("");
    const previous = history.map((h) => `<li class="th-node">
      <div class="th-meta"><time>${histLabel(h.edition)}</time><span>此前</span></div>
      <p>${esc(h.note)}</p>
    </li>`).join("");
    const mins = readMinutes(t.report);
    return `<details class="thread" id="th-${esc(t.id)}">
      <summary><strong>${esc(t.name)}</strong><span class="th-preview">${esc(t.note)}</span><span class="th-n">${stories.length} 条要闻</span>${ICON.down}</summary>
      <ol class="th-line">
        <li class="th-node th-current">
          <div class="th-meta"><time>${histLabel(ed.id)}</time><b>本期进展</b>
            ${mins ? `<button type="button" class="th-read" data-thread-report="${esc(t.id)}">深度专题 · 约 ${mins} 分钟</button>` : ""}
            ${stories.length ? `<button type="button" data-related="${esc(t.id)}">查看相关要闻</button>` : ""}
          </div>
          ${t.note ? `<p>${esc(t.note)}</p>` : ""}
          ${rows ? `<ul class="th-stories">${rows}</ul>` : ""}
        </li>
        ${previous}
      </ol>
      ${previous ? "" : '<p class="th-missing">本期未收录此前进展</p>'}
    </details>`;
  }).join("");
}

function histLabel(id) {
  const m = /^(\d{4})-(\d{2})-(\d{2})-(am|pm|\d{2})$/.exec(id || "");
  if (!m) return esc(id);
  const slot = editionSlot({ id });
  return `${Number(m[2])}月${Number(m[3])}日 ${slot.hour != null && /\d/.test(m[4]) ? `${m[4]}:00` : slot.name}`;
}

export function editionMeta(ed) {
  return `${bjDate(ed.generated, { year: true, weekday: true })} · ${editionLabel(ed).split(" ")[1] || ""} · ${bjDateTime(ed.generated).split(" ")[1]} 发布`;
}

export const ICON = {
  pin: '<svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path d="M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.8"/></svg>',
  x: '<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/></svg>',
  up: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M6 14.5l6-6 6 6"/></svg>',
  down: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M6 9.5l6 6 6-6"/></svg>',
  link: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M10 14a4 4 0 0 0 5.66 0l3-3a4 4 0 0 0-5.66-5.66l-1 1"/><path d="M14 10a4 4 0 0 0-5.66 0l-3 3a4 4 0 0 0 5.66 5.66l1-1"/></svg>',
};
