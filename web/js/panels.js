// 弹层：往期版次、分享海报、请喝咖啡、更新日志、图片灯箱。全部基于原生 <dialog>，点背景关闭。另含长页导航（回到顶部 + 栏目高亮）。

import { esc, bjDate, bjTime, editionSlot, editionLabel, track } from "./util.js";
import { topIds, storyMap } from "./stories.js";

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
