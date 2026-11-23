// 小工具：类别、颜色、严重程度、时间格式、URL 状态。

export const CAT = {
  conflict: "冲突",
  politics: "政治外交",
  economy: "经济",
  tech: "科技",
  disaster: "灾害",
  society: "社会",
  science: "科学健康",
};
export const CAT_KEYS = Object.keys(CAT);

export const REGIONS = [
  { id: "global", zh: "全球" },
  { id: "asia", zh: "亚洲" },
  { id: "europe", zh: "欧洲" },
  { id: "mideast", zh: "中东" },
  { id: "africa", zh: "非洲" },
  { id: "americas", zh: "美洲" },
  { id: "oceania", zh: "大洋洲" },
];
export const REGION_ZH = Object.fromEntries(REGIONS.map((r) => [r.id, r.zh]));

export const CUR_ZH = {
  CNY: "人民币", JPY: "日元", EUR: "欧元", GBP: "英镑", KRW: "韩元", INR: "印度卢比",
  AUD: "澳元", CAD: "加元", CHF: "瑞士法郎", BRL: "巴西雷亚尔", MXN: "墨西哥比索",
  ZAR: "南非兰特", TRY: "土耳其里拉", IDR: "印尼盾", THB: "泰铢", MYR: "林吉特",
  PHP: "菲律宾比索", SGD: "新加坡元", NZD: "新西兰元", NOK: "挪威克朗", SEK: "瑞典克朗",
  DKK: "丹麦克朗", PLN: "波兰兹罗提", CZK: "捷克克朗", HUF: "匈牙利福林",
  RON: "罗马尼亚列伊", BGN: "保加利亚列弗", ISK: "冰岛克朗", ILS: "以色列谢克尔", HKD: "港币",
};

const EURO_ISO = "AUT BEL HRV CYP EST FIN FRA DEU GRC IRL ITA LVA LTU LUX MLT NLD PRT SVK SVN ESP".split(" ");
// 货币 → 使用它的国家（用来给地图上的国家按汇率涨跌着色）
const CUR_ISO = {
  CNY: ["CHN"], JPY: ["JPN"], GBP: ["GBR"], KRW: ["KOR"], INR: ["IND"], AUD: ["AUS"],
  CAD: ["CAN"], CHF: ["CHE"], BRL: ["BRA"], MXN: ["MEX"], ZAR: ["ZAF"], TRY: ["TUR"],
  IDR: ["IDN"], THB: ["THA"], MYR: ["MYS"], PHP: ["PHL"], NZD: ["NZL"], NOK: ["NOR"],
  SEK: ["SWE"], DKK: ["DNK"], PLN: ["POL"], CZK: ["CZE"], HUF: ["HUN"], RON: ["ROU"],
  BGN: ["BGR"], ISK: ["ISL"], ILS: ["ISR"], EUR: EURO_ISO,
};
export const ISO_CUR = {};
for (const [cur, isos] of Object.entries(CUR_ISO)) for (const iso of isos) ISO_CUR[iso] = cur;

export const CP_ZH = {
  "Suez Canal": "苏伊士运河", "Panama Canal": "巴拿马运河", "Bosporus Strait": "博斯普鲁斯海峡",
  "Bab el-Mandeb Strait": "曼德海峡", "Malacca Strait": "马六甲海峡", "Strait of Hormuz": "霍尔木兹海峡",
  "Cape of Good Hope": "好望角", "Gibraltar Strait": "直布罗陀海峡", "Dover Strait": "多佛尔海峡",
  "Oresund Strait": "厄勒海峡", "Taiwan Strait": "台湾海峡", "Korea Strait": "朝鲜海峡",
  "Tsugaru Strait": "津轻海峡", "Luzon Strait": "吕宋海峡", "Lombok Strait": "龙目海峡",
  "Ombai Strait": "翁拜海峡", "Bohai Strait": "渤海海峡", "Torres Strait": "托雷斯海峡",
  "Sunda Strait": "巽他海峡", "Makassar Strait": "望加锡海峡", "Magellan Strait": "麦哲伦海峡",
  "Yucatan Channel": "尤卡坦海峡", "Windward Passage": "向风海峡", "Mona Passage": "莫纳海峡",
  "Balabac Strait": "巴拉巴克海峡", "Bering Strait": "白令海峡", "Mindoro Strait": "民都洛海峡",
  "Kerch Strait": "刻赤海峡",
};

export const DISASTER_ZH = { TC: "热带气旋", FL: "洪水", WF: "野火", VO: "火山", DR: "干旱" };

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ESC[c]);

export const color = (cat) => `var(--c-${CAT[cat] ? cat : "politics"})`;

export function sev(imp) {
  const n = Number(imp) || 5;
  if (n >= 9) return ["紧急", "var(--crit)"];
  if (n >= 8) return ["重要", "var(--high)"];
  return ["关注", "var(--elev)"];
}

// 取简介里的第一句，太长就截断（五件大事卡片用）
export function oneSentence(text, max = 56) {
  const t = String(text ?? "").trim();
  if (!t) return "";
  const m = t.match(/^[\s\S]*?[。！？!?]/);
  let s = m ? m[0] : t;
  if (s.length > max) s = s.slice(0, max - 1).trimEnd() + "…";
  return s;
}

const BJ = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
export function bjParts(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const p = Object.fromEntries(BJ.formatToParts(d).map((x) => [x.type, x.value]));
  return { month: Number(p.month), day: Number(p.day), hh: p.hour, mm: p.minute };
}
export const fmtClock = (iso) => {
  const p = bjParts(iso);
  return p ? `${p.hh}:${p.mm}` : "";
};
export const fmtDay = (iso) => {
  const p = bjParts(iso);
  return p ? `${p.month}月${p.day}日` : "";
};

// "2026-11-24-am" → "11月24日 早报"
export function editionLabel(id) {
  const m = /^(\d{4})-(\d{2})-(\d{2})-(am|pm)$/.exec(String(id ?? ""));
  if (!m) return String(id ?? "");
  return `${Number(m[2])}月${Number(m[3])}日 ${m[4] === "am" ? "早报" : "晚报"}`;
}

export function parseHash() {
  const p = new URLSearchParams(location.hash.replace(/^#/, ""));
  const out = {};
  if (p.get("s") != null && p.get("s") !== "") out.s = Number(p.get("s"));
  if (p.get("e")) out.e = p.get("e");
  return out;
}

let hashTimer = 0;
export function writeHash(params) {
  const p = new URLSearchParams();
  if (params.e) p.set("e", params.e);
  if (params.s != null && Number.isFinite(Number(params.s))) p.set("s", String(params.s));
  const next = p.toString() ? `#${p}` : location.pathname + location.search;
  if (location.hash.replace(/^#/, "") === p.toString() && p.toString()) return;
  clearTimeout(hashTimer);
  hashTimer = setTimeout(() => history.replaceState(null, "", next), 60);
}

export const debounce = (fn, ms = 120) => {
  let t = 0;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
};

export const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
export const prefersReducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

export async function getJSON(url) {
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) throw new Error(`${res.status} ${url}`);
  return res.json();
}
