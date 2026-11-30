from __future__ import annotations

import json
from datetime import datetime, timezone

from jworld import edition, layers, news, stories, validate
from testdata import make_edition


def test_news_annotations():
    item = news.annotate({"title": "Opinion: A view", "url": "https://x/opinion/a", "time": "2026-11-24T00:00:00Z"}, datetime(2026, 11, 24, 2, tzinfo=timezone.utc))
    assert item["hours_ago"] == 2.0 and item["is_opinion"] is True


def test_fx_cny_rates(monkeypatch):
    payload = {"rates": {"2026-11-20": {"CNY": 7, "EUR": 0.9, "JPY": 150, "HKD": 7.8, "GBP": 0.8}, "2026-11-21": {"CNY": 7.1, "EUR": 0.91, "JPY": 149, "HKD": 7.9, "GBP": 0.81}}}
    monkeypatch.setattr(layers, "get", lambda *args, **kwargs: json.dumps(payload).encode())
    cny = layers.fx(datetime(2026, 11, 24, tzinfo=timezone.utc))["cny_rates"]
    assert cny["USD"] == 7.1
    assert cny["JPY100"] == round(7.1 / 149 * 100, 4)


def test_markets_sina_fallback_and_rounding(monkeypatch):
    sina_body = (
        'var hq_str_hf_OIL="86.53,,86.53,86.55,87.13,86.45,09:20:47,86.68,86.88,0,2,2,2026-11-24,布伦特原油,0";\n'
        'var hq_str_hf_GC="3694.68,,3693.9,3694.4,3699.5,3648.6,09:20:49,3681.70,3666.7,0,1,1,2026-11-24,纽约黄金,0";\n'
        'var hq_str_gds_AU9999="784.93,0,784.01,784.90,800.00,775.00,15:29:56,784.00,785.00,544326,2.00,272.00,2026-11-24,沪金99";\n'
        'var hq_str_gb_inx="标普500指数,7237.17,4.73,2026-11-24 05:42:44";\n'
        'var hq_str_sh000001="上证指数,0,3500.00,3535.00";\n'
        'var hq_str_b_DAX="德国DAX指数,25361.79,559.01,2.25";\n'
        'var hq_str_DINIW="09:20:56,104.24,104.24,104.32,0,0,0,0,0,美元指数,2026-11-24";\n'
    ).encode("gbk")

    def fake_get(url, timeout=60, headers=None):
        if "sinajs" in url:
            return sina_body
        if "eastmoney" in url:
            raise OSError("eastmoney down")
        if "coingecko" in url:
            return json.dumps({"bitcoin": {"usd": 61436.123, "usd_24h_change": 0.75791}}).encode()
        raise AssertionError(url)

    monkeypatch.setattr(layers, "get", fake_get)
    m = layers.markets(datetime(2026, 11, 24, tzinfo=timezone.utc))
    assert {x["id"]: (x["price"], x["change_pct"]) for x in m["indices"]}["spx"] == (7237.17, 4.73)
    assert {x["id"]: (x["price"], x["change_pct"]) for x in m["indices"]}["sse"] == (3535.0, 1.0)
    assert {x["id"]: x["price"] for x in m["commodities"]}["gold"] == 3694.68
    gold_cny = next(x for x in m["commodities"] if x["id"] == "gold_cny")
    assert (gold_cny["price"], gold_cny["change_pct"], gold_cny["unit"], gold_cny["trade_date"]) == (784.93, 0.12, "元/克", "2026-11-24")
    assert m["crypto"][0]["change_pct"] == 0.76
    assert m["dxy"]["price"] == 104.24


def test_single_source_imp_cap():
    class FakeLLM:
        concurrency = 1
        def chat_json(self, system, user, tag=""):
            return {"cards": [{"id": 0, "title": "评论文章", "brief": "简介", "why": "", "cat": "politics", "imp": 9, "place": "北京，中国", "country": "中国", "iso3": "CHN", "lat": 39.9, "lng": 116.4}]}

    from jworld.geo import Geo
    items = [{"source": "CNA", "title": "Commentary: X", "url": "https://x/commentary/1", "zh": False, "is_opinion": True}]
    cands = [{"e": "评论", "ids": [0], "imp": 9, "where": "北京，中国"}]
    out = stories.step_c(FakeLLM(), Geo(), cands, items, [{"cands": [0], "imp": 9}])
    assert len(out) == 1 and out[0]["imp"] == 5


def test_chokepoint_lag(monkeypatch):
    ref = [{"portid": 1, "portname": "Strait of Hormuz", "lat": 1, "lon": 2}]
    daily = [{"portid": 1, "date": "2026-11-20", "n_total": 1, "n_tanker": 1, "n_container": 1}] * 14
    monkeypatch.setattr(layers, "arcgis", lambda path, **kwargs: ref if "database" in path else daily)
    assert layers.chokepoints(datetime(2026, 11, 24, tzinfo=timezone.utc))[0]["lag_days"] == 4


def test_sources_media_cap_and_chinese_priority():
    items = [{"source": "同一媒体", "title": str(i), "url": f"https://x/{i}", "zh": i == 2} for i in range(4)]
    out = stories._sources(range(4), items)
    assert len(out) == 2 and out[0]["zh"] is True


def test_same_edition_history_and_status():
    threads = [{"id": "line", "note": "new", "history": [{"edition": "2026-11-24-am", "note": "self"}, {"edition": "old", "note": "old"}]}]
    edition.apply_thread_history(threads, {"id": "2026-11-24-am", "threads": threads}, "2026-11-24-am")
    assert threads[0]["history"] == [{"edition": "old", "note": "old"}]
    current = [{"id": 0, "title": "新标题", "brief": "全新进展", "n": 3}]
    edition.apply_story_status(current, {"stories": [{"id": 2, "title": "旧标题", "brief": "旧简介", "n": 1}]}, {0: 2})
    assert current[0]["status"] == "developing"


def test_validate_optional_markets_and_status():
    doc = make_edition()
    doc["stories"][0]["status"] = "new"
    doc["stories"][0]["first_published_at"] = "2026-11-24T05:00:00Z"
    doc["stories"][0]["sources"][0]["published_at"] = "2026-11-24T06:00:00Z"
    doc["data"]["markets"] = {"commodities": [], "indices": [], "crypto": []}
    assert validate.validate_edition(doc) == []
