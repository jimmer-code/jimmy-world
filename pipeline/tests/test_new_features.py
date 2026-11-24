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
    assert layers.fx(datetime(2026, 11, 24, tzinfo=timezone.utc))["cny_rates"]["JPY100"] == round(7.1 / 149 * 100, 6)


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


def test_precluster_keeps_all_ids():
    rows = [{"title": "伊朗谈判", "summary": "外交"}, {"title": "天气", "summary": "南方"}, {"title": "伊朗谈判最新进展", "summary": "外交"}]
    assert {i for i, _ in stories._precluster_items(rows)} == {0, 1, 2}


def test_validate_optional_markets_and_status():
    doc = make_edition()
    doc["stories"][0]["status"] = "new"
    doc["data"]["markets"] = {"commodities": [], "indices": [], "crypto": []}
    assert validate.validate_edition(doc) == []
