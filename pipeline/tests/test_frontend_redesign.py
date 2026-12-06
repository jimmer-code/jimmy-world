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
    assert rows["cn"]["basis"] == "11/28 收盘" and rows["cn"]["jump"] == "baro-ashare"
    assert rows["cn"]["summary"] == "成交 1.66万亿 · 涨 4306 家 / 跌 780 家 · 领涨 半导体 +3.21%"
    assert rows["us"]["summary"] == "纳指 +2.31% · 道指 +0.80%" and rows["us"]["jump"] == "baro-markets"
    assert rows["hk"]["name"] == "恒生指数" and rows["hk"]["delta"] == -0.4
    assert rows["gold"]["value"] == "950.12 元/克" and rows["gold"]["basis"].startswith("上金所现货")
    assert "COMEX期货" in rows["gold"]["summary"] and "美元/盎司" in rows["gold"]["summary"]
    assert "现货" not in rows["gold"]["summary"]
    assert rows["fx"]["value"] == "1 美元 = 7.1234 元" and rows["fx"]["delta"] == 0
    assert "休市或持平" in rows["fx"]["basis"] and "美元指数 104.24 -0.08%" in rows["fx"]["summary"]
    assert "休市" not in out["fxMove"]["basis"] and out["fxMove"]["delta"] == 0.12

    live = {r["id"]: r for r in out["live"]}
    assert live["cn"]["value"] == "3,610.00" and live["cn"]["basis"] == "盘中" and live["cn"]["jump"] == "mkt-live"
    assert live["cn"]["summary"] == "成交 1.20万亿"
    assert live["us"]["value"] == "6,810.00" and live["us"]["basis"] == "11/27 收盘" and live["us"]["summary"] == "纳指 +1.10%"
    assert out["staleLive"][:2] == ["baro-ashare", "baro-markets"]
    assert out["openNow"] == [True, False, False]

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
        const { topCard, picHTML } = await import(process.argv[1]);
        const base = { id: 7, title: "测试大事", cat: "economy", brief: "第一句事实。第二句不该出现。", scores: { importance: 83.24 } };
        const img = { src: "data/img/0123456789ab.webp", sm: "data/img/0123456789ab-320.webp", lg: "data/img/0123456789ab-1280.webp", w: 640, h: 360, credit: "Test Wire", alt: "" };
        console.log(JSON.stringify({
          full: topCard({ ...base, why: "关税上调会直接推高进口成本，影响国内出口链。后面一句。" }, 0, {}),
          boiler: topCard({ ...base, why: "值得关注" }, 1, {}),
          noScore: topCard({ ...base, scores: null, why: "" }, 2, {}),
          oldImp: topCard({ ...base, scores: null, imp: 7 }, 3, {}),
          thumb: topCard({ ...base, img }, 0, {}),
          large: picHTML({ ...base, img }, { size: "lg", cls: "d-pic", eager: true }),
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
    assert 'class="tcard cc-economy has-pic"' in out["thumb"]
    assert 'class="pic tc-pic"' in out["thumb"] and 'loading="lazy"' in out["thumb"]
    assert 'width="640" height="360"' in out["thumb"]
    large = out["large"]
    assert 'srcset="data/img/0123456789ab-320.webp 320w, data/img/0123456789ab.webp 640w"' in large
    assert 'loading="eager"' in large and '图 · Test Wire' in large
    assert 'data-act="zoom-pic"' in large and 'data-full="data/img/0123456789ab-1280.webp"' in large
    assert "zoom-pic" not in out["thumb"]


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
          focus: [b.hasPmUsCalendar(ed), b.hasPmUsCalendar(asia), b.hasPmUsCalendar({ ...ed, edition_type: "am" }), b.hasPmUsCalendar({ data: {} })],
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


def test_briefing_layout_mode_truth_table():
    out = run_node(
        r"""
        const b = await import(process.argv[1]);
        const mode = (hasAshare, calCount, isWide) => b.briefingLayoutMode({ hasAshare, calCount, isWide });
        console.log(JSON.stringify({
          paired: mode(true, 4, true), moreRows: mode(true, 8, true),
          sparse: mode(true, 3, true), noAshare: mode(false, 8, true),
          narrow: mode(true, 8, false), missingCount: mode(true, undefined, true),
        }));
        """,
        (WEB_JS / "barometer.js").as_uri(),
    )
    assert out == {
        "paired": "paired", "moreRows": "paired",
        "sparse": "stacked", "noAshare": "stacked", "narrow": "stacked", "missingCount": "stacked",
    }


def test_calendar_card_marks_rendered_row_count_and_pairing_pill():
    out = run_node(
        r"""
        const b = await import(process.argv[1]);
        const ed = { id: "2026-11-28-21", edition_type: "pm", data: { calendar: {
          economic: [
            { title: "CPI", country_zh: "美国", impact: "high", time_bj: "2026-11-28 21:30" },
            { title: "初请失业金人数", country_zh: "美国", impact: "high", time_bj: "2026-11-28 21:30" },
          ],
          fed_speakers: [{ speaker: "Powell", topic: "FOMC press conference", time_bj: "2026-11-28 23:00" }],
          earnings: [{ symbol: "NVDA", name: "英伟达", market_cap_b: 500, time_bj: "2026-11-29 05:00" }],
        } } };
        console.log(JSON.stringify({ html: b.calendarCard(ed) }));
        """,
        (WEB_JS / "barometer.js").as_uri(),
    )
    html = out["html"]
    assert 'data-cal-count="4"' in html
    assert '<span class="tl-pill cal-tl-pill">未来 · 待公布</span>' in html
    assert html.count('class="cal-row') == 4


def test_markets_tile_balanced_groups_and_dxy_dedupe_fallback():
    out = run_node(
        r"""
        const b = await import(process.argv[1]); const ed = JSON.parse(process.argv[2]);
        ed.data.markets.commodities = [
          { id: "brent", name: "布伦特原油", price: 90, change_pct: 1, unit: "美元/桶" },
          { id: "gold", name: "COMEX黄金", price: 4100, change_pct: 0.5, unit: "美元/盎司" },
          { id: "silver", name: "白银", price: 44, change_pct: 1.2, unit: "美元/盎司" },
        ];
        ed.data.markets.crypto = [{ id: "btc", name: "比特币", price: 100000, change_pct: 2 }];
        ed.data.markets.dxy = { name: "美元指数", price: 104.2, change_pct: -0.1 };
        const noFx = JSON.parse(JSON.stringify(ed)); delete noFx.data.fx;
        const html = b.renderBarometer(ed, null), plain = b.renderBarometer(noFx, null);
        const tile = (s, id) => s.slice(s.indexOf(`id="${id}"`), s.indexOf("</article>", s.indexOf(`id="${id}"`)));
        const markets = tile(html, "baro-markets"), fx = tile(html, "baro-fx"), fallback = tile(plain, "baro-markets");
        console.log(JSON.stringify({
          heads: [...markets.matchAll(/<h4>([^<]+)<\/h4>/g)].map((m) => m[1]),
          marketsHasDxy: markets.includes("美元指数"), fxHasDxy: fx.includes("美元指数"), fallbackHasDxy: fallback.includes("美元指数"),
          ashLower: b.ashareCard(ed).includes('class="ash-lower"'),
        }));
        """,
        (WEB_JS / "barometer.js").as_uri(), json.dumps(ED),
    )
    assert out["heads"] == ["全球股市", "能源与大宗", "贵金属与加密"]
    assert out["marketsHasDxy"] is False and out["fxHasDxy"] is True
    assert out["fallbackHasDxy"] is True
    assert out["ashLower"] is True


def test_layout_numbered_cards_stay_clear():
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
        console.log(JSON.stringify({ n: cards.length, ranks: cards.map((c) => c.info.rank), bad, extra: ranked.ww - plain.ww, plainRank: plain.rank, extraW: m.CARD_RANK_EXTRA_W }));
        """,
        (WEB_JS / "map" / "layout.js").as_uri(),
    )
    assert out["n"] == 5 and sorted(out["ranks"]) == [1, 2, 3, 4, 5]
    assert out["bad"] == []
    assert out["extra"] == out["extraW"] > 0 and out["plainRank"] is None


def test_core_assets_basis_comes_from_the_quote_not_the_slot():
    legacy = {"id": "gold", "name": "黄金", "price": 4100, "change_pct": 0.5}
    alias = {"id": "xau", "name": "现货黄金", "price": 4100, "change_pct": 0.5}
    out = run_node(
        """
        const m = await import(process.argv[1]);
        const one = (row) => m.buildCoreAssets({ data: { markets: { commodities: [JSON.parse(row)] } } }, null, 0)[0];
        console.log(JSON.stringify([one(process.argv[2]), one(process.argv[3])]));
        """,
        (WEB_JS / "core-assets.js").as_uri(), json.dumps(legacy), json.dumps(alias),
    )
    assert out[0]["basis"] == "COMEX期货"
    assert "COMEX" not in out[1]["basis"] and "期货" not in out[1]["basis"]
