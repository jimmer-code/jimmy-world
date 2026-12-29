// 市场：行情条、A 股（叠加实时快轨）、美股、全球股市与大宗、汇率。实时数据只在最新版次传入。

import { esc, fmt, chg, pct, dir, yi, num, bjDateTime, reducedMotion, flashTo } from "./util.js";
import { spark } from "./charts.js";

const SESSION = { open: "盘中", lunch: "午间休市", pre: "盘前", closed: "已收盘", close: "收盘", prev_close: "上一交易日收盘", intraday: "盘中" };
const NT = [["off", "没看到"], ["maybe", "有点动静"], ["likely", "像在上班"], ["on", "上班了"]];
const LIVE_MAX_AGE = 20 * 60e3;

const freshLive = (live, now) => live && now - Date.parse(live.asof || "") < 36 * 3600e3;
const isLiveSession = (sess) => sess === "open" || sess === "lunch" || sess === "pre";

// 实时 A 股可用：快轨的交易日不早于版次复盘的交易日
export function cnLive(ed, live, now = Date.now()) {
  const cn = freshLive(live, now) ? live.cn : null;
  if (!cn?.indices?.length) return null;
  const td = ed?.data?.ashare?.trade_date || "";
  return !td || (cn.trade_date || "") >= td ? cn : null;
}
export const usLive = (live, now = Date.now()) => (freshLive(live, now) && live.us?.indices?.length ? live.us : null);
export const marketIsLive = (live, now = Date.now()) =>
  !!live && now - Date.parse(live.asof || "") < LIVE_MAX_AGE && ["cn", "us"].some((k) => isLiveSession(live[k]?.session));

// pane：点击后跳到 #markets 里对应的卡片
function tickItem(name, price, change, digits, pane) {
  return `<li><button type="button" class="tk" data-pane="${pane}" data-name="${esc(name)}"><span class="tk-n">${esc(name)}</span><span class="tk-p num">${fmt(price, digits)}</span>${chg(change)}</button></li>`;
}

export function tickerHTML(ed, live, now = Date.now()) {
  const m = ed?.data?.markets || {};
  const out = [];
  const cn = cnLive(ed, live, now), us = usLive(live, now);
  const pick = (arr, ids) => ids.map((id) => (arr || []).find((x) => x.id === id)).filter(Boolean);
  const cnIdx = cn ? pick(cn.indices, ["sse", "chinext", "star50"]) : pick(ed?.data?.ashare?.indices, ["sse", "chinext"]);
  for (const i of cnIdx) out.push(tickItem(i.name, i.price, i.change_pct, 2, "paneA"));
  const hsi = pick(m.indices, ["hsi", "n225"]);
  for (const i of hsi) out.push(tickItem(i.name, i.price, i.change_pct, 2, "paneG"));
  const usIdx = us ? us.indices : pick(m.indices, ["spx", "ndx", "dji"]);
  for (const i of usIdx) out.push(tickItem(i.name, i.price, i.change_pct, 2, "paneUS"));
  for (const c of pick(m.commodities, ["brent", "gold", "gold_cny", "copper"])) out.push(tickItem(c.name, c.price, c.change_pct, 2, "paneCom"));
  for (const c of m.crypto || []) out.push(tickItem(c.name, c.price, c.change_pct, 0, "paneCom"));
  if (m.dxy) out.push(tickItem(m.dxy.name, m.dxy.price, m.dxy.change_pct, 2, "paneCom"));
  const cny = usdQuotes(ed?.data?.fx).find((x) => x.code === "CNY");
  if (cny) out.push(tickItem("美元/人民币", cny.rate, cny.change_pct, 4, "paneFX"));
  return out.join("");
}

function idxTile(i, { span = null } = {}) {
  return `<div class="ix ${dir(i.change_pct)}" data-asset="${esc(i.id)}">
    <div class="ix-h"><span>${esc(i.name)}</span>${chg(i.change_pct)}</div>
    <div class="ix-p num">${fmt(i.price, 2)}</div>
    ${i.spark ? spark(i.spark, { w: 160, h: 34, baseline: i.prev_close, span }) : ""}
  </div>`;
}

export function ashareHTML(ed, live, now = Date.now()) {
  const a = ed?.data?.ashare;
  if (!a) return "";
  const cn = cnLive(ed, live, now);
  const nt = cn && live.nt && live.nt.date === cn.trade_date ? live.nt : null;
  const indices = cn ? cn.indices : a.indices || [];
  const sess = cn ? `${SESSION[cn.session] || ""} · ${cn.quote_time_bj?.slice(5) || ""}` : `${a.trade_date} ${SESSION[a.session] || "收盘"}`;
  const turnover = cn ? cn.turnover_bn : a.turnover_bn;
  const prevT = cn ? nt?.prev_mkt : a.prev_turnover_bn;
  const deltaT = cn ? (num(turnover) != null && num(prevT) != null ? turnover - prevT : null) : a.turnover_delta_bn;
  const ntSrc = nt || a.national_team;
  const lvl = ntSrc?.level || "none";
  const b = a.breadth;
  return `<div class="pane-h"><h3>A 股</h3><span class="sess${cn && isLiveSession(cn.session) ? " live" : ""}">${esc(sess)}</span></div>
    <div class="ix-row">${indices.map((i) => idxTile(i, { span: cn?.span })).join("")}</div>
    <div class="a-stats">
      <div class="a-to"><span class="lbl">两市成交${cn && isLiveSession(cn.session) ? "（盘中累计）" : ""}</span><b class="num">${yi(turnover)}</b>${num(deltaT) != null && !(cn && isLiveSession(cn.session)) ? `<span class="${deltaT >= 0 ? "up" : "down"}">较前日${deltaT >= 0 ? "放量" : "缩量"} ${yi(Math.abs(deltaT))}</span>` : num(prevT) != null ? `<span class="muted">前日全天 ${yi(prevT)}</span>` : ""}</div>
      <div class="a-nt"><span class="lbl">国家队信号</span>
        <div class="nt-g" role="img" aria-label="国家队信号：${esc(ntSrc?.title || "暂无")}">${NT.map(([k, t]) => `<i class="${k === lvl ? "on" : ""}" title="${t}"></i>`).join("")}</div>
        <b>${esc(ntSrc?.title || "等开盘")}</b>${num(ntSrc?.p) != null ? `<span class="muted num">概率 ${(ntSrc.p * 100).toFixed(0)}%</span>` : ""}
      </div>
    </div>
    ${b ? `<div class="breadth"><div class="lbl">${esc(a.trade_date)} 涨跌家数 <span class="muted">涨停 ${b.limit_up} · 跌停 ${b.limit_down}</span></div>
      <div class="br-bar"><i class="up" style="flex:${b.up}"></i><i class="flat" style="flex:${b.flat || 0}"></i><i class="down" style="flex:${b.down}"></i></div>
      <div class="br-n"><span class="up">涨 ${b.up}</span>${b.flat ? `<span class="muted">平 ${b.flat}</span>` : ""}<span class="down">跌 ${b.down}</span></div></div>` : ""}
`;
}

export function ashareSectorsHTML(ed) {
  const a = ed?.data?.ashare;
  if (!a || !(a.leaders?.length || a.policy_highlights?.length)) return "";
  const sectors = (arr, cls) => (arr || []).slice(0, 5).map((x) => `<li class="${cls}"><span>${esc(x.name)}</span>${chg(x.change_pct)}</li>`).join("");
  return `<div class="pane-h"><h3>A 股复盘</h3><span class="sess">${esc(a.trade_date || "")} 收盘</span></div>
    <div class="sectors"><div><h4>领涨行业</h4><ul>${sectors(a.leaders, "up")}</ul></div><div><h4>领跌行业</h4><ul>${sectors(a.laggards, "down")}</ul></div></div>
    ${(a.policy_highlights || []).length ? `<div class="policy"><h4>政策要点</h4><ul>${a.policy_highlights.map((p) => `<li><b>${esc(p.title)}</b><span>${esc(p.impact)}</span></li>`).join("")}</ul></div>` : ""}`;
}

export function usHTML(ed, live, now = Date.now()) {
  const us = usLive(live, now);
  const idx = us ? us.indices : (ed?.data?.markets?.indices || []).filter((i) => i.iso === "USA");
  if (!idx.length) return "";
  const sess = us ? `${SESSION[us.session] || ""} · 北京时间 ${us.quote_time_bj?.slice(5) || ""}` : `北京时间 ${idx[0].bj_time?.slice(5) || ""} ${SESSION[idx[0].session] || ""}`;
  return `<div class="pane-h"><h3>美股</h3><span class="sess${us && isLiveSession(us.session) ? " live" : ""}">${esc(sess)}</span></div>
    <div class="ix-row ix-3">${idx.map((i) => idxTile(i, { span: us?.span })).join("")}</div>`;
}

function assetRow(asset, digits, unit = "") {
  const { id, symbol, iso, region, name, price, change_pct } = asset;
  return `<li data-asset="${esc(id)}" data-keywords="${esc([symbol, iso, region].join(" "))}"><span class="g-n">${esc(name)}</span><span class="num">${fmt(price, digits)}${unit ? `<small>${esc(unit)}</small>` : ""}</span>${chg(change_pct)}</li>`;
}

export function worldHTML(ed) {
  const m = ed?.data?.markets;
  const world = (m?.world || []).filter((w) => w.iso !== "CHN" && w.iso !== "USA");
  if (!world.length) return "";
  return `<div class="pane-h"><h3>全球股市</h3><span class="sess">${m.asof ? `${bjDateTime(m.asof)} 快照 · 地球「股市」图层同源` : ""}</span></div>
    <ul class="g-list g-world">${world.map((w) => assetRow(w, 2)).join("")}</ul>`;
}

export function commoditiesHTML(ed) {
  const m = ed?.data?.markets;
  if (!m?.commodities?.length && !m?.crypto?.length) return "";
  return `<div class="pane-h"><h3>大宗商品与加密</h3><span class="sess">收盘价 / 结算价</span></div>
    <ul class="g-list">${(m.commodities || []).map((c) => assetRow(c, 2, c.unit)).join("")}
      ${(m.crypto || []).map((c) => assetRow(c, 0, c.unit)).join("")}
      ${m.dxy ? assetRow(m.dxy, 2) : ""}</ul>`;
}

function usdQuotes(fx) {
  if (fx?.usd?.length) return fx.usd;
  if (!fx?.rate) return [];
  const names = new Intl.DisplayNames("zh-CN", { type: "currency" });
  return Object.entries(fx.rate).filter(([code, rate]) => /^[A-Z]{3}$/.test(code) && num(rate) > 0)
    .map(([code, rate]) => {
      // 旧版 change 表示本币兑美元的区间涨跌，换成与报价一致的美元兑本币口径。
      const change = num(fx.change?.[code]);
      const change_pct = change != null && change > -100 ? -100 * change / (100 + change) : null;
      return { code, name: names.of(code), rate, change_pct };
    });
}

// 海报只取版次快照，避免把盘中快轨带入历史简报。
export function briefMarkets(ed) {
  const { ashare, markets, fx } = ed.data || {};
  const indices = [...(ashare?.indices || []), ...(markets?.indices || [])];
  const commodities = markets?.commodities || [];
  const pick = (items, id) => items.find((item) => item.id === id && num(item.change_pct) != null);
  const cny = usdQuotes(fx).find((item) => item.code === "CNY" && num(item.change_pct) != null);
  return [
    pick(indices, "sse") || pick(indices, "csi300"),
    pick(indices, "spx") || pick(indices, "ndx"),
    cny && { name: "美元/人民币", change_pct: cny.change_pct },
    pick(commodities, "gold") || pick(commodities, "gold_cny"),
    pick(commodities, "brent") || pick(commodities, "wti"),
  ].filter(Boolean);
}

export function fxHTML(ed) {
  const fx = ed?.data?.fx;
  if (!fx) return "";
  const usd = usdQuotes(fx);
  const cny = fx.cny || [];
  if (!usd.length && !cny.length) return "";
  const date = fx.usd?.length ? usd[0].date || fx.to : [fx.from, fx.to].filter(Boolean).join(" – ");
  function column(rows, base, label) {
    if (!rows.length) return "";
    return `<div><h4>${label}</h4><ul class="g-list${!cny.length ? " g-world" : ""}">${rows.map((c) => {
      const digits = base === "USD" && c.rate > 100 ? 2 : 4;
      return `<li data-base="${base}" data-code="${esc(c.code)}"><span class="g-n">${c.per > 1 ? esc(c.per) : ""}${esc(c.name)}</span><span class="num">${fmt(c.rate, digits)}</span>${chg(c.change_pct)}</li>`;
    }).join("")}</ul></div>`;
  }
  return `<div class="pane-h"><h3>汇率</h3><span class="sess">${esc(date)}</span></div>
    <div class="${cny.length ? "fx-cols" : ""}">${column(cny, "CNY", "外币合人民币")}${column(usd, "USD", "1 美元合")}</div>`;
}

// 地球「股市」图层：国家填色 + 提示
export function worldFills(ed) {
  const fills = new Map();
  const byIso = new Map();
  for (const w of ed?.data?.markets?.world || []) {
    if (num(w.change_pct) == null) continue;
    fills.set(w.iso, w.change_pct);
    byIso.set(w.iso, w);
  }
  return { fills, byIso };
}

export const worldTip = (w, zh) =>
  w ? `<b>${esc(zh || w.iso)} · ${esc(w.name)}</b><span class="num">${fmt(w.price, 2)}</span> <span class="chg ${dir(w.change_pct)}">${pct(w.change_pct)}</span><small>${SESSION[w.session] || ""} ${esc(w.bj_time?.slice(5) || "")}</small>` : "";

/* ---------- 行情条交互：溢出时匀速循环滚动，悬停 / 聚焦 / 拖动 / 滑动即暂停，可拖、可点、可步进 ---------- */
const TK_SPEED = 32; // px/s
const TK_IDLE = 2500; // 手动操作后多久恢复滚动

export function bindTicker(box) {
  const vp = box.querySelector(".tk-vp"), list = vp.querySelector("ul"), play = box.querySelector('[data-tk="play"]');
  let html = "", w1 = 0, pos = 0, last = 0, raf = 0, idleUntil = 0, hover = false, focus = false, visible = true;
  let userPaused = reducedMotion();
  let drag = null, dragged = false, wrapTimer = 0;

  const loops = () => box.classList.contains("loop");
  const running = () => loops() && !userPaused && !hover && !focus && !drag && visible && !document.hidden;
  const syncBtn = () => {
    play.setAttribute("aria-pressed", String(!userPaused));
    play.setAttribute("aria-label", userPaused ? "继续滚动行情" : "暂停滚动行情");
    play.hidden = !loops();
  };
  const wrap = () => { if (loops() && w1 && vp.scrollLeft >= w1) vp.scrollLeft -= w1; };

  function tick(t) {
    raf = 0;
    if (!running()) return;
    if (t < idleUntil) { last = 0; raf = requestAnimationFrame(tick); return; }
    if (!last) pos = vp.scrollLeft;
    pos += last ? (TK_SPEED * Math.min(64, t - last)) / 1000 : 0;
    if (w1 && pos >= w1) pos -= w1;
    vp.scrollLeft = pos;
    last = t;
    raf = requestAnimationFrame(tick);
  }
  const kick = () => { last = 0; if (!raf && running()) raf = requestAnimationFrame(tick); };
  const touch = () => { idleUntil = performance.now() + TK_IDLE; last = 0; kick(); };

  // 内容溢出才复制一份做无缝循环；数据未变不动 DOM，滚动相位保持不变
  function measure() {
    const one = list.querySelector(".tk-copy") ? list.scrollWidth / 2 : list.scrollWidth;
    const over = one > vp.clientWidth + 4;
    if (over !== loops()) {
      const x = vp.scrollLeft;
      list.innerHTML = over ? html + html.replace(/<li>/g, '<li class="tk-copy" aria-hidden="true">').replace(/<button /g, '<button tabindex="-1" ') : html;
      vp.scrollLeft = x;
    }
    box.classList.toggle("loop", over);
    w1 = over ? list.scrollWidth / 2 : 0;
    wrap();
    syncBtn();
    kick();
  }

  function update(next) {
    if (next === html) return;
    html = next;
    const x = vp.scrollLeft;
    box.classList.remove("loop");
    list.innerHTML = html;
    measure();
    vp.scrollLeft = Math.min(x, Math.max(0, list.scrollWidth - vp.clientWidth));
  }

  function step(dir) {
    const d = Math.max(120, vp.clientWidth * 0.6) * dir;
    if (dir < 0 && loops() && vp.scrollLeft + d < 0) vp.scrollLeft += w1;
    vp.scrollBy({ left: d, behavior: reducedMotion() ? "auto" : "smooth" });
    touch();
  }

  box.addEventListener("click", (e) => {
    const b = e.target.closest("[data-tk]");
    if (b) {
      const k = b.dataset.tk;
      if (k === "play") { userPaused = !userPaused; syncBtn(); kick(); } else step(k === "next" ? 1 : -1);
      return;
    }
    const it = e.target.closest(".tk");
    if (!it || dragged) return;
    const pane = document.getElementById(it.dataset.pane);
    const target = pane && !pane.hidden ? pane : document.getElementById("markets");
    const row = pane && [...pane.querySelectorAll(".ix, li")].find((r) => r.querySelector(".ix-h span, .g-n")?.textContent.trim() === it.dataset.name);
    const fx = pane?.querySelector('[data-base="USD"][data-code="CNY"]');
    flashTo(row || fx || target);
  });

  // 鼠标拖动；触屏交给原生横滑
  vp.addEventListener("pointerdown", (e) => {
    if (e.pointerType !== "mouse" || e.button !== 0) { touch(); return; }
    drag = { x: e.clientX, left: vp.scrollLeft, id: e.pointerId };
    dragged = false;
  });
  vp.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const dx = e.clientX - drag.x;
    if (!dragged && Math.abs(dx) > 4) { dragged = true; vp.setPointerCapture(e.pointerId); box.classList.add("dragging"); }
    if (dragged) {
      let left = drag.left - dx;
      if (loops() && w1) { if (left < 0) { left += w1; drag.left += w1; } else if (left >= w1) { left -= w1; drag.left -= w1; } }
      vp.scrollLeft = left;
    }
  });
  const endDrag = () => {
    if (!drag) return;
    drag = null;
    box.classList.remove("dragging");
    setTimeout(() => { dragged = false; }, 0);
    touch();
  };
  vp.addEventListener("pointerup", endDrag);
  vp.addEventListener("pointercancel", endDrag);
  vp.addEventListener("dragstart", (e) => e.preventDefault());
  // 只接管横向滚轮（触控板横扫 / Shift+滚轮），纵向滚轮照常滚页面
  vp.addEventListener("wheel", (e) => { if (Math.abs(e.deltaX) > Math.abs(e.deltaY) || e.shiftKey) touch(); }, { passive: true });
  vp.addEventListener("touchstart", touch, { passive: true });
  vp.addEventListener("scroll", () => { clearTimeout(wrapTimer); wrapTimer = setTimeout(() => { if (!raf) wrap(); }, 160); }, { passive: true });

  box.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") { hover = true; } });
  box.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") { hover = false; kick(); } });
  box.addEventListener("focusin", (e) => { focus = !e.target.closest("[data-tk]"); });
  box.addEventListener("focusout", () => { focus = false; kick(); });
  new IntersectionObserver(([en]) => { visible = en.isIntersecting; kick(); }).observe(box);
  const ro = new ResizeObserver(() => requestAnimationFrame(measure));
  ro.observe(vp);
  ro.observe(list);
  document.addEventListener("visibilitychange", kick);
  syncBtn();
  return { update, get running() { return !!raf && running(); } };
}
