"""PR-3 观测值口径：商品 / 美元指数四元组、CPI 基期缺失说明、国债来源与页脚来源自动派生。"""

from __future__ import annotations

import importlib
import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from jworld import layers, validate
from jworld.data_notes import build_data_notes
from jworld.layers.base import _sina_fields
from jworld.layers.runner import LAYER_SOURCES, NEWS_SOURCE, collect_sources_used
from testdata import make_edition

us_macro_mod = importlib.import_module("jworld.layers.us_macro")

ROOT = Path(__file__).resolve().parents[2]
WEB_JS = ROOT / "web" / "js"
NODE = shutil.which("node")

# 2026-12-01 20:32（北京时间）实抓的新浪原始报文：hf_* / gds_* 时间在 [6]、日期在 [12]；DINIW 时间在 [0]、日期在 [10]
SINA_LIVE = (
    'var hq_str_hf_OIL="92.130,,92.070,92.080,92.740,90.450,20:32:17,90.440,90.710,0,6,4,2026-12-01,布伦特原油,116367";\n'
    'var hq_str_hf_GC="3701.432,,3701.300,3701.500,3701.800,3613.100,20:32:18,3665.800,3653.000,0,7,4,2026-12-01,纽约黄金,0";\n'
    'var hq_str_gds_AU9999="785.20,0,785.20,786.48,787.00,783.00,20:32:05,779.99,784.00,556,28.00,1.00,2026-12-01,沪金99";\n'
    'var hq_str_DINIW="20:32:15,104.1746,104.1746,104.4323,3413,104.4505,104.4557,104.1144,104.1746,美元指数,2026-12-01";\n'
)
# 上金所日盘 15:30 收市后的报文（11-24 实抓），18:00 版抓到时应是收盘口径
SINA_AU_AFTER_CLOSE = 'var hq_str_gds_AU9999="784.93,0,784.01,784.90,800.00,775.00,15:29:56,784.00,785.00,544326,2.00,272.00,2026-11-24,沪金99";\n'


def _markets(monkeypatch, body: str, now: datetime) -> dict:
    sina = _sina_fields(body.encode("gbk"))
    monkeypatch.setattr(layers, "_sina_market_fields", lambda: sina)
    monkeypatch.setattr(layers, "_east_index_rows", lambda: {})
    monkeypatch.setattr(layers, "get", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    return layers.markets(now)


def test_real_sina_commodity_and_dxy_provenance(monkeypatch):
    out = _markets(monkeypatch, SINA_LIVE, datetime(2026, 12, 1, 12, 35, tzinfo=timezone.utc))
    rows = {row["id"]: row for row in out["commodities"]}
    pick = ("bj_time", "session", "prev_close", "instrument", "venue")
    assert {k: rows["brent"][k] for k in pick} == {
        "bj_time": "2026-12-01 20:32", "session": "intraday", "prev_close": 90.44, "instrument": "期货", "venue": "ICE"}
    assert rows["brent"]["change_pct"] == 1.87
    assert {k: rows["gold"][k] for k in pick} == {
        "bj_time": "2026-12-01 20:32", "session": "intraday", "prev_close": 3665.8, "instrument": "期货", "venue": "COMEX"}
    assert {k: rows["gold_cny"][k] for k in pick} == {
        "bj_time": "2026-12-01 20:32", "session": "intraday", "prev_close": 779.99, "instrument": "现货",
        "venue": "上金所 Au99.99"}
    assert out["dxy"] == {"name": "美元指数", "price": 104.17, "change_pct": -0.25, "bj_time": "2026-12-01 20:32",
                          "prev_close": 104.4323, "source": "新浪 DINIW"}


def test_sge_quote_after_day_session_is_close(monkeypatch):
    out = _markets(monkeypatch, SINA_AU_AFTER_CLOSE, datetime(2026, 11, 24, 10, 0, tzinfo=timezone.utc))
    gold_cny = out["commodities"][0]
    assert (gold_cny["bj_time"], gold_cny["session"], gold_cny["trade_date"]) == ("2026-11-24 15:29", "close", "2026-11-24")


def test_index_time_before_date_is_not_read_as_beijing_time():
    # b_* 股指日期前的独立时间是当地收盘时刻（东京 15:00），不能拼成北京时间
    markets_mod = importlib.import_module("jworld.layers.markets")
    assert markets_mod._sina_stamp(["日经225指数", "49876.5", "300.2", "0.61", "15:00:00", "2026-11-24"]) == ("2026-11-24", None)
    day, stamp = markets_mod._sina_stamp(["3.603", "0", "2026-11-24", "00:00:00"])
    assert (day, stamp.isoformat()) == ("2026-11-24", "2026-11-24T00:00:00+08:00")


def test_east_commodity_fallback_carries_spec_provenance(monkeypatch):
    now = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(layers, "_sina_market_fields", lambda: {})
    monkeypatch.setattr(layers, "_east_index_rows", lambda: {"GC00Y": {"f2": 3674.96, "f3": 0.25, "f124": int(now.timestamp())}})
    monkeypatch.setattr(layers, "get", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    gold = layers.markets(now)["commodities"][0]
    assert {k: gold[k] for k in ("id", "name", "unit", "instrument", "venue", "bj_time", "session", "prev_close")} == {
        "id": "gold", "name": "黄金", "unit": "美元/盎司", "instrument": "期货", "venue": "COMEX",
        "bj_time": "2026-12-01 18:00", "session": "intraday", "prev_close": None}


# ---------------------------------------------------------------- FRED CPI 基期缺失

def _cpi_csv() -> str:
    rows = ["observation_date,CPIAUCSL"]
    level = 315.0
    for year, month in [(y, m) for y in (2024, 2025, 2026) for m in range(1, 13)]:
        day = f"{year}-{month:02d}-01"
        if day > "2026-10-01": break
        level += 0.6
        value = {"2025-09-01": 324.245, "2026-09-01": 336.298, "2026-10-01": 337.476}.get(day, round(level, 3))
        rows.append(f"{day},{'.' if day == '2025-10-01' else value}")
    return "\n".join(rows) + "\n"


def test_cpi_yoy_gap_is_explained_with_latest_mom():
    spec = next(s for s in us_macro_mod.SERIES if s[0] == "cpi")
    item = us_macro_mod.build_item(spec, us_macro_mod.parse_fred_csv(_cpi_csv()))
    assert item["period"] == "2026-09-01"
    assert item["latest_raw_period"] == "2026-10-01"
    assert item["note"] == "10月因2025年同期缺值无同比，暂示9月同比；10月环比+0.35%"


def test_no_gap_or_non_yoy_series_has_no_note():
    obs = [(f"2025-{m:02d}-01", 100.0 + m) for m in range(1, 13)] + [(f"2026-{m:02d}-01", 110.0 + m) for m in range(1, 11)]
    for key in ("core_pce", "unemployment", "retail_sales"):
        item = us_macro_mod.build_item(next(s for s in us_macro_mod.SERIES if s[0] == key), obs)
        assert "note" not in item and "latest_raw_period" not in item


# ---------------------------------------------------------------- 国债来源与页脚来源

def test_collect_sources_used_follows_active_layers():
    data = {
        "us_macro": {"items": [{"id": "cpi", "value": 3.7}]},
        "fed_rates": {"source": "polymarket", "current": {"low": 3.75, "high": 4.0},
                      "next_meeting": {"kalshi_consensus": {"key": "hike_25", "prob": 93.1}}},
        "fed_hawk_dove": {"index": 3.19, "history": []},
        "yields": {"US": {"curve": [], "source_label": "美国财政部收盘曲线"}, "CN": {"curve": [], "source_label": "中债登"},
                   "DE": {"curve": []}, "JP": {"curve": []}},
        "fx": {"rate": {"CNY": 7.1}, "usd": [{"code": "CNY"}]},
        "markets": {"commodities": [{"id": "brent"}], "indices": [{"id": "spx"}], "crypto": [{"id": "btc"}], "dxy": None},
        "ashare": {"trade_date": "2026-12-01", "turnover_source": "panel"},
        "quakes": [{"mag": 5.1}], "disasters": [{"type": "TC"}], "chokepoints": [{"name": "Suez Canal"}],
    }
    full = [NEWS_SOURCE] + [name for name, _ in LAYER_SOURCES]
    assert collect_sources_used(data) == full
    realtime_only = {**data, "ashare": {"trade_date": "2026-12-01", "turnover_source": "realtime"}}
    assert "panel.kangupiao.cn" not in collect_sources_used(realtime_only)

    sparse = {"quakes": [{"mag": 5.1}], "markets": {"commodities": [{"id": "gold"}], "crypto": []},
              "yields": {"CN": {"curve": [], "source_label": "东方财富"}}, "fed_rates": None, "us_macro": None}
    assert collect_sources_used(sparse) == ["公开新闻报道", "新浪行情", "东方财富", "USGS"]
    assert collect_sources_used(None) == ["公开新闻报道"]
    for name in full:
        assert "CME" not in name and "FedWatch" not in name and "Wind" not in name
    assert len(full) == len(set(full))


def test_static_footer_lists_registry_in_order():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    foot = re.search(r'<p id="footSources">(?P<text>[^<]*)</p>', html)
    assert foot, "页脚来源段落缺少 id=footSources"
    assert foot.group("text") == "数据来源：" + "、".join([NEWS_SOURCE] + [name for name, _ in LAYER_SOURCES])


def test_fetch_layers_attaches_sources_used(monkeypatch):
    monkeypatch.setattr(layers, "LAYERS", [layers.LayerSpec("quakes", lambda: [{"mag": 5.0}], "list"),
                                           layers.LayerSpec("chokepoints", lambda: None, "list")])
    out = layers.fetch_layers(log=False)
    assert out["sources_used"] == ["公开新闻报道", "USGS"]


def test_commodity_fact_and_dxy_note_carry_provenance():
    markets = {
        "commodities": [
            {"id": "brent", "name": "布伦特原油", "price": 91.737, "change_pct": 1.43, "unit": "美元/桶",
             "bj_time": "2026-12-01 18:00", "session": "intraday", "prev_close": 90.44, "instrument": "期货", "venue": "ICE"},
            {"id": "gold_cny", "name": "上海黄金", "price": 780.0, "change_pct": -0.63, "unit": "元/克",
             "bj_time": "2026-12-01 15:30", "session": "close", "prev_close": 784.94, "instrument": "现货", "venue": "上金所 Au99.99"},
        ],
        "dxy": {"name": "美元指数", "price": 104.17, "change_pct": -0.25, "bj_time": "2026-12-01 18:00",
                "prev_close": 104.4323, "source": "新浪 DINIW"},
    }
    facts = layers.compute_derived_facts({"markets": markets})["commodity_facts"]
    assert facts[0]["text"] == "布伦特原油（ICE期货，北京时间12月1日18:00盘中，较昨结90.44）上涨 1.43% 至 91.737 美元/桶"
    assert {k: facts[0][k] for k in ("bj_time", "instrument", "venue", "prev_close")} == {
        "bj_time": "2026-12-01 18:00", "instrument": "期货", "venue": "ICE", "prev_close": 90.44}
    assert facts[1]["text"] == "上海黄金（上金所 Au99.99现货，北京时间12月1日15:30收盘，较昨收784.94）下跌 0.63% 至 780 元/克"
    note = build_data_notes({"markets": markets}, "pm")["markets"]
    assert "美元指数（新浪 DINIW，北京时间12月1日18:00，较昨收104.4323）下跌 0.25% 至 104.17" in note


# ---------------------------------------------------------------- 契约与向后兼容

_PR3_FIELDS = ("sources_used", "bj_time", "prev_close", "instrument", "venue", "source_label", "latest_raw_period", "note")


def test_old_edition_gets_no_new_errors():
    # 仓库旧版次早于后来收紧的校验（iso3=UNK、chokepoints 缺 name_zh 等），基线就有存量错误；PR-3 字段一律可选，不得新增
    doc = json.loads((ROOT / "web" / "data" / "editions" / "2026-11-24-am.json").read_text(encoding="utf-8"))
    assert "sources_used" not in doc["data"]
    before = validate.validate_edition(doc)
    assert not [e for e in before if any(field in e for field in _PR3_FIELDS)]
    doc["data"]["sources_used"] = ["公开新闻报道", "USGS"]
    assert validate.validate_edition(doc) == before


def test_provenance_fields_are_optional_and_sources_used_is_checked():
    doc = make_edition()
    assert validate.validate_edition(doc) == []
    doc["data"].update(markets=ED["data"]["markets"], us_macro=ED["data"]["us_macro"], sources_used=["公开新闻报道", "USGS"],
                       yields={"US": {"date": "2026-11-30", "curve": [["10Y", 10, 4.3]], "source_label": "美国财政部收盘曲线"}})
    assert validate.validate_edition(doc) == []
    doc["data"]["sources_used"] = ["公开新闻报道", 3]
    assert validate.validate_edition(doc) == ["data.sources_used 必须是字符串数组或 null"]


# ---------------------------------------------------------------- 前端纯函数（Node ESM）

ED = {
    "id": "2026-12-01-18", "generated": "2026-12-01T10:00:25Z",
    "data": {
        "markets": {
            "asof": "2026-12-01T10:00:25Z", "indices": [],
            "commodities": [
                {"id": "brent", "name": "布伦特原油", "price": 91.737, "change_pct": 1.43, "unit": "美元/桶",
                 "trade_date": "2026-12-01", "bj_time": "2026-12-01 18:00", "session": "intraday", "prev_close": 90.44,
                 "instrument": "期货", "venue": "ICE"},
                {"id": "gold_cny", "name": "上海黄金", "price": 780.0, "change_pct": -0.63, "unit": "元/克",
                 "trade_date": "2026-12-01", "bj_time": "2026-12-01 15:30", "session": "close", "prev_close": 784.94,
                 "instrument": "现货", "venue": "上金所 Au99.99"},
                {"id": "silver", "name": "白银", "price": 44.219, "change_pct": 1.84, "unit": "美元/盎司", "trade_date": "2026-12-01"},
            ],
            "dxy": {"name": "美元指数", "price": 104.17, "change_pct": -0.25, "bj_time": "2026-12-01 18:00",
                    "prev_close": 104.4323, "source": "新浪 DINIW"},
        },
        "fx": {"asof": "2026-12-01T10:00:25Z", "cny": [{"code": "USD", "name": "美元", "per": 1, "rate": 7.1, "change_pct": 0.1}]},
        "yields": {
            "US": {"date": "2026-11-30", "curve": [["2Y", 2, 3.9], ["10Y", 10, 4.3], ["30Y", 30, 4.8]]},
            "JP": {"date": "2026-11-27", "curve": [["2Y", 2, 1.1], ["10Y", 10, 1.9], ["30Y", 30, 3.2]]},
            "DE": {"date": "2026-11-29", "curve": [["2Y", 2, 2.0], ["10Y", 10, 2.6], ["30Y", 30, 3.1]]},
        },
        "chokepoints": [{"name": "Suez Canal", "name_zh": "苏伊士运河", "week": 30.1, "base": 32.0, "asof": "2026-11-22",
                         "lag_days": 9, "spark": [30, 31, 32]}],
        "us_macro": {"source_label": "圣路易斯联储 FRED", "items": [
            {"id": "cpi", "name": "CPI 同比", "value": 3.7, "prev": 3.4, "change": 0.3, "unit": "%", "freq": "M",
             "period": "2026-09-01", "latest_raw_period": "2026-10-01", "spark": [3.1, 3.4, 3.7],
             "note": "10月因2025年同期缺值无同比，暂示9月同比；10月环比+0.35%"},
            {"id": "core_pce", "name": "核心 PCE 同比", "value": 3.3, "prev": 3.1, "change": 0.2, "unit": "%", "freq": "M",
             "period": "2026-10-01", "spark": [3.0, 3.1, 3.3]},
        ]},
    },
}


def _render() -> dict:
    script = r'''
const baro = await import(process.argv[1]); const usm = await import(process.argv[2]);
const ed = JSON.parse(process.argv[3]);
const plain = JSON.parse(process.argv[3]); delete plain.data.markets.dxy.source; delete plain.data.markets.dxy.bj_time; delete plain.data.markets.dxy.prev_close;
const noFx = JSON.parse(process.argv[3]); delete noFx.data.fx;
console.log(JSON.stringify({ baro: baro.renderBarometer(ed, null), pulse: baro.renderPulse(ed, null),
  plain: baro.renderBarometer(plain, null), noFx: baro.renderBarometer(noFx, null), usm: usm.usMacroCard(ed) }));'''
    res = subprocess.run([NODE, "--input-type=module", "-e", script, (WEB_JS / "barometer.js").as_uri(),
                          (WEB_JS / "usmacro.js").as_uri(), json.dumps(ED, ensure_ascii=False)],
                         capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def _tile(html: str, tile_id: str) -> str:
    match = re.search(rf'<article class="tile[^"]*" id="{tile_id}">(?P<body>[\s\S]*?)</article>', html)
    assert match, tile_id
    return match.group("body")


@pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")
def test_frontend_cards_show_quote_provenance():
    out = _render()
    nb = "\u00a0"  # 段内不换行空格：只在「·」处折行，「12/1 18:00」不被拆开
    markets = _tile(out["baro"], "baro-markets")
    assert f"<small>美元/桶 · ICE期货 · 12/1{nb}18:00</small>" in markets
    assert f"<small>元/克 · 上金所{nb}Au99.99现货 · 12/1{nb}15:30</small>" in markets
    assert "<small>美元/盎司</small>" in markets  # 旧字段缺失时只剩单位
    dxy = f"新浪DINIW · 12/1{nb}18:00 · 昨收{nb}104.43"
    assert f"<small>{dxy}</small>" not in markets  # fx 卡在旁边已展示 DXY，markets 不再相邻重复
    assert "美元指数" not in markets
    fx = _tile(out["baro"], "baro-fx")
    assert f"美元指数<small>{dxy}</small>" in fx
    no_fx_markets = _tile(out["noFx"], "baro-markets")
    assert f"美元指数<small>{dxy}</small>" in no_fx_markets  # fx 缺失时 DXY 口径完整回落到 markets
    assert "美元指数</span>" in _tile(out["plain"], "baro-fx")  # 旧版次 DXY 无口径时不出空 small
    pills = re.findall(r'<span class="pl-k">([^<]*)</span>[\s\S]*?<span class="pl-s">([^<]*)</span>', out["pulse"])
    assert ("原油", "12/1 18:00 盘中") in pills and ("黄金", "12/1 15:30 收盘") in pills


@pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")
def test_frontend_yields_and_ships_explain_lag():
    out = _render()
    foot = re.search(r'<p class="fx-foot">([^<]*)</p>', _tile(out["baro"], "baro-yields")).group(1)
    assert foot == ("单位 %，圆点是 10 年期；官方收盘收益率曲线（与盘中二级市场报价不同），日期为各国最近工作日；"
                    "日本较最新曲线晚 3 天")
    ships = _tile(out["baro"], "baro-ships")
    assert '<span class="sub">数据滞后 9 天 · IMF 卫星统计例行滞后 7–10 天</span>' in ships


@pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")
def test_frontend_usmacro_renders_cpi_note():
    usm = _render()["usm"]
    assert '<span class="pill">最新可算读数</span>' in usm and "最新公布值" not in usm
    assert '<span class="usm-h usm-note">10月因2025年同期缺值无同比，暂示9月同比；10月环比+0.35%</span>' in usm
    assert '<span class="usm-h">美联储最看重的通胀指标</span>' in usm


def _treasury_xml(rows: list[tuple[str, float]]) -> bytes:
    entries = []
    for dt, y10 in rows:
        entries.append(
            f"<entry><content><m:properties>"
            f"<d:NEW_DATE>{dt}T00:00:00</d:NEW_DATE>"
            f"<d:BC_3MONTH>4.30</d:BC_3MONTH><d:BC_1YEAR>4.60</d:BC_1YEAR>"
            f"<d:BC_2YEAR>4.70</d:BC_2YEAR><d:BC_5YEAR>4.75</d:BC_5YEAR>"
            f"<d:BC_10YEAR>{y10}</d:BC_10YEAR><d:BC_20YEAR>5.35</d:BC_20YEAR>"
            f"<d:BC_30YEAR>5.32</d:BC_30YEAR>"
            f"</m:properties></content></entry>"
        )
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<feed xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices" '
        'xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">'
        + "".join(entries)
        + "</feed>"
    ).encode("utf-8")


@pytest.mark.parametrize(
    ("now", "empty_month", "fallback_month", "expected_date"),
    [
        (datetime(2026, 12, 1, 14, 0, tzinfo=timezone.utc), "202612", "202611", "2026-11-30"),
        (datetime(2027, 1, 1, 2, 0, tzinfo=timezone.utc), "202701", "202612", "2026-12-31"),
    ],
)
def test_yields_falls_back_to_prev_month_when_current_month_xml_empty(
    monkeypatch, now, empty_month, fallback_month, expected_date
):
    from jworld import layers as layers_pkg
    from jworld.layers import yields as yields_mod

    seen: list[str] = []

    def fake_get(url: str) -> bytes:
        seen.append(url)
        if f"field_tdr_date_value_month={empty_month}" in url:
            return _treasury_xml([])
        if f"field_tdr_date_value_month={fallback_month}" in url:
            return _treasury_xml([(expected_date, 4.98)])
        if "bundesbank" in url:
            return b"date;BBSIS.D.I.ZAR.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A\n2026-11-30;3,31\n"
        if "mof.go.jp" in url:
            return b"header\nDate,10Y\n2026/11/30,2.71\n"
        raise AssertionError(f"unexpected url: {url}")

    monkeypatch.setattr(layers_pkg, "get", fake_get)
    monkeypatch.setattr(yields_mod, "_china_yields", lambda: {"date": "2026-11-30", "curve": [["10Y", 10, 1.58]]})
    res = yields_mod.yields(now=now)
    assert res["US"]["date"] == expected_date
    assert ["10Y", 10, 4.98] in res["US"]["curve"]
    assert any(f"month={empty_month}" in u for u in seen)
    assert any(f"month={fallback_month}" in u for u in seen)


def test_yields_does_not_fetch_prev_month_when_current_month_populated(monkeypatch):
    from jworld import layers as layers_pkg
    from jworld.layers import yields as yields_mod

    seen: list[str] = []

    def fake_get(url: str) -> bytes:
        seen.append(url)
        if "field_tdr_date_value_month=202612" in url:
            return _treasury_xml([("2026-12-01", 5.01)])
        if "bundesbank" in url:
            return b"date;BBSIS.D.I.ZAR.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A\n2026-12-01;3,35\n"
        if "mof.go.jp" in url:
            return b"header\nDate,10Y\n2026/12/01,2.72\n"
        raise AssertionError(f"unexpected url: {url}")

    monkeypatch.setattr(layers_pkg, "get", fake_get)
    monkeypatch.setattr(yields_mod, "_china_yields", lambda: None)
    res = yields_mod.yields(now=datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc))
    assert res["US"]["date"] == "2026-12-01"
    assert not any("month=202611" in u for u in seen)
