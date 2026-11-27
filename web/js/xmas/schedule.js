// 圣诞季节开关与倒计时（纯函数，无 DOM 依赖，统一北京时间 UTC+8 口径）。
// 规则：
//   - ?xmas=0 / off / false 强制关闭；?xmas=1 / on / true 强制开启（便于任意时间预览验收）
//   - world-beta.* 灰度站默认常开
//   - 正式站按北京时间 12 月 1 日 00:00 自动开启，12 月 26 日 23:59 结束（12 月 27 日 00:00 自动恢复日常主题）；
//     仅当 XMAS_AUTO 为 true 时生效，目前关闭（在 beta 确认前正式站不自动换圣诞皮肤）

const BJ_OFFSET_MS = 8 * 3600 * 1000;
const DAY_MS = 86400 * 1000;

export const XMAS_START_MONTH = 12;
export const XMAS_START_DAY = 1;
export const XMAS_END_DAY = 26;
export const XMAS_AUTO = false;  // 正式站按日期自动开启的总开关；要上线圣诞皮肤时改成 true

export function bjYMD(now = new Date()) {
  const d = new Date((now instanceof Date ? now.getTime() : Number(now)) + BJ_OFFSET_MS);
  return { year: d.getUTCFullYear(), month: d.getUTCMonth() + 1, day: d.getUTCDate() };
}

export function isChristmasSeason(now = new Date()) {
  const { month, day } = bjYMD(now);
  return month === XMAS_START_MONTH && day >= XMAS_START_DAY && day <= XMAS_END_DAY;
}

export function shouldEnableXmas({ hostname = "", search = "", now = new Date() } = {}) {
  const q = new URLSearchParams(search || "").get("xmas");
  if (q === "0" || q === "off" || q === "false") return false;
  if (q === "1" || q === "on" || q === "true") return true;
  if (/^world-beta\./i.test(String(hostname || ""))) return true;
  return XMAS_AUTO && isChristmasSeason(now);
}

// 距当年圣诞节（12/25 北京时间）的天数；12/25 返回 0，12/24 返回 1，12/26 及之后返回 null
export function daysUntilChristmas(now = new Date()) {
  const { year, month, day } = bjYMD(now);
  const todayUtc = Date.UTC(year, month - 1, day);
  const xmasUtc = Date.UTC(year, 11, 25);
  const days = Math.round((xmasUtc - todayUtc) / DAY_MS);
  return days >= 0 ? days : null;
}
