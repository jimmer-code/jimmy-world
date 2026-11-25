// 地图悬停 / 固定浮卡：定位、模板与股市附加指数兼容逻辑。
import {
  esc, clamp, CAT, catOf, ccls, cpName, cpPct, chg, quakePlace, disasterZh,
  fmtNum, dateMD, fmtDay, oneSentence, clipText, icon,
} from "../util.js";

export function createTooltip(rc) {
  const { tipEl } = rc;
  const prio = (s) => (rc.topRank.has(s.id) ? 100 - rc.topRank.get(s.id) : 0) + (Number(s.imp) || 0);

  /* ---------- 浮卡 ---------- */
  function showTip(html, anchor, { pinned = false, key = "" } = {}) {
    if (key && rc.tip && rc.tip.key === key && rc.tip.pinned === pinned) { rc.tip.anchor = anchor; placeTip(); return; }
    rc.tip = { anchor, pinned, key, tw: 0, th: 0 };
    tipEl.innerHTML = `${pinned ? `<button class="gt-x" type="button" aria-label="关闭">${icon("x", 14)}</button>` : ""}${html}`;
    tipEl.classList.toggle("is-pinned", pinned);
    tipEl.hidden = false;
    rc.tip.tw = tipEl.offsetWidth;
    rc.tip.th = tipEl.offsetHeight;
    placeTip();
    rc.kick();
  }
  function hideTip(force = false) {
    if (!rc.tip) return;
    if (rc.tip.pinned && !force) return;
    if (rc.tip.pinned && rc.st.focusQ) { rc.st.focusQ = null; rc.invalidate(); }
    rc.tip = null;
    tipEl.hidden = true;
  }
  function placeTip() {
    if (!rc.tip) return;
    const p = rc.projection.P(rc.tip.anchor[0], rc.tip.anchor[1], 0);
    if (!p || p.a < 0.3) { tipEl.style.opacity = "0"; return; }
    tipEl.style.opacity = "";
    const { tw, th } = rc.tip;
    let x = p.x + 16;
    let y = p.y - th - 12;
    const xr = rc.w - rc.inset;
    if (x + tw > xr - 10) x = p.x - 16 - tw;
    if (y < 10) y = p.y + 16;
    x = clamp(x, 10, Math.max(10, xr - tw - 10));
    y = clamp(y, 10, Math.max(10, rc.h - th - 10));
    tipEl.style.transform = `translate3d(${Math.round(x)}px,${Math.round(y)}px,0)`;
  }
  tipEl?.addEventListener("click", (e) => { if (e.target.closest(".gt-x")) { hideTip(true); rc.camera?.scheduleAuto(); } });

  const metaRow = (cat, ...bits) => `<div class="gt-meta ${ccls(cat)}"><i class="gt-dot"></i>${bits.filter(Boolean).map((b) => `<span>${esc(b)}</span>`).join("")}</div>`;
  function storyTip(s) {
    return `${metaRow(s.cat, rc.topRank.has(s.id) ? "今日大事" : "", CAT[catOf(s.cat)], s.place)}
      <div class="gt-t">${esc(s.title)}</div>
      ${s.brief ? `<p class="gt-b">${esc(oneSentence(s.brief, 70))}</p>` : ""}`;
  }
  function countryTip(f) {
    const ids = rc.storyIso.get(f.properties.iso) || [];
    const list = ids.map((id) => rc.byId.get(id)).filter(Boolean).sort((a, b) => prio(b) - prio(a));
    return `<div class="gt-t">${esc(f.properties.zh)}<span class="gt-n">${list.length} 件要闻</span></div>
      <ul class="gt-list">${list.slice(0, 3).map((s) => `<li class="${ccls(s.cat)}"><i class="gt-dot"></i>${esc(clipText(s.title, 20))}</li>`).join("")}</ul>`;
  }
  // 航运浮卡里的涨跌也按警示语义着色：下降才是警示色，回升中性
  const cpChg = (pct) => {
    if (!Number.isFinite(pct)) return `<span class="chg flat">—</span>`;
    const c = pct <= -35 ? rc.pal.shipDanger : pct <= -15 ? rc.pal.shipWarn : "var(--ink-2)";
    const ar = pct > 0.05 ? "▲" : pct < -0.05 ? "▼" : "";
    return `<span class="chg" style="color:${c}">${ar ? `<i>${ar}</i>` : ""}${Math.abs(pct).toFixed(2)}%</span>`;
  };
  function cpTip(cp) {
    const pct = cpPct(cp);
    const kv = [
      ["常态", Number.isFinite(cp.base) ? `${fmtNum(cp.base, 1)} 艘/天` : null],
      ["油轮", cp.tanker != null ? `${fmtNum(cp.tanker, 1)} 艘/天` : null],
      ["集装箱船", cp.container != null ? `${fmtNum(cp.container, 1)} 艘/天` : null],
    ].filter(([, x]) => x);
    const sp = (cp.spark || []).filter(Number.isFinite);
    return `<div class="gt-t">${esc(cpName(cp))}</div>
      <div class="gt-big"><b class="num">${fmtNum(cp.week, 1)}</b><small>艘/天</small>${cpChg(pct)}</div>
      ${kv.length ? `<dl class="gt-kv">${kv.map(([k, x]) => `<div><dt>${k}</dt><dd class="num">${x}</dd></div>`).join("")}</dl>` : ""}
      ${sp.length > 1 ? `<svg class="gt-spark" viewBox="0 0 200 36" preserveAspectRatio="none" aria-hidden="true"><path d="${sparkD(sp)}"/></svg>` : ""}
      ${cp.asof ? `<p class="gt-sub">截至 ${dateMD(cp.asof, "zh")}</p>` : ""}`;
  }
  function quakeTip(q) {
    return `<div class="gt-t">${q.mag.toFixed(1)} 级地震</div>
      <p class="gt-b">${esc(quakePlace(q, rc.geo))}</p>
      <dl class="gt-kv">${Number.isFinite(q.depth) ? `<div><dt>震源深度</dt><dd class="num">${Math.round(q.depth)} 公里</dd></div>` : ""}<div><dt>时间</dt><dd>${esc(dayClock(q.time))}</dd></div></dl>`;
  }
  function disasterTip(d) {
    const z = disasterZh(d, rc.geo);
    return `<div class="gt-t">${esc(z.name)}</div>
      <div class="gt-meta"><span class="lvtag lv-${esc(String(d.level || "green").toLowerCase())}">${esc(z.level || "预警")}</span><span>${esc(z.type)}</span>${z.country ? `<span>${esc(z.country)}</span>` : ""}</div>`;
  }
  // 股市专题：国家 ISO3 → 该国代表股指
  function stockByIso() {
    return new Map((rc.ed?.data?.markets?.world || []).filter((x) => x?.iso).map((x) => [x.iso, x]));
  }
  const stockPx = (v) => Number(v).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
  const stockOk = (e) => e && Number.isFinite(Number(e.price)) && Number(e.price) > 0 && Number.isFinite(Number(e.change_pct));
  // 主指数之外的附加指数（如美国的纳斯达克、道琼斯）：新版次走 world 记录的 extra；
  // 旧版次美国项没有 extra 时从 markets.indices 里找纳指、道指补显
  function stockExtras(x, iso) {
    let extras = (Array.isArray(x?.extra) ? x.extra : []).filter((e) => stockOk(e) && e.name !== x?.name);
    if (!extras.length && iso === "USA") {
      const idx = rc.ed?.data?.markets?.indices || [];
      const find = (ids, re) => idx.find((i) => ids.includes(String(i?.id || "").toLowerCase()) || re.test(String(i?.name || "")));
      extras = [find(["ndx", "ixic", "nasdaq"], /纳斯达克|纳指/), find(["dji", "djia"], /道琼斯|道指/)].filter((e) => stockOk(e));
    }
    return extras;
  }
  function stockTip(f) {
    const x = stockByIso().get(f.properties.iso);
    const val = x ? Number(x.change_pct) : NaN;
    if (!x || !Number.isFinite(val)) return `<div class="gt-t">${esc(f.properties.zh)}</div><p class="gt-b">暂无该国股市数据</p>`;
    const day = /^\d{4}-\d{2}-\d{2}$/.test(x.time || "") ? dateMD(x.time, "zh") : x.time ? fmtDay(x.time) : "";
    const extras = stockExtras(x, f.properties.iso);
    return `<div class="gt-t">${esc(f.properties.zh)}</div>
      <div class="gt-big">${chg(val)}</div><p class="gt-sub">${esc(x.name)} ${Number.isFinite(Number(x.price)) ? stockPx(x.price) : ""}${day ? ` · ${day}` : ""}</p>
      ${extras.length ? `<dl class="gt-kv">${extras.map((e) => `<div><dt>${esc(e.name || "指数")}</dt><dd><span class="num">${stockPx(e.price)}</span> ${chg(Number(e.change_pct))}</dd></div>`).join("")}</dl>` : ""}`;
  }

  return { showTip, hideTip, placeTip, storyTip, countryTip, cpTip, quakeTip, disasterTip, stockTip, stockExtras, stockByIso, sparkD, dayClock };
}

export function sparkD(vals) {
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  return vals.map((x, i) => `${i ? "L" : "M"}${((i / (vals.length - 1)) * 200).toFixed(1)},${(33 - ((x - lo) / (hi - lo || 1)) * 30).toFixed(1)}`).join("");
}
export function dayClock(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const f = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  return `北京时间 ${f.format(d)}`;
}
