from __future__ import annotations

import json
from datetime import datetime, timezone

from jworld import layers, news


def test_ashare_parses_sina_amount_sectors_and_xuangubao_breadth(monkeypatch):
    sina_idx = b"".join([
        'var hq_str_s_sh000001="上证指数,3548.37,9.5,0.27,100,77186100";\n'.encode("gbk"),
        'var hq_str_s_sz399001="深证成指,10423.60,-30.1,-0.29,200,88322500";\n'.encode("gbk"),
    ])
    sina_hy = (
        'var S_Finance_bankuai_sinaindustry = {'
        '"new_cbzz":"new_cbzz,船舶制造,8,12.9,0.17,3.45,100,200,sh600150,10.0,30,3,中国船舶",'
        '"new_blhy":"new_blhy,玻璃行业,19,12.1,-0.09,-1.25,100,200,sh603021,2.0,3.5,0.1,福耀玻璃"'
        '};'
    ).encode("gbk")
    xgb = json.dumps({
        "code": 20000,
        "data": [{"rise_count": 3210, "fall_count": 1820, "limit_up_count": 64, "limit_down_count": 9}],
    }).encode("utf-8")

    def fake(url, headers=None):
        if "hq.sinajs.cn" in url:
            return sina_idx
        if "newSinaHy" in url:
            return sina_hy
        if "xuangubao" in url:
            return xgb
        return b'{"data":{"diff":[]}}'

    monkeypatch.setattr(layers, "_market_get", fake)
    prev = {"trade_date": "2026-11-23", "turnover_bn": 15000.0}
    out = layers.ashare(datetime(2026, 11, 24, 7, 15, tzinfo=timezone.utc), prev_ashare=prev)
    assert out is not None
    assert out["session"] == "closed"
    assert out["turnover_bn"] == 16550.86
    assert out["turnover_delta_bn"] == 1550.86
    assert out["leaders"][0]["name"] == "船舶制造"
    assert out["leaders"][0]["lead_stock"] == "中国船舶"
    assert out["laggards"][0]["name"] == "玻璃行业"
    assert out["breadth"]["up"] == 3210
    assert out["breadth"]["limit_up"] == 64


def test_calendar_parses_fed_month_days_and_nasdaq_dollar_cap(monkeypatch):
    ff = json.dumps([
        {"title": "Core PCE Price Index m/m", "country": "USD", "date": "2026-11-24T15:00:00-05:00", "impact": "High", "forecast": "0.3%", "previous": "0.3%"}
    ]).encode("utf-8")
    fed = json.dumps({
        "events": [
            {"month": "2026-11", "days": "24", "time": "2:00 p.m.", "type": "Speeches", "title": "Speech - Governor Waller", "description": "Economic Outlook", "live": "https://www.federalreserve.gov/live"}
        ]
    }).encode("utf-8")
    nasdaq = json.dumps({
        "data": {
            "rows": [
                {"symbol": "DELL", "name": "Dell Technologies Inc.", "marketCap": "$176,768,664,000", "time": "time-after-hours", "epsForecast": "$6.55"},
                {"symbol": "TINY", "name": "Tiny Corp", "marketCap": "$500,000,000", "time": "time-pre-market", "epsForecast": "$0.10"},
            ]
        }
    }).encode("utf-8")

    def fake_get(url, *args, **kwargs):
        if "faireconomy" in url:
            return ff
        if "federalreserve" in url:
            return fed
        if "nasdaq" in url:
            return nasdaq if "2026-11-24" in url else b'{"data":{"rows":[]}}'
        raise AssertionError(url)

    monkeypatch.setattr(layers, "get", fake_get)
    monkeypatch.setattr(layers, "_market_get", lambda url, headers=None: fake_get(url))
    out = layers.calendar(datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc))
    assert out is not None
    assert len(out["economic"]) == 1
    assert len(out["fed_speakers"]) == 1
    assert out["fed_speakers"][0]["speaker"] == "Governor Waller"
    assert len(out["earnings"]) == 1
    assert out["earnings"][0]["symbol"] == "DELL"
    assert out["earnings"][0]["session"] == "amc"
    assert out["earnings"][0]["market_cap_b"] == 176.77


def test_calendar_sources_fail_independently(monkeypatch):
    def fail(url, *args, **kwargs):
        raise OSError(url)

    monkeypatch.setattr(layers, "get", fail)
    monkeypatch.setattr(layers, "_market_get", fail)
    assert layers.calendar(datetime(2026, 11, 24, tzinfo=timezone.utc)) is None


def test_fetch_layers_reuses_safe_previous_value_on_error_and_none(monkeypatch):
    def fail():
        raise RuntimeError("offline")

    def empty():
        return None

    monkeypatch.setattr(layers, "LAYERS", [("markets", fail, "dict"), ("chokepoints", empty, "list"), ("calendar", fail, "dict")])
    previous = {
        "markets": {"asof": "2020-01-01T00:00:00Z", "indices": []},
        "chokepoints": [{"name": "Strait of Hormuz", "name_zh": "霍尔木兹海峡"}],
        "calendar": {"asof": datetime.now(timezone.utc).isoformat(), "economic": []},
    }
    out = layers.fetch_layers(log=False, prev_data=previous)
    assert out["markets"] == previous["markets"]
    assert out["chokepoints"] == previous["chokepoints"]
    assert out["calendar"] == previous["calendar"]


def _east_diff(rows):
    return json.dumps({"data": {"diff": rows}}).encode("utf-8")


# 新浪美股行情：gb_* [1]=现价 [2]=涨跌幅
SINA_GB = (
    'var hq_str_gb_inx="标普500指数,7237.1699,4.73,0,0,0,0,0,0,0,0,0,0";\n'
    'var hq_str_gb_ixic="纳斯达克,24089.5577,6.51,0,0,0,0,0,0,0,0,0,0";\n'
    'var hq_str_gb_dji="道琼斯,49595.3086,3.01,0,0,0,0,0,0,0,0,0,0";\n'
)


def _no_network(*args, **kwargs):
    raise OSError("offline")


def test_markets_fetches_spx_ndx_dji_from_sina_and_eastmoney(monkeypatch):
    east_markets = _east_diff([
        {"f12": "SPX", "f14": "标普500", "f2": 7237.17, "f3": 4.73},
        {"f12": "IXIC", "f14": "纳斯达克综合指数", "f2": 24089.56, "f3": 6.51},
        {"f12": "DJIA", "f14": "道琼斯", "f2": 49595.31, "f3": 3.01},
    ])
    east_world = _east_diff([
        {"f12": "SPX", "f14": "标普500", "f2": 7237.17, "f3": 4.73, "f124": 1763851353},
    ])

    def fake(url, headers=None):
        if "hq.sinajs.cn" in url:
            return SINA_GB.encode("gbk")
        if "push2" in url:
            return east_markets if "GC00Y" in url else east_world
        raise AssertionError(url)

    monkeypatch.setattr(layers, "_market_get", fake)
    monkeypatch.setattr(layers, "get", _no_network)
    out = layers.markets(datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc))
    assert out is not None
    idx = {x["id"]: x for x in out["indices"]}
    assert idx["spx"]["price"] == 7237.17
    assert idx["ndx"]["name"] == "纳斯达克" and idx["ndx"]["price"] == 24089.56
    assert idx["dji"]["name"] == "道琼斯" and idx["dji"]["price"] == 49595.31
    usa = next(x for x in out["world"] if x["iso"] == "USA")
    assert usa["name"] == "标普500"
    extra = {x["name"]: x for x in usa["extra"]}
    assert extra["纳斯达克"]["price"] == 24089.56
    assert extra["道琼斯"]["change_pct"] == 3.01


def test_markets_us_indices_sina_fallback_when_eastmoney_fails(monkeypatch):
    def fake(url, headers=None):
        if "hq.sinajs.cn" in url:
            return SINA_GB.encode("gbk")
        raise OSError("east down")

    monkeypatch.setattr(layers, "_market_get", fake)
    monkeypatch.setattr(layers, "get", _no_network)
    out = layers.markets(datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc))
    idx = {x["id"]: x for x in out["indices"]}
    assert idx["ndx"]["price"] == 24089.56 and idx["dji"]["price"] == 49595.31
    usa = next(x for x in out["world"] if x["iso"] == "USA")
    assert {x["name"] for x in usa["extra"]} == {"纳斯达克", "道琼斯"}


def test_world_indices_usa_extra_from_eastmoney(monkeypatch):
    def fake(url, headers=None):
        if "push2" in url:
            return _east_diff([
                {"f12": "SPX", "f14": "标普500", "f2": 7237.17, "f3": 4.73, "f124": 1763851353},
                {"f12": "IXIC", "f14": "纳斯达克综合指数", "f2": 24089.56, "f3": 6.51, "f124": 1763827200},
                {"f12": "DJIA", "f14": "道琼斯", "f2": 49595.31, "f3": 3.01, "f124": 1763851359},
            ])
        if "hq.sinajs.cn" in url:
            return b""
        raise AssertionError(url)

    monkeypatch.setattr(layers, "_market_get", fake)
    world = layers._world_indices(datetime(2026, 11, 24, tzinfo=timezone.utc))
    usa = next(x for x in world if x["iso"] == "USA")
    extra = {x["name"]: x for x in usa["extra"]}
    assert extra["纳斯达克"]["change_pct"] == 6.51
    assert extra["道琼斯"]["price"] == 49595.31
    # markets() 已抓到的行情优先于东财全球股指兜底
    world = layers._world_indices(
        datetime(2026, 11, 24, tzinfo=timezone.utc),
        [{"id": "ndx", "name": "纳斯达克", "price": 24100.0, "change_pct": 6.6}],
    )
    usa = next(x for x in world if x["iso"] == "USA")
    extra = {x["name"]: x for x in usa["extra"]}
    assert extra["纳斯达克"]["price"] == 24100.0
    assert extra["道琼斯"]["price"] == 49595.31


def test_world_indices_sina_six_and_seven_column_dates(monkeypatch):
    def fake(url, headers=None):
        if "push2" in url:
            raise OSError("east down")
        if "hq.sinajs.cn" in url:
            return (
                # 6 列：日期在索引 [5]（此前读 [6] 导致全部被 freshness 丢掉）
                'var hq_str_b_SPX="标准普尔500指数,7237.17,326.78,4.73,16:42:33,2026-11-23";\n'
                'var hq_str_b_CCMP="纳斯达克综合指数,24089.56,1471.83,6.51,16:00:00,2026-11-23";\n'
                'var hq_str_b_INDU="道琼斯30种工业股票平均价格指数,49595.31,1447.98,3.01,16:42:39,2026-11-23";\n'
                # 7 列：日期仍在最后一列；过期数据一律丢弃
                'var hq_str_b_DAX="德国DAX,24500.5,120.3,0.49,x,16:00:00,2026-11-23";\n'
                'var hq_str_b_HSI="恒生指数,20000,100,0.5,16:00:00,2025-01-02";\n'
            ).encode("gbk")
        raise AssertionError(url)

    monkeypatch.setattr(layers, "_market_get", fake)
    world = layers._world_indices(datetime(2026, 11, 24, tzinfo=timezone.utc))
    by_iso = {x["iso"]: x for x in world}
    usa = by_iso["USA"]
    assert usa["price"] == 7237.17 and usa["time"] == "2026-11-23"
    extra = {x["name"]: x for x in usa["extra"]}
    assert extra["纳斯达克"]["price"] == 24089.56
    assert extra["道琼斯"]["change_pct"] == 3.01
    assert by_iso["DEU"]["time"] == "2026-11-23"
    assert "HKG" not in by_iso


def test_parse_wscn_json_feed():
    now_ts = int(datetime.now(timezone.utc).timestamp())
    raw = json.dumps({
        "code": 20000,
        "data": {
            "items": [
                {"display_time": now_ts, "content_text": "沪深两市今日成交额合计16550.86亿元。半导体板块走强。", "uri": "https://wallstreetcn.com/livenews/1"}
            ]
        },
    }).encode("utf-8")
    cutoff = datetime.fromtimestamp(now_ts - 3600, timezone.utc)
    rows = news.parse_feed(raw, {"name": "华尔街见闻·A股快讯", "topic": "ashare", "region": "asia", "zh": True}, cutoff)
    assert len(rows) == 1
    assert rows[0]["zh"] is True
    assert rows[0]["topic"] == "ashare"
    assert "16550.86" in rows[0]["title"]
