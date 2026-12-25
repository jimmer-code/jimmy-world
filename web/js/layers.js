// 地球图层数据与配套列表：要闻、股市、航运咽喉、地震。

import { esc, fmt, CAT, STATUS, ago, bjDateTime, num } from "./util.js";
import { spark } from "./charts.js";
import { topIds } from "./stories.js";
import { worldFills } from "./markets.js";

export const MODES = [
  ["news", "要闻"],
  ["stocks", "股市"],
  ["ships", "航运"],
  ["quakes", "地震"],
];

const ratio = (c) => (num(c.week) != null && num(c.base) ? c.week / c.base : 1);

export function newsItems(ed, lens, col) {
  const top = topIds(ed, lens);
  return (ed.stories || []).filter((s) => num(s.lat) != null && num(s.lng) != null).map((s) => {
    const rank = top.indexOf(s.id);
    return {
      id: s.id, lng: s.lng, lat: s.lat, z: rank >= 0 ? 100 - rank : s.imp,
      r: rank >= 0 ? 9 : 3 + Math.max(0, s.imp - 3) * 0.6,
      color: col.cat[s.cat] || col.accent,
      label: rank >= 0 ? String(rank + 1) : "",
      ring: s.severity === "urgent",
      kind: "story",
      // 地球标题标签：五件大事恒有，其次紧急、再其次重要度 ≥6；pri < 0 不出标签
      title: s.title, rank: rank + 1, cat: s.cat,
      pri: rank >= 0 ? 1000 - rank : s.severity === "urgent" ? 500 + s.imp : s.imp >= 6 ? s.imp : -1,
      tip: `<b>${esc(s.title)}</b><small>${STATUS[s.status] ? `${STATUS[s.status]} · ` : ""}${CAT[s.cat] || ""} · ${esc(s.place || "")}</small>`,
    };
  });
}

export function shipItems(ed, col) {
  return (ed.data?.chokepoints || []).map((c, i) => {
    const r = ratio(c);
    const low = r < 0.85, high = r > 1.15;
    return {
      id: `cp${i}`, idx: i, lng: c.lng, lat: c.lat, z: c.week,
      r: 3 + Math.sqrt(Math.max(0, c.week || 0)) * 0.9,
      color: low ? col.cat.conflict : high ? col.cat.science : col.cat.tech,
      kind: "choke",
      tip: `<b>${esc(c.name_zh || c.name)}</b><span class="num">日均 ${fmt(c.week, 1)} 艘</span> <small>前四周 ${fmt(c.base, 1)} · ${r >= 1 ? "+" : "−"}${Math.abs((r - 1) * 100).toFixed(0)}%</small><small>截至 ${esc(c.asof || "")}（滞后 ${c.lag_days ?? "?"} 天）</small>`,
    };
  });
}

export function quakeItems(ed, col) {
  return (ed.data?.quakes || []).map((q, i) => ({
    id: `qk${i}`, idx: i, lng: q.lng, lat: q.lat, z: q.mag,
    r: 2 + Math.pow(Math.max(0, q.mag - 4), 1.6) * 2.4,
    color: q.depth < 70 ? col.cat.conflict : q.depth < 300 ? col.cat.disaster : col.cat.politics,
    alpha: 0.75,
    ring: q.mag >= 6,
    kind: "quake",
    tip: `<b>M${fmt(q.mag, 1)} · ${esc(q.place_zh || q.place)}</b><small>震源深度 ${fmt(q.depth, 0)} km · ${bjDateTime(q.time)}</small>`,
  }));
}

export function layerFor(mode, ed, lens, col) {
  if (mode === "stocks") {
    const { fills } = worldFills(ed);
    return { items: [], fills };
  }
  if (mode === "ships") return { items: shipItems(ed, col), fills: null };
  if (mode === "quakes") return { items: quakeItems(ed, col), fills: null };
  return { items: newsItems(ed, lens, col), fills: null };
}

export function legendHTML(mode, ed) {
  if (mode === "news") return `<span class="lg-t">圆点颜色 = 类别，数字 = 今日排名，外圈脉动 = 紧急，点标题看详情</span>`;
  if (mode === "stocks") return `<span class="lg-t">各国主要股指涨跌</span><span class="lg-ramp"><i class="down"></i>跌<i class="flat"></i>平<i class="up"></i>涨</span>`;
  if (mode === "ships") {
    const c = ed.data?.chokepoints?.[0];
    return `<span class="lg-t">28 条航运咽喉 7 日均通行量 vs 前四周</span><span class="lg-ramp"><i class="lg-c-conflict"></i>下降 15%+<i class="lg-c-tech"></i>持平<i class="lg-c-science"></i>上升 15%+</span>${c ? `<small>IMF PortWatch · 截至 ${esc(c.asof)}</small>` : ""}`;
  }
  return `<span class="lg-t">近 24 小时 M4.5+ 地震 · ${(ed.data?.quakes || []).length} 次</span><span class="lg-ramp"><i class="lg-c-conflict"></i>浅源<i class="lg-c-disaster"></i>中源<i class="lg-c-politics"></i>深源</span>`;
}

export function chokeHTML(ed) {
  const list = [...(ed.data?.chokepoints || [])].map((c, i) => ({ c, i, r: ratio(c) })).sort((a, b) => Math.abs(b.r - 1) - Math.abs(a.r - 1));
  if (!list.length) return "";
  return `<div class="pane-h"><h3>航运咽喉</h3><span class="sess">IMF PortWatch · 截至 ${esc(list[0].c.asof || "")}</span></div>
    <p class="note">按偏离前四周均值的幅度排序 · 共 ${list.length} 条，点击在地球上定位。</p>
    <ul class="cp-list">${list.map(({ c, i, r }) => `<li><button type="button" data-choke="${i}">
      <span class="cp-n">${esc(c.name_zh || c.name)}</span>
      ${spark(c.spark, { w: 90, h: 22, fill: false, cls: "neutral" })}
      <span class="num">${fmt(c.week, 1)}<small> 艘/日</small></span>
      <span class="chg ${r < 0.97 ? "down" : r > 1.03 ? "up" : "flat"}">${r >= 1 ? "+" : "−"}${Math.abs((r - 1) * 100).toFixed(0)}%</span>
    </button></li>`).join("")}</ul>`;
}

export function quakeHTML(ed, now = Date.now()) {
  const q = [...(ed.data?.quakes || [])].map((x, i) => ({ x, i })).sort((a, b) => b.x.mag - a.x.mag);
  if (!q.length) return "";
  return `<div class="pane-h"><h3>地震</h3><span class="sess">USGS · 近 24 小时 M4.5+</span></div>
    <p class="note">按震级排序 · 共 ${q.length} 次，点击在地球上定位。</p>
    <ul class="qk-list">${q.map(({ x, i }) => `<li><button type="button" data-quake="${i}"><b class="qk-m num${x.mag >= 6 ? " big" : ""}">${fmt(x.mag, 1)}</b><span class="qk-p">${esc(x.place_zh || x.place)}</span><span class="muted">${fmt(x.depth, 0)} km · ${ago(x.time, now)}</span></button></li>`).join("")}</ul>`;
}
