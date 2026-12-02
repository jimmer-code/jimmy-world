"""双视角评分、Top-10 前缀不变量、双分衰减与新增契约字段的聚焦测试。"""

from __future__ import annotations

import copy

from jworld import validate
from jworld import jev as jev_mod
from jworld.jev import JevClient
from jworld.stories import apply_staleness_decay, pick_top
from jworld.stories.context import StoryMetaStore
from jworld.validation import gate

from testdata import make_edition


def test_world_importance_no_china_boost_and_keeps_consensus_headroom():
    dims = {"impact": 5.0, "materiality": 5.0, "durability": 5.0, "market_impact": 5.0}
    plain = jev_mod.world_importance(dims, sources_unique=2, intl_sources=1)
    assert plain == jev_mod.world_importance({**dims, "china_investor_impact": 5.0}, sources_unique=2, intl_sources=1)
    assert plain <= 84.0
    consensus = jev_mod.world_importance(dims, sources_unique=8, intl_sources=5)
    assert consensus > plain  # 高覆盖国际共识使用预留的 16 分头部空间，不在 84 处饱和


def test_world_importance_international_consensus_beats_ceremonial_bloc_copy():
    consensus = jev_mod.world_importance(
        {"impact": 4.2, "materiality": 3.0, "durability": 4.0, "market_impact": 3.4},
        sources_unique=8, intl_sources=5,
    )
    ceremonial = jev_mod.world_importance(
        {"impact": 4.6, "materiality": 1.6, "durability": 2.4, "market_impact": 1.8},
        sources_unique=3, intl_sources=0, single_bloc=True,
    )
    assert consensus > ceremonial
    high_cover = jev_mod.world_importance(
        {"impact": 4.0, "materiality": 1.6, "durability": 3.0, "market_impact": 2.0}, sources_unique=4, intl_sources=2
    )
    low_cover = jev_mod.world_importance(
        {"impact": 4.0, "materiality": 1.6, "durability": 3.0, "market_impact": 2.0}, sources_unique=3, intl_sources=2
    )
    assert high_cover > low_cover  # sources>=4 的 materiality floor 更宽，且覆盖加分未被门控抵消


def test_china_importance_is_anchored_on_china_investor_impact():
    base = {"impact": 5.0, "materiality": 3.0, "durability": 3.0, "market_impact": 2.0}
    anchored = jev_mod.china_importance({**base, "china_investor_impact": 5.0})
    weak = jev_mod.china_importance({**base, "china_investor_impact": 1.0})
    market_only = jev_mod.china_importance({**base, "market_impact": 5.0, "china_investor_impact": 1.0})
    assert anchored > weak
    assert market_only < anchored  # 世界 market_impact 不能替代中国投资者轴心


def _cluster():
    return [{"ids": [0], "rep_idx": 0, "sources_n": 2, "min_hours_ago": 1, "has_zh": False, "is_china_hint": False}]


def _items():
    return [{"title": "Fed cuts rates", "summary": "US stocks rally", "source": "Reuters"}]


def test_score_clusters_single_call_returns_china_investor_dim(monkeypatch):
    client = JevClient(api_key="test")
    seen = {}

    def fake_decide(prompt, questions, tag):
        seen.update(questions)
        return {"is_real_news": True, "china_relevance": False,
                "impact": 4, "materiality": 3, "durability": 4, "market_impact": 2, "china_investor_impact": 5}

    monkeypatch.setattr(client, "decide", fake_decide)
    out = client.score_clusters(_cluster(), _items())
    assert out[0]["china_investor_impact"] == 5.0
    assert "china_investor_impact" in seen
    assert sum(isinstance(v, dict) and v.get("type") == "score" for v in seen.values()) == 5  # Option A：同一次 decide 五维


def test_score_clusters_legacy_responses_fall_back_without_confusing_shapes(monkeypatch):
    client = JevClient(api_key="test")
    monkeypatch.setattr(client, "decide", lambda *args: {
        "impact": 3, "materiality": 2, "durability": 3, "market_impact": 1, "is_real_news": True,
    })
    out = client.score_clusters(_cluster(), _items())
    assert out[0]["china_investor_impact"] == 2.0

    monkeypatch.setattr(client, "decide", lambda *args: {"importance": "high"})
    out = client.score_clusters(_cluster(), _items())
    assert all(dim in out[0] for dim in ("impact", "materiality", "durability", "market_impact"))
    assert out[0]["china_investor_impact"] == out[0]["market_impact"]


def _story(sid, world, china=None, thread=None, iso3="USA"):
    return {"id": sid, "scores": {"importance": world, "importance_china": china if china is not None else world, "heat": 10},
            "sources_unique": 2, "n": 2, "thread": thread, "iso3": iso3}


def test_pick_top_ten_prefix_invariant_and_world_has_no_domestic_floor():
    stories = [_story(i, 100 - i, 100 - i, thread=f"t{i}") for i in range(8)]
    stories.append(_story(99, 70, 90, thread="cn", iso3="CHN"))
    store = StoryMetaStore()
    assert pick_top(stories, n=10, store=store, perspective="world")[:5] == pick_top(stories, n=5, store=store, perspective="world")
    assert 99 not in pick_top(stories, n=5, store=store, perspective="world")
    assert 99 in pick_top(stories, n=5, store=store, perspective="china")


def test_dual_importance_decay_is_idempotent():
    story = {"id": 0, "scores": {"importance": 80.0, "importance_china": 70.0},
             "first_seen": "2026-01-01T00:00:00Z", "published_at": "2026-01-01T00:00:00Z", "n": 2, "sources_unique": 2}
    store = StoryMetaStore()
    generated = "2026-01-03T00:00:00Z"
    apply_staleness_decay([story], generated, store=store)
    first = copy.deepcopy(story["scores"])
    assert first["importance"] == 48.0 and first["importance_china"] == 42.0
    apply_staleness_decay([story], generated, store=store)
    assert story["scores"]["importance"] == first["importance"]
    assert story["scores"]["importance_china"] == first["importance_china"]


def test_schema_validates_dual_lists_scores_and_china_headline():
    doc = make_edition()
    ids = [s["id"] for s in doc["stories"][:10]]
    doc["top_world"] = [*doc["top"], *[x for x in ids if x not in doc["top"]][:5]]
    doc["top_china"] = list(reversed(doc["top_world"]))
    doc["headline_china"] = "中国视角下市场关注政策与资金流向变化，投资者继续评估外部风险传导"
    doc["stories"][0]["scores"] = {"importance": 84.0, "importance_china": 72.0, "china_investor": 3.5}
    assert validate.validate_edition(doc) == []

    bad = copy.deepcopy(doc)
    bad["top_world"][1] = bad["top_world"][0]
    assert any("top_world" in e for e in validate.validate_edition(bad))
    bad = copy.deepcopy(doc)
    bad["top_world"] = list(reversed(doc["top_world"]))
    assert any("前 5" in e for e in validate.validate_edition(bad))
    bad = copy.deepcopy(doc)
    bad["stories"][0]["scores"]["china_investor"] = 6.0
    assert any("china_investor" in e for e in validate.validate_edition(bad))


def test_fact_gate_processes_headline_china_with_grounding():
    doc = {
        "headline": "外围市场波动加剧。",
        "headline_china": "纳指上涨3.45%。外围市场波动加剧。",
        "stories": [{"id": 0, "title": "纳指波动", "brief": "纳指（北京时间11月25日05:00收盘）下跌2.02%。",
                     "why": "", "market_reaction": "", "watch_next": ""}],
        "threads": [], "data": {}, "stats": {},
    }
    report = validate.apply_fact_gate(doc)
    assert report["drops"] >= 1
    assert "3.45" not in doc["headline_china"]
    assert doc["headline_china"] == "外围市场波动加剧。"
    assert isinstance(gate._build_grounding_corpus(doc), str)


def test_fact_gate_drops_empty_headline_china_and_remains_schema_valid():
    doc = make_edition()
    doc["headline_china"] = "纳指大涨9.87%。"
    report = validate.apply_fact_gate(doc)
    assert report["drops"] >= 1
    assert "headline_china" not in doc
    assert validate.validate_edition(doc) == []


def test_schema_validates_top_lists_independently_and_handles_unhashable_items():
    doc = make_edition()
    doc["top"] = [0, 1]  # 无效 top 也不应跳过 top_world / top_china 校验
    doc["top_world"] = [[1]]  # 不可哈希元素不应触发 TypeError
    doc["top_china"] = [0, 0]
    errs = validate.validate_edition(doc)
    assert any("top_world" in e for e in errs)
    assert any("top_china" in e for e in errs)


def test_feeds_reuters_entries_share_single_media_key():
    import json
    from pathlib import Path
    from jworld.stories.rank import _media_key

    feeds = json.loads((Path(__file__).resolve().parents[1] / "feeds.json").read_text(encoding="utf-8"))["feeds"]
    reuters_keys = {_media_key(f["name"]) for f in feeds if "reuters" in f["name"].lower()}
    assert reuters_keys == {"reuters"}


def test_china_top5_deep_fields_are_not_stripped_before_fill(monkeypatch):
    from jworld import stories as stories_mod

    monkeypatch.setattr(stories_mod.config, "DEEP_STORIES", 5)
    cands = []
    items = []
    for i in range(8):
        items.append({"title": f"Story {i}", "summary": f"Summary {i}", "source": "Reuters", "url": f"https://ex/{i}",
                      "published_at": "2026-12-01T00:00:00Z"})
        items.append({"title": f"Story {i} b", "summary": f"Summary {i} b", "source": "AP News", "url": f"https://ex/{i}b",
                      "published_at": "2026-12-01T00:00:00Z"})
        world = 90.0 - i if i < 6 else 65.0
        china = 95.0 if i == 7 else 60.0 - i
        cands.append({
            "ids": [2 * i, 2 * i + 1], "rep_idx": 2 * i, "imp": 8, "sources_unique": 2,
            "is_china": i == 7, "region": "asia" if i == 7 else "europe",
            "rank_score": world, "rank_score_china": china,
            "scores": {"importance": world, "importance_china": china, "china_investor": 5.0 if i == 7 else 2.0,
                       "impact": 4.0, "materiality": 3.5, "durability": 3.5, "market": 3.0},
            "cluster": {"ids": [2 * i, 2 * i + 1], "rep_idx": 2 * i, "sources_n": 2, "min_hours_ago": 1, "has_zh": i == 7},
            "superseded": False,
        })
    from types import SimpleNamespace
    groups = [{"cands": [i], "imp": 8} for i in range(len(cands))]
    monkeypatch.setattr(stories_mod, "JevClient", lambda: SimpleNamespace(calls=0))
    monkeypatch.setattr(
        stories_mod,
        "cluster_and_rank",
        lambda *a, **k: {"cands": cands, "groups": groups, "deep_ids": {0, 1, 2, 3, 4, 7}, "seconds": 0.0, "clusters": 8},
    )
    monkeypatch.setattr(stories_mod, "_enrich_deep_items", lambda *a, **k: None)

    def fake_step_c(client, geo, cands_in, items_in, groups_in, *, layers, deep_ids, store, generated):
        out = []
        for idx, c in enumerate(cands_in):
            is_deep = idx in deep_ids
            out.append({
                "id": idx, "title": f"事件{idx}", "cat": "economy", "region": c["region"],
                "iso3": "CHN" if idx == 7 else "USA", "country": "中国" if idx == 7 else "美国",
                "place": "北京" if idx == 7 else "纽约", "lat": 39.9, "lng": 116.4,
                "imp": 8, "tier": "deep" if is_deep else "brief", "is_china": idx == 7,
                "brief": f"事件{idx}简述，内容足够长用于测试。", "why": "",
                "market_reaction": f"原有深卡市场反应{idx}" if is_deep else "",
                "watch_next": f"原有深卡后续观察{idx}" if is_deep else "",
                "sources": [{"name": "Reuters", "title": "a", "url": "https://a", "zh": False},
                            {"name": "AP News", "title": "b", "url": "https://b", "zh": False}],
                "n": 2, "sources_unique": 2, "scores": dict(c["scores"]),
            })
        return out

    fill_called = []
    monkeypatch.setattr(stories_mod, "step_c", fake_step_c)
    monkeypatch.setattr(stories_mod, "dedupe_stories", lambda s, *a, **k: s)
    monkeypatch.setattr(stories_mod, "step_d", lambda *a, **k: {"links": [], "threads": [], "prev": [], "headline": "世界头条", "headline_china": "中国视角头条"})
    monkeypatch.setattr(stories_mod, "build_data_notes", lambda *a, **k: {})
    monkeypatch.setattr(stories_mod, "fill_deep_fields", lambda client, batch, *a, **k: (fill_called.append(batch), {})[1])
    monkeypatch.setattr(stories_mod, "name_thread_causes", lambda *a, **k: None)
    monkeypatch.setattr(stories_mod, "ensure_headline", lambda client, text, *a, **k: text or "兜底标题")

    res = stories_mod.build(None, None, items, {}, prev=None, edition="2026-12-01-09", generated="2026-12-01T01:00:00Z")
    cn_story = next(s for s in res["stories"] if s["iso3"] == "CHN")
    assert cn_story["id"] in res["top_china"][:5]
    assert cn_story["tier"] == "deep"
    assert cn_story["market_reaction"] == "原有深卡市场反应7"
    assert fill_called == []

