// 弹层：往期版次、分享海报、请喝咖啡、更新日志、图片灯箱。全部基于原生 <dialog>，点背景关闭。另含长页导航（回到顶部 + 栏目高亮）。

import { $, CAT, esc, bjDate, bjTime, bjDateTime, editionSlot, editionLabel, track } from "./util.js";
import { ICON, topIds, storyMap } from "./stories.js";

export function bindDialog(dlg) {
  dlg.addEventListener("click", (e) => {
    if (e.target === dlg) dlg.close();
  });
  dlg.addEventListener("click", (e) => {
    if (e.target.closest("[data-close]")) dlg.close();
  });
}

export function open(dlg, name) {
  if (!dlg.open) dlg.showModal();
  track(`open-${name}`);
}

/* ---------- 图片灯箱 ---------- */
export function openLightbox(dlg, img) {
  const big = dlg.querySelector("img");
  big.src = img.dataset.lg || img.currentSrc || img.src;
  big.alt = img.alt || "";
  const cap = dlg.querySelector("figcaption");
  cap.textContent = img.dataset.credit ? `图源 ${img.dataset.credit}` : "";
  cap.hidden = !img.dataset.credit;
  open(dlg, "lightbox");
}

/* ---------- 长页导航：过了首屏出现「回到地球」，桌面栏目条随滚动高亮当前栏目 ---------- */
export function bindNav(hero, btn, links) {
  new IntersectionObserver(([en]) => { btn.hidden = en.isIntersecting; }).observe(hero);
  btn.addEventListener("click", () => {
    scrollTo({ top: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    track("to-top");
  });
  const byId = new Map(links.map((a) => [a.hash.slice(1), a]));
  const seen = new Map();
  const io = new IntersectionObserver((ens) => {
    for (const en of ens) seen.set(en.target.id, en.isIntersecting);
    const cur = [...byId.keys()].find((id) => seen.get(id));
    for (const [id, a] of byId) if (id === cur) a.setAttribute("aria-current", "location"); else a.removeAttribute("aria-current");
  }, { rootMargin: "-30% 0px -60% 0px" });
  for (const id of byId.keys()) { const el = document.getElementById(id); if (el) io.observe(el); }
}

/* ---------- 往期 ---------- */
export function archiveHTML(index, currentId, latestId) {
  const groups = new Map();
  for (const e of index || []) {
    const day = bjDate(e.generated, { weekday: true }) || e.id.slice(0, 10);
    if (!groups.has(day)) groups.set(day, []);
    groups.get(day).push(e);
  }
  if (!groups.size) return `<p class="empty">暂无往期索引。</p>`;
  return [...groups].map(([day, list]) => `<section class="ar-day"><h3>${esc(day)}</h3><ul>${list.map((e) => {
    const slot = editionSlot(e);
    return `<li><button type="button" data-edition="${esc(e.id)}" class="${e.id === currentId ? "on" : ""}" ${e.id === currentId ? 'aria-current="true"' : ""}>
      <span class="ar-t"><b>${bjTime(e.generated)}</b><small>${slot.name}</small>${e.id === latestId ? '<i class="ar-latest">最新</i>' : ""}</span>
      <span class="ar-h">${esc(e.headline)}</span></button></li>`;
  }).join("")}</ul></section>`).join("");
}

/* ---------- 分享海报 ---------- */
const QR_N = 25;
// https://world.acity.me — Version 2 (25×25, EC-M) 预编码位图
const QR_ROWS = [
  0x1fdcb7f, 0x104c941, 0x174f35d, 0x1757d5d, 0x175f35d, 0x1052d41, 0x1fd557f, 0x1e500, 0x11774f9,
  0x9b371a, 0xccce7c, 0x11a5366, 0x96a0cf, 0x1f19792, 0x55f7bc, 0x6a64f6, 0x1bed3fc, 0x1cd10,
  0x1fd8550, 0x104171f, 0x175edff, 0x17414e7, 0x1747dca, 0x1042a7e, 0x1fdda47,
];
const FONT = '-apple-system, "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif';

function wrap(ctx, text, maxW, maxLines) {
  const lines = [];
  let line = "";
  for (const ch of String(text || "")) {
    if (ctx.measureText(line + ch).width > maxW && line) {
      lines.push(line);
      line = ch;
      if (lines.length === maxLines) break;
    } else line += ch;
  }
  if (lines.length < maxLines && line) lines.push(line);
  else if (lines.length === maxLines && line) lines[maxLines - 1] = lines[maxLines - 1].slice(0, -1) + "…";
  return lines;
}

export function drawPoster(canvas, ed, lens, dark) {
  const W = 1080, P = 72;
  const ctx = canvas.getContext("2d");
  const pal = dark
    ? { bg: "#101317", ink: "#ECE8E1", mut: "#8E949C", rule: "#2A2F36", acc: "#FF6A4D" }
    : { bg: "#F5F2EB", ink: "#15171B", mut: "#6A6E76", rule: "#D9D3C7", acc: "#C8361F" };
  const map = storyMap(ed);
  const top = topIds(ed, lens).map((id) => map.get(id));
  const headline = lens === "china" && ed.headline_china ? ed.headline_china : ed.headline;
  // 先量高度
  ctx.font = `700 54px ${FONT}`;
  const hl = wrap(ctx, headline, W - P * 2, 5);
  ctx.font = `600 34px ${FONT}`;
  const items = top.map((s) => wrap(ctx, s.title, W - P * 2 - 70, 2));
  const H = 250 + hl.length * 76 + 50 + items.reduce((n, l) => n + l.length * 48 + 30, 0) + 230;
  canvas.width = W;
  canvas.height = H;
  ctx.fillStyle = pal.bg; ctx.fillRect(0, 0, W, H);
  ctx.textBaseline = "alphabetic";
  // 刊头
  ctx.strokeStyle = pal.acc; ctx.lineWidth = 4;
  ctx.beginPath(); ctx.arc(P + 22, 104, 20, 0, Math.PI * 2); ctx.stroke();
  ctx.beginPath(); ctx.ellipse(P + 22, 104, 9, 20, 0, 0, Math.PI * 2); ctx.moveTo(P + 2, 104); ctx.lineTo(P + 42, 104); ctx.stroke();
  ctx.fillStyle = pal.ink; ctx.font = `800 44px ${FONT}`; ctx.fillText("今日世界", P + 60, 120);
  ctx.fillStyle = pal.mut; ctx.font = `500 28px ${FONT}`;
  ctx.textAlign = "right"; ctx.fillText(`${bjDate(ed.generated, { year: true, weekday: true })} · ${editionLabel(ed).split(" ")[1] || ""}`, W - P, 118); ctx.textAlign = "left";
  ctx.fillStyle = pal.rule; ctx.fillRect(P, 160, W - P * 2, 2);
  let y = 250;
  ctx.fillStyle = pal.ink; ctx.font = `700 54px ${FONT}`;
  for (const l of hl) { ctx.fillText(l, P, y); y += 76; }
  y += 10;
  ctx.fillStyle = pal.acc; ctx.fillRect(P, y, 80, 6);
  y += 70;
  top.forEach((s, i) => {
    ctx.fillStyle = pal.acc; ctx.font = `700 40px "JetBrains Mono", ${FONT}`; ctx.fillText(String(i + 1), P, y);
    ctx.fillStyle = pal.ink; ctx.font = `600 34px ${FONT}`;
    for (const l of items[i]) { ctx.fillText(l, P + 70, y); y += 48; }
    y += 30;
  });
  // 页脚
  const fy = H - 200;
  ctx.fillStyle = pal.rule; ctx.fillRect(P, fy, W - P * 2, 2);
  ctx.fillStyle = pal.ink; ctx.font = `700 34px ${FONT}`; ctx.fillText("world.acity.me", P, fy + 84);
  ctx.fillStyle = pal.mut; ctx.font = `500 26px ${FONT}`; ctx.fillText("交互地球 · 每日四期 · A 股与全球市场", P, fy + 130);
  const q = 140, qx = W - P - q, qy = fy + 30, pad = 10, cell = (q - pad * 2) / QR_N;
  ctx.fillStyle = "#fff"; ctx.fillRect(qx, qy, q, q);
  ctx.fillStyle = "#000";
  for (let r = 0; r < QR_N; r++) for (let c = 0; c < QR_N; c++) if ((QR_ROWS[r] >> (QR_N - 1 - c)) & 1) ctx.fillRect(qx + pad + c * cell, qy + pad + r * cell, Math.ceil(cell), Math.ceil(cell));
}

/* ---------- 更新日志 ---------- */
export const CHANGELOG = [
  {
    version: "v2.0", date: "2026-12-25", title: "全新设计",
    items: [
      "从零重做整站：首屏是今日总述与五件大事，旁边是可拖动、缩放的地球，带实时晨昏线与海底深度",
      "版次改为每天四期（北京时间 08:00 / 12:00 / 16:00 / 21:00），每条事件标出「新增 / 有进展 / 持续」，顶部汇总较上一期的变化，回访一眼看到新内容",
      "地球四个图层：要闻、各国股市涨跌、28 条航运咽喉通行量、近 24 小时地震，列表与地球双向联动",
      "A 股、美股盘中实时叠加分时走势；日程实时刷新公布值；往期版次只显示当时的数据",
      "美联储利率预期、点阵图、官员鹰鸽指数、美国经济、四国国债曲线集中到「宏观」一栏",
    ],
  },
  {
    version: "v1.12", date: "2026-12-02", title: "双视角榜单",
    items: ["要闻新增「世界大事 / 中国视角」双视角", "新增五大资产速览与美联储 2×2 网格"],
  },
  {
    version: "v1.11", date: "2026-12-01", title: "美联储鹰鸽指数与美国经济速览",
    items: ["美联储卡片接入官员鹰鸽指数", "新增美国经济 10 项读数与迷你走势线"],
  },
];

export function changelogHTML() {
  return CHANGELOG.map((c) => `<section class="cl-v"><h3><b>${c.version}</b>${esc(c.title)}<time>${c.date}</time></h3><ul>${c.items.map((i) => `<li>${esc(i)}</li>`).join("")}</ul></section>`).join("");
}

/* ---------- 本版情报检索 ---------- */
const regions = { asia: "亚洲", europe: "欧洲", mideast: "中东", africa: "非洲", americas: "美洲", oceania: "大洋洲", global: "全球" };
const synonyms = {
  sse: "沪指 上证综指 上海", szse: "深成指 深圳", spx: "标普指数 S&P500", ndx: "纳指 Nasdaq IXIC",
  dji: "道指 道琼斯工业指数", HKG: "香港 港股 恒指 hsi", JPN: "日本 日股 n225", AUS: "澳大利亚",
  brent: "石油 油价", wti: "石油 油价", gold: "金价 XAU", gold_cny: "金价 人民币", btc: "加密货币 Bitcoin",
};

// 旧版地震地点只有 USGS 英文，保留原文并补充国家检索词。
const quakeAreas = {
  China: "中国", Japan: "日本", Russia: "俄罗斯", Indonesia: "印度尼西亚 印尼", Philippines: "菲律宾",
  "Papua New Guinea": "巴布亚新几内亚", Vanuatu: "瓦努阿图", Fiji: "斐济", Chile: "智利", Peru: "秘鲁",
  "Timor Leste": "东帝汶", Palau: "帕劳", "South Sandwich": "南桑威奇", Macquarie: "麦夸里岛",
};

const normalize = (s) => s.normalize("NFKC").toLowerCase().replace(/[\s\p{P}\p{S}]/gu, "");
const rowText = (el, selector) => el.querySelector(selector)?.textContent.trim() || "";

function searchIndex(ed, countries) {
  const entries = [];
  function add(type, title, detail, action, ...keywords) {
    if (!title) return;
    const fields = [title, type, detail, ...keywords].map((value) => normalize(String(value ?? "")));
    entries.push({ type, title, detail, action, fields });
  }

  const stories = storyMap(ed);
  for (const s of stories.values()) {
    add("要闻", s.title, s.place || s.country, { kind: "story", id: s.id },
      s.country, s.iso3, countries.get(s.iso3)?.zh, s.region, regions[s.region], CAT[s.cat], s.brief, s.why, s.market_reaction, s.watch_next,
      ...(s.sources || []).map((source) => source.name));
  }
  for (const t of ed.threads || []) {
    const linked = (t.story_ids || []).map((id) => stories.get(id)).filter(Boolean);
    add("主线", t.name, t.note, { kind: "thread", id: t.id },
      ...linked.flatMap((s) => [s.title, s.country, regions[s.region]]), ...(t.history || []).map((h) => h.note));
  }
  for (const [id, c] of (ed.data?.chokepoints || []).entries()) {
    add("航运", c.name_zh || c.name, c.name_zh ? c.name : "", { kind: "choke", id }, "航道 咽喉 海运", c.name);
  }
  for (const [id, q] of (ed.data?.quakes || []).entries()) {
    const area = Object.keys(quakeAreas).find((key) => q.place?.includes(key));
    add("地震", `M${q.mag} · ${q.place_zh || q.place}`, bjDateTime(q.time), { kind: "quake", id }, q.place, quakeAreas[area]);
  }

  // 从已渲染的行取值和目标，复用行情快轨的时效判断、日程的合并排序及旧版回退。
  function data(target, type, title, detail, ...terms) {
    add(type, title, detail, { kind: "data", target }, target.dataset.keywords, ...terms);
  }
  const marketTypes = { paneA: "A 股", paneUS: "美股", paneG: "全球股市", paneCom: "大宗与加密" };
  for (const row of document.querySelectorAll("#markets [data-asset]")) {
    const pane = row.closest(".pane").id;
    const id = row.dataset.asset;
    const title = rowText(row, ".ix-h span, .g-n");
    const aliases = (row.dataset.keywords || "").split(" ").flatMap((key) => {
      const country = countries.get(key);
      return [synonyms[key], country?.zh, regions[country?.region || key]];
    });
    data(row, marketTypes[pane], title, `${rowText(row, ".num")}  ${rowText(row, ".chg")}`,
      "市场", id, synonyms[id], ...aliases, title === "美元指数" ? "DXY" : "",
      pane === "paneUS" ? "美国 股指" : pane === "paneA" ? "中国 股指" : "");
  }
  for (const row of document.querySelectorAll("#paneFX [data-base]")) {
    const { base, code } = row.dataset;
    // 两个报价列都有美元兑人民币，统一跳到美元基准列。
    if (base === "CNY" && code === "USD" && document.querySelector('#paneFX [data-base="USD"][data-code="CNY"]')) continue;
    const name = rowText(row, ".g-n");
    const title = base === "USD" ? `美元/${name}` : `${name}/人民币`;
    const pair = base === "USD" ? base + code : code + base;
    const alias = (ed.data.fx.pairs || []).find((p) => {
      const codePair = p.pair?.replace("/", "");
      return codePair === pair || (base === "USD" && codePair === code + base);
    });
    data(row, "汇率", title, `${rowText(row, ".num")}  ${rowText(row, ".chg")}`,
      "市场 外汇", pair, alias?.name, alias?.pair, title.replace("/", "兑"));
  }
  for (const row of document.querySelectorAll("#paneA2 li, #paneA .a-to, #paneA .a-nt, #paneA .breadth")) {
    data(row, "A 股", rowText(row, ".lbl, b, span"), rowText(row, ".chg, .num, .br-n, .policy li span"), "中国 市场 复盘", row.textContent);
  }
  for (const row of document.querySelectorAll("#paneMac .mac")) {
    data(row, "美国经济", rowText(row, ".mac-n"), rowText(row, ".mac-v"), "宏观");
  }
  for (const row of document.querySelectorAll("#paneCal .cal-i")) {
    const label = rowText(row, ".flag");
    data(row, "日程", row.dataset.label, [label, rowText(row, "time small"), rowText(row, "time b")].join(" "), "宏观 财经日历", row.textContent);
  }
  for (const row of document.querySelectorAll("#paneYC .yc-legend > span")) {
    const country = row.dataset.country;
    data(row, "宏观", `${country}国债收益率曲线`, `10 年期 ${rowText(row, "b")}`, country[0] + "债", "10Y");
  }
  for (const row of document.querySelectorAll("#paneFed .fed-now, #paneFed .dots, #paneHD .hd-top")) {
    const title = row.matches(".dots") ? "FOMC 点阵图" : rowText(row.closest(".pane"), "h3");
    data(row, "宏观", title, rowText(row, "b, .hd-v, small"), "美国 美联储 Fed FOMC", row.closest(".pane").textContent);
  }
  return entries;
}

function searchScore({ fields, action }, terms) {
  let score = 0;
  for (const term of terms) {
    const index = fields.findIndex((field) => field.includes(term));
    if (index === 0) score += fields[0] === term ? 10 : 6;
    else if (action.kind === "data" && fields.slice(3).includes(term)) score += 7;
    else if (index > 0) {
      if (index <= 2) score += 4;
      else score += action.kind === "data" ? 3 : 2;
    }
    else {
      // 标题内允许跳字，如「纳达克」，避免在长正文里误匹配。
      let pos = -1;
      for (const char of term) {
        pos = fields[0].indexOf(char, pos + 1);
        if (pos < 0) return -1;
      }
      score++;
    }
  }
  return score;
}

export function bindSearch(onSelect) {
  const dlg = $("searchDlg");
  dlg.classList.add("modal");
  dlg.innerHTML = `<div class="search-head">
      <input id="searchInput" type="text" role="combobox" aria-label="检索本版情报" placeholder="搜索要闻、地区、资产或指标"
        aria-controls="searchResults" aria-expanded="true" aria-autocomplete="list" autocomplete="off" enterkeyhint="search" autofocus>
      <button type="button" class="ib" aria-label="关闭检索" data-close>${ICON.x}</button>
    </div>
    <div id="searchResults" role="listbox" aria-label="检索结果"></div>
    <div class="search-foot"><span role="status"></span><span>↑ ↓ 选择　Enter 打开　Esc 关闭</span></div>`;
  bindDialog(dlg);
  const input = $("searchInput"), list = $("searchResults"), status = dlg.querySelector('[role="status"]');
  let countries = new Map();
  let edition, entries = [], results = [], active = -1;

  function highlight(index, reveal = true) {
    list.children[active]?.setAttribute("aria-selected", "false");
    active = index;
    const row = list.children[index];
    if (!row) {
      input.removeAttribute("aria-activedescendant");
      return;
    }
    input.setAttribute("aria-activedescendant", row.id);
    row.setAttribute("aria-selected", "true");
    if (reveal) row.scrollIntoView({ block: "nearest" });
  }

  function render(keepSelection = false) {
    const previous = keepSelection && results[active];
    const terms = input.value.trim().split(/\s+/).map(normalize).filter(Boolean);
    results = entries.map((entry) => ({ entry, score: searchScore(entry, terms) }))
      .filter(({ score }) => score >= 0).sort((a, b) => b.score - a.score).map(({ entry }) => entry);
    list.innerHTML = results.map(({ type, title, detail }, i) =>
      `<div role="option" id="searchHit-${i}" data-hit="${i}" aria-selected="false"><span>${esc(type)}</span>
        <div><b>${esc(title)}</b>${detail ? `<small>${esc(detail)}</small>` : ""}</div></div>`).join("");
    status.textContent = results.length ? `${terms.length ? "匹配" : "本版"} ${results.length} 条` :
      edition ? "没有匹配结果，试试其他关键词" : "正在加载本版情报…";
    const next = previous ? results.findIndex((r) => r.type === previous.type && r.title === previous.title && r.action.id === previous.action.id) : -1;
    if (!keepSelection) list.scrollTop = 0;
    highlight(results.length ? Math.max(0, next) : -1, !keepSelection);
  }

  function fitKeyboard() {
    if (window.visualViewport) dlg.style.setProperty("--search-height", window.visualViewport.height + "px");
  }
  dlg.addEventListener("close", () => {
    if (dlg.open) return;
    window.visualViewport?.removeEventListener("resize", fitKeyboard);
    entries = [];
    results = [];
    list.replaceChildren();
  });
  function show() {
    if (!dlg.open) {
      if (document.querySelector("dialog[open]")) return;
      input.value = "";
      fitKeyboard();
      window.visualViewport?.addEventListener("resize", fitKeyboard);
      open(dlg, "search");
      entries = edition ? searchIndex(edition, countries) : [];
      render();
    }
    input.focus();
  }
  function select(index) {
    const result = results[index];
    if (!result) return;
    dlg.close();
    onSelect(result.action);
  }
  $("searchBtn").addEventListener("click", show);
  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k" && !e.isComposing && !e.altKey) {
      e.preventDefault();
      show();
    }
  });
  input.addEventListener("input", () => render());
  input.addEventListener("keydown", (e) => {
    if (e.isComposing || e.keyCode === 229 || !results.length) return;
    if (e.key === "Enter") {
      e.preventDefault();
      select(active);
    } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      highlight((active + (e.key === "ArrowDown" ? 1 : -1) + results.length) % results.length);
    }
  });
  list.addEventListener("click", (e) => {
    const row = e.target.closest("[data-hit]");
    if (row) select(Number(row.dataset.hit));
  });
  return (ed, geo) => {
    if (geo) countries = new Map(geo.features.map(({ properties }) => [properties.iso, properties]));
    const sameEdition = edition === ed;
    edition = ed;
    if (!dlg.open) return;
    entries = ed ? searchIndex(ed, countries) : [];
    render(sameEdition);
  };
}
