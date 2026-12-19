from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from jworld import layers, news

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _panel_get(url, timeout=60, headers=None):
    """panel.kangupiao.cn 三分支：live / history / panel，其它 URL 一律不应到达。"""
    if "nt/live.json" in url:
        return _fixture("nt-live.json")
    if "nt/history.json" in url:
        return _fixture("nt-history.json")
    if "panel.json" in url:
        return _fixture("panel.json")
    raise AssertionError(url)


def _no_network(*args, **kwargs):
    raise OSError("offline")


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
    monkeypatch.setattr(layers, "get", _no_network)  # panel 超时场景：优雅回退实时源
    prev = {"trade_date": "2026-11-23", "turnover_bn": 15000.0}
    out = layers.ashare(datetime(2026, 11, 24, 7, 15, tzinfo=timezone.utc), prev_ashare=prev)
    assert out is not None
    assert out["session"] == "closed"
    assert out["turnover_source"] == "realtime"
    assert out["turnover_bn"] == 16550.86
    assert out["prev_turnover_bn"] == 15000.0
    assert out["turnover_delta_bn"] == 1550.86
    assert out["national_team"] is None
    assert out["leaders"][0]["name"] == "船舶制造"
    assert out["leaders"][0]["lead_stock"] == "中国船舶"
    assert out["laggards"][0]["name"] == "玻璃行业"
    # 领跌行业不得挂上涨股：接口只给领涨股，一律置空
    assert out["laggards"][0]["lead_stock"] is None
    assert all(row["lead_pct"] is None or row["lead_pct"] <= 0 for row in out["laggards"])
    assert out["breadth"]["up"] == 3210
    assert out["breadth"]["limit_up"] == 64
    assert out["breadth"]["flat"] is None  # 拿不到平盘给 null 而不是 0
    assert out["breadth"]["source"] == "realtime"


def test_ashare_panel_takes_over_turnover_breadth_and_industry(monkeypatch):
    """panel 可用且 asof == trade_date：成交额/国家队/breadth/行业全部由 panel 接管。"""
    sina_idx = b"".join([
        'var hq_str_s_sh000001="上证指数,3548.37,9.5,0.27,100,77186100";\n'.encode("gbk"),
        'var hq_str_s_sz399001="深证成指,10423.60,-30.1,-0.29,200,88322500";\n'.encode("gbk"),
    ])
    sina_hy = (
        'var S_Finance_bankuai_sinaindustry = {'
        '"new_cbzz":"new_cbzz,船舶制造,8,12.9,0.17,3.45,100,200,sh600150,10.0,30,3,中国船舶"'
        '};'
    ).encode("gbk")

    def fake_market(url, headers=None):
        if "hq.sinajs.cn" in url:
            return sina_idx
        if "newSinaHy" in url:
            return sina_hy
        return b'{"data":{"diff":[]}}'

    monkeypatch.setattr(layers, "_market_get", fake_market)
    monkeypatch.setattr(layers, "get", _panel_get)
    out = layers.ashare(datetime(2026, 11, 24, 7, 15, tzinfo=timezone.utc))
    assert out["turnover_source"] == "panel"
    assert out["turnover_bn"] == 16550.9
    # live.json 暂无 prev_mkt：从 history.json days[] 确定性算出 15527.0
    assert out["prev_turnover_bn"] == 15527.0
    assert out["turnover_delta_bn"] == 1023.9
    nt = out["national_team"]
    assert nt["title"] == "没看到" and nt["level"] == "off" and nt["p"] == 0.109
    assert nt["confirm"] == {"d": "2026-11-23", "net": 161.0, "netN": 21}
    assert nt["source"] == "panel.kangupiao.cn"
    # panel.json asof=2026-11-24 == trade_date → breadth/行业接管
    assert out["breadth"] == {"up": 4306, "down": 780, "flat": None,
                            "limit_up": 151, "limit_down": 7, "source": "panel"}
    assert out["leaders"][0]["name"] == "林业Ⅱ"
    assert out["laggards"][0]["name"] == "房地产开发"
    assert all(row["lead_stock"] is None and row["lead_pct"] is None for row in out["laggards"])
    facts = layers.compute_derived_facts({"ashare": out})
    assert facts["ashare_volume_trend"]["state"] == "up"
    assert facts["ashare_national_team"]["state"] == "off"


def test_ashare_closed_panel_turnover_lagging_sina_uses_final_sina(monkeypatch):
    """11-27 15:00 实例：panel 收盘首个快照 19905.8 亿漏了集合竞价末段，新浪指数额 19997.94 亿已是终值。"""
    sina_idx = b"".join([
        'var hq_str_s_sh000001="上证指数,3606.49,129.61,3.73,100,92977700";\n'.encode("gbk"),
        'var hq_str_s_sz399001="深证成指,10814.02,729.98,7.24,200,107001700";\n'.encode("gbk"),
    ])
    lagging = json.dumps({**json.loads(_fixture("nt-live.json")), "date": "2026-11-27",
                          "session": "closed", "mkt": 19905.8, "prev_mkt": 13173.8}).encode()

    def fake_get(url, timeout=60, headers=None):
        if "nt/live.json" in url:
            return lagging
        if "panel.json" in url:
            return _fixture("panel.json")
        raise AssertionError(url)

    monkeypatch.setattr(layers, "_market_get", lambda url, headers=None: sina_idx if "hq.sinajs.cn" in url else b'{"data":{"diff":[]}}')
    monkeypatch.setattr(layers, "get", fake_get)
    out = layers.ashare(datetime(2026, 11, 27, 7, 0, 38, tzinfo=timezone.utc))
    assert out["session"] == "closed"
    assert out["turnover_source"] == "realtime"
    assert out["turnover_bn"] == 19997.94
    assert out["prev_turnover_bn"] == 13173.8  # 上一交易日仍取 panel 定稿值，同一口径
    assert out["turnover_delta_bn"] == 6824.14


def test_ashare_panel_stale_asof_keeps_realtime(monkeypatch):
    """panel.json asof 落后于交易日时不接管 breadth/行业。"""
    sina_idx = 'var hq_str_s_sh000001="上证指数,3548.37,9.5,0.27,100,77186100";\n'.encode("gbk")
    xgb = json.dumps({"code": 20000, "data": [{"rise_count": 3210, "fall_count": 1820}]}).encode()
    stale_panel = json.dumps({**json.loads(_fixture("panel.json")), "asof": "2026-11-23"}).encode()

    def fake_market(url, headers=None):
        if "hq.sinajs.cn" in url:
            return sina_idx
        if "xuangubao" in url:
            return xgb
        raise OSError("sector down")

    def fake_get(url, timeout=60, headers=None):
        if "nt/live.json" in url:
            return _fixture("nt-live.json")
        if "nt/history.json" in url:
            return _fixture("nt-history.json")
        if "panel.json" in url:
            return stale_panel
        raise AssertionError(url)

    monkeypatch.setattr(layers, "_market_get", fake_market)
    monkeypatch.setattr(layers, "get", fake_get)
    out = layers.ashare(datetime(2026, 11, 24, 7, 15, tzinfo=timezone.utc))
    assert out["turnover_source"] == "panel"  # live.json 仍接管成交额
    assert out["breadth"]["source"] == "realtime"
    assert out["breadth"]["up"] == 3210


def test_ashare_eastmoney_laggards_get_real_loser_stocks(monkeypatch):
    """东财板块路径：领跌行业补板块内真实领跌股（lead_pct ≤ 0）。"""
    sina_idx = 'var hq_str_s_sh000001="上证指数,3548.37,9.5,0.27,100,77186100";\n'.encode("gbk")
    east_sectors = _east_diff([
        {"f12": "BK0478", "f14": "煤炭行业", "f3": -1.58, "f128": "*ST春天", "f136": 10.0},
        {"f12": "BK0437", "f14": "钢铁行业", "f3": -0.9, "f128": "宝钢股份", "f136": 0.4},
        {"f12": "BK0428", "f14": "半导体", "f3": 2.2, "f128": "中芯国际", "f136": 7.1},
    ])
    east_losers = _east_diff([
        {"f12": "601225", "f14": "陕西煤业", "f3": -3.2},
        {"f12": "601088", "f14": "中国神华", "f3": -2.1},
    ])

    def fake_market(url, headers=None):
        if "hq.sinajs.cn" in url:
            return sina_idx
        if "newSinaHy" in url:
            raise OSError("sina sector down")
        if "fs=b:BK0478" in url:
            return east_losers
        if "push2" in url and "fs=m:90" in url:
            return east_sectors
        return b'{"data":{"diff":[]}}'

    monkeypatch.setattr(layers, "_market_get", fake_market)
    monkeypatch.setattr(layers, "get", _no_network)
    out = layers.ashare(datetime(2026, 11, 24, 7, 15, tzinfo=timezone.utc))
    laggards = {row["name"]: row for row in out["laggards"]}
    # *ST春天 ▲10% 这种领涨股绝不允许出现在领跌行业
    assert laggards["煤炭行业"]["lead_stock"] == "陕西煤业"
    assert laggards["煤炭行业"]["lead_pct"] == -3.2
    assert all(row["lead_pct"] is None or row["lead_pct"] <= 0 for row in out["laggards"])
    leaders = {row["name"]: row for row in out["leaders"]}
    assert leaders["半导体"]["lead_stock"] == "中芯国际"


def test_ashare_eastmoney_splits_po1_po0_and_dedupes_tier_suffix(monkeypatch):
    """东财全行业超过 100 个时，po=1 与 po=0 分开抓取，绝不拿涨幅榜末尾冒充领跌，且同名 Ⅱ/Ⅲ 级行业去重。"""
    sina_idx = 'var hq_str_s_sh000001="上证指数,3513.64,-34.7,-0.98,100,34077100";\n'.encode("gbk")
    east_up = json.dumps({"data": {"total": 430, "diff": [
        {"f12": "BK1001", "f14": "水产养殖", "f3": 7.35, "f128": "好当家", "f136": 10.09},
        {"f12": "BK1002", "f14": "专业连锁Ⅲ", "f3": 1.36, "f128": "天音控股", "f136": 0.0},
        {"f12": "BK1003", "f14": "专业连锁Ⅱ", "f3": 1.36, "f128": "天音控股", "f136": 0.0},
    ]}}).encode("utf-8")
    east_dn = json.dumps({"data": {"total": 430, "diff": [
        {"f12": "BK9000", "f14": "停牌板块", "f3": "-"},
        {"f12": "BK2001", "f14": "半导体", "f3": -3.45, "f128": "某涨股", "f136": 4.2},
        {"f12": "BK2002", "f14": "通信设备Ⅲ", "f3": -2.80},
        {"f12": "BK2003", "f14": "通信设备Ⅱ", "f3": -2.75},
    ]}}).encode("utf-8")

    def fake_market(url, headers=None):
        if "hq.sinajs.cn" in url:
            return sina_idx
        if "newSinaHy" in url:
            raise OSError("sina sector down")
        if "push2" in url and "fs=m:90" in url:
            return east_dn if "po=0" in url else east_up
        return b'{"data":{"diff":[]}}'

    monkeypatch.setattr(layers, "_market_get", fake_market)
    monkeypatch.setattr(layers, "get", _no_network)
    out = layers.ashare(datetime(2026, 11, 25, 3, 21, tzinfo=timezone.utc))
    assert [r["name"] for r in out["leaders"]] == ["水产养殖", "专业连锁Ⅲ"]
    assert [r["name"] for r in out["laggards"]] == ["半导体", "通信设备Ⅲ"]
    assert all(r["change_pct"] < 0 for r in out["laggards"])


def test_ashare_eastmoney_truncated_up_not_reused_as_laggards(monkeypatch):
    """东财 po=0 失败且 po=1 被截断（total > 返回条数）时，laggards 宁可为空，也不拿涨幅中游充数。"""
    sina_idx = 'var hq_str_s_sh000001="上证指数,3513.64,-34.7,-0.98,100,34077100";\n'.encode("gbk")
    east_up = json.dumps({"data": {"total": 430, "diff": [
        {"f12": "BK1001", "f14": "水产养殖", "f3": 7.35},
        {"f12": "BK1002", "f14": "普钢", "f3": 1.34},
    ]}}).encode("utf-8")

    def fake_market(url, headers=None):
        if "hq.sinajs.cn" in url:
            return sina_idx
        if "newSinaHy" in url:
            raise OSError("sina sector down")
        if "push2" in url and "fs=m:90" in url:
            if "po=0" in url:
                raise OSError("po=0 down")
            return east_up
        return b'{"data":{"diff":[]}}'

    monkeypatch.setattr(layers, "_market_get", fake_market)
    monkeypatch.setattr(layers, "get", _no_network)
    out = layers.ashare(datetime(2026, 11, 25, 3, 21, tzinfo=timezone.utc))
    assert out["leaders"][0]["name"] == "水产养殖"
    assert out["laggards"] == []


def test_breadth_rejects_truncated_eastmoney_page():
    raw = json.dumps({"data": {"total": 5568, "diff": [{"f3": 10.0} for _ in range(100)]}}).encode()
    assert layers._breadth(raw) is None
    complete = json.dumps({"data": {"total": 2, "diff": [{"f3": 1.0}, {"f3": -1.0}]}}).encode()
    assert layers._breadth(complete) == {"up": 1, "down": 1, "flat": 0, "limit_up": 0, "limit_down": 0}


_SINA_ASHARE_IDX = 'var hq_str_s_sh000001="上证指数,3548.37,9.5,0.27,100,77186100";\n'.encode("gbk")


def _east_index_breadth(rows):
    return json.dumps({"data": {"total": len(rows), "diff": rows}}).encode("utf-8")


def test_ashare_falls_back_to_eastmoney_index_breadth_and_limit_pools(monkeypatch):
    index = _east_index_breadth([
        {"f12": "000002", "f14": "上证A股", "f104": 1500, "f105": 900, "f106": 100},
        {"f12": "399107", "f14": "深证A指", "f104": 1800, "f105": 1200, "f106": 50},
    ])
    seen = []

    def fake_market(url, headers=None):
        seen.append(url)
        if "hq.sinajs.cn" in url:
            return _SINA_ASHARE_IDX
        if "xuangubao" in url:
            raise OSError("xgb down")
        if "fs=i:1.000002,i:0.399107" in url:
            return index
        if "getTopicZTPool" in url:
            return json.dumps({"data": {"tc": 64}}).encode()
        if "getTopicDTPool" in url:
            return json.dumps({"data": {"tc": 7}}).encode()
        raise OSError("down")

    monkeypatch.setattr(layers, "_market_get", fake_market)
    monkeypatch.setattr(layers, "get", _no_network)
    out = layers.ashare(datetime(2026, 11, 24, 7, 15, tzinfo=timezone.utc))
    assert out["breadth"] == {"up": 3300, "down": 2100, "flat": 150,
                              "limit_up": 64, "limit_down": 7, "source": "realtime"}
    assert any("getTopicZTPool" in url and "date=20261124" in url for url in seen)
    assert any("getTopicDTPool" in url and "date=20261124" in url for url in seen)


def test_ashare_limit_pool_failures_keep_market_breadth(monkeypatch):
    index = _east_index_breadth([
        {"f12": "000002", "f14": "上证A股", "f104": 1500, "f105": 900, "f106": 100},
        {"f12": "399107", "f14": "深证A指", "f104": 1800, "f105": 1200, "f106": 50},
    ])

    def fake_market(url, headers=None):
        if "hq.sinajs.cn" in url:
            return _SINA_ASHARE_IDX
        if "xuangubao" in url:
            raise OSError("xgb down")
        if "fs=i:1.000002,i:0.399107" in url:
            return index
        if "getTopicZTPool" in url:
            raise OSError("zt pool down")
        if "getTopicDTPool" in url:
            return b'{"data": null}'
        raise OSError("down")

    monkeypatch.setattr(layers, "_market_get", fake_market)
    monkeypatch.setattr(layers, "get", _no_network)
    out = layers.ashare(datetime(2026, 11, 24, 7, 15, tzinfo=timezone.utc))
    assert out["breadth"] == {"up": 3300, "down": 2100, "flat": 150,
                              "limit_up": None, "limit_down": None, "source": "realtime"}


def test_realtime_breadth_rejects_incomplete_or_zero_index_breadth():
    from jworld.layers.ashare import _realtime_breadth

    def run(rows):
        raw = _east_index_breadth(rows)

        def fake(url, headers=None):
            if "xuangubao" in url:
                raise OSError("xgb down")
            if "fs=i:1.000002,i:0.399107" in url:
                return raw
            raise AssertionError(url)

        return _realtime_breadth(fake, "2026-11-24")

    assert run([{"f12": "000002", "f104": 1500, "f105": 900, "f106": 100}]) is None
    assert run([
        {"f12": "000002", "f104": 0, "f105": 0, "f106": 0},
        {"f12": "399107", "f104": 0, "f105": 0, "f106": 0},
    ]) is None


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
                {"symbol": "BHP", "name": "BHP Group Ltd", "marketCap": "$140,000,000,000", "time": "time-not-supplied", "epsForecast": ""},
                {"symbol": "PAST", "name": "Past Corp", "marketCap": "$120,000,000,000", "time": "time-pre-market", "epsForecast": "$1.20"},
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
    monkeypatch.setattr(layers, "_translate_earnings_names", lambda names: {})
    # BJ 时间 2026-11-24 20:00：DELL amc（BJ 11-25 05:05）未到；PAST bmo（BJ 11-24 21:00）也未到
    out = layers.calendar(datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc))
    assert out is not None
    assert len(out["economic"]) == 1
    assert len(out["fed_speakers"]) == 1
    assert out["fed_speakers"][0]["speaker"] == "Governor Waller"
    by_symbol = {row["symbol"]: row for row in out["earnings"]}
    # BHP：session 待定且无 eps 预期 → 剔除；TINY：市值 < 200 亿 → 过滤
    assert "BHP" not in by_symbol and "TINY" not in by_symbol
    dell = by_symbol["DELL"]
    assert dell["session"] == "amc" and dell["session_zh"] == "盘后"
    assert dell["market_cap_b"] == 176.77
    # 美东 2026-11-24 16:05（EST，UTC-5）→ 北京 2026-11-25 05:05
    assert dell["time_bj"] == "2026-11-25 05:05"
    assert dell["name"] == "戴尔"  # 内置中文名映射，绝不输出英文全称
    assert dell["name_en"] == "Dell Technologies Inc."
    past = by_symbol["PAST"]
    assert past["time_bj"] == "2026-11-24 21:00"  # bmo 美东 08:00 → 北京 21:00
    assert past["name"] == "PAST"  # 补译失败退回 symbol


def test_calendar_keeps_past_premarket_earnings_as_pending(monkeypatch):
    """已到发布时刻的盘前财报不再剔除：查不到本季实际 EPS 时是 pending，未到时刻的是 upcoming。"""
    nasdaq = json.dumps({
        "data": {
            "rows": [
                {"symbol": "OLD", "name": "Old Corp", "marketCap": "$120,000,000,000", "time": "time-pre-market", "epsForecast": "$1.00", "fiscalQuarterEnding": "Oct/2026"},
                {"symbol": "AMC1", "name": "Amc Corp", "marketCap": "$150,000,000,000", "time": "time-after-hours", "epsForecast": "$2.00", "fiscalQuarterEnding": "Oct/2026"},
            ]
        }
    }).encode("utf-8")

    def fake_get(url, *args, **kwargs):
        if "calendar/earnings" in url:
            return nasdaq if "2026-11-24" in url else b'{"data":{"rows":[]}}'
        raise OSError(url)

    monkeypatch.setattr(layers, "get", fake_get)
    monkeypatch.setattr(layers, "_market_get", lambda url, headers=None: fake_get(url))
    monkeypatch.setattr(layers, "_translate_earnings_names", lambda names: {})
    # BJ 2026-11-24 22:00（UTC 14:00）：OLD 盘前 21:00 已过，实际 EPS 抓失败 → pending
    out = layers.calendar(datetime(2026, 11, 24, 14, 0, tzinfo=timezone.utc))
    by_symbol = {row["symbol"]: row for row in out["earnings"]}
    assert by_symbol["OLD"]["status"] == "pending" and by_symbol["OLD"]["eps_actual"] is None
    assert by_symbol["AMC1"]["status"] == "upcoming"
    assert by_symbol["OLD"]["id"] == "earn-OLD-2026-11-24"


def test_calendar_earnings_llm_translation_used_when_unknown(monkeypatch):
    nasdaq = json.dumps({
        "data": {
            "rows": [
                {"symbol": "ZZZZ", "name": "Zizzle Holdings Inc.", "marketCap": "$120,000,000,000", "time": "time-after-hours", "epsForecast": "$1.00"},
            ]
        }
    }).encode("utf-8")

    def fake_get(url, *args, **kwargs):
        if "nasdaq" in url:
            return nasdaq if "2026-11-24" in url else b'{"data":{"rows":[]}}'
        raise OSError(url)

    monkeypatch.setattr(layers, "get", fake_get)
    monkeypatch.setattr(layers, "_market_get", lambda url, headers=None: fake_get(url))
    monkeypatch.setattr(layers, "_translate_earnings_names",
                        lambda names: {"Zizzle Holdings Inc.": "兹佐控股"})
    out = layers.calendar(datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc))
    row = out["earnings"][0]
    assert row["name"] == "兹佐控股" and row["name_en"] == "Zizzle Holdings Inc."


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
    monkeypatch.setattr(layers, "get", _no_network)
    out = layers.markets(datetime(2026, 11, 24, tzinfo=timezone.utc))
    usa = next(x for x in out["world"] if x["iso"] == "USA")
    extra = {x["name"]: x for x in usa["extra"]}
    assert extra["纳斯达克"]["change_pct"] == 6.51
    assert extra["道琼斯"]["price"] == 49595.31


def test_world_indices_sina_six_and_seven_column_dates(monkeypatch):
    def fake(url, headers=None):
        if "push2" in url:
            raise OSError("east down")
        if "hq.sinajs.cn" in url:
            return (
                'var hq_str_gb_inx="标普500指数,7237.1699,4.73,0,0,0,0,0,0,0,0,0,0";\n'
                'var hq_str_gb_ixic="纳斯达克,24089.5577,6.51,0,0,0,0,0,0,0,0,0,0";\n'
                'var hq_str_gb_dji="道琼斯,49595.3086,3.01,0,0,0,0,0,0,0,0,0,0";\n'
                # 6 列：日期在索引 [5]（此前读 [6] 导致全部被 freshness 丢掉）
                'var hq_str_b_NKY="日经225指数,49876.5,300.2,0.61,15:00:00,2026-11-24";\n'
                # 7 列：日期仍在最后一列；非主指数过期数据一律丢弃
                'var hq_str_b_UKX="英国富时100,9800.5,42.3,0.43,x,16:00:00,2026-11-23";\n'
                'var hq_str_b_CAC="法国CAC40,8100,20,0.25,x,16:00:00,2025-01-02";\n'
            ).encode("gbk")
        raise AssertionError(url)

    monkeypatch.setattr(layers, "_market_get", fake)
    monkeypatch.setattr(layers, "get", _no_network)
    out = layers.markets(datetime(2026, 11, 24, tzinfo=timezone.utc))
    by_iso = {x["iso"]: x for x in out["world"]}
    usa = by_iso["USA"]
    assert usa["price"] == 7237.17
    assert usa["label"] == "美" and usa["name"] == "标普500"
    extra = {x["name"]: x for x in usa["extra"]}
    assert extra["纳斯达克"]["price"] == 24089.56
    assert extra["道琼斯"]["change_pct"] == 3.01
    assert by_iso["JPN"]["time"] == "2026-11-24"
    assert by_iso["JPN"]["trade_date"] == "2026-11-24"
    assert by_iso["GBR"]["time"] == "2026-11-23"
    assert by_iso["GBR"]["trade_date"] == "2026-11-23"
    assert "FRA" not in by_iso  # 过期 CAC 数据丢弃


def test_markets_world_consistent_with_indices_and_has_twn_can_sgp(monkeypatch):
    """indices 与 world 同源：同一指数数值必须完全一致；world 补 TWN/CAN/SGP 并带 label/trade_date。"""
    east = _east_diff([
        {"f12": "000001", "f14": "上证指数", "f2": 3548.37, "f3": 0.27, "f124": 1764038400},
        {"f12": "SPX", "f14": "标普500", "f2": 7237.17, "f3": 4.73, "f124": 1763851353},
        {"f12": "GDAXI", "f14": "德国DAX", "f2": 24500.5, "f3": 0.49, "f124": 1763851353},
        {"f12": "TWII", "f14": "台湾加权", "f2": 27891.2, "f3": -0.5, "f124": 1764038400},
        {"f12": "GSPTSE", "f14": "加拿大TSX", "f2": 30250.1, "f3": 0.12, "f124": 1763851353},
        {"f12": "STI", "f14": "海峡时报", "f2": 4102.3, "f3": 0.35, "f124": 1764038400},
    ])
    sina_ng = 'var hq_str_hf_NG="3.603,0,0,0,0,0,0,3.523,0,0,2026-11-24,00:00:00";\n'
    sina_dxy = 'var hq_str_DINIW="美元指数,107.1234,0,107.05,0,0,2026-11-24,00:00:00";\n'

    def fake(url, headers=None):
        if "hq.sinajs.cn" in url:
            return (sina_ng + sina_dxy).encode("gbk")
        if "push2" in url:
            return east
        raise AssertionError(url)

    monkeypatch.setattr(layers, "_market_get", fake)
    monkeypatch.setattr(layers, "get", _no_network)
    out = layers.markets(datetime(2026, 11, 24, tzinfo=timezone.utc))
    world = {x["iso"]: x for x in out["world"]}
    indices = {x["id"]: x for x in out["indices"]}
    # 同一指数两处完全一致
    for iso, ident in (("USA", "spx"), ("CHN", "sse"), ("DEU", "dax")):
        assert world[iso]["price"] == indices[ident]["price"]
        assert world[iso]["change_pct"] == indices[ident]["change_pct"]
    # TWN / CAN / SGP 补齐
    assert world["TWN"]["name"] == "台湾加权" and world["TWN"]["label"] == "台"
    assert world["CAN"]["name"] == "加拿大标普TSX" and world["CAN"]["label"] == "加"
    assert world["SGP"]["name"] == "新加坡海峡时报" and world["SGP"]["label"] == "新"
    assert all(x["trade_date"] for x in out["world"])
    assert all(x["label"] for x in out["world"])
    assert all("trade_date" in x for x in out["indices"])
    # DXY 两位小数；天然气名必须是美国 Henry Hub
    assert out["dxy"]["price"] == 107.12
    ng = next(x for x in out["commodities"] if x["id"] == "natgas")
    assert ng["name"] == "美国天然气 (Henry Hub)"
    assert ng["change_pct"] == 2.27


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


def test_market_get_falls_back_to_push2_mirror(monkeypatch):
    from jworld import layers
    seen = []

    def fake_get(url, headers=None, **kw):
        seen.append(url)
        if "//push2.eastmoney.com/" in url:
            raise OSError("502")
        return b"ok"

    monkeypatch.setattr(layers, "get", fake_get)
    assert layers._market_get("https://push2.eastmoney.com/api/qt/x", {}) == b"ok"
    assert seen[1].startswith("https://82.push2.eastmoney.com/")
