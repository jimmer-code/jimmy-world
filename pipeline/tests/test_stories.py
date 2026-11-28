from __future__ import annotations

import json
import os
import time
from pathlib import Path

from jworld import edition, stories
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


# ---------------------------------------------------------------- C 步事件级卡片缓存

class CardLLM:
    """模拟 LLM：按 user 里的「事件 N」行回卡，记录调用次数。"""

    def __init__(self):
        self.calls: list[str] = []
        self.concurrency = 2
        self.use_cache = True
        self.model = "test-model"

    def chat_json(self, system, user, tag=""):
        self.calls.append(tag)
        ids = [
            int(line.split("事件 ", 1)[1].split()[0].split("（", 1)[0])
            for line in user.splitlines()
            if line.startswith("事件 ")
        ]
        return {
            "cards": [
                {
                    "id": sid,
                    "title": f"伊朗事件{sid}",
                    "brief": "伊朗发生了一件大事。",
                    "why": "影响油价。",
                    # 完整深度卡（空壳深度卡不进缓存、会触发定向补写）
                    "market_reaction": "布伦特原油盘中走高。",
                    "watch_next": "下周维也纳核谈判复会。",
                    "cat": "politics",
                    "place": "德黑兰，伊朗",
                    "country": "伊朗",
                    "iso3": "IRN",
                    "lat": 35.7,
                    "lng": 51.4,
                }
                for sid in ids
            ]
        }


def _step_c_args(n_items: int = 3):
    items = [
        {"source": f"S{i}", "title": f"标题{i}", "url": f"https://x/{i}", "summary": "s"}
        for i in range(n_items)
    ]
    cands = [{"e": "伊朗发生大事", "ids": list(range(n_items)), "imp": 8, "where": "德黑兰，伊朗"}]
    groups = [{"cands": [0], "imp": 8}]
    return items, cands, groups


def _age_cache(path: Path, hours: float) -> None:
    old = time.time() - hours * 3600
    for file in path.glob("*.json"):
        os.utime(file, (old, old))


def test_step_c_card_cache_reuses_same_event(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(stories.config, "CARD_CACHE_DIR", tmp_path / "cards")
    items, cands, groups = _step_c_args(3)
    client = CardLLM()
    out1 = stories.step_c(client, GEO, cands, items, groups)
    assert len(out1) == 1 and len(client.calls) == 1

    out2 = stories.step_c(client, GEO, cands, items, groups)  # 同事件二次调用
    assert len(out2) == 1
    assert len(client.calls) == 1  # 0 次新 LLM 调用
    assert out2[0]["n"] == 3 and out2[0]["sources"]  # n/sources/scores 仍绑最新


def test_step_c_card_cache_bucket_jump_misses(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(stories.config, "CARD_CACHE_DIR", tmp_path / "cards")
    client = CardLLM()
    items, cands, groups = _step_c_args(3)  # n=3 → 桶 2-3
    stories.step_c(client, GEO, cands, items, groups)
    assert len(client.calls) == 1

    items5, cands5, groups5 = _step_c_args(5)  # n=5 → 桶 4-7，量级跃升
    out = stories.step_c(client, GEO, cands5, items5, groups5)
    assert out[0]["n"] == 5
    assert len(client.calls) == 2  # 桶变了 → miss 重跑


def test_step_c_card_cache_expired_misses(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(stories.config, "CARD_CACHE_DIR", tmp_path / "cards")
    items, cands, groups = _step_c_args(3)
    client = CardLLM()
    stories.step_c(client, GEO, cands, items, groups, deep_ids=set())  # brief 档
    _age_cache(tmp_path / "cards", 19)  # brief TTL=18h → 过期
    stories.step_c(client, GEO, cands, items, groups, deep_ids=set())
    assert len(client.calls) == 2


def test_step_c_deep_card_ttl_shorter(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(stories.config, "CARD_CACHE_DIR", tmp_path / "cards")
    items, cands, groups = _step_c_args(3)
    client = CardLLM()
    stories.step_c(client, GEO, cands, items, groups, deep_ids={0})
    _age_cache(tmp_path / "cards", 7)  # deep TTL=6h → 过期；brief 18h 则还没过
    stories.step_c(client, GEO, cands, items, groups, deep_ids={0})
    assert len(client.calls) == 2

    client2 = CardLLM()
    items, cands, groups = _step_c_args(3)
    stories.step_c(client2, GEO, cands, items, groups, deep_ids=set())  # brief
    _age_cache(tmp_path / "cards", 7)
    stories.step_c(client2, GEO, cands, items, groups, deep_ids=set())
    assert len(client2.calls) == 1  # brief 7h 未过 18h TTL，仍命中


def test_step_c_no_disk_cache_without_use_cache_attr(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(stories.config, "CARD_CACHE_DIR", tmp_path / "cards")
    items, cands, groups = _step_c_args(3)
    client = CardLLM()
    del client.use_cache  # 未设 use_cache 的 mock client 不启用磁盘缓存
    stories.step_c(client, GEO, cands, items, groups)
    stories.step_c(client, GEO, cands, items, groups)
    assert len(client.calls) == 2  # 每次都重新调
    assert not (tmp_path / "cards").exists()


# ---------------------------------------------------------------- 时间线 / published_at / severity
from datetime import datetime, timezone  # noqa: E402


def test_item_time_label_beijing_and_stale():
    fresh = {"time": "2026-11-24T10:30:00Z", "hours_ago": 2.0}
    assert stories._item_time_label(fresh) == "[北京时间11-24 18:30]"
    old = {"time": "2026-11-23T01:00:00Z", "hours_ago": 36.0}
    assert stories._item_time_label(old) == "[旧闻·北京时间11-23 09:00]"
    assert stories._item_time_label({"time": None}) == "[时间未知]"


def test_item_marker_flags_stale_and_unknown():
    assert stories._item_marker({"hours_ago": 3.5}) == "[4h前] "
    assert stories._item_marker({"hours_ago": 30.0}) == "[旧闻] "
    assert stories._item_marker({"time": None}) == "[时间未知] "
    assert stories._item_marker({"hours_ago": 1.0, "is_opinion": True}) == "[1h前] [评论] "


def test_published_at_picks_latest_real_time():
    items = [
        {"time": "2026-11-24T03:12:00Z"},
        {"time": "2026-11-24T06:12:00+00:00"},
        {"time": None},
        {},
    ]
    assert stories._published_at([0, 1, 2, 3], items) == "2026-11-24T06:12:00Z"
    assert stories._published_at([2, 3], items) is None


def test_story_publication_times_keep_sources_and_drop_future_times():
    items = [
        {"title": "旧稿", "source": "A", "url": "https://x/old", "zh": False,
         "time": "2026-11-24T05:00:00+00:00"},
        {"title": "新稿", "source": "B", "url": "https://x/new", "zh": False,
         "time": "2026-11-24T09:00:00Z"},
        {"title": "未来脏稿", "source": "C", "url": "https://x/future", "zh": False,
         "time": "2026-11-24T10:11:00Z"},
        {"title": "无时间稿", "source": "D", "url": "https://x/none", "zh": False},
    ]
    generated = "2026-11-24T10:00:00Z"
    assert stories._first_published_at(range(4), items, generated) == "2026-11-24T05:00:00Z"
    assert stories._published_at(range(4), items, generated) == "2026-11-24T09:00:00Z"
    by_url = {source["url"]: source for source in stories._sources(range(4), items, generated=generated)}
    assert by_url["https://x/future"]["published_at"] is None
    assert by_url["https://x/none"]["published_at"] is None
    assert by_url["https://x/new"]["published_at"] == "2026-11-24T09:00:00Z"


def test_dedupe_merge_publication_bounds_use_min_and_max():
    a = _story(0, "事件A", 9)
    a.update({
        "first_published_at": "2026-11-24T05:00:00Z",
        "published_at": "2026-11-24T07:00:00Z",
    })
    b = _story(1, "事件B", 8)
    b.update({
        "first_published_at": "2026-11-24T04:00:00Z",
        "published_at": "2026-11-24T09:00:00+00:00",
    })
    merged = stories.merge_story(a, b)
    assert merged["first_published_at"] == "2026-11-24T04:00:00Z"
    assert merged["published_at"] == "2026-11-24T09:00:00Z"


def test_story_status_uses_previous_generated_when_times_exist():
    previous = {
        "generated": "2026-11-24T10:00:00Z",
        "stories": [
            {"id": 1, "title": "旧一", "brief": "旧简介", "n": 1},
            {"id": 2, "title": "旧二", "brief": "旧简介", "n": 1},
            {"id": 3, "title": "旧三", "brief": "旧简介", "n": 1},
        ],
    }
    current = [
        {"id": 0, "title": "新事件", "brief": "新简介", "published_at": "2026-11-24T11:00:00Z"},
        {"id": 1, "title": "同一事件", "brief": "新报道", "published_at": "2026-11-24T11:00:00Z"},
        {"id": 2, "title": "同一事件", "brief": "旧报道", "published_at": "2026-11-24T09:00:00Z"},
        {"id": 3, "title": "全新标题", "brief": "全新正文", "n": 2},
    ]
    edition.apply_story_status(current, previous, {1: 1, 2: 2, 3: 3})
    assert [row["status"] for row in current] == ["new", "developing", "ongoing", "developing"]


def test_sources_keep_original_english_title():
    items = [
        {"title": "中文标题", "title_en": "Original English Title", "source": "彭博（中文）",
         "url": "https://x/1", "zh": True},
        {"title": "BBC headline", "source": "BBC", "url": "https://x/2", "zh": False},
    ]
    out = stories._sources([0, 1], items)
    by_url = {s["url"]: s for s in out}
    assert by_url["https://x/1"]["title"] == "Original English Title"  # 契约：原标题保留原文
    assert by_url["https://x/1"]["name"] == "彭博"
    assert by_url["https://x/2"]["title"] == "BBC headline"


def test_apply_severity_mundane_high_imp_not_urgent():
    rows = [
        {"id": 0, "cat": "economy", "imp": 8, "title": "某市郊快速路开工修建", "brief": ""},
        {"id": 1, "cat": "economy", "imp": 9, "title": "新款混动车续航突破一千公里", "brief": ""},
        {"id": 2, "cat": "politics", "imp": 8, "title": "最高法院公布反垄断判例", "brief": ""},
        {"id": 3, "cat": "science", "imp": 8, "title": "新药获批治疗罕见病", "brief": ""},
        {"id": 4, "cat": "conflict", "imp": 9, "title": "边境城市遭大规模导弹袭击", "brief": "",
         "scores": {"importance": 95}},
    ]
    stories.apply_severity(rows)
    assert all(s["severity"] == "major" for s in rows[:4])
    assert rows[4]["severity"] == "urgent"


def test_translate_calendar_translates_fed_speaker_and_topic():
    speaker = "Vice Chair for Supervision Michelle W. Bowman"
    topic = "Modernizing Banking Supervision: A Shared Agenda for the Americas (via pre-recorded video)"
    seen = {}

    class CalLLM:
        def chat_json(self, system, user, tag=""):
            seen["system"], seen["user"] = system, json.loads(user)
            return {"translations": {
                speaker: "鲍曼（美联储负责监管的副主席）",
                topic: "推进银行监管现代化：美洲共同议程（视频讲话）",
                "Core PCE Price Index m/m": "核心PCE物价指数月率",
            }}

    cal = {
        "economic": [{"title": "Core PCE Price Index m/m", "country": "US"}],
        "fed_speakers": [{"speaker": speaker, "topic": topic, "title_en": topic}],
    }
    out = stories.translate_calendar(CalLLM(), cal)
    fed = out["fed_speakers"][0]
    assert speaker in seen["user"] and topic in seen["user"]
    assert f"v{stories._CALENDAR_ZH_VERSION}" in seen["system"]
    assert fed["speaker"] == "鲍曼（美联储负责监管的副主席）" and fed["speaker_en"] == speaker
    assert fed["topic"].startswith("推进银行监管") and fed["topic_en"] == topic
    assert out["economic"][0]["title"] == "核心PCE物价指数月率"
    assert out["economic"][0]["title_en"] == "Core PCE Price Index m/m"
    # 已是中文的字段不再送翻，也不会被覆盖
    again = stories.translate_calendar(None, out)
    assert again["fed_speakers"][0]["speaker"] == fed["speaker"]


def test_translate_calendar_keeps_speaker_name_when_llm_unavailable():
    cal = {"fed_speakers": [{"speaker": "Governor Christopher J. Waller", "topic": "Economic Outlook speech"}]}
    out = stories.translate_calendar(None, cal)
    assert out["fed_speakers"][0]["speaker"] == "Governor Christopher J. Waller"
    assert out["fed_speakers"][0]["topic"] == "讲话"
