"""首屏枢纽与首屏以下三层时间轴：五大资产速览、五件大事卡的重要度与影响句、手机 Tab 归属、编号标题卡布局。"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB_JS = ROOT / "web" / "js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")


def run_node(script: str, *args: str):
    res = subprocess.run([NODE, "--input-type=module", "-e", script, *args], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


ED = {
    "id": "2026-11-28-21", "edition_type": "pm", "generated": "2026-11-28T13:00:00Z",
    "data": {
        "ashare": {
            "trade_date": "2026-11-28", "session": "closed", "turnover_bn": 16550.9,
            "breadth": {"up": 4306, "down": 780, "flat": None},
            "leaders": [{"name": "半导体", "change_pct": 3.21}],
            "indices": [{"id": "sse", "name": "上证指数", "price": 3606.49, "change_pct": 1.2}],
        },
        "markets": {
            "indices": [
                {"id": "spx", "name": "标普500", "price": 6800.1, "change_pct": 0.5, "trade_date": "2026-11-27", "session": "close", "bj_time": "2026-11-28 05:00"},
                {"id": "ndx", "name": "纳斯达克", "price": 23000, "change_pct": 2.31},
                {"id": "dji", "name": "道琼斯", "price": 47000, "change_pct": 0.8},
            ],
            "world": [{"iso": "HKG", "name": "恒生指数", "price": 25800, "change_pct": -0.4, "trade_date": "2026-11-28", "session": "close"}],
            "commodities": [
                {"id": "gold_cny", "name": "上海黄金", "price": 950.12, "change_pct": 0.3, "venue": "上金所 Au99.99", "instrument": "现货", "bj_time": "2026-11-28 15:30"},
                {"id": "gold", "name": "COMEX黄金", "price": 4120.5, "change_pct": 0.52, "venue": "COMEX", "instrument": "期货"},
            ],
            "dxy": {"price": 104.24, "change_pct": -0.08},
        },
        "fx": {"asof": "2026-11-28T08:00:00Z", "cny": [{"code": "USD", "name": "美元", "per": 1, "rate": 7.1234, "change_pct": 0}]},
    },
}
LIVE = {
    "asof": "2026-11-28T06:00:00Z",
    "cn": {"session": "open", "trade_date": "2026-11-28", "turnover_bn": 12000, "indices": [{"id": "sse", "name": "上证指数", "price": 3610, "change_pct": 1.3}]},
    "us": {"session": "closed", "trade_date": "2026-11-27", "indices": [
        {"id": "spx", "name": "标普500", "price": 6810, "change_pct": 0.6},
        {"id": "ndx", "name": "纳指", "price": 23100, "change_pct": 1.1},
    ]},
}


def test_core_assets_builder_and_card():
    out = run_node(
        r"""
        const m = await import(process.argv[1]); const ed = JSON.parse(process.argv[2]); const live = JSON.parse(process.argv[3]);
        const at = Date.parse("2026-11-28T06:05:00Z"), stale = Date.parse("2026-11-28T13:00:00Z");
        const goldOnlyUsd = { ...ed, data: { markets: { commodities: [ed.data.markets.commodities[1]] } } };
        const fxMove = { data: { fx: { cny: [{ code: "USD", per: 1, rate: 7.2, change_pct: 0.12 }] } } };
        console.log(JSON.stringify({
          edition: m.buildCoreAssets(ed, null, stale),
          live: m.buildCoreAssets(ed, live, at),
          staleLive: m.buildCoreAssets(ed, live, stale).map((r) => r.jump),
          openNow: [m.marketOpenNow(live, at), m.marketOpenNow(live, stale), m.marketOpenNow(null, at)],
          goldOnlyUsd: m.buildCoreAssets(goldOnlyUsd, null, stale),
          fxMove: m.buildCoreAssets(fxMove, null, stale)[0],
          empty: [m.coreAssetsCard({ data: {} }), m.coreAssetsCard({}), m.coreAssetsCard(null)],
          card: m.coreAssetsCard(ed, null, stale),
          specIds: m.CORE_ASSET_SPECS.map((s) => s.id),
        }));
        """,
        (WEB_JS / "core-assets.js").as_uri(), json.dumps(ED), json.dumps(LIVE),
    )
    assert out["specIds"] == ["cn", "us", "hk", "gold", "fx"]
    rows = {r["id"]: r for r in out["edition"]}
    assert list(rows) == ["cn", "us", "hk", "gold", "fx"]
    # 版次口径：A 股写收盘日期，要点只拼现成的成交额 / 涨跌家数 / 领涨行业
    assert rows["cn"]["basis"] == "11/28 收盘" and rows["cn"]["jump"] == "baro-ashare"
    assert rows["cn"]["summary"] == "成交 1.66万亿 · 涨 4306 家 / 跌 780 家 · 领涨 半导体 +3.21%"
    assert rows["us"]["summary"] == "纳指 +2.31% · 道指 +0.80%" and rows["us"]["jump"] == "baro-markets"
    assert rows["hk"]["name"] == "恒生指数" and rows["hk"]["delta"] == -0.4
    # 黄金：主行上金所现货，国际金写 COMEX 期货，现货与期货口径分开
    assert rows["gold"]["value"] == "950.12 元/克" and rows["gold"]["basis"].startswith("上金所现货")
    assert "COMEX期货" in rows["gold"]["summary"] and "美元/盎司" in rows["gold"]["summary"]
    assert "现货" not in rows["gold"]["summary"]
    # 汇率 0.00%：口径与要点都写明「休市或持平」
    assert rows["fx"]["value"] == "1 美元 = 7.1234 元" and rows["fx"]["delta"] == 0
    assert "休市或持平" in rows["fx"]["basis"] and "美元指数 104.24 -0.08%" in rows["fx"]["summary"]
    assert "休市" not in out["fxMove"]["basis"] and out["fxMove"]["delta"] == 0.12

    # 新鲜快轨覆盖：A 股盘中价、美股收盘价换成快轨；盘中不拼版次快照里的涨跌家数
    live = {r["id"]: r for r in out["live"]}
    assert live["cn"]["value"] == "3,610.00" and live["cn"]["basis"] == "盘中" and live["cn"]["jump"] == "mkt-live"
    assert live["cn"]["summary"] == "成交 1.20万亿"
    assert live["us"]["value"] == "6,810.00" and live["us"]["basis"] == "11/27 收盘" and live["us"]["summary"] == "纳指 +1.10%"
    assert out["staleLive"][:2] == ["baro-ashare", "baro-markets"]  # 快轨超 15 分钟：退回版次
    assert out["openNow"] == [True, False, False]

    # 只有国际金：主行改 COMEX 期货、美元/盎司，要点留空；缺数据的行整行不出
    assert [r["id"] for r in out["goldOnlyUsd"]] == ["gold"]
    g = out["goldOnlyUsd"][0]
    assert g["name"] == "国际金" and g["value"] == "4,121 美元/盎司" and g["basis"] == "COMEX期货" and g["summary"] == ""

    assert out["empty"] == ["", "", ""]
    card = out["card"]
    assert 'id="baro-assets"' in card and card.count('class="ca-row"') == 5
    for jump in ["baro-ashare", "baro-markets", "baro-fx"]:
        assert f'data-jump="{jump}"' in card
    assert "<span>资产</span><span>最新与涨跌</span><span>口径</span><span>盘面要点</span>" in card


def test_top_card_importance_and_impact():
    out = run_node(
        r"""
        const { topCard } = await import(process.argv[1]);
        const base = { id: 7, title: "测试大事", cat: "economy", brief: "第一句事实。第二句不该出现。", scores: { importance: 83.24 } };
        console.log(JSON.stringify({
          full: topCard({ ...base, why: "关税上调会直接推高进口成本，影响国内出口链。后面一句。" }, 0, {}),
          boiler: topCard({ ...base, why: "值得关注" }, 1, {}),
          noScore: topCard({ ...base, scores: null, why: "" }, 2, {}),
          oldImp: topCard({ ...base, scores: null, imp: 7 }, 3, {}),
        }));
        """,
        (WEB_JS / "detail.js").as_uri(),
    )
    full = out["full"]
    assert '<span class="tc-imp num" title="重要度 83.2 / 100">重要度 8.3</span>' in full
    assert '<span class="tc-why"><em>影响</em>关税上调会直接推高进口成本，影响国内出口链。</span>' in full
    assert '<span class="tc-b">第一句事实。</span>' in full and "第二句" not in full
    assert "tc-why" not in out["boiler"] and "tc-imp" in out["boiler"]
    assert "tc-why" not in out["noScore"] and "tc-imp" not in out["noScore"]
    assert "重要度 7.0" in out["oldImp"]


def test_mobile_tabs_new_targets():
    out = run_node(
        r"""
        const m = await import(process.argv[1]);
        const ids = ["sec-briefing", "mkt-live", "baro-assets", "baro-ashare", "sec-upcoming", "baro-calendar", "sec-fed", "baro-fed", "baro-usmacro", "sec-library", "baro-yields", "sec-threads", "stage"];
        console.log(JSON.stringify({ tabs: m.MOBILE_TABS.map((t) => t.id), map: Object.fromEntries(ids.map((id) => [id, m.tabForTarget(id)])) }));
        """,
        (WEB_JS / "mobile-tabs.js").as_uri(),
    )
    assert out["tabs"] == ["globe", "news", "market", "data"]
    market = ["sec-briefing", "mkt-live", "baro-assets", "baro-ashare", "sec-upcoming", "baro-calendar", "sec-fed", "baro-fed", "baro-usmacro"]
    assert {k: v for k, v in out["map"].items() if k in market} == dict.fromkeys(market, "market")
    assert out["map"]["sec-library"] == "data" and out["map"]["baro-yields"] == "data"
    assert out["map"]["sec-threads"] == "news" and out["map"]["stage"] == "globe"


def test_library_nav_and_calendar_focus():
    out = run_node(
        r"""
        const b = await import(process.argv[1]);
        const ed = { id: "2026-11-28-21", edition_type: "pm", data: {
          yields: { US: { curve: [["2Y", 2, 3.9], ["10Y", 10, 4.12]] } },
          fed_rates: { next_meeting: { date: "2026-12-09" } }, chokepoints: [{ week: 3 }, { week: 4 }],
          calendar: { economic: [{ title: "初请失业金人数", country_zh: "美国", impact: "high", time_bj: "2026-11-28 21:30" }] } } };
        const asia = { ...ed, data: { calendar: { economic: [{ title: "东京CPI", country_zh: "日本", impact: "high" }] } } };
        console.log(JSON.stringify({
          all: b.libraryNav(ed, { threads: 3, stories: 42 }),
          some: b.libraryNav(ed, { has: (id) => id === "sec-all" || id === "stage", stories: 42 }),
          focus: [b.calendarFocus(ed), b.calendarFocus(asia), b.calendarFocus({ ...ed, edition_type: "am" }), b.calendarFocus({ data: {} })],
        }));
        """,
        (WEB_JS / "barometer.js").as_uri(),
    )
    for target, stat in [("stage", None), ("sec-threads", "3 条"), ("baro-fed", "12/9 议息"), ("baro-yields", "美债10年 4.12%"), ("baro-ships", "2 处"), ("sec-all", "42 件")]:
        assert f'data-jump="{target}"' in out["all"]
        if stat:
            assert stat in out["all"]
    assert out["some"].count('class="lib-p"') == 2 and 'data-jump="baro-fed"' not in out["some"]
    assert out["focus"] == [True, False, False, False]


def test_layout_numbered_cards_stay_clear():
    """五件大事带编号时卡片加宽，几何不变量（不互压、引线不交叉、不压障碍）照样成立。"""
    out = run_node(
        r"""
        const m = await import(process.argv[1]);
        const fontOf = (fs, wt) => `${wt} ${fs}px mock`;
        const measure = (text, font) => [...String(text)].length * Number(/ (\d+(?:\.\d+)?)px /.exec(` ${font} `)[1]) * 0.56;
        const V = { x0: 8, y0: 8, x1: 1272, y1: 712 };
        const mk = (rank) => [[610, 350], [626, 348], [612, 366], [628, 365], [620, 356]].map(([x, y], i) => ({
          s: { id: i + 1, title: `第${i + 1}件全球大事 发生地很密集 需要避让`, cat: "politics", place: "测试地" }, p: { x, y, a: 1 }, rank: rank ? i + 1 : null }));
        const obstacles = [{ x: 700, y: 300, w: 120, h: 96 }];
        const cards = m.layoutCards(mk(true), V, obstacles, { measure, fontOf });
        const plain = m.cardSize(mk(false)[0].s, m.CTIERS[0], { measure, fontOf });
        const ranked = m.cardSize(mk(true)[0].s, m.CTIERS[0], { measure, fontOf, rank: 1 });
        const bad = [];
        for (let i = 0; i < cards.length; i++) for (let j = i + 1; j < cards.length; j++) {
          if (m.overlapR(cards[i].b, cards[j].b)) bad.push(["overlap", i, j]);
          if (m.segSeg(cards[i].seg.a, cards[i].seg.b, cards[j].seg.a, cards[j].seg.b)) bad.push(["cross", i, j]);
        }
        cards.forEach((c, i) => obstacles.forEach((r) => { if (m.overlapR(c.b, r)) bad.push(["obstacle", i]); }));
        console.log(JSON.stringify({ n: cards.length, ranks: cards.map((c) => c.info.rank), bad, extra: ranked.ww - plain.ww, plainRank: plain.rank, RANK_W: m.RANK_W }));
        """,
        (WEB_JS / "map" / "layout.js").as_uri(),
    )
    assert out["n"] == 5 and sorted(out["ranks"]) == [1, 2, 3, 4, 5]
    assert out["bad"] == []
    assert out["extra"] == out["RANK_W"] > 0 and out["plainRank"] is None
