"""derived_facts 确定性事实层回归测试：一切数值方向/曲线形态只能由纯 Python 算出。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from jworld import layers

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


# ---------------------------------------------------------- us_yield_curve

def test_yield_curve_far_inverted_regression():
    """3M 4.37 / 2Y 4.63 / 10Y 4.92 / 20Y 5.33 / 30Y 5.29：
    近端未倒挂（3M<2Y、2Y<10Y），超长端 20Y 高于 30Y → far_inverted。"""
    yields = {
        "US": {"date": "2026-11-21", "curve": [
            ["3M", 0.25, 4.37], ["1Y", 1, 4.57], ["2Y", 2, 4.63], ["5Y", 5, 4.74],
            ["10Y", 10, 4.92], ["20Y", 20, 5.33], ["30Y", 30, 5.29],
        ]},
        "CN": {"date": "2026-11-24", "curve": [["10Y", 10, 1.82]]},
    }
    fact = layers.compute_derived_facts({"yields": yields})["us_yield_curve"]
    assert fact["near_inverted"] is False
    assert fact["far_inverted"] is True
    assert fact["shape"] == "far_inverted"
    assert fact["spread_2s10s_bp"] == 29
    assert fact["spread_3m10y_bp"] == 55
    assert fact["cn_us_10y_bp"] == -310
    assert "未倒挂" in fact["text"]


def test_yield_curve_near_inverted():
    yields = {"US": {"curve": [["3M", 0.25, 4.9], ["2Y", 2, 4.6], ["10Y", 10, 4.5]]}}
    fact = layers.compute_derived_facts({"yields": yields})["us_yield_curve"]
    assert fact["near_inverted"] is True
    assert fact["shape"] == "near_inverted"  # near 优先于 far
    assert "倒挂" in fact["text"]


def test_yield_curve_normal_and_unknown():
    yields = {"US": {"curve": [["3M", 0.25, 4.3], ["2Y", 2, 4.6], ["10Y", 10, 4.9], ["30Y", 30, 5.4]]}}
    fact = layers.compute_derived_facts({"yields": yields})["us_yield_curve"]
    assert fact["shape"] == "normal" and fact["near_inverted"] is False and fact["far_inverted"] is False
    fact = layers.compute_derived_facts({"yields": {"US": {"curve": [["2Y", 2, 4.6]]}}})["us_yield_curve"]
    assert fact["shape"] == "unknown" and "禁止判断" in fact["text"]


# ---------------------------------------------------------- fx_facts

USD_QUOTES = [
    {"code": "CNY", "name": "在岸人民币", "unit": "元", "rate": 6.6621, "change_pct": -0.07, "date": "2026-11-24"},
    {"code": "JPY", "name": "日元", "unit": "日元", "rate": 150.2, "change_pct": -0.12, "date": "2026-11-24"},
    {"code": "EUR", "name": "欧元", "unit": "欧元", "rate": 0.9125, "change_pct": -0.53, "date": "2026-11-24"},
    {"code": "GBP", "name": "英镑", "unit": "英镑", "rate": 0.7638, "change_pct": -0.48, "date": "2026-11-24"},
    {"code": "HKD", "name": "港币", "unit": "港元", "rate": 7.7888, "change_pct": 0.02, "date": "2026-11-24"},
    {"code": "KRW", "name": "韩元", "unit": "韩元", "rate": 1456.3, "change_pct": 0.31, "date": "2026-11-24"},
]


def test_fx_pairs_eur_usd_inverts_rate_and_direction():
    """USD/EUR = 0.9125 (-0.53%) → EUR/USD = 1.0959 (+0.53%)，方向取倒数不取负。"""
    pairs = {row["pair"]: row for row in layers._fx_pairs(USD_QUOTES)}
    eur = pairs["EUR/USD"]
    assert eur["rate"] == 1.0959
    assert eur["change_pct"] == 0.53
    gbp = pairs["GBP/USD"]
    assert gbp["rate"] == round(1 / 0.7638, 4)
    assert gbp["change_pct"] == 0.48
    assert pairs["USD/JPY"]["rate"] == 150.2 and pairs["USD/JPY"]["change_pct"] == -0.12
    assert pairs["USD/CNY"]["rate"] == 6.6621 and pairs["USD/CNY"]["change_pct"] == -0.07


def test_fx_facts_text_regression():
    facts = layers.compute_derived_facts({"fx": {"pairs": layers._fx_pairs(USD_QUOTES)}})["fx_facts"]
    eur = next(f for f in facts if f["pair"] == "EUR/USD")
    assert eur["text"] == "欧元兑美元上涨 0.53% 至 1.0959"
    gbp = next(f for f in facts if f["pair"] == "GBP/USD")
    assert gbp["text"] == "英镑兑美元上涨 0.48% 至 1.3092"
    jpy = next(f for f in facts if f["pair"] == "USD/JPY")
    assert jpy["text"] == "美元兑日元下跌 0.12% 至 150.2"


def test_fx_cny_view_derives_from_usd():
    cny = {row["code"]: row for row in layers._fx_cny(USD_QUOTES)}
    assert cny["USD"]["rate"] == 6.6621 and cny["USD"]["change_pct"] == -0.07
    eur = cny["EUR"]
    assert eur["rate"] == round(6.6621 / 0.9125, 4)
    # (1-0.07%)/(1-0.53%) - 1 = +0.4625% → 0.46
    assert eur["change_pct"] == 0.46
    assert cny["JPY"]["per"] == 100 and cny["JPY"]["rate"] == round(6.6621 / 150.2 * 100, 2)
    assert "CNH" not in cny


# ---------------------------------------------------------- ashare facts

def test_volume_trend_real_data_2026_11_24():
    """2026-11-24 真实数据：mkt 16550.9 / 前日 15527.0 → 放量 1024 亿元。"""
    ashare = {"trade_date": "2026-11-24", "session": "closed",
              "turnover_bn": 16550.9, "prev_turnover_bn": 15527.0, "turnover_delta_bn": 1023.9}
    fact = layers.compute_derived_facts({"ashare": ashare})["ashare_volume_trend"]
    assert fact["state"] == "up"
    assert "放量" in fact["text"] and "1024" in fact["text"] and "1.66 万亿" in fact["text"]


def test_volume_trend_intraday_is_unknown():
    """盘中成交额与昨日全天不可比：session == intraday 一律 unknown（prev_close 是已收盘的上一交易日，可比）。"""
    for session in ("intraday",):
        ashare = {"trade_date": "2026-11-24", "session": session,
                  "turnover_bn": 8000.0, "prev_turnover_bn": 15527.0, "turnover_delta_bn": -7527.0}
        fact = layers.compute_derived_facts({"ashare": ashare})["ashare_volume_trend"]
        assert fact["state"] == "unknown"
        assert "禁止判断放缩量" in fact["text"]


def test_volume_trend_prev_close_is_comparable():
    ashare = {"trade_date": "2026-11-24", "session": "prev_close",
              "turnover_bn": 16550.9, "prev_turnover_bn": 15528.8, "turnover_delta_bn": 1022.1}
    fact = layers.compute_derived_facts({"ashare": ashare})["ashare_volume_trend"]
    assert fact["state"] == "up" and "放量" in fact["text"]


def test_volume_trend_missing_data_is_unknown():
    fact = layers.compute_derived_facts({"ashare": {"session": "closed", "turnover_bn": 16550.9}})["ashare_volume_trend"]
    assert fact["state"] == "unknown" and "禁止判断放缩量" in fact["text"]
    fact = layers.compute_derived_facts({})["ashare_volume_trend"]
    assert fact["state"] == "unknown"


def test_national_team_off_means_no_entry():
    """panel title『没看到』/ level off → state off，文本明确今日未进场。"""
    live = _fixture("nt-live.json")
    ashare = {"trade_date": "2026-11-24", "national_team": layers._panel_national_team(live)}
    fact = layers.compute_derived_facts({"ashare": ashare})["ashare_national_team"]
    assert fact["state"] == "off"
    assert fact["title"] == "没看到" and fact["p"] == 0.109
    assert "今日未见国家队明显进场" in fact["text"]


def test_national_team_stale_date_is_unknown():
    ashare = {"trade_date": "2026-11-24",
              "national_team": {"date": "2026-11-23", "level": "on", "title": "上班了", "p": 0.9}}
    fact = layers.compute_derived_facts({"ashare": ashare})["ashare_national_team"]
    assert fact["state"] == "unknown"
    assert layers.compute_derived_facts({})["ashare_national_team"]["state"] == "unknown"


def test_commodity_facts_natgas_is_us_not_eu():
    """Henry Hub 天然气必须写成美国天然气，禁止欧洲天然气。"""
    markets = {"commodities": [
        {"id": "natgas", "name": "美国天然气 (Henry Hub)", "price": 3.603, "change_pct": 2.27, "unit": "美元/百万英热"},
        {"id": "brent", "name": "布伦特原油", "price": 86.53, "change_pct": -0.17, "unit": "美元/桶"},
        {"id": "gold_cny", "name": "上海黄金", "price": 784.93, "change_pct": 0.12, "unit": "元/克"},
    ]}
    facts = layers.compute_derived_facts({"markets": markets})["commodity_facts"]
    ng = next(f for f in facts if f["id"] == "natgas")
    assert ng["text"] == "美国 Henry Hub 天然气上涨 2.27% 至 3.603 美元/百万英热"
    assert "欧洲" not in ng["text"]
    brent = next(f for f in facts if f["id"] == "brent")
    assert brent["text"] == "布伦特原油下跌 0.17% 至 86.53 美元/桶"
    gold_cny = next(f for f in facts if f["id"] == "gold_cny")
    assert gold_cny["text"] == "上海黄金上涨 0.12% 至 784.93 元/克"


# ---------------------------------------------------------- fetch_layers 集成

def test_fetch_layers_appends_derived_facts(monkeypatch):
    def fake_markets():
        return {"commodities": [{"id": "natgas", "name": "美国天然气 (Henry Hub)",
                                 "price": 3.603, "change_pct": 2.27, "unit": "美元/百万英热"}]}

    monkeypatch.setattr(layers, "LAYERS", [("markets", fake_markets, "dict")])
    out = layers.fetch_layers(log=False)
    assert "derived_facts" in out
    assert out["derived_facts"]["commodity_facts"][0]["text"].startswith("美国 Henry Hub 天然气")
    assert out["derived_facts"]["ashare_volume_trend"]["state"] == "unknown"
