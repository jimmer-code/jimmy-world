// 五大资产速览（A 股 / 美股 / 港股 / 黄金 / 汇率）：首屏以下「现在与最近收盘」层的一张表。
// 纯函数、零 DOM：每行的取数规则登记在 CORE_ASSET_SPECS，buildCoreAssets 只按表执行；
// 盘面要点全部由现成行情拼出，不经 LLM、不给投资建议；某行取不到数就整行不出，五行都没有时整卡不出。
import { esc, fmtNum, chg, num, fmtYi, dateMD, bjDateStr, fmtClock, usdRates } from "./util.js";
import { mk, mkSub } from "./barometer.js";
import { marketPlan } from "./marketlive.js";

const LIVE_OPEN = new Set(["open", "lunch"]);
const pct = (v) => { const n = num(v); return n == null ? "" : `${n > 0 ? "+" : n < 0 ? "-" : ""}${Math.abs(n).toFixed(2)}%`; };
const flat = (v) => { const n = num(v); return n != null && Math.abs(n) < 0.005; };
const dots = (...xs) => xs.filter(Boolean).join(" · ");
const byId = (list, id) => (Array.isArray(list) ? list : []).find((x) => x && x.id === id && num(x.price) != null) || null;
const bjShort = (v) => { const m = /^\d{4}-(\d{2})-(\d{2}) (\d{2}:\d{2})$/.exec(String(v || "")); return m ? `${Number(m[1])}/${Number(m[2])} ${m[3]}` : ""; };

// 快轨里某个市场的口径：开盘中写「盘中」，午休写「午间休市」，其余按交易日写「M/D 收盘」
function liveBasis(m) {
  if (m?.session === "open") return "盘中";
  if (m?.session === "lunch") return "午间休市";
  const md = dateMD(m?.trade_date); return md ? `${md} 收盘` : "最新";
}
// 快轨新鲜且该市场有指数才用实时；往期版次调用方传 null
function liveMarket(liveDoc, nowMs, key) {
  if (!liveDoc || !marketPlan(liveDoc, nowMs).show) return null;
  const m = liveDoc[key]; return (m?.indices || []).length ? m : null;
}
// 场所 + 品种：「上金所 Au99.99 / 现货」→「上金所现货」，「COMEX / 期货」→「COMEX期货」
const venueOf = (x, venue, inst) => `${String(x?.venue || venue).split(/\s+/)[0]}${x?.instrument || inst}`;

// A 股盘面要点：成交额 + 涨跌家数 + 领涨行业；涨跌家数与行业是版次快照，只在同一交易日且实时已收盘时才拼进来
function ashSummary(a, { turnover, tradeDate, open = false } = {}) {
  const same = a && !open && (!tradeDate || a.trade_date === tradeDate);
  const turn = fmtYi(turnover ?? (same ? a?.turnover_bn : null), { short: true });
  const b = same ? a?.breadth : null; const up = num(b?.up), down = num(b?.down);
  const lead = same ? (a?.leaders || []).find((x) => x && x.name && num(x.change_pct) != null) : null;
  return dots(turn && `成交 ${turn}`, up != null && down != null && `涨 ${up} 家 / 跌 ${down} 家`, lead && `领涨 ${lead.name} ${pct(lead.change_pct)}`);
}

export const CORE_ASSET_SPECS = [
  { id: "cn", label: "A股", pick(ed, liveDoc, nowMs) {
    const d = ed?.data || {}; const a = d.ashare && typeof d.ashare === "object" ? d.ashare : null;
    const live = liveMarket(liveDoc, nowMs, "cn"); const lx = live && byId(live.indices, "sse");
    if (lx) return { name: lx.name || "上证指数", price: lx.price, delta: lx.change_pct, basis: liveBasis(live),
      summary: ashSummary(a, { turnover: num(live.turnover_bn), tradeDate: live.trade_date, open: LIVE_OPEN.has(live.session) }), jump: "mkt-live" };
    const ax = a && (a.indices || []).find((x) => x && (x.id === "sse" || x.name === "上证指数") && num(x.price) != null);
    if (ax) { const md = dateMD(ax.trade_date || a.trade_date);
      return { name: "上证指数", price: ax.price, delta: ax.change_pct, basis: a.session === "intraday" ? "盘中" : md ? `${md} 收盘` : "最近收盘",
        summary: ashSummary(a), jump: "baro-ashare" };
    }
    const mx = mk(d.markets?.indices, "sse");
    return mx && num(mx.price) != null ? { name: mx.name || "上证指数", price: mx.price, delta: mx.change_pct, basis: mkSub(mx, bjDateStr(ed?.generated)), summary: "", jump: "baro-markets" } : null;
  } },
  { id: "us", label: "美股", pick(ed, liveDoc, nowMs) {
    const live = liveMarket(liveDoc, nowMs, "us"); const lx = live && byId(live.indices, "spx");
    if (lx) { const rest = [["ndx", "纳指"], ["dji", "道指"]].map(([id, zh]) => [zh, byId(live.indices, id)]).filter(([, x]) => x);
      return { name: lx.name || "标普500", price: lx.price, delta: lx.change_pct, basis: liveBasis(live), summary: dots(...rest.map(([zh, x]) => `${zh} ${pct(x.change_pct)}`)), jump: "mkt-live" };
    }
    const m = ed?.data?.markets; const x = mk(m?.indices, "spx"); if (!x || num(x.price) == null) return null;
    const rest = [["ndx", "纳指"], ["dji", "道指"]].map(([k, zh]) => [zh, mk(m.indices, k)]).filter(([, y]) => y && num(y.change_pct) != null);
    return { name: x.name || "标普500", price: x.price, delta: x.change_pct, basis: mkSub(x, bjDateStr(ed?.generated)), summary: dots(...rest.map(([zh, y]) => `${zh} ${pct(y.change_pct)}`)), jump: "baro-markets" };
  } },
  { id: "hk", label: "港股", pick(ed) {
    const m = ed?.data?.markets; const x = mk(m?.indices, "hsi") || (m?.world || []).find((w) => w && w.iso === "HKG");
    return x && num(x.price) != null ? { name: x.name || "恒生指数", price: x.price, delta: x.change_pct, basis: mkSub(x, bjDateStr(ed?.generated)), summary: "", jump: "baro-markets" } : null;
  } },
  { id: "gold", label: "黄金", pick(ed) {
    const list = ed?.data?.markets?.commodities; const cny = mk(list, "gold_cny"); const usd = byId(list, "gold") || byId(list, "xau");
    const ok = (x) => x && num(x.price) != null; if (!ok(cny) && !ok(usd)) return null;
    // 主行优先上金所现货（元/克），国际金（COMEX 期货，美元/盎司）放进要点；两者口径各自写明，绝不混称
    const [x, unit, d, venue] = ok(cny) ? [cny, "元/克", 2, venueOf(cny, "上金所", "现货")] : [usd, "美元/盎司", 0, venueOf(usd, "COMEX", "期货")];
    const intl = ok(cny) && ok(usd) ? `国际金 ${venueOf(usd, "COMEX", "期货")} ${fmtNum(num(usd.price), 0)} 美元/盎司 ${pct(usd.change_pct)}`.trim() : "";
    return { name: ok(cny) ? "上海金" : "国际金", price: x.price, digits: d, unit, delta: x.change_pct, basis: dots(venue, bjShort(x.bj_time)), summary: intl, jump: "baro-markets" };
  } },
  { id: "fx", label: "汇率", pick(ed) {
    const d = ed?.data || {}; const row = (d.fx?.cny || []).find((x) => x && x.code === "USD" && num(x.rate) != null);
    const alt = row ? null : (usdRates(d.fx) || []).find((x) => x.code === "CNY"); if (!row && !alt) return null;
    const rate = row ? num(row.rate) / (num(row.per) || 1) : alt.rate; const delta = row ? num(row.change_pct) : alt.chg;
    const asof = d.fx?.asof ? `${dateMD(bjDateStr(d.fx.asof))} ${fmtClock(d.fx.asof)}`.trim() : ""; const still = flat(delta);
    const dxy = d.markets?.dxy && num(d.markets.dxy.price) != null ? d.markets.dxy : null;
    return { name: "美元兑人民币", value: `1 美元 = ${fmtNum(rate, 4)} 元`, delta, basis: dots(asof, still && "休市或持平"),
      summary: dots(dxy && `美元指数 ${fmtNum(num(dxy.price), 2)} ${pct(dxy.change_pct)}`.trim(), still && "今日较前值无变化，多为周末或假期休市"), jump: "baro-fx" };
  } },
];

// [{ id, label, name, value, delta, basis, summary, jump }]，按表顺序，缺数据的行不出
export function buildCoreAssets(ed, liveDoc = null, nowMs = Date.now()) {
  return CORE_ASSET_SPECS.map((spec) => { const r = spec.pick(ed, liveDoc, nowMs); if (!r) return null;
    const value = r.value ?? `${fmtNum(num(r.price), r.digits ?? 2)}${r.unit ? ` ${r.unit}` : ""}`;
    return { id: spec.id, label: spec.label, name: r.name, value, delta: num(r.delta), basis: r.basis || "", summary: r.summary || "", jump: r.jump };
  }).filter(Boolean);
}

// 「现在 · 进行中」只在快轨新鲜且 A 股或美股确实开盘 / 午休时出现
export function marketOpenNow(liveDoc, nowMs = Date.now()) {
  return !!liveDoc && marketPlan(liveDoc, nowMs).show && ["cn", "us"].some((k) => LIVE_OPEN.has(liveDoc[k]?.session));
}

export function coreAssetsCard(ed, liveDoc = null, nowMs = Date.now()) {
  const rows = buildCoreAssets(ed, liveDoc, nowMs); if (!rows.length) return "";
  return `<article class="tile brief t-assets" id="baro-assets"> <header class="tile-h"><h3>五大资产速览</h3><span class="sub">点一行看完整数据</span></header> <div class="ca"> <div class="ca-head" aria-hidden="true"><span>资产</span><span>最新与涨跌</span><span>口径</span><span>盘面要点</span></div> <ul class="ca-list">${rows.map((r) => `<li><button type="button" class="ca-row" data-jump="${r.jump}" data-asset="${r.id}"> <span class="ca-a"><b>${esc(r.label)}</b><small>${esc(r.name)}</small></span> <span class="ca-v"><span class="num">${esc(r.value)}</span>${r.delta != null ? chg(r.delta) : ""}</span> <span class="ca-b">${esc(r.basis)}</span> <span class="ca-s">${esc(r.summary)}</span> </button></li>`).join("")}</ul> </div> </article>`;
}
