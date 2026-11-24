// 航运专题的主要航线：手工取的海上航点（经度, 纬度），经过的海上咽喉写在 via 里，第一个是这条线的「关键咽喉」，
// 船流密度按它的周均通行量算，它比常态少 15% 以上就画成受阻。航点之间按大圆插值，所以航点要落在海上。
const LANES = [
  {
    id: "asia-eu", zh: "亚欧航线（经苏伊士）", via: ["Malacca Strait", "Suez Canal", "Bab el-Mandeb Strait", "Gibraltar Strait", "Taiwan Strait", "Korea Strait", "Dover Strait"],
    pts: [[129.1, 35.0], [129.2, 34.1], [125, 31.5], [122.8, 30.6], [121.6, 26.5], [119.8, 24.7], [116.5, 22.3], [112, 15], [109, 9], [105.5, 4.5],
      [104.3, 1.2], [102.6, 1.6], [100.4, 3.1], [97.8, 5.6], [95, 6.2], [86, 5.4], [80.6, 5.5], [72, 9.5], [62, 13], [51, 12.7], [45, 12.3],
      [43.35, 12.75], [41, 15.8], [38, 21], [34.8, 26.6], [33.6, 28], [32.5, 29.9], [32.35, 31.3], [28, 33.6], [20, 35.2], [12, 37.2],
      [11.5, 37.6], [8, 38.1], [0, 36.6], [-5.6, 35.95], [-9.6, 37], [-9.9, 43.3], [-6, 47.8], [-3, 49.7], [1.5, 51.0], [3.9, 52.0]],
  },
  {
    id: "cape", zh: "好望角航线", via: ["Cape of Good Hope"],
    pts: [[80.6, 5.5], [70, -5], [58, -20], [45, -30.5], [32, -35.5], [20.9, -35.3], [14, -31], [8, -18], [2, -4], [-10, 4],
      [-18.5, 12], [-19.5, 21], [-15, 30], [-11, 38], [-9.9, 43.3]],
  },
  {
    id: "gulf", zh: "波斯湾原油航线（经霍尔木兹）", via: ["Strait of Hormuz", "Malacca Strait"],
    pts: [[50.4, 26.9], [52.8, 26.4], [55.3, 26.6], [56.86, 26.3], [57.8, 25.2], [60.5, 22.5], [66, 15.5], [74, 8.5], [80.6, 5.5]],
  },
  {
    id: "pacific", zh: "跨太平洋航线", via: [], w: 90,
    pts: [[122.8, 30.6], [131, 30.4], [141, 34.2], [160, 40.5], [180, 44], [-160, 42.5], [-138, 37.5], [-118.4, 33.6]],
  },
  {
    id: "panama", zh: "亚洲—美东航线（经巴拿马）", via: ["Panama Canal", "Windward Passage"],
    pts: [[131, 30.4], [150, 28], [-170, 22], [-130, 13], [-98, 9.5], [-86, 7.2], [-80, 6.9], [-79.3, 8.4], [-79.55, 8.9], [-79.92, 9.38], [-77.5, 13], [-75, 16.5], [-73.7, 20],
      [-72.6, 21.9], [-71.5, 26], [-73.8, 39.5], [-73.9, 40.4]],
  },
  {
    id: "atlantic", zh: "跨大西洋航线", via: ["Dover Strait"],
    pts: [[1.5, 51.0], [-5.5, 49.4], [-20, 47.5], [-40, 44.5], [-60, 41.5], [-73.9, 40.4]],
  },
  {
    id: "black", zh: "黑海粮食航线（经博斯普鲁斯）", via: ["Bosporus Strait"],
    pts: [[30.9, 46.3], [30.9, 44.5], [29.6, 42.2], [29.09, 41.17], [28.2, 40.8], [26.6, 40.3], [25.8, 39.4], [25.2, 37.5], [24.6, 36.3],
      [26.8, 35.8], [28.5, 34.6], [32.35, 31.3]],
  },
  {
    id: "ore", zh: "澳洲铁矿石航线", via: ["Lombok Strait", "Makassar Strait"],
    pts: [[118.6, -19.9], [116.8, -14], [115.8, -8.6], [117.3, -5], [118.4, -2.5], [119.26, 0.35], [120.2, 3.2], [122, 6.8], [121, 9.5],
      [120.4, 12.47], [119.5, 16.5], [120.3, 20], [122.6, 23.5], [122.8, 30.6]],
  },
  {
    id: "baltic", zh: "波罗的海航线", via: ["Oresund Strait", "Dover Strait"],
    pts: [[3.9, 52.0], [6.5, 54.2], [7.2, 56.5], [8.5, 57.6], [10.9, 58.05], [11.8, 56.6], [12.85, 55.5], [14.5, 55.1], [17, 55.5], [19.6, 56.3],
      [20.6, 58.2], [22.8, 59.5], [27, 60]],
  },
];

const STEP = 1.2 * Math.PI / 180; // 插值步长约 1.2°

// 把航点加密成大圆折线，记下每点的累计弧长（弧度），用来按比例取船的位置
function densify(pts) {
  const out = [pts[0]];
  const len = [0];
  for (let i = 1; i < pts.length; i++) {
    const a = pts[i - 1];
    const b = pts[i];
    const d = d3.geoDistance(a, b);
    const n = Math.max(1, Math.ceil(d / STEP));
    const ip = d3.geoInterpolate(a, b);
    for (let k = 1; k <= n; k++) {
      out.push(ip(k / n));
      len.push(len[len.length - 1] + d / n);
    }
  }
  return { line: out, cum: len, total: len[len.length - 1] };
}

// 航线 + 当期咽喉数据 → 画图用的结构；关键咽喉没有数据的航线照样画，密度取中等
export function buildLanes(chokepoints) {
  const by = new Map((chokepoints || []).map((c) => [c.name, c]));
  return LANES.map((l) => {
    const key = by.get(l.via[0]);
    const week = Number.isFinite(key?.week) ? key.week : l.w ?? 40;
    const pct = key?.base > 0 && Number.isFinite(key.week) ? ((key.week - key.base) / key.base) * 100 : null;
    const g = densify(l.pts);
    const ships = Math.max(2, Math.min(28, Math.round(g.total * Math.sqrt(week) * 0.55)));
    return { ...l, ...g, key, week, pct, blocked: pct != null && pct <= -15, ships, seed: (l.id.length * 0.173) % 1 };
  });
}

// 航线上弧长位置 s（弧度）处的经纬度
export function laneAt(lane, s) {
  const { cum, line, total } = lane;
  s = Math.min(Math.max(s, 0), total);
  let lo = 0;
  let hi = cum.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (cum[mid] <= s) lo = mid; else hi = mid;
  }
  const t = (s - cum[lo]) / (cum[hi] - cum[lo] || 1);
  const a = line[lo];
  const b = line[hi];
  let dl = b[0] - a[0];
  if (dl > 180) dl -= 360; else if (dl < -180) dl += 360;
  let lng = a[0] + dl * t;
  if (lng > 180) lng -= 360; else if (lng < -180) lng += 360;
  return [lng, a[1] + (b[1] - a[1]) * t];
}
