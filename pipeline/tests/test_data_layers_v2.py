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
