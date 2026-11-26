// 站内社交媒体分享卡片：Canvas 2D 生成自适应高度高清编辑部海报（1080×1040..1440），含地球经纬装饰、结构化要闻与可扫二维码。
import { CAT, catOf, dateMD, editionSlot, oneSentence, usefulWhy } from "./util.js";

const W = 1080, PAD = 68, MIN_H = 1040, MAX_H = 1440, FOOT_H = 216;
const FONT = '-apple-system, BlinkMacSystemFont, "SF Pro Display", "PingFang SC", "Hiragino Sans GB", sans-serif';
const TOKEN_RE = /[A-Za-z0-9][A-Za-z0-9._%+/-]*|\s+|./gu, WIDE_RE = /[^\x00-\xff]/, HANG_RE = /^[。，、；：！？）》」』.,!?;:]$/;
// https://world.acity.me — Version 2 (25×25, EC-M) 预编码位图矩阵，零外部依赖且实测可扫
const QR_N = 25, QR_ROWS = [
  0x1fdcb7f, 0x104c941, 0x174f35d, 0x1757d5d, 0x175f35d, 0x1052d41, 0x1fd557f, 0x1e500, 0x11774f9,
  0x9b371a, 0xccce7c, 0x11a5366, 0x96a0cf, 0x1f19792, 0x55f7bc, 0x6a64f6, 0x1bed3fc, 0x1cd10,
  0x1fd8550, 0x104171f, 0x175edff, 0x17414e7, 0x1747dca, 0x1042a7e, 0x1fdda47,
];
export const shareUnits = (text) => [...String(text ?? "")].reduce((n, ch) => n + (WIDE_RE.test(ch) ? 2 : 1), 0);

// 中英文混排折行：英文单词优先整块移动，行尾标点悬挂防孤字换行，超出行数补省略号。
export function wrapShareLines(text, maxUnits = 32, maxLines = 3) {
  const src = String(text ?? "").replace(/\s+/g, " ").trim();
  if (!src || maxUnits < 2 || maxLines < 1) return [];
  const tokens = src.match(TOKEN_RE) || [...src], lines = [];
  let line = "", truncated = false;
  const flush = () => { const clean = line.trimEnd(); line = ""; if (clean) lines.push(clean); };
  outer: for (const raw of tokens) {
    if (/^\s+$/.test(raw)) { if (line && !line.endsWith(" ") && shareUnits(line) < maxUnits) line += " "; continue; }
    for (const piece of shareUnits(raw) <= maxUnits ? [raw] : [...raw]) {
      if (lines.length >= maxLines) { truncated = true; break outer; }
      const limit = HANG_RE.test(piece) && line ? maxUnits + 2 : maxUnits;
      if (shareUnits(line) + shareUnits(piece) <= limit) { line += piece; continue; }
      flush();
      if (lines.length >= maxLines || shareUnits(piece) > maxUnits) { truncated = true; break outer; }
      line = piece;
    }
  }
  if (!truncated && line.trimEnd()) lines.length < maxLines ? flush() : truncated = true;
  if (truncated && lines.length) {
    const chars = [...lines.at(-1).trimEnd()];
    while (chars.length && shareUnits(`${chars.join("")}…`) > maxUnits) chars.pop();
    lines[lines.length - 1] = `${chars.join("").trimEnd()}…`;
  }
  return lines;
}

export function buildSharePayload(ed, { storyId = null, mode = "story", latestId = null, baseUrl = "https://world.acity.me/" } = {}) {
  const stories = (ed?.stories || []).filter((s) => s && s.id != null);
  if (!ed || !stories.length) return null;
  const byId = new Map(stories.map((s) => [Number(s.id), s]));
  const story = mode === "story" ? byId.get(Number(storyId)) : null;
  const slot = editionSlot(ed.id), day = dateMD(String(ed.id || "").slice(0, 10), "zh") || "今日";
  const editionLabel = `${day}${slot?.zh ? ` ${slot.zh}` : ""}`;
  const params = new URLSearchParams();
  if (latestId && ed.id && ed.id !== latestId) params.set("e", ed.id);
  if (story) params.set("s", String(story.id));
  const base = String(baseUrl || "https://world.acity.me/").replace(/\/+$/, "");
  const topIds = Array.isArray(ed.top) ? ed.top : stories.map((s) => s.id);
  return {
    mode: story ? "story" : "edition", story, editionLabel, day,
    topStories: topIds.map((id) => byId.get(Number(id))).filter(Boolean).slice(0, 5),
    headline: String(ed.headline || ""),
    title: story ? String(story.title || "") : `今日世界 — ${editionLabel}`,
    text: story ? oneSentence(story.brief, 90) : oneSentence(ed.headline, 110),
    url: `${base}/${params.size ? `#${params}` : ""}`,
    filename: `今日世界-${day}.png`,
  };
}

function bindLightDismissFallback(dialog) {
  if ("closedBy" in HTMLDialogElement.prototype) return;
  const out = (e) => { const r = dialog.getBoundingClientRect(); return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom; };
  let down = false;
  dialog.addEventListener("pointerdown", (e) => { down = out(e); });
  dialog.addEventListener("pointerup", (e) => { if (down && out(e)) dialog.close(); });
}

const rr = (ctx, x, y, w, h, r) => { ctx.beginPath(); ctx.roundRect ? ctx.roundRect(x, y, w, h, r) : ctx.rect(x, y, w, h); };
const linesFor = (text, fs, width, maxLines) => wrapShareLines(text, Math.max(8, Math.floor((width / fs) * 1.92)), maxLines);
const drawLines = (ctx, lines, x, y, lh) => { lines.forEach((l, i) => ctx.fillText(l, x, y + i * lh)); return lines.length ? y + lines.length * lh : y; };
const catColor = (cat, pal, suf = "") => getComputedStyle(document.documentElement).getPropertyValue(`--c-${catOf(cat)}${suf}`).trim() || pal.accent;

function palette() {
  const cs = getComputedStyle(document.documentElement), dark = document.documentElement.dataset.theme === "dark";
  const v = (k, fb) => cs.getPropertyValue(k).trim() || fb;
  return {
    dark, bgTop: dark ? "#0d1220" : "#ffffff", bgBot: dark ? "#070a11" : "#f3f5f9", card: dark ? "#141a28" : "#f4f6f9",
    ink: v("--ink", dark ? "#f5f5f7" : "#1d1d1f"), ink2: v("--ink-2", dark ? "#a1a1a6" : "#515154"),
    ink3: v("--ink-3", dark ? "#7c7c84" : "#86868b"), accent: v("--accent", dark ? "#0a84ff" : "#0071e3"),
    line: dark ? "rgba(255,255,255,.11)" : "rgba(0,0,0,.09)", grid: dark ? "rgba(110,165,255,.09)" : "rgba(0,113,227,.07)",
    glow: dark ? "rgba(40,115,255,.16)" : "rgba(0,113,227,.09)",
  };
}

function drawBackdrop(ctx, h, pal) {
  const bg = ctx.createLinearGradient(0, 0, 0, h);
  bg.addColorStop(0, pal.bgTop); bg.addColorStop(1, pal.bgBot);
  ctx.fillStyle = bg; ctx.fillRect(0, 0, W, h);
  const cx = W - 110, cy = 120, R = 360;
  const glow = ctx.createRadialGradient(cx, cy, 40, cx, cy, R * 1.35);
  glow.addColorStop(0, pal.glow); glow.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = glow; ctx.fillRect(0, 0, W, Math.min(h, 640));
  ctx.save(); ctx.strokeStyle = pal.grid; ctx.lineWidth = 1.6;
  ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2); ctx.stroke();
  for (const r of [R * 0.34, R * 0.68]) {
    ctx.beginPath(); ctx.ellipse(cx, cy, r, R, 0, 0, Math.PI * 2); ctx.stroke();
    ctx.beginPath(); ctx.ellipse(cx, cy, R, r, 0, 0, Math.PI * 2); ctx.stroke();
  }
  ctx.restore();
}

function drawHeader(ctx, payload, pal) {
  ctx.save(); ctx.translate(PAD + 22, 90); ctx.strokeStyle = pal.accent; ctx.lineCap = "round";
  ctx.lineWidth = 3; ctx.beginPath(); ctx.arc(0, 0, 20, 0, Math.PI * 2); ctx.stroke();
  ctx.lineWidth = 2.2; ctx.beginPath(); ctx.moveTo(-19, 0); ctx.lineTo(19, 0);
  ctx.moveTo(0, -19); ctx.bezierCurveTo(8, -10, 8, 10, 0, 19);
  ctx.moveTo(0, -19); ctx.bezierCurveTo(-8, -10, -8, 10, 0, 19); ctx.stroke(); ctx.restore();
  ctx.fillStyle = pal.ink; ctx.font = `700 34px ${FONT}`; ctx.fillText("今日世界", PAD + 56, 102);
  ctx.fillStyle = pal.ink2; ctx.font = `500 24px ${FONT}`;
  ctx.fillText(payload.editionLabel, W - PAD - ctx.measureText(payload.editionLabel).width, 99);
  ctx.strokeStyle = pal.line; ctx.lineWidth = 1.5;
  ctx.beginPath(); ctx.moveTo(PAD, 144); ctx.lineTo(W - PAD, 144); ctx.stroke();
}

function drawFooter(ctx, h, pal) {
  const fy = h - FOOT_H, qx = W - PAD - 144, qy = fy + 36, qSize = 144, pad = 10, cell = (qSize - pad * 2) / QR_N;
  ctx.strokeStyle = pal.line; ctx.lineWidth = 1.5;
  ctx.beginPath(); ctx.moveTo(PAD, fy); ctx.lineTo(W - PAD, fy); ctx.stroke();
  ctx.fillStyle = pal.ink; ctx.font = `700 32px ${FONT}`; ctx.fillText("world.acity.me", PAD, fy + 82);
  ctx.fillStyle = pal.ink2; ctx.font = `500 24px ${FONT}`; ctx.fillText("10 秒看懂今日世界与市场", PAD, fy + 122);
  ctx.fillStyle = pal.ink3; ctx.font = `400 21px ${FONT}`; ctx.fillText("长按或扫码打开 3D 交互地球与完整复盘", PAD, fy + 158);
  ctx.save(); rr(ctx, qx, qy, qSize, qSize, 16); ctx.fillStyle = "#ffffff"; ctx.fill();
  ctx.strokeStyle = "rgba(0,0,0,.08)"; ctx.lineWidth = 1.5; ctx.stroke();
  ctx.fillStyle = "#111113";
  for (let r = 0; r < QR_N; r++) for (let c = 0; c < QR_N; c++) {
    if ((QR_ROWS[r] >> (QR_N - 1 - c)) & 1) ctx.fillRect(qx + pad + c * cell, qy + pad + r * cell, Math.ceil(cell), Math.ceil(cell));
  }
  ctx.restore();
}

function planStory(payload) {
  const s = payload.story, cw = W - PAD * 2;
  const titleLines = linesFor(s.title, 60, cw, 3), briefLines = linesFor(s.brief || "", 32, cw, 5);
  const raw = [["为什么重要", usefulWhy(s.why), "cat"], ["市场怎么反应", usefulWhy(s.market_reaction), "accent"], ["后续看点", usefulWhy(s.watch_next), "ink2"]]
    .filter(([, txt]) => txt).slice(0, 2);
  const cards = raw.map(([label, txt, tone]) => ({ label, tone, lines: linesFor(txt, 28, cw - 68, 3) }));
  let y = 212 + titleLines.length * 76 + 34 + briefLines.length * 50 + (cards.length ? 26 : 0);
  for (const c of cards) y += 116 + (c.lines.length - 1) * 44 + 20;
  const metaSrc = Number(s.n) >= 2 ? `综合 ${s.n} 篇报道${Number(s.sources_unique) >= 2 ? `  ${s.sources_unique} 家媒体` : ""}` : "";
  if (metaSrc) y += 36;
  return { titleLines, briefLines, cards, metaSrc, height: Math.max(MIN_H, Math.min(MAX_H, y + 48 + FOOT_H)) };
}

function drawStoryMode(ctx, payload, plan, pal) {
  const s = payload.story, cw = W - PAD * 2, cPin = catColor(s.cat, pal, "-pin"), cTxt = catColor(s.cat, pal, "-t"), catZh = CAT[catOf(s.cat)];
  let y = 204;
  ctx.fillStyle = cPin; ctx.beginPath(); ctx.arc(PAD + 7, y - 9, 7, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = cTxt; ctx.font = `600 25px ${FONT}`; ctx.fillText(catZh, PAD + 26, y);
  if (s.place) { ctx.fillStyle = pal.ink2; ctx.font = `500 25px ${FONT}`; ctx.fillText(String(s.place), PAD + 46 + ctx.measureText(catZh).width, y); }
  ctx.fillStyle = pal.ink; ctx.font = `700 60px ${FONT}`; y = drawLines(ctx, plan.titleLines, PAD, y + 74, 76) + 28;
  ctx.fillStyle = pal.ink2; ctx.font = `400 32px ${FONT}`; y = drawLines(ctx, plan.briefLines, PAD, y, 50) + (plan.cards.length ? 22 : 0);
  for (const card of plan.cards) {
    const bh = 116 + (card.lines.length - 1) * 44;
    const barCol = card.tone === "cat" ? cPin : card.tone === "accent" ? pal.accent : pal.ink3;
    rr(ctx, PAD, y, cw, bh, 22); ctx.fillStyle = pal.card; ctx.fill();
    rr(ctx, PAD + 20, y + 24, 6, bh - 48, 3); ctx.fillStyle = barCol; ctx.fill();
    ctx.fillStyle = card.tone === "cat" ? cTxt : card.tone === "accent" ? pal.accent : pal.ink2;
    ctx.font = `700 23px ${FONT}`; ctx.fillText(card.label, PAD + 44, y + 48);
    ctx.fillStyle = pal.ink; ctx.font = `400 28px ${FONT}`; drawLines(ctx, card.lines, PAD + 44, y + 90, 44);
    y += bh + 20;
  }
  if (plan.metaSrc) { ctx.fillStyle = pal.ink3; ctx.font = `500 22px ${FONT}`; ctx.fillText(plan.metaSrc, PAD, y + 26); }
}

function planEdition(payload) {
  const cw = W - PAD * 2, hlLines = linesFor(payload.headline, 41, cw, 4);
  const items = payload.topStories.map((s) => {
    const tLines = linesFor(s.title, 31, cw - 66, 2), sub = oneSentence(s.brief, 36);
    const sLines = sub ? linesFor(sub, 24, cw - 66, 1) : [];
    return { s, tLines, sLines, h: tLines.length * 42 + (sLines.length ? 34 : 0) + 28 };
  });
  const yEnd = 212 + hlLines.length * 56 + 44 + items.reduce((a, it) => a + it.h, 0);
  return { hlLines, items, height: Math.max(MIN_H, Math.min(MAX_H, yEnd + 32 + FOOT_H)) };
}

function drawEditionMode(ctx, payload, plan, pal) {
  let y = 216;
  ctx.fillStyle = pal.ink; ctx.font = `700 41px ${FONT}`; y = drawLines(ctx, plan.hlLines, PAD, y, 56) + 18;
  ctx.strokeStyle = pal.line; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(PAD, y); ctx.lineTo(W - PAD, y); ctx.stroke();
  y += 34;
  plan.items.forEach(({ s, tLines, sLines, h }, i) => {
    const pin = catColor(s.cat, pal, "-pin"), on = catColor(s.cat, pal, "-on");
    if (i > 0) { ctx.strokeStyle = pal.line; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(PAD + 64, y - 16); ctx.lineTo(W - PAD, y - 16); ctx.stroke(); }
    ctx.fillStyle = pin; ctx.beginPath(); ctx.arc(PAD + 20, y + 18, 20, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = on === pal.accent ? "#ffffff" : on; ctx.font = `700 23px ${FONT}`;
    ctx.fillText(String(i + 1), PAD + 20 - ctx.measureText(String(i + 1)).width / 2, y + 26);
    ctx.fillStyle = pal.ink; ctx.font = `600 31px ${FONT}`;
    const afterT = drawLines(ctx, tLines, PAD + 62, y + 29, 42);
    if (sLines.length) { ctx.fillStyle = pal.ink2; ctx.font = `400 24px ${FONT}`; drawLines(ctx, sLines, PAD + 62, afterT + 4, 32); }
    y += h;
  });
}

function drawShareCanvas(payload) {
  const pal = palette(), isStory = payload.mode === "story" && payload.story;
  const plan = isStory ? planStory(payload) : planEdition(payload);
  const canvas = document.createElement("canvas"), ctx = canvas.getContext("2d");
  canvas.width = W; canvas.height = plan.height;
  drawBackdrop(ctx, plan.height, pal); drawHeader(ctx, payload, pal);
  if (isStory) drawStoryMode(ctx, payload, plan, pal); else drawEditionMode(ctx, payload, plan, pal);
  drawFooter(ctx, plan.height, pal);
  return canvas;
}

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch { /* 回退 */ }
  const old = document.activeElement, f = document.createElement("textarea");
  f.value = text; f.setAttribute("readonly", ""); f.style.cssText = "position:fixed;top:0;opacity:0";
  document.body.append(f); f.select();
  let ok = false; try { ok = document.execCommand("copy"); } catch { ok = false; }
  f.remove(); old?.focus?.({ preventScroll: true });
  return ok;
}

function flashCopied(btn, ok) {
  flashCopied.timers ??= new WeakMap();
  clearTimeout(flashCopied.timers.get(btn));
  btn.dataset.label ??= btn.textContent;
  btn.textContent = ok ? "已复制链接" : "复制失败";
  flashCopied.timers.set(btn, setTimeout(() => { btn.textContent = btn.dataset.label; }, 2000));
}

export function initShare({ getEl, state }) {
  const dialog = getEl("shareModal"), seg = getEl("shareSeg"), preview = getEl("sharePreview");
  const downloadBtn = getEl("shareDownload"), linkBtn = getEl("shareLink");
  if (!dialog || !preview || !downloadBtn || !linkBtn) return;
  let storyId = null, mode = "story", payload = null, png = "";

  const syncSeg = () => {
    seg?.style.setProperty("--i", mode === "edition" ? 1 : 0);
    seg?.querySelectorAll("[data-share-mode]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.shareMode === mode)));
  };
  const render = () => {
    payload = buildSharePayload(state.ed, { storyId, mode, latestId: state.index?.[0]?.id });
    if (!payload) return false;
    mode = payload.mode; syncSeg();
    png = drawShareCanvas(payload).toDataURL("image/png"); preview.src = png;
    return true;
  };
  const open = (id) => { storyId = Number(id); mode = "story"; if (render() && !dialog.open) dialog.showModal(); };

  document.addEventListener("click", (e) => { const b = e.target.closest('[data-act="share-story"]'); if (b) open(b.dataset.id); });
  seg?.addEventListener("click", (e) => { const b = e.target.closest("[data-share-mode]"); if (!b) return; mode = b.dataset.shareMode === "edition" ? "edition" : "story"; render(); });
  downloadBtn.addEventListener("click", () => {
    if (!png || !payload) return;
    const a = document.createElement("a"); a.href = png; a.download = payload.filename; document.body.append(a); a.click(); a.remove();
  });
  linkBtn.addEventListener("click", async () => {
    if (!payload) return;
    if (navigator.share) { try { await navigator.share({ title: payload.title, text: payload.text, url: payload.url }); return; } catch (err) { if (err?.name === "AbortError") return; } }
    flashCopied(linkBtn, await copyText(`${payload.title}\n${payload.url}`));
  });
  bindLightDismissFallback(dialog);
  dialog.addEventListener("close", () => { dialog.returnValue = ""; });
  new MutationObserver(() => { if (dialog.open) render(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
}
