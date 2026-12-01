// 「美国经济速览」卡：读 data.us_macro（FRED 最新可算读数，换算全部由 pipeline 算好；同比缺基期时 note 说明原因），
// 和「今晚美股」日程卡同栏上下排；旧版次没有 us_macro 时整卡不出。
// 宏观数据没有统一的好坏方向（通胀升是坏、就业升是好），变化一律中性色，不套红涨绿跌。
import { esc, sparkPath, dateMD, num } from "./util.js";

// 展示顺序与一句话说明；名字以数据里的 name 为准
const META = {
  cpi: "美联储目标 2%",
  core_cpi: "剔除食品和能源",
  core_pce: "美联储最看重的通胀指标",
  unemployment: "就业市场冷热",
  payrolls: "每月第一个周五公布",
  jobless_claims: "每周四公布，裁员风向标",
  gdp: "季环比折年率",
  retail_sales: "美国消费的体温计",
  mortgage30: "房地美每周调查",
  sentiment: "密歇根大学月度调查",
};
const ORDER = Object.keys(META);
const QZH = ["一", "二", "三", "四"];

function periodZh(x) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(x.period || ""));
  if (!m) return "";
  if (x.freq === "Q") return `${QZH[Math.floor((Number(m[2]) - 1) / 3)]}季度`;
  if (x.freq === "W") return `${dateMD(x.period)} 当周`;
  return `${Number(m[2])}月`;
}
const digits = (x) => (x.id === "mortgage30" ? 2 : 1);
function fmtVal(x, v, { signed = false } = {}) {
  if (!Number.isFinite(v)) return "—";
  const s = `${signed && v > 0 ? "+" : ""}${v.toFixed(digits(x))}`;
  return x.unit === "%" ? `${s}%` : x.unit ? `${s}${x.unit === "万人" ? "万" : x.unit}` : s;
}

function cell(x) {
  const v = num(x.value), p = num(x.prev), c = num(x.change);
  const signed = x.id === "payrolls";
  const unit = x.unit === "%" ? "%" : x.unit === "万人" ? "万人" : "";
  const big = Number.isFinite(v) ? `${signed && v > 0 ? "+" : ""}${v.toFixed(digits(x))}` : "—";
  const ar = c == null || Math.abs(c) < 10 ** -digits(x) / 2 ? "持平" : `${c > 0 ? "▲" : "▼"}${Math.abs(c).toFixed(digits(x))}`;
  const sp = (x.spark || []).filter(Number.isFinite);
  return `<li><a class="usm-c" href="${esc(x.url || "https://fred.stlouisfed.org/")}" target="_blank" rel="noopener noreferrer">
    <span class="usm-k"><b>${esc(x.name || x.id)}</b><small>${esc(periodZh(x))}</small></span>
    <span class="usm-m"><span class="usm-v num">${big}${unit ? `<small>${unit}</small>` : ""}</span>
      ${sp.length > 2 ? `<svg class="usm-sp" viewBox="0 0 80 28" preserveAspectRatio="none" aria-hidden="true"><path d="${sparkPath(sp, 80, 28)}"/></svg>` : ""}</span>
    <span class="usm-d"><span class="num">前值 ${fmtVal(x, p, { signed })}</span><i class="num">${ar}</i></span>
    <span class="usm-h${x.note ? " usm-note" : ""}">${esc(x.note || META[x.id] || "")}</span>
  </a></li>`;
}

export function usMacroCard(ed) {
  const u = ed?.data?.us_macro;
  const items = (Array.isArray(u?.items) ? u.items : []).filter((x) => x?.id && Number.isFinite(num(x.value)))
    .sort((a, b) => (ORDER.indexOf(a.id) + 1 || 99) - (ORDER.indexOf(b.id) + 1 || 99));
  if (!items.length) return "";
  return `<article class="tile brief t-usm" id="baro-usmacro">
    <header class="tile-h"><h3>美国经济速览</h3><span class="pill">最新可算读数</span><span class="sub">来源：${esc(u.source_label || "圣路易斯联储 FRED")}</span></header>
    <ul class="usm">${items.map(cell).join("")}</ul>
    <p class="fx-foot">「前值」是上一期公布值；点任一项可看 FRED 原始数据与完整历史</p>
  </article>`;
}
