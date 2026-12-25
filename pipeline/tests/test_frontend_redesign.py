"""v2 前端渲染行为测试：要闻、市场、宏观与快轨隔离。"""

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
    "id": "2026-12-25-16", "generated": "2026-12-25T08:00:00Z",
    "headline": "世界总述", "headline_china": "中国视角总述",
    "top_world": [1, 2], "top_china": [2, 1],
    "stats": {"delta": {"new": 2, "developing": 1, "ongoing": 3}},
    "stories": [
        {"id": 1, "title": "全球芯片反弹", "brief": "第一句事实。第二句。", "cat": "tech", "status": "new", "tier": "deep", "imp": 9, "is_china": False, "sources_unique": 5, "n": 8,
         "why": "影响供应链。", "market_reaction": "科技股上涨。", "watch_next": "看财报。",
         "img": {"src": "data/img/a.webp", "sm": "data/img/a-320.webp", "lg": "data/img/a-1280.webp", "w": 640, "h": 400, "credit": "Wire"}},
        {"id": 2, "title": "国内政策更新", "brief": "支持实体经济。", "cat": "economy", "status": "developing", "tier": "brief", "imp": 8, "is_china": True, "sources_unique": 3, "n": 4, "thread": "t1"},
    ],
    "threads": [{"id": "t1", "name": "宏观政策", "note": "持续跟踪。", "story_ids": [2]}],
    "links": [{"a": 1, "b": 2, "kind": "market", "reason": "板块联动"}],
    "data": {
        "ashare": {
            "trade_date": "2026-12-25", "session": "closed", "turnover_bn": 16550.9, "turnover_delta_bn": 1200,
            "breadth": {"up": 4306, "down": 780, "flat": None, "limit_up": 80, "limit_down": 2},
            "leaders": [{"name": "半导体", "change_pct": 3.21}],
            "laggards": [{"name": "煤炭", "change_pct": -1.5}],
            "indices": [{"id": "sse", "name": "上证指数", "price": 3606.49, "change_pct": 1.2}],
            "national_team": {"level": "likely", "title": "像在上班", "p": 0.72},
        },
        "markets": {
            "asof": "2026-12-25T08:00:00Z",
            "indices": [
                {"id": "spx", "name": "标普500", "iso": "USA", "price": 6800.1, "change_pct": 0.5, "session": "close", "bj_time": "2026-12-25 05:00"},
                {"id": "ndx", "name": "纳斯达克", "iso": "USA", "price": 23000, "change_pct": 2.31, "session": "close", "bj_time": "2026-12-25 05:00"},
                {"id": "dji", "name": "道琼斯", "iso": "USA", "price": 47000, "change_pct": 0.8, "session": "close", "bj_time": "2026-12-25 05:00"},
            ],
            "world": [
                {"iso": "HKG", "name": "恒生指数", "price": 25800, "change_pct": -0.4, "session": "close", "bj_time": "2026-12-25 16:00"},
                {"iso": "CHN", "name": "上证指数", "price": 3606.49, "change_pct": 1.2},
            ],
            "commodities": [
                {"id": "gold_cny", "name": "上海黄金", "price": 950.12, "change_pct": 0.3, "unit": "元/克"},
                {"id": "brent", "name": "布伦特原油", "price": 82.4, "change_pct": -0.6, "unit": "美元/桶"},
            ],
            "crypto": [{"id": "btc", "name": "比特币", "price": 98500, "change_pct": 2.1}],
            "dxy": {"name": "美元指数", "price": 104.24, "change_pct": -0.08},
        },
        "fx": {
            "cny": [{"code": "USD", "name": "美元", "per": 1, "rate": 7.1234, "change_pct": 0.1},
                    {"code": "JPY", "name": "日元", "per": 100, "rate": 4.5678, "change_pct": -0.2}],
            "usd": [{"code": "CNY", "name": "人民币", "rate": 7.1234, "change_pct": 0.1, "date": "2026-12-25"}],
        },
    },
}

LIVE = {
    "asof": "2026-12-25T08:02:00Z",
    "cn": {"session": "open", "trade_date": "2026-12-25", "turnover_bn": 12000, "indices": [{"id": "sse", "name": "上证指数", "price": 3610, "change_pct": 1.3}]},
    "us": {"session": "closed", "trade_date": "2026-12-24", "indices": [{"id": "spx", "name": "标普500", "price": 6810, "change_pct": 0.6}]},
}


def test_hero_filters_grid_and_detail():
    out = run_node(
        r"""
        const st = await import(process.argv[1]);
        const ed = JSON.parse(process.argv[2]);
        console.log(JSON.stringify({
          hw: st.heroHTML(ed, "world"),
          hc: st.heroHTML(ed, "china"),
          delta: st.deltaHTML(ed, true),
          deltaPast: st.deltaHTML(ed, false),
          filters: st.filtersHTML(ed, "all"),
          gridAll: st.gridHTML(ed, "all"),
          gridChina: st.gridHTML(ed, "china"),
          gridEmpty: st.gridHTML(ed, "disaster"),
          detail: st.detailHTML(ed, ed.stories[0], [1, 2]),
        }));
        """,
        (WEB_JS / "stories.js").as_uri(), json.dumps(ED, ensure_ascii=False),
    )
    assert "世界总述" in out["hw"]["headline"]
    assert "中国视角总述" in out["hc"]["headline"]
    assert "较上一期" in out["delta"] and "<b>2</b> 新增" in out["delta"]
    assert "相对其上一期" in out["deltaPast"]
    assert 'data-filter="china"' in out["filters"] and 'data-filter="disaster"' not in out["filters"]
    assert "card-img" in out["gridAll"] and "briefs" in out["gridAll"] and "320w" in out["gridAll"]
    assert "国内政策更新" in out["gridChina"] and "全球芯片反弹" not in out["gridChina"]
    assert "没有事件" in out["gridEmpty"]
    assert "为什么重要" in out["detail"] and "市场反应" in out["detail"] and "接下来看" in out["detail"]
    assert "图源 Wire" in out["detail"] and "板块联动" in out["detail"]


def test_markets_panels_and_live_guard():
    out = run_node(
        r"""
        const mk = await import(process.argv[1]);
        const ed = JSON.parse(process.argv[2]);
        const live = JSON.parse(process.argv[3]);
        const at = Date.parse("2026-12-25T08:05:00Z");
        const stale = Date.parse("2026-12-25T09:00:00Z");
        const wf = mk.worldFills(ed);
        console.log(JSON.stringify({
          ashLive: mk.ashareHTML(ed, live, at),
          ashPast: mk.ashareHTML(ed, null, at),
          sectors: mk.ashareSectorsHTML(ed),
          us: mk.usHTML(ed, null, at),
          world: mk.worldHTML(ed),
          com: mk.commoditiesHTML(ed),
          fx: mk.fxHTML(ed),
          isLive: mk.marketIsLive(live, at),
          isStale: mk.marketIsLive(live, stale),
          worldTip: mk.worldTip(wf.byIso.get("HKG"), "香港"),
        }));
        """,
        (WEB_JS / "markets.js").as_uri(), json.dumps(ED, ensure_ascii=False), json.dumps(LIVE, ensure_ascii=False),
    )
    assert "3,610.00" in out["ashLive"] and "盘中累计" in out["ashLive"]
    assert "3,606.49" in out["ashPast"] and "1.66 万亿" in out["ashPast"]
    assert "平 0" not in out["ashPast"]  # flat=null must not show 平 0
    assert "像在上班" in out["ashPast"] and "概率 72%" in out["ashPast"]
    assert "半导体" in out["sectors"] and "煤炭" in out["sectors"]
    assert "标普500" in out["us"] and "纳斯达克" in out["us"]
    assert "恒生指数" in out["world"] and "上证指数" not in out["world"]  # CHN/USA excluded from world grid
    assert "上海黄金" in out["com"] and "比特币" in out["com"] and "美元指数" in out["com"]
    assert "100日元" in out["fx"] and "美元" in out["fx"]
    assert out["isLive"] is True and out["isStale"] is False
    assert "香港" in out["worldTip"] and "恒生指数" in out["worldTip"]


def test_empty_inputs_return_empty_strings():
    out = run_node(
        r"""
        const mk = await import(process.argv[1]);
        const mac = await import(process.argv[2]);
        const lay = await import(process.argv[3]);
        const empty = { data: {} };
        console.log(JSON.stringify([
          mk.ashareHTML(empty, null), mk.ashareSectorsHTML(empty), mk.usHTML(empty, null),
          mk.worldHTML(empty), mk.commoditiesHTML(empty), mk.fxHTML(empty),
          mac.fedHTML(empty), mac.hawkHTML(empty), mac.usMacroHTML(empty), mac.yieldsHTML(empty), mac.calendarHTML(empty, null),
          lay.chokeHTML(empty), lay.quakeHTML(empty),
        ]));
        """,
        (WEB_JS / "markets.js").as_uri(), (WEB_JS / "macro.js").as_uri(), (WEB_JS / "layers.js").as_uri(),
    )
    assert out == [""] * len(out)
