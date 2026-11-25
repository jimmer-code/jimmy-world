// 股市专题：国家涨跌幅色阶在光照层下绘制，市场短标签在光照层上参与碰撞避让。
// 股市短标签：world[].label 优先，旧版次没有 label 时用 ISO3 → 短名兜底；STOCK_PT 是放标签的代表点（国土质心常跑偏）
export const ISO_SHORT = { USA: "美", CHN: "中", HKG: "港", TWN: "台", JPN: "日", KOR: "韩", IND: "印", DEU: "德", GBR: "英", FRA: "法", AUS: "澳", BRA: "巴", CAN: "加", SGP: "新", ITA: "意", ESP: "西", RUS: "俄", MEX: "墨", IDN: "印尼", ZAF: "南非", SAU: "沙", TUR: "土", NLD: "荷", CHE: "瑞", NZL: "新西兰", ARG: "阿根廷", CHL: "智利", POL: "波", ISR: "以", ARE: "阿", NOR: "挪", SWE: "瑞典" };
export const STOCK_PT = { USA: [-98, 39], CHN: [104, 35], HKG: [114.2, 22.3], TWN: [121, 23.7], JPN: [138, 37], KOR: [127.9, 36.4], IND: [79, 22.5], DEU: [10.4, 51], GBR: [-1.8, 53.5], FRA: [2.4, 46.6], AUS: [134, -25], BRA: [-52, -10], CAN: [-106, 56], SGP: [103.8, 1.35] };
// 股市标签占位优先级：按经济体量排，序号越小越先占位（同屏放不下时小市场让位）
export const STOCK_CORE = new Map(["USA", "CHN", "JPN", "DEU", "GBR", "FRA", "IND", "HKG", "TWN", "KOR", "BRA", "AUS", "CAN", "ITA"].map((iso, i) => [iso, i]));

export function createStocksTheme(rc) {
  function countryGroups(_rc, add) {
    const stocks = rc.tt.stockByIso();
    for (const f of rc.feats) {
      const iso = f.properties.iso;
      const val = stocks.get(iso)?.change_pct;
      if (Number.isFinite(val)) {
        const a = Math.abs(val);
        // 涨跌幅按 |涨跌| 分四档：≥3%、≥1.5%、≥0.5%、其余；色阶方向按涨跌分开
        const step = a >= 3 ? 4 : a >= 1.5 ? 3 : a >= 0.5 ? 2 : 1;
        add(`${val > 0 ? "u" : "d"}${step}`, rc.pal.fx[val > 0 ? "up" : "down"][step - 1], null, f);
      } else add("nd", rc.pal.nodataPat, null, f);  // 无数据：细斜纹，和低涨跌色阶区分开
    }
  }

  // 股市短标签：「美 +4.7%」直接标在图上，做碰撞避让，放不下的按 |涨跌| 小的先舍
  function stockItems(items) {
    const featBy = new Map(rc.feats.map((f) => [f.properties.iso, f]));
    for (const x of rc.ed?.data?.markets?.world || []) {
      const iso = x?.iso;
      const val = Number(x?.change_pct);
      if (!iso || !Number.isFinite(val)) continue;
      const lab = x.label || ISO_SHORT[iso];
      if (!lab) continue;
      let ll = STOCK_PT[iso];
      if (!ll) {
        const f = featBy.get(iso);
        if (!f) continue;
        ll = d3.geoCentroid(f);
      }
      const p = rc.projection.P(ll[0], ll[1]);
      if (!p) continue;
      const up = val > 0.049, dn = val < -0.049;
      items.push({
        key: `f-${iso}`, x: p.x, y: p.y, r: 4, a: p.a, fs: 12, wt: 600,
        parts: [{ t: `${lab} ` }, { t: `${up ? "+" : dn ? "-" : ""}${Math.abs(val).toFixed(1)}%`, c: up ? rc.pal.upT : dn ? rc.pal.downT : null }],
        // 核心经济体按权重先占位，其余市场再按 |涨跌| 竞争剩下的空位
        prio: (STOCK_CORE.has(iso) ? 1000 - STOCK_CORE.get(iso) * 10 : 0) + Math.abs(val),
      });
    }
  }

  return {
    countryGroups,
    drawOverlay(_rc, _now, _obstacles, modeItems) {
      if (rc.morph === 0 || rc.morph === 1) stockItems(modeItems);
    },
    hitTooltip: (hit) => rc.tt.stockTip(hit.f || rc.feats.find((x) => x.properties.iso === hit.iso)),
    countryTooltip: (feat) => rc.tt.stockTip(feat),
    hasAmbient: () => false,
  };
}
