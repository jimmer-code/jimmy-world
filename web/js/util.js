// 小工具：类别、地区、中文字典、格式化、派生字段（兼容新旧版次）、URL 状态、图标。

export const CAT = { conflict: "冲突",
  politics: "政治",
  economy: "经济",
  tech: "科技",
  disaster: "灾害",
  society: "社会",
  science: "科学",
}; export const CAT_KEYS = Object.keys(CAT);
export const catOf = (c) => (CAT[c] ? c : "politics");
export const ccls = (cat) => `cc-${cat === null ? "neutral" : catOf(cat)}`; // 模板用：class="cc-…" 带出整组类别色变量
export const mapIso = (iso) => (iso === "TWN" || iso === "HKG" || iso === "MAC" ? "CHN" : iso); // 地图因素材把台港澳并入中国

// 按当前榜单名次优先、其次重要度排序；右栏榜单与全部要闻共用（scoreOf 供不同口径覆写）
export function sortIdsByRank(ids, byId, topRank, scoreOf = (s) => Number(s?.imp) || 0) { const rank = (id) => (topRank?.has(id) ? topRank.get(id) : 99);
  return [...ids].sort((a, b) => rank(a) - rank(b) || scoreOf(byId?.get(b)) - scoreOf(byId?.get(a)));
}
// 地图事件排序权重：当前榜单名次越高越靠前，其余按编辑重要度
export const prioByRank = (s, topRank) => (topRank?.has(s.id) ? 100 - topRank.get(s.id) : 0) + (Number(s.imp) || 0);

export const REGIONS = [
  { id: "global", zh: "全球" },
  { id: "asia", zh: "亚洲" },
  { id: "mideast", zh: "中东" },
  { id: "europe", zh: "欧洲" },
  { id: "africa", zh: "非洲" },
  { id: "americas", zh: "美洲" },
  { id: "oceania", zh: "大洋洲" },
]; export const REGION_ZH = Object.fromEntries(REGIONS.map((r) => [r.id, r.zh]));
// 地区视野：[西经度, 南纬度, 东经度, 北纬度]
export const REGION_BOX = { asia: [60, -10, 150, 55],
  mideast: [25, 10, 65, 42],
  europe: [-12, 35, 45, 66],
  africa: [-20, -36, 52, 37],
  americas: [-130, -50, -32, 60],
  oceania: [110, -48, 180, 0],
};

export const STATUS = { new: "新", developing: "进展", ongoing: "持续" };

export const CUR_ZH = { USD: "美元", CNY: "人民币", JPY: "日元", EUR: "欧元", GBP: "英镑", KRW: "韩元", INR: "印度卢比",
  AUD: "澳元", CAD: "加元", CHF: "瑞士法郎", BRL: "巴西雷亚尔", MXN: "墨西哥比索",
  ZAR: "南非兰特", TRY: "土耳其里拉", IDR: "印尼盾", THB: "泰铢", MYR: "林吉特",
  PHP: "菲律宾比索", SGD: "新加坡元", NZD: "新西兰元", NOK: "挪威克朗", SEK: "瑞典克朗",
  DKK: "丹麦克朗", PLN: "波兰兹罗提", CZK: "捷克克朗", HUF: "匈牙利福林",
  RON: "罗马尼亚列伊", BGN: "保加利亚列弗", ISK: "冰岛克朗", ILS: "以色列谢克尔", HKD: "港币",
};

export const CP_ZH = { "Suez Canal": "苏伊士运河", "Panama Canal": "巴拿马运河", "Bosporus Strait": "博斯普鲁斯海峡",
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
// 默认就要列出的核心海峡（其余有明显异动才列）
export const CP_CORE = new Set([
  "Strait of Hormuz", "Suez Canal", "Bab el-Mandeb Strait", "Malacca Strait", "Panama Canal",
  "Taiwan Strait", "Bosporus Strait", "Cape of Good Hope", "Gibraltar Strait",
]); export const cpName = (c) => c.name_zh || CP_ZH[c.name] || "某海峡";
export const cpShort = (c) => { const name = cpName(c);
  const short = name.replace(/(海峡|运河|水道)$/, ""); return [...short].length >= 3 ? short : name; // 「曼德海峡」这类两字专名保留通名，避免只剩「曼德」
}; export const cpPct = (c) => (c.base > 0 && c.week != null ? ((c.week - c.base) / c.base) * 100 : null);

export const DISASTER_ZH = { TC: "热带气旋", FL: "洪水", WF: "山火", VO: "火山", DR: "干旱", EQ: "地震", TS: "海啸" }; export const LEVEL_ZH = { Red: "红色预警", Orange: "橙色预警", Green: "绿色预警" };
export const levelRank = (lv) => ({ Red: 3, Orange: 2, Green: 1 }[lv] || 0);

// 常见英文国名 / 海区 → 中文（灾害、地震地点没有中文时兜底）
const EN_ZH = { "China": "中国", "Japan": "日本", "Indonesia": "印度尼西亚", "Philippines": "菲律宾", "Thailand": "泰国",
  "Vietnam": "越南", "Viet Nam": "越南", "Malaysia": "马来西亚", "Myanmar": "缅甸", "India": "印度",
  "Pakistan": "巴基斯坦", "Bangladesh": "孟加拉国", "Nepal": "尼泊尔", "Afghanistan": "阿富汗", "Iran": "伊朗",
  "Iraq": "伊拉克", "Turkey": "土耳其", "Türkiye": "土耳其", "Greece": "希腊", "Italy": "意大利",
  "Spain": "西班牙", "Portugal": "葡萄牙", "France": "法国", "Ireland": "爱尔兰", "United Kingdom": "英国",
  "Germany": "德国", "Russia": "俄罗斯", "Ukraine": "乌克兰", "United States": "美国", "USA": "美国",
  "Mexico": "墨西哥", "Canada": "加拿大", "Chile": "智利", "Peru": "秘鲁", "Ecuador": "厄瓜多尔",
  "Colombia": "哥伦比亚", "Argentina": "阿根廷", "Brazil": "巴西", "Bolivia": "玻利维亚", "Guatemala": "危地马拉",
  "Honduras": "洪都拉斯", "Nicaragua": "尼加拉瓜", "Haiti": "海地", "Cuba": "古巴", "Australia": "澳大利亚",
  "New Zealand": "新西兰", "Papua New Guinea": "巴布亚新几内亚", "Solomon Islands": "所罗门群岛",
  "Vanuatu": "瓦努阿图", "Fiji": "斐济", "Fiji Islands": "斐济群岛", "Tonga": "汤加", "Samoa": "萨摩亚",
  "Cook Islands": "库克群岛", "Palau": "帕劳", "Timor Leste": "东帝汶", "Timor-Leste": "东帝汶",
  "Taiwan": "台湾", "South Korea": "韩国", "North Korea": "朝鲜", "Mongolia": "蒙古", "Kazakhstan": "哈萨克斯坦",
  "Egypt": "埃及", "Libya": "利比亚", "Sudan": "苏丹", "Ethiopia": "埃塞俄比亚", "Somalia": "索马里",
  "Kenya": "肯尼亚", "Nigeria": "尼日利亚", "Congo": "刚果", "South Africa": "南非", "Mozambique": "莫桑比克",
  "Madagascar": "马达加斯加", "Algeria": "阿尔及利亚", "Morocco": "摩洛哥", "Iceland": "冰岛", "Alaska": "阿拉斯加",
  "Hawaii": "夏威夷", "South Sandwich Islands": "南桑威奇群岛", "Macquarie Island": "麦夸里岛",
  "Kermadec Islands": "克马德克群岛", "Mid-Atlantic Ridge": "大西洋中脊", "Kuril Islands": "千岛群岛",
  "Aleutian Islands": "阿留申群岛", "Mariana Islands": "马里亚纳群岛", "Banda Sea": "班达海",
  "Molucca Sea": "马鲁古海", "Caribbean Sea": "加勒比海", "East Pacific Rise": "东太平洋海隆",
};
export function enToZh(name) { const t = String(name ?? "").trim();
  if (!t) return ""; if (EN_ZH[t]) return EN_ZH[t];
  const m = /^(?:the\s+)?(?:(north|south|east|west|central|southern|northern|eastern|western)[a-z]*\s+(?:of\s+)?)?(?:the\s+)?(.+?)(?:\s+region)?$/i.exec(t); if (m && EN_ZH[m[2]]) return EN_ZH[m[2]];
  return "";
}

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }; export const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ESC[c]);

// 重要度（0-100）：新版次 scores.importance 优先，旧版次按 imp×10 推算；都没有为 null
export function impScore(s) { const v = num(s?.scores?.importance);
  if (v != null) return clamp(v, 0, 100); const imp = num(s?.imp);
  return imp != null ? imp * 10 : null;
}
// 热度排序值：新版次 scores.heat（0-100）优先，旧版次退回报道篇数 n；只用于排序，不直接展示
export function heatScore(s) { const v = num(s?.scores?.heat);
  return v != null ? clamp(v, 0, 100) : (num(s?.n) ?? 0);
}
// 紧急 / 重点徽章：新版次 severity 字段直接给语义（urgent 红「紧急」、major 中性「重点」、normal 不显示）；
// 旧版次没有 severity 时一律按 imp ≥ 7 → 重点，绝不推断紧急（数据约定）
export function sev(s) { const v = s?.severity;
  if (v === "urgent") return { zh: "紧急", cls: "crit" }; if (v === "major") return { zh: "重点", cls: "high" };
  if (v === "normal") return null; const imp = num(s?.imp) ?? (num(s?.scores?.importance) != null ? num(s.scores.importance) / 10 : null);
  return imp != null && imp >= 7 ? { zh: "重点", cls: "high" } : null;
}
// 要闻双视角：世界大事（默认）/ 中国视角。key 是版次里的排好序的榜单，旧版次没有时用 seed + rank 现场排：
// 世界大事接旧 ed.top 再按重要度补齐；中国视角按 importance_china，旧版次退回「重要度 + 涉华 + 市场影响」的确定性代理分
const chinaProxy = (s) => (impScore(s) ?? 0) + (s?.is_china ? 20 : 0) + 2 * (num(s?.scores?.market) ?? 0);
export const LENS_SPEC = {
  world: { zh: "世界大事", key: "top_world", seed: (ed) => ed?.top, rank: (s) => impScore(s) ?? 0, score: (s) => impScore(s) },
  china: { zh: "中国视角", key: "top_china", seed: () => [], rank: (s) => num(s?.scores?.importance_china) ?? chinaProxy(s), score: (s) => num(s?.scores?.importance_china) ?? impScore(s) },
};
export const TOP_LIMITS = [5, 10];
export const lensOf = (lens) => (LENS_SPEC[lens] ? lens : "world");
export const topLimitOf = (n) => (TOP_LIMITS.includes(Number(n)) ? Number(n) : 5);
export const lensScore = (s, lens = "world") => LENS_SPEC[lensOf(lens)].score(s);
export const lensHeadline = (ed, lens = "world") => String((lensOf(lens) === "china" && ed?.headline_china) || ed?.headline || "");
export function lensTopIds(ed, lens = "world", limit = 5) { const spec = LENS_SPEC[lensOf(lens)];
  const stories = (ed?.stories || []).filter((s) => s && s.id != null); const have = new Set(stories.map((s) => s.id));
  const valid = (ids) => (Array.isArray(ids) ? ids : []).filter((id) => have.has(id)); const given = valid(ed?.[spec.key]);
  const ids = given.length ? given : [...valid(spec.seed(ed)), ...stories.slice().sort((a, b) => spec.rank(b) - spec.rank(a)).map((s) => s.id)];
  return [...new Set(ids)].slice(0, topLimitOf(limit));
}
// 右栏 / 手机卡片共用的视角 + 条数切换（data-lens / data-top-limit 由 router.js 统一分发）
export function lensControls(lens, limit, cls = "") { const btn = (attr, v, label, on) => `<button type="button" ${attr}="${v}" aria-pressed="${on}">${label}</button>`;
  return `<div class="lens-bar${cls ? ` ${cls}` : ""}"><div class="seg seg-sm" role="group" aria-label="要闻视角">${Object.entries(LENS_SPEC).map(([id, s]) => btn("data-lens", id, s.zh, id === lens)).join("")}</div>`
    + `<div class="seg seg-sm seg-limit" role="group" aria-label="显示条数">${TOP_LIMITS.map((n) => btn("data-top-limit", n, `前 ${n}`, n === limit)).join("")}</div></div>`;
}

export function oneSentence(text, max = 60) { const t = String(text ?? "").trim();
  if (!t) return ""; const m = t.match(/^[\s\S]*?[。！？!?]/);
  let s = m ? m[0] : t; if (s.length > max) s = s.slice(0, max - 1).trimEnd() + "…";
  return s;
}

// why 为空或是一句空话就不显示
const BOILER = /^(暂无|无|没有直接关系|与我们(关系|无关)|对世界(有|的)影响|值得关注|有待观察|影响有限)[。.]?$/;
export const usefulWhy = (w) => { const t = String(w ?? "").trim();
  return t.length >= 10 && !BOILER.test(t) ? t : "";
};

// 演进态：新字段 status 优先；旧版次按 first_seen 推算（整版都是「新」时不标，免得满屏一样）
export function statusMap(ed) { const stories = ed.stories || [];
  const gen = Date.parse(ed.generated); const out = new Map();
  let anyExplicit = false;
  for (const s of stories) { if (STATUS[s.status]) { out.set(s.id, s.status); anyExplicit = true; continue; }
    const fs = Date.parse(s.first_seen); if (Number.isFinite(fs) && Number.isFinite(gen)) out.set(s.id, gen - fs > 6 * 3600e3 ? "ongoing" : "new");
  }
  if (!anyExplicit && stories.length && [...out.values()].every((v) => v === "new")) out.clear(); return out;
}

const BJ = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
export function bjParts(iso) { const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null; const p = Object.fromEntries(BJ.formatToParts(d).map((x) => [x.type, x.value]));
  return { year: Number(p.year), month: Number(p.month), day: Number(p.day), hh: p.hour, mm: p.minute };
}
export const fmtClock = (iso) => { const p = bjParts(iso); return p ? `${p.hh}:${p.mm}` : ""; };
export const fmtDay = (iso) => { const p = bjParts(iso); return p ? `${p.month}月${p.day}日` : ""; };
// 北京时间日历日（YYYY-MM-DD）：判断行情 trade_date 是不是「当日」用
export function bjDateStr(v) { const d = v instanceof Date ? v : new Date(v);
  return Number.isNaN(d.getTime()) ? "" : new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai" }).format(d);
}
// 只有日期的字符串（"2026-11-15"）按字面取，不做时区换算
export function dateMD(s, sep = "/") { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(s ?? ""));
  if (!m) return "";
  return sep === "zh" ? `${Number(m[2])}月${Number(m[3])}日` : `${Number(m[2])}${sep}${Number(m[3])}`;
}

// 版次时段：北京时间 7 档整点（00/06/09/12/15/18/21）+ 旧 am/pm；其他合法两位小时兜底「HH时」
const SLOT_ZH = { "00": "深夜", "06": "晨报", "09": "早报", "12": "午报", "15": "收盘", "18": "晚报", "21": "夜报", am: "早报", pm: "晚报" }; const LEGACY_SLOT_HOUR = { am: 7, pm: 17 }; // 旧版次没有时刻，按大致出刊时间排序

// 时段信息 { code, zh, clock, kind, sortHour }：kind 取 edition_type 优先，否则 HH ≥ 12 为 pm
export function editionSlot(idOrEd) { const ed = idOrEd && typeof idOrEd === "object" ? idOrEd : null;
  const id = String(ed ? ed.id : idOrEd ?? ""); const code = /^\d{4}-\d{2}-\d{2}-(am|pm|\d{2})$/.exec(id)?.[1];
  const sortHour = code === "am" || code === "pm" ? LEGACY_SLOT_HOUR[code]
    : /^\d{2}$/.test(code || "") && Number(code) < 24 ? Number(code) : null; if (sortHour == null) return null;
  return { code,
    zh: SLOT_ZH[code] || `${code}时`,
    clock: code === "am" || code === "pm" ? "" : `${code}:00`,
    kind: ed?.edition_type === "am" || ed?.edition_type === "pm" ? ed.edition_type : sortHour >= 12 ? "pm" : "am",
    sortHour,
  };
}

// 版次类型：新字段 edition_type 优先，否则按 id 后缀推算（-pm 或 HH ≥ 12 为 pm）
export const editionKind = (ed) => (ed?.edition_type === "am" || ed?.edition_type === "pm"
  ? ed.edition_type
  : editionSlot(ed?.id)?.kind ?? (/-pm$/.test(String(ed?.id ?? "")) ? "pm" : "am")); export const KIND_ZH = { am: "早报", pm: "晚报" };

// 版次标题：常规「11月24日 15:00 收盘」、紧凑「11/24 收盘」、clock「11/24 15:00」；旧版「11月24日 早报 / 晚报」
export function editionLabel(id, { compact = false, clock = false } = {}) { const s = editionSlot(id);
  if (!s) return String(id ?? ""); const day = String(id).slice(0, 10);
  if (clock) return `${dateMD(day)} ${s.clock || s.zh}`; // 「11/24 09:00」：同一天多档版次一眼分清
  if (compact) return `${dateMD(day)} ${s.zh}`;
  return `${dateMD(day, "zh")}${s.clock ? ` ${s.clock}` : ""}${SLOT_ZH[s.code] ? ` ${s.zh}` : ""}`;
}

// 给观众看的版次：每天只留早报（09:00，旧版次 -am）和晚报（21:00，旧版次 -pm），再加上最新一版。
// 流水线仍每天出 7 档，其余档只在最新时露面；旧链接 #e=<id> 照样能打开。index 须按新到旧排好。
const PUBLIC_ROLE = { "09": "am", am: "am", "21": "pm", pm: "pm" };
export function publicEditions(index) { const list = Array.isArray(index) ? index.filter((x) => x?.id) : [];
  const pick = new Map();
  for (const x of list) { const code = editionSlot(x.id)?.code;
    const role = PUBLIC_ROLE[code]; if (!role) continue;
    const key = `${String(x.id).slice(0, 10)}-${role}`; const had = pick.get(key);
    // 同一天同一角色既有新整点（09/21）又有旧 am/pm 时，取整点那版
    if (!had || (/^\d{2}$/.test(code) && !/^\d{2}$/.test(editionSlot(had.id)?.code))) pick.set(key, x);
  }
  const out = [...pick.values()]; if (list[0] && !out.some((x) => x.id === list[0].id)) out.push(list[0]);
  return out.sort((a, b) => editionSortKey(b.id) - editionSortKey(a.id));
}
// 观众视角的版次名：早报 / 晚报；不是早晚两期的（只会是最新那版，或旧链接打开的）写「最新」或原时段名
export function publicRole(id, latestId) { const role = PUBLIC_ROLE[editionSlot(id)?.code];
  if (role) return { kind: role, zh: KIND_ZH[role] }; const s = editionSlot(id);
  return id === latestId ? { kind: s?.kind || "am", zh: "最新" } : { kind: s?.kind || "am", zh: s?.zh || "" };
}
export function publicLabel(id, latestId, { compact = false } = {}) { const day = String(id ?? "").slice(0, 10);
  const r = publicRole(id, latestId);
  return compact ? `${dateMD(day)} ${r.zh}` : `${dateMD(day, "zh")} ${r.zh}`;
}

// 版次排序键：按北京日期 + 时段真实先后比大小，新 -HH 与旧 -am/-pm 混排不错乱；大 = 新
export function editionSortKey(id) {
  const t = Date.parse(`${String(id ?? "").slice(0, 10)}T00:00:00+08:00`); return (Number.isFinite(t) ? t : 0) + (editionSlot(id)?.sortHour ?? 0) * 3600e3;
}

export function lagDays(cp, generated) { if (Number.isInteger(cp?.lag_days)) return cp.lag_days;
  const a = Date.parse(String(cp?.asof ?? "").slice(0, 10) + "T00:00:00Z"); const g = Date.parse(generated) + 8 * 3600e3; // 按北京日期算
  if (!Number.isFinite(a) || !Number.isFinite(g)) return null; return Math.max(0, Math.floor((g - a) / 86400e3));
}

// 人民币参考价：新字段 cny_rates 优先；否则用「每美元多少外币」的 rate 推算
export const CNY_CURS = ["USD", "EUR", "JPY100", "HKD", "GBP"];
export function cnyRates(fx) { if (!fx) return null;
  const given = fx.cny_rates && typeof fx.cny_rates === "object" ? fx.cny_rates : null; const r = fx.rate || {};
  const ch = fx.change || {}; const out = [];
  for (const k of CNY_CURS) { const cur = k === "JPY100" ? "JPY" : k;
    let v = given && Number.isFinite(given[k]) ? given[k] : null;
    if (v == null && Number.isFinite(r.CNY)) { const per = cur === "USD" ? 1 : r[cur];
      if (Number.isFinite(per) && per > 0) v = (r.CNY / per) * (k === "JPY100" ? 100 : 1);
    }
    if (v == null) continue;
    // 一周变化：外币兑人民币 ≈ (1+外币兑美元)/(1+人民币兑美元) − 1
    let chg = null; const cc = ch.CNY;
    const cx = cur === "USD" ? 0 : ch[cur]; if (Number.isFinite(cc) && Number.isFinite(cx)) chg = ((1 + cx / 100) / (1 + cc / 100) - 1) * 100;
    out.push({ k, cur, name: k === "JPY100" ? "100日元" : CUR_ZH[cur], v, chg });
  }
  return out.length ? out : null;
}

// 以美元为基准的主流汇率：1 美元 = rate 个该货币；chg 为美元相对该货币的涨跌（正 = 美元走强）。
// 新字段 fx.usd（新浪当日实时）优先；旧版次用 frankfurter 的 rate / change 推算（近一周变化）。
const USD_MAIN = [["CNY", "人民币", "元"], ["JPY", "日元", "日元"], ["EUR", "欧元", "欧元"], ["GBP", "英镑", "英镑"], ["HKD", "港币", "港元"], ["KRW", "韩元", "韩元"]];
export function usdRates(fx) { if (!fx) return null;
  if (Array.isArray(fx.usd) && fx.usd.length) { const out = fx.usd.filter((x) => x && Number.isFinite(x.rate))
      .map((x) => ({ code: x.code, name: x.name || CUR_ZH[x.code] || x.code, unit: x.unit || "", rate: x.rate, chg: num(x.change_pct), date: x.date || null, daily: true })); if (out.length) return out;
  }
  const r = fx.rate || {}; const ch = fx.change || {};
  const out = [];
  for (const [code, name, unit] of USD_MAIN) { if (!Number.isFinite(r[code])) continue;
    const c = ch[code]; out.push({ code, name, unit, rate: r[code], chg: Number.isFinite(c) ? (1 / (1 + c / 100) - 1) * 100 : null, daily: false });
  }
  return out.length ? out : null;
}

// 汇率卡两种视角统一成行 {label, rate, unit, chg}：
// - cnyRows：人民币视角（默认）。fx.cny 是当日数据；旧版次退回 cnyRates / rate 推算（近一周）。
// - pairRows：美元基准。fx.pairs 是当日国际惯例报价；旧版次退回 usdRates（1 美元换多少外币）。
export function cnyRows(fx) { if (!fx) return null;
  if (Array.isArray(fx.cny) && fx.cny.length) { const out = fx.cny.filter((x) => x && Number.isFinite(x.rate))
      .map((x) => ({
        label: `${x.per && x.per !== 1 ? `${fmtNum(x.per, 0)} ` : "1 "}${x.name || CUR_ZH[x.code] || x.code}`,
        rate: x.rate, unit: "元", chg: num(x.change_pct),
      })); if (out.length) return { daily: true, rows: out };
  }
  const old = cnyRates(fx); if (!old) return null;
  return { daily: false, rows: old.map((x) => ({ label: x.name, rate: x.v, unit: "元", chg: x.chg })) };
}
export function pairRows(fx) { if (!fx) return null;
  if (Array.isArray(fx.pairs) && fx.pairs.length) { const out = fx.pairs.filter((x) => x && Number.isFinite(x.rate))
      .map((x) => ({ label: x.name || x.pair, rate: x.rate, unit: "", chg: num(x.change_pct) })); if (out.length) return { daily: true, pairs: true, rows: out };
  }
  const usd = usdRates(fx); if (!usd) return null;
  return { daily: usd[0]?.daily === true, pairs: false,
    rows: usd.map((x) => ({ label: x.name, rate: x.rate, unit: x.unit || "", chg: x.chg })),
  };
}

// 数字格式
// null / "" / undefined 不当 0：拿不到的数字一律不显示
export const num = (v) => (v == null || v === "" ? null : Number.isFinite(Number(v)) ? Number(v) : null);
// 亿元金额：≥1 万亿换算成万亿元
export function fmtYi(v, { short = false } = {}) { const n = num(v);
  if (n == null) return ""; const a = Math.abs(n);
  return a >= 10000 ? `${(n / 10000).toFixed(2)}${short ? "万亿" : " 万亿元"}` : `${fmtNum(n, 0)}${short ? "亿" : " 亿元"}`;
}
export function fmtNum(v, d) { if (!Number.isFinite(v)) return "—";
  const dd = d ?? (Math.abs(v) >= 1000 ? 0 : Math.abs(v) >= 100 ? 1 : 2); return v.toLocaleString("zh-CN", { minimumFractionDigits: dd, maximumFractionDigits: dd });
}
// 涨跌：红涨绿跌（国内习惯），配 ▲▼
export function chg(v, d = 2, unit = "%") {
  if (!Number.isFinite(v)) return `<span class="chg flat">—</span>`; const cls = v > 0.005 ? "up" : v < -0.005 ? "down" : "flat";
  const ar = cls === "up" ? "▲" : cls === "down" ? "▼" : "";
  return `<span class="chg ${cls}">${ar ? `<i>${ar}</i>` : ""}${Math.abs(v).toFixed(d)}${unit}</span>`;
}

export function sparkPath(vals, w, h, pad = 2, padX = pad) { const vs = (vals || []).filter(Number.isFinite);
  if (vs.length < 2) return ""; const lo = Math.min(...vs);
  const hi = Math.max(...vs); const X = (i) => padX + (i / (vs.length - 1)) * (w - padX * 2);
  const Y = (v) => h - pad - ((v - lo) / (hi - lo || 1)) * (h - pad * 2);
  return vs.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("");
}

// 国家查询：坐标 → 中文国名（灾害 / 地震的地点兜底）；质心延迟到首次查询才算，不阻塞首屏挂载
// 构造时为每个国家预计算经纬包围盒（跨 ±180 的俄罗斯 / 斐济 / 美国等标 antimeridian，永不按盒排除），
// 查询先命中坐标记忆，再用包围盒筛掉绝大多数国家，最后才调 d3.geoContains——海洋点保留原有质心兜底。
const GEO_PAD = 0.75; // 球面大圆边缘可能微微鼓出顶点包围盒，留一点余量确保零漏判
function geoBBox(f) { const g = f?.geometry;
  if (!g) return null; let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  const walk = (node) => { if (!Array.isArray(node)) return;
    if (typeof node[0] === "number" && typeof node[1] === "number") { const x = node[0], y = node[1];
      if (!Number.isFinite(x) || !Number.isFinite(y)) return; if (x < minX) minX = x;
      if (x > maxX) maxX = x; if (y < minY) minY = y;
      if (y > maxY) maxY = y; return;
    }
    for (const c of node) walk(c);
  }; if (g.type === "GeometryCollection") (g.geometries || []).forEach((x) => walk(x.coordinates));
  else walk(g.coordinates); if (minX === Infinity) return null;
  const anti = maxX - minX > 180; // 多边形横跨 ±180：包围盒不可信，查询时整块回退
  return { x0: minX - GEO_PAD, y0: minY - GEO_PAD, x1: maxX + GEO_PAD, y1: maxY + GEO_PAD, anti };
}
export function makeGeo(countries) { const feats = (countries?.features || []).filter((f) => f.properties?.zh);
  let cents = null; const getCents = () => (cents ??= feats.map((f) => ({ zh: f.properties.zh, c: d3.geoCentroid(f), f })));
  const byIso = new Map(feats.map((f) => [f.properties.iso, f.properties])); const boxes = feats.map(geoBBox);
  const memo = new Map(); // 精确坐标 `${lng},${lat}` → 结果（不量化，避免国界线邻近点串缓存）
  const contains = (f, box, lng, lat) => { if (box && !box.anti && (lng < box.x0 || lng > box.x1 || lat < box.y0 || lat > box.y1)) return false;
    return d3.geoContains(f, [lng, lat]);
  };
  return { byIso,
    at(lng, lat) { if (!Number.isFinite(lng) || !Number.isFinite(lat)) return null;
      const key = `${lng},${lat}`; const memoHit = memo.get(key);
      if (memoHit !== undefined) return memoHit; let hit = null;
      for (let i = 0; i < feats.length; i++) if (contains(feats[i], boxes[i], lng, lat)) { hit = feats[i]; break; }
      let out; if (hit) out = { zh: hit.properties.zh, sea: false };
      else { let best = null;
        let bd = Infinity;
        for (const x of getCents()) { const dd = d3.geoDistance(x.c, [lng, lat]);
          if (dd < bd) { bd = dd; best = x; }
        }
        out = best && bd * 6371 < 1600 ? { zh: best.zh, sea: true } : null;
      }
      if (memo.size > 800) memo.clear(); memo.set(key, out);
      return out;
    },
  };
}
export function coordZh(lng, lat) { if (!Number.isFinite(lng) || !Number.isFinite(lat)) return "某地";
  return `${lat >= 0 ? "北纬" : "南纬"}${Math.abs(lat).toFixed(0)}° ${lng >= 0 ? "东经" : "西经"}${Math.abs(lng).toFixed(0)}°`;
}
export function quakePlace(q, geo) { if (q.place_zh) return q.place_zh;
  const tail = String(q.place || "").split(",").pop().trim(); const hit = geo?.at(q.lng, q.lat);
  if (hit && !hit.sea) return hit.zh; const zh = enToZh(tail);
  if (zh) return /海|洋|脊|隆/.test(zh) ? zh : `${zh}附近${hit?.sea || /of|region/i.test(q.place) ? "海域" : ""}`;
  if (hit) return `${hit.zh}附近海域`; return coordZh(q.lng, q.lat);
}
// GDACS 给没命名的气旋 / 事件只发机器编号（如 Tropical Cyclone 03-20262027-27），这种名字不是地名
const MACHINE_ID = /\d{2}-\d{4,}/;

export function disasterZh(d, geo) { const country = d.country_zh || enToZh(d.country) || geo?.at(d.lng, d.lat)?.zh || "";
  const type = DISASTER_ZH[d.type] || "灾害"; const machine = MACHINE_ID.test(String(d.name_zh || d.name || ""));
  return {
    name: machine ? `${country}${type}` : d.name_zh || `${country}${type}`,
    country,
    type,
    level: d.level_zh || LEVEL_ZH[d.level] || "",
    rank: levelRank(d.level),
    placed: Boolean(country) || (!machine && Boolean(d.name_zh)), // 有可读的国家 / 海域 / 地名
  };
}

export function parseHash() { const p = new URLSearchParams(location.hash.replace(/^#/, ""));
  const out = {}; if (p.get("s") != null && p.get("s") !== "") out.s = Number(p.get("s"));
  if (p.get("e")) out.e = p.get("e"); return out;
}
let hashTimer = 0;
export function writeHash(params) { const p = new URLSearchParams();
  if (params.e) p.set("e", params.e); if (params.s != null && Number.isFinite(Number(params.s))) p.set("s", String(params.s));
  const next = p.toString() ? `#${p}` : location.pathname + location.search; clearTimeout(hashTimer);
  hashTimer = setTimeout(() => history.replaceState(null, "", next), 60);
}

export const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v)); export const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
export const scrollBehavior = () => (reducedMotion() ? "auto" : "smooth"); export const isDesktop = () => matchMedia("(min-width: 960px)").matches;

// 文字截断（按字符，不切坏汉字）
export const clipText = (t, n) => ([...String(t ?? "")].length > n ? [...String(t)].slice(0, n - 1).join("") + "…" : String(t ?? ""));

// 图标：24×24 线性图标，1.75 线宽，圆头圆角，一套风格；颜色跟随 currentColor
const ICONS = { chevL: '<path d="M14.5 6 8.5 12l6 6"/>',
  chevR: '<path d="m9.5 6 6 6-6 6"/>',
  chevD: '<path d="m6.5 9.5 5.5 5.5 5.5-5.5"/>',
  x: '<path d="M7 7l10 10M17 7 7 17"/>',
  plus: '<path d="M12 6v12M6 12h12"/>',
  minus: '<path d="M6 12h12"/>',
  locate: '<circle cx="12" cy="12" r="6.5"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3"/>',
  rotate: '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3"/><path d="M19.6 4.2v3.6H16"/>',
  globe: '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.4 2.3 3.6 5.1 3.6 8.5s-1.2 6.2-3.6 8.5M12 3.5C9.6 5.8 8.4 8.6 8.4 12s1.2 6.2 3.6 8.5"/>',
  map: '<path d="M3.5 6.5 9 4.5l6 2 5.5-2v13l-5.5 2-6-2-5.5 2z"/><path d="M9 4.5v13M15 6.5v13"/>',
  calendar: '<rect x="4" y="5.5" width="16" height="14.5" rx="3.5"/><path d="M4 10h16M8.5 3.5v3.5M15.5 3.5v3.5"/>',
  sun: '<circle cx="12" cy="12" r="3.8"/><path d="M12 2.8v2M12 19.2v2M2.8 12h2M19.2 12h2M5.5 5.5l1.4 1.4M17.1 17.1l1.4 1.4M5.5 18.5l1.4-1.4M17.1 6.9l1.4-1.4"/>',
  moon: '<path d="M19.5 14.6A7.9 7.9 0 0 1 9.4 4.5a7.9 7.9 0 1 0 10.1 10.1z"/>',
  arrowDown: '<path d="M12 5v13.5M6.5 13l5.5 5.5 5.5-5.5"/>',
  arrowUp: '<path d="M12 18.5V5M6.5 10.5 12 5l5.5 5.5"/>',
  coffee: '<path d="M4.5 9h11v5.5a4 4 0 0 1-4 4h-3a4 4 0 0 1-4-4z"/><path d="M15.5 10.5h1a2.5 2.5 0 0 1 0 5h-1"/><path d="M7.5 4.5c0 1 1 1 1 2M11.5 4.5c0 1 1 1 1 2"/>',
  share: '<path d="M12 15V4.5M7.5 9 12 4.5 16.5 9"/><path d="M5.5 12.5v4.75A2.75 2.75 0 0 0 8.25 20h7.5a2.75 2.75 0 0 0 2.75-2.75V12.5"/>',
  external: '<path d="M13.5 5.5h5v5M18.5 5.5l-7.5 7.5M17.5 14v3.5a1.5 1.5 0 0 1-1.5 1.5H7a1.5 1.5 0 0 1-1.5-1.5V8.5A1.5 1.5 0 0 1 7 7h3.5"/>',
  search: '<circle cx="11" cy="11" r="6"/><path d="m15.5 15.5 4 4"/>',
  layers: '<path d="m12 4 8.5 4.5L12 13 3.5 8.5z"/><path d="m3.5 12.5 8.5 4.5 8.5-4.5"/>',
  news: '<rect x="4" y="4.5" width="16" height="15" rx="2.5"/><path d="M8 9h8M8 12.5h8M8 16h5"/>',
  trend: '<path d="M4 16.5 9.5 11l3.5 3.5 7-7"/><path d="M15.5 7.5H20V12"/>',
  branch: '<circle cx="6.5" cy="6.5" r="2.2"/><circle cx="17.5" cy="8.5" r="2.2"/><circle cx="10.5" cy="17.5" r="2.2"/><path d="M8.5 7.2 15.3 8.2M7.6 8.5l2.1 6.8M15.9 10.2l-4 5.7"/>',
};
export function icon(name, size = 16, cls = "") {
  return `<svg class="ic${cls ? ` ${cls}` : ""}" viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ""}</svg>`;
}
