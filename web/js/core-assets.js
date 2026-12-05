import { esc, fmtNum, chg, num, fmtYi, dateMD, bjDateStr, fmtClock, usdRates } from "./util.js";
import { mk, mkSub } from "./barometer.js";
import { marketPlan } from "./marketlive.js";

const LIVE_OPEN = new Set(["open", "lunch"]);
const pct = (v) => { const n = num(v); return n == null ? "" : `${n > 0 ? "+" : n < 0 ? "-" : ""}${Math.abs(n).toFixed(2)}%`; };
const flat = (v) => { const n = num(v); return n != null && Math.abs(n) < 0.005; };
const dots = (...xs) => xs.filter(Boolean).join(" · ");
const byId = (list, id) => (Array.isArray(list) ? list : []).find((x) => x && x.id === id && num(x.price) != null) || null;
const bjShort = (v) => { const m = /^\d{4}-(\d{2})-(\d{2}) (\d{2}:\d{2})$/.exec(String(v || "")); return m ? `${Number(m[1])}/${Number(m[2])} ${m[3]}` : ""; };

function liveBasis(m) {
  if (m?.session === "open") return "盘中";
  if (m?.session === "lunch") return "午间休市";
  const md = dateMD(m?.trade_date); return md ? `${md} 收盘` : "最新";
}
function liveMarket(liveDoc, nowMs, key) {
  if (!liveDoc || !marketPlan(liveDoc, nowMs).show) return null;
  const m = liveDoc[key]; return (m?.indices || []).length ? m : null;
}
const LEGACY_QUOTE_BASIS = { gold: ["COMEX", "期货"], gold_cny: ["上金所", "现货"] };
const venueOf = (x) => { const [venue = "", inst = ""] = LEGACY_QUOTE_BASIS[x?.id] || []; return `${String(x?.venue || venue).split(/\s+/)[0]}${x?.instrument || inst}`; };

function ashSummary(a, { turnover, tradeDate, open = false } = {}) {
  const useClosedSnapshot = Boolean(a && !open && (!tradeDate || a.trade_date === tradeDate));
  const turn = fmtYi(turnover ?? (useClosedSnapshot ? a.turnover_bn : null), { short: true });
  const b = useClosedSnapshot ? a.breadth : null; const up = num(b?.up), down = num(b?.down);
  const lead = useClosedSnapshot ? (a.leaders || []).find((x) => x && x.name && num(x.change_pct) != null) : null;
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
    const peers = (pick) => dots(...[["ndx", "纳指"], ["dji", "道指"]].map(([k, zh]) => { const p = pct(pick(k)?.change_pct); return p && `${zh} ${p}`; }));
    const live = liveMarket(liveDoc, nowMs, "us"); const lx = live && byId(live.indices, "spx");
    if (lx) return { name: lx.name || "标普500", price: lx.price, delta: lx.change_pct, basis: liveBasis(live), summary: peers((id) => byId(live.indices, id)), jump: "mkt-live" };
    const m = ed?.data?.markets; const x = mk(m?.indices, "spx"); if (!x || num(x.price) == null) return null;
    return { name: x.name || "标普500", price: x.price, delta: x.change_pct, basis: mkSub(x, bjDateStr(ed?.generated)), summary: peers((k) => mk(m.indices, k)), jump: "baro-markets" };
  } },
  { id: "hk", label: "港股", pick(ed) {
    const m = ed?.data?.markets; const x = mk(m?.indices, "hsi") || (m?.world || []).find((w) => w && w.iso === "HKG");
    return x && num(x.price) != null ? { name: x.name || "恒生指数", price: x.price, delta: x.change_pct, basis: mkSub(x, bjDateStr(ed?.generated)), summary: "", jump: "baro-markets" } : null;
  } },
  { id: "gold", label: "黄金", pick(ed) {
    const list = ed?.data?.markets?.commodities; const cny = mk(list, "gold_cny"); const hasCny = num(cny?.price) != null;
    const usd = byId(list, "gold") || byId(list, "xau"); if (!hasCny && !usd) return null;
    const usdVenue = venueOf(usd);
    const [x, unit, digits, venue] = hasCny ? [cny, "元/克", 2, venueOf(cny)] : [usd, "美元/盎司", 0, usdVenue];
    const summary = hasCny && usd ? `国际金 ${usdVenue} ${fmtNum(num(usd.price), 0)} 美元/盎司 ${pct(usd.change_pct)}`.trim() : "";
    return { name: hasCny ? "上海金" : "国际金", price: x.price, digits, unit, delta: x.change_pct, basis: dots(venue, bjShort(x.bj_time)), summary, jump: "baro-markets" };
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

export function buildCoreAssets(ed, liveDoc = null, nowMs = Date.now()) {
  return CORE_ASSET_SPECS.map((spec) => { const r = spec.pick(ed, liveDoc, nowMs); if (!r) return null;
    const value = r.value ?? `${fmtNum(num(r.price), r.digits ?? 2)}${r.unit ? ` ${r.unit}` : ""}`;
    return { id: spec.id, label: spec.label, name: r.name, value, delta: num(r.delta), basis: r.basis || "", summary: r.summary || "", jump: r.jump };
  }).filter(Boolean);
}

export function marketOpenNow(liveDoc, nowMs = Date.now()) {
  return !!liveDoc && marketPlan(liveDoc, nowMs).show && ["cn", "us"].some((k) => LIVE_OPEN.has(liveDoc[k]?.session));
}

export function coreAssetsCard(ed, liveDoc = null, nowMs = Date.now()) {
  const rows = buildCoreAssets(ed, liveDoc, nowMs); if (!rows.length) return "";
  return `<article class="tile brief t-assets" id="baro-assets"> <header class="tile-h"><h3>五大资产速览</h3><span class="sub">点一行看完整数据</span></header> <div class="ca"> <div class="ca-head" aria-hidden="true"><span>资产</span><span>最新与涨跌</span><span>口径</span><span>盘面要点</span></div> <ul class="ca-list">${rows.map((r) => `<li><button type="button" class="ca-row" data-jump="${r.jump}"> <span class="ca-a"><b>${esc(r.label)}</b><small>${esc(r.name)}</small></span> <span class="ca-v"><span class="num">${esc(r.value)}</span>${r.delta != null ? chg(r.delta) : ""}</span> <span class="ca-b">${esc(r.basis)}</span> <span class="ca-s">${esc(r.summary)}</span> </button></li>`).join("")}</ul> </div> </article>`;
}
