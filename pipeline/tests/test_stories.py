from __future__ import annotations

from jworld import stories
from jworld.geo import Geo

GEO = Geo()


def _story(sid: int, title: str, imp: int, n: int = 2, region: str = "asia") -> dict:
    return {
        "id": sid,
        "title": title,
        "brief": "简介",
        "imp": imp,
        "n": n,
        "region": region,
        "thread": None,
        "is_china": False,
        "sources": [{"name": f"S{n}", "title": "t", "url": f"https://x/{sid}/{n}", "zh": False}],
    }


def test_jaccard_similar_titles():
    assert stories.jaccard("伊朗反击美国海上封锁", "伊朗扬言反击美国海上封锁") > 0.6
    assert stories.jaccard("伊朗反击美国封锁", "巴西雨林砍伐下降") < 0.2


def test_dedupe_merges_duplicates():
    rows = [
        _story(0, "黄仁勋重返英伟达", 9, n=5),
        _story(1, "黄仁勋重返英伟达公司", 8, n=3),
        _story(2, "日本央行维持利率不变", 7),
    ]
    out = stories.dedupe_stories(rows)
    assert len(out) == 2
    merged = out[0]
    assert merged["title"] == "黄仁勋重返英伟达"
    assert merged["n"] == 8
    assert len(merged["sources"]) == 2


def test_pick_top_strict_importance_no_region_penalty():
    rows = [
        _story(0, "a", 10, region="asia"),
        _story(1, "b", 10, region="asia"),   # 同地区不再受罚
        _story(2, "c", 9, region="europe"),
        _story(3, "d", 9, region="africa"),
        _story(4, "e", 8, region="americas"),
        _story(5, "f", 8, region="mideast"),
    ]
    top = stories.pick_top(rows)
    assert top == [0, 1, 2, 3, 4]  # 严格按 importance 降序


def test_pick_top_scores_importance_thread_cap_and_monotonic():
    def scored(sid, importance, n=3, thread=None):
        row = _story(sid, f"ev{sid}", imp_from_scores(importance), n=n)
        row["scores"] = {"importance": importance}
        row["sources_unique"] = n
        row["thread"] = thread
        return row

    def imp_from_scores(x):
        return max(1, min(10, int(round(x / 10))))

    rows = [
        scored(0, 95, thread="t1"),
        scored(1, 92, thread="t1"),   # 同主线顺延
        scored(2, 90),
        scored(3, 88),
        scored(4, 86),
        scored(5, 84),
        scored(6, 40, n=1),           # 单源候补
    ]
    rows[5]["sources_unique"] = 3
    top = stories.pick_top(rows)
    assert top == [0, 2, 3, 4, 5]     # id=1 因同 thread 顺延
    by_id = {s["id"]: s for s in rows}
    vals = [by_id[i]["scores"]["importance"] for i in top]
    assert vals == sorted(vals, reverse=True)  # 落盘单调不增


def test_normalize_card_resolves_country_and_coords():
    card = {
        "title": "伊朗表示愿意谈判",
        "brief": "伊朗官员说愿意继续谈。",
        "why": "中东局势会影响油价。",
        "cat": "politics",
        "place": "德黑兰，伊朗",
        "country": "伊朗",
        "iso3": "XXX",
        "lat": 0,
        "lng": 0,
    }
    out = stories.normalize_card(card, GEO, "伊朗谈判")
    assert out["iso3"] == "IRN"
    assert out["country"] == "伊朗"
    assert out["region"] == "mideast"
    assert GEO.point_ok("IRN", out["lat"], out["lng"])


def test_normalize_card_drops_unknown_country():
    card = {"title": "某件说不清在哪的事", "brief": "b", "why": "w", "iso3": "XXX", "lat": 0, "lng": 0}
    assert stories.normalize_card(card, GEO, "说不清") is None


def test_normalize_threads_reuses_previous_id():
    raw = [{"name": "美伊对峙", "ids": [1, 2], "note": "今天又有新进展"}]
    prev = [{"id": "us-iran", "name": "美伊对峙", "note": "昨天"}]
    out = stories.normalize_threads(raw, {1, 2}, prev)
    assert out[0]["id"] == "us-iran"
    assert out[0]["continued"] is True
    assert out[0]["story_ids"] == [1, 2]


def test_normalize_threads_bad_slug_and_duplicates():
    raw = [
        {"id": "美国 伊朗", "name": "美伊", "ids": [1], "note": "a"},
        {"id": "美国 伊朗", "name": "美伊二", "ids": [2], "note": "b"},
    ]
    out = stories.normalize_threads(raw, {1, 2}, [])
    ids = [t["id"] for t in out]
    assert all(stories.SLUG.match(i) for i in ids)
    assert len(set(ids)) == len(ids)


def test_filter_links():
    links = [
        {"a": 1, "b": 2, "reason": "因果", "kind": "cause"},
        {"a": 2, "b": 1, "reason": "反向重复", "kind": "cause"},
        {"a": 1, "b": 1, "reason": "自己", "kind": "cause"},
        {"a": 1, "b": 9, "reason": "不存在", "kind": "cause"},
        {"a": 2, "b": 3, "reason": "", "kind": "cause"},
        {"a": 2, "b": 3, "reason": "市场传导", "kind": "瞎写"},
    ]
    out = stories.filter_links(links, {1, 2, 3})
    assert len(out) == 2
    assert out[1]["kind"] == "same_thread"
    assert out[1]["reason"] == "市场传导"


def test_data_summary_handles_null_layers():
    layers = {
        "quakes": [{"mag": 5.1, "place": "X", "place_zh": "某地"}],
        "disasters": None,
        "chokepoints": [{"name_zh": "霍尔木兹海峡", "week": 10, "base": 8}],
        "yields": None,
        "fx": None,
    }
    summary = stories.data_summary(layers)
    assert summary["quakes"] == ["M5.1 某地"]
    assert "霍尔木兹海峡" in summary["chokepoints"][0]
    assert "yields" not in summary and "fx" not in summary


def test_fit_headline_cuts_at_punctuation():
    long = (
        "今天，黄仁勋回英伟达当CEO，AI芯片股先跌后涨；美国封锁伊朗，德黑兰放话反击，气田遇袭推高油价；"
        "俄乌在利比亚海域交手，基辅州遇袭至少15人死亡，北约召开紧急会议讨论下一步。"
    )
    assert len(long) > 70
    out = stories.fit_headline(long)
    assert len(out) <= 70
    assert out.endswith("推高油价")


def test_fit_headline_keeps_short_text():
    assert stories.fit_headline("今天世界比较平静。") == "今天世界比较平静。"


class FakeClient:
    def __init__(self, text: str):
        self.text = text

    def chat_json(self, *args, **kwargs):
        return {"headline": self.text}


def test_ensure_headline_fits_rewrite():
    long = (
        "今天，黄仁勋回英伟达当CEO，AI芯片股先跌后涨；美国封锁伊朗，德黑兰放话反击，气田遇袭推高油价；"
        "俄乌在利比亚海域交手，基辅州遇袭至少15人死亡，北约召开紧急会议讨论下一步。"
    )
    out = stories.ensure_headline(FakeClient(long), "太短", [{"title": "测试", "imp": 5}])
    assert len(out) <= 70
    assert out.endswith("推高油价")
