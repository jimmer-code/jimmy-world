"""打分/排序/去重新机制：4 维评分、实质门控、成对校准、heat、语义去重、id 一致性。"""
from __future__ import annotations

from pathlib import Path

from jworld import stories, validate
from jworld import jev as jev_mod
from jworld.geo import Geo
from jworld.jev import JevClient

from testdata import make_edition


# ---------------------------------------------------------------- 4 维评分 + 实质性门控

def test_materiality_gate_bounds():
    assert jev_mod.materiality_gate(5.0) == 1.0
    assert jev_mod.materiality_gate(2.6) == 1.0
    assert jev_mod.materiality_gate(1.8) == 0.72
    assert jev_mod.materiality_gate(1.0) == 0.72
    mid = jev_mod.materiality_gate(2.2)
    assert 0.72 < mid < 1.0


def test_verbal_response_loses_to_landed_sanctions():
    """口头回应媒体报道（materiality 低）必须输给已落地实质制裁。"""
    verbal = jev_mod.weighted_importance(
        {"impact": 3.8, "materiality": 1.6, "durability": 3.0, "market_impact": 1.5}
    )
    landed = jev_mod.weighted_importance(
        {"impact": 4.1, "materiality": 3.5, "durability": 3.9, "market_impact": 3.6}
    )
    assert verbal < landed
    # 门控力度：口头事件被压到实质事件的 7.2 折以下，进不了前五
    assert verbal / landed <= 0.73
    assert verbal <= 55 and landed >= 80


def test_weighted_importance_weights_and_range():
    low = jev_mod.weighted_importance(
        {"impact": 1.0, "materiality": 1.0, "durability": 1.0, "market_impact": 1.0}
    )
    high = jev_mod.weighted_importance(
        {"impact": 5.0, "materiality": 5.0, "durability": 5.0, "market_impact": 5.0}
    )
    assert low < 30 and high > 90
    d1 = jev_mod.weighted_importance(
        {"impact": 5.0, "materiality": 3.0, "durability": 3.0, "market_impact": 3.0}
    )
    d2 = jev_mod.weighted_importance(
        {"impact": 3.0, "materiality": 3.0, "durability": 5.0, "market_impact": 3.0}
    )
    assert d1 > d2  # 核心影响轴权重 0.45 > durability 0.30
    no_mkt = jev_mod.weighted_importance(
        {"impact": 4.0, "materiality": 3.2, "durability": 3.6, "market_impact": 1.0}
    )
    with_mkt = jev_mod.weighted_importance(
        {"impact": 4.0, "materiality": 3.2, "durability": 3.6, "market_impact": 4.0}
    )
    assert no_mkt >= 75 and with_mkt > no_mkt  # 市场分低不倒扣，双高仍有小幅奖励


# ---------------------------------------------------------------- 真实版次回归（2026-11-24-pm 校准）

def test_cop31_low_market_not_penalized():
    """COP31 谈崩：impact/durability 高、market=1.3 不被市场轴拖垮。"""
    cop = jev_mod.weighted_importance(
        {"impact": 4.0, "materiality": 3.2, "durability": 3.6, "market_impact": 1.3}
    )
    flash = jev_mod.weighted_importance(  # 普通单媒体行情快讯
        {"impact": 2.4, "materiality": 3.0, "durability": 2.2, "market_impact": 3.2}
    )
    assert cop >= 75 and cop > flash + 15


def test_china_major_event_beats_single_source_cap():
    """涉华特大政治事件（陈吉宁级）：涉华加成后显著高于单源封顶 56。"""
    score = jev_mod.weighted_importance(
        {"impact": 3.1, "materiality": 3.9, "durability": 4.1, "market_impact": 1.9},
        china_relevance=0.95,
    )
    assert score >= 75 and score > 56.0 + 15


def test_verbal_response_gated_below_50():
    """北约式口头回应：materiality=1.6 经门控后 <50，远低于落地大事。"""
    score = jev_mod.weighted_importance(
        {"impact": 3.8, "materiality": 1.6, "durability": 3.0, "market_impact": 1.5}
    )
    assert score < 50


def test_top_event_reaches_urgent_threshold():
    """头号大事（黄仁勋复职级）>=82，能触发前端「紧急」档位。"""
    score = jev_mod.weighted_importance(
        {"impact": 4.0, "materiality": 4.0, "durability": 3.5, "market_impact": 4.2}
    )
    assert score >= 82


def test_china_bonus_requires_materiality_and_relevance():
    """涉华加成只给实质涉华事件：materiality<3 或 china_relevance<0.7 都不加。"""
    dims = {"impact": 3.2, "materiality": 2.4, "durability": 3.0, "market_impact": 1.5}
    assert jev_mod.weighted_importance(dims, china_relevance=0.95) == jev_mod.weighted_importance(dims)
    landed = {"impact": 3.2, "materiality": 3.4, "durability": 3.0, "market_impact": 1.5}
    plain = jev_mod.weighted_importance(landed)
    boosted = jev_mod.weighted_importance(landed, china_relevance=1.0)
    assert 3.9 <= boosted - plain <= 4.1  # 满加成 +4
    mild = jev_mod.weighted_importance(landed, china_relevance=0.5)
    assert mild == plain


def test_is_multi_source_strict_unique_media():
    """同媒体连发（sources_unique=1, n=3）算单源；旧数据缺字段退回 n。"""
    assert not stories._is_multi_source({"sources_unique": 1, "n": 3})
    assert stories._is_multi_source({"sources_unique": 2, "n": 3})
    assert stories._is_multi_source({"n": 2})          # 旧数据无 sources_unique
    assert not stories._is_multi_source({"n": 1})


def test_pick_top_same_media_burst_no_multi_seat():
    """Bloomberg 单媒体连发 3 条（u=1,n=3）不得挤占多源事件的 Top 席位。"""
    def row(sid, importance, n, unique):
        return {
            "id": sid, "title": f"e{sid}", "imp": int(round(importance / 10)),
            "n": n, "sources_unique": unique, "thread": None,
            "scores": {"importance": importance, "heat": 50},
        }

    rows = [row(0, 92, 3, 1)]                                   # 同媒体连发高分
    rows += [row(i, 90 - i, 2, 2) for i in range(1, 7)]          # 6 件多源
    top = stories.pick_top(rows, n=5)
    assert top == [1, 2, 3, 4, 5]
    assert 0 not in top


def test_score5_parse():
    assert JevClient._score5({"type": "score", "score": 3.4}) == 4.4
    assert JevClient._score5({"score": 0}) == 1.0
    assert JevClient._score5({"score": 4}) == 5.0
    assert JevClient._score5("critical") == 5.0
    assert JevClient._score5(None) is None
    assert JevClient._score5("garbage") is None


def test_imp_from_importance_monotonic():
    assert stories.imp_from_importance(0) == 1
    assert stories.imp_from_importance(100) == 10
    assert stories.imp_from_importance(50) == 5
    xs = [i * 0.7 for i in range(145)]
    assert all(
        stories.imp_from_importance(a) <= stories.imp_from_importance(b)
        for a, b in zip(xs, xs[1:])
    )  # 严格单调不倒挂


# ---------------------------------------------------------------- 成对校准

def test_compare_pair_bidirectional_positions_used():
    client = JevClient(api_key="fake")
    calls = []

    def fake(text_a, text_b):
        calls.append((text_a, text_b))
        return 0.9 if text_a == "A" else 0.2

    client.compare_pair = fake
    p = client._compare_pair_debiased("A", "B")
    # A→B: A wins 0.9；B→A: B wins 0.2 → A 去偏胜率 (0.9 + 0.8)/2 = 0.85
    assert abs(p - 0.85) < 1e-9
    assert calls == [("A", "B"), ("B", "A")]  # 每对都交换位置测两次


def test_calibrate_top_pairs_bounded_and_position_debiased():
    cands = [{"text": f"大事{i}"} for i in range(10)]
    client = JevClient(api_key="fake")
    seen = []

    def biased(a, b):
        # 位置偏差型裁判：永远偏袒 A 位的内容
        seen.append((a, b))
        return 0.9 if a.endswith("0") else (0.8 if "大事" in a else 0.5)

    client.compare_pair = biased
    offsets = client.calibrate_top_pairs(cands)
    assert len(offsets) == len(cands)
    assert all(-12.0 <= o <= 12.0 for o in offsets)
    # 每对都被交换位置测了两次
    pair_set = {frozenset(pair) for pair in seen}
    assert len(seen) == 2 * len(pair_set)


def test_calibrate_top_pairs_no_key_returns_zeros():
    client = JevClient(api_key="")
    offsets = client.calibrate_top_pairs([{"text": "a"}, {"text": "b"}])
    assert offsets == [0.0, 0.0]


def test_calibrate_position_aware_mock_offsets(tmp_path: Path):
    client = JevClient(api_key="k", cache_dir=tmp_path)

    def fake_decide(state, questions, tag=""):
        # 永远判「x 这件事」更重要（内容感知，不偏位置）
        return {"a_more_important": {"noul": 0.95 if "Event A: x" in state else 0.05}}

    client.decide = fake_decide
    first = client.calibrate_top_pairs([{"text": "x"}, {"text": "y"}])
    assert first[0] > 0 and first[1] < 0
    # 同一对交换位置的两次 decide 都会走缓存/调用，偏移有界
    assert -12.0 <= first[1] <= 12.0


# ---------------------------------------------------------------- heat 与 hot 榜

def test_compute_heat_status_decay():
    fresh = stories.compute_heat(8, 20, "new", 0.5)
    stale_new = stories.compute_heat(8, 20, "new", 24)
    stale_ongoing = stories.compute_heat(8, 20, "ongoing", 24)
    assert fresh > stale_new > stale_ongoing  # ongoing 半衰期最短掉得最快
    developing = stories.compute_heat(8, 20, "developing", 24)
    assert developing > stale_ongoing  # developing 半衰期最长
    one_media = stories.compute_heat(1, 30, "new", 1)   # 单媒体刷屏上不去
    many_media = stories.compute_heat(8, 8, "new", 1)
    assert many_media > one_media


def test_pick_hot_orders_by_heat_thread_cap2():
    def row(sid, heat, n=3, thread=None):
        return {
            "id": sid, "title": f"h{sid}", "n": n, "sources_unique": n,
            "thread": thread, "imp": 5,
            "scores": {"importance": 50, "heat": heat},
        }
    rows = [
        row(0, 90, thread="t"), row(1, 85, thread="t"), row(2, 80, thread="t"),  # 同线最多 2 席
        row(3, 75), row(4, 70), row(5, 60, n=1, thread=None),
    ]
    rows[5]["sources_unique"] = 1
    hot = stories.pick_hot(rows, n=4)
    assert hot == [0, 1, 3, 4]  # id=2 同线第 3 件被挤出，单源候补也没轮到


# ---------------------------------------------------------------- 语义去重

class FakeMergeJev:
    def __init__(self, prob):
        self.prob = prob
        self.jobs = []

    def available(self):
        return True

    def adjudicate_merges(self, pairs):
        self.jobs.extend(pairs)
        return {(a, b): self.prob for a, b, _, _ in pairs}


def _card(sid, title, iso3="USA", cat="tech", imp=7, n=2):
    return {
        "id": sid, "title": title, "brief": f"{title}简介", "cat": cat, "iso3": iso3,
        "imp": imp, "n": n, "sources_unique": 2,
        "sources": [{"name": f"S{sid}", "title": "t", "url": f"https://x/{sid}", "zh": False}],
        "scores": {"importance": imp * 10.0},
    }


def test_dedupe_semantic_merge_same_event_low_jaccard():
    rows = [
        _card(0, "黄仁勋重返英伟达担任CEO", n=3, imp=9),
        _card(1, "英伟达宣布黄仁勋复职", n=2, imp=8),   # 同 iso3+cat，字面 Jaccard 不高
        _card(2, "日本央行维持利率不变", iso3="JPN", cat="economy", n=2, imp=7),
    ]
    jev = FakeMergeJev(0.85)
    out = stories.dedupe_stories(rows, jev=jev)
    assert len(out) == 2
    merged = next(s for s in out if "黄仁勋" in s["title"] or "英伟达" in s["title"])
    assert merged["n"] == 5 and merged["sources_unique"] == 2
    assert merged["scores"]["importance"] == 90.0  # 保留重要度高者


def test_dedupe_semantic_rejects_below_threshold():
    rows = [_card(0, "美国加征芯片关税", imp=8), _card(1, "美国通过芯片补贴法案", imp=7)]
    jev = FakeMergeJev(0.5)  # 仲裁不同事
    out = stories.dedupe_stories(rows, jev=jev)
    assert len(out) == 2


def test_dedupe_without_jev_only_literal():
    rows = [_card(0, "美国对华加征关税", imp=8), _card(1, "日本东部海域地震", imp=7)]
    out = stories.dedupe_stories(rows, jev=None)
    assert len(out) == 2


# ---------------------------------------------------------------- sources 独立媒体优先 + 上限 8

def test_sources_unique_media_first_cap8():
    items = []
    for m in range(9):      # 9 家媒体各 1 条
        items.append({"source": f"媒体{m}", "title": f"t{m}", "url": f"https://x/{m}", "zh": False})
    for extra in range(2):  # 媒体0 再 2 条
        items.append({"source": "媒体0", "title": f"x{extra}", "url": f"https://x/0/{extra}", "zh": False})
    out = stories._sources(range(len(items)), items)
    assert len(out) == 8
    media = [s["name"] for s in out]
    assert len(set(media)) == 8  # 9 家媒体也只保留 8 条、每媒体 1 条


def test_sources_backfill_second_per_media():
    items = [
        {"source": "A", "title": "a1", "url": "u1", "zh": False},
        {"source": "A", "title": "a2", "url": "u2", "zh": False},
        {"source": "A", "title": "a3", "url": "u3", "zh": False},
        {"source": "中", "title": "z1", "url": "u4", "zh": True},
        {"source": "B", "title": "b1", "url": "u5", "zh": False},
    ]
    out = stories._sources(range(5), items)
    assert out[0]["zh"] is True                # 中文源排最前
    assert len(out) == 4                       # 3 家媒体各 1 + A 补第 2 条
    assert sum(1 for s in out if s["name"] == "A") == 2


def test_merge_story_sources_cap8_and_unique():
    a = _card(0, "事件A", imp=9)
    a["sources"] = [{"name": f"媒体{i}", "title": "t", "url": f"u{i}", "zh": False} for i in range(6)]
    a["sources_unique"] = 6
    b = _card(1, "事件B", imp=8)
    b["sources"] = [{"name": f"媒体{i}", "title": "t", "url": f"v{i}", "zh": False} for i in range(3, 8)]
    b["sources_unique"] = 5
    merged = stories.merge_story(a, b)
    assert len(merged["sources"]) <= 8
    assert merged["sources_unique"] == 8      # 媒体0-7 去重后 8 家
    assert merged["n"] == 4


# ---------------------------------------------------------------- 隔日衰减 + 重排重索引

def test_staleness_decay_ongoing_only():
    rows = [
        {"id": 0, "status": "ongoing", "first_seen": "2026-11-22T00:00:00Z", "n": 4,
         "sources_unique": 4, "scores": {"importance": 90.0}, "imp": 9},
        {"id": 1, "status": "developing", "first_seen": "2026-11-22T00:00:00Z", "n": 4,
         "sources_unique": 4, "scores": {"importance": 90.0}, "imp": 9},
        {"id": 2, "status": "new", "first_seen": "2026-11-24T00:00:00Z", "n": 4,
         "sources_unique": 4, "scores": {"importance": 90.0}, "imp": 9},
    ]
    stories.apply_staleness_decay(rows, "2026-11-24T12:00:00Z")
    assert rows[0]["scores"]["importance"] == round(90 * 0.80, 1)  # >36h ongoing
    assert rows[1]["scores"]["importance"] == 90.0                  # developing 不衰减
    assert rows[2]["scores"]["importance"] == 90.0
    assert rows[0]["imp"] == stories.imp_from_importance(rows[0]["scores"]["importance"])
    for s in rows:
        assert "heat" in s["scores"]


def test_reindex_keeps_all_id_refs_consistent():
    rows = [
        {"id": 0, "scores": {"importance": 50, "heat": 10}, "imp": 5, "thread": "t1"},
        {"id": 1, "scores": {"importance": 90, "heat": 20}, "imp": 9, "thread": "t1"},
        {"id": 2, "scores": {"importance": 70, "heat": 30}, "imp": 7, "thread": "t2"},
    ]
    links = [{"a": 0, "b": 1, "reason": "r", "kind": "cause"},
             {"a": 1, "b": 2, "reason": "r", "kind": "same_thread"}]
    threads = [
        {"id": "t1", "story_ids": [0, 1]},
        {"id": "t2", "story_ids": [2]},
    ]
    prev_map = {0: 7, 2: 9}
    new_links, new_threads, new_prev = stories._reindex_stories(rows, links, threads, prev_map)
    # 重排后 id 应为 importance 顺序 1,2,0
    assert [s["id"] for s in rows] == [0, 1, 2]
    assert [s["scores"]["importance"] for s in rows] == [90, 70, 50]
    id_set = {s["id"] for s in rows}
    for link in new_links:
        assert link["a"] in id_set and link["b"] in id_set
    for thread in new_threads:
        for sid in thread["story_ids"]:
            assert sid in id_set
            # thread 成员关系与 story.thread 一致
            assert rows[sid]["thread"] == thread["id"]
    assert set(new_prev) <= id_set and sorted(new_prev.values()) == [7, 9]


# ---------------------------------------------------------------- validate 向后兼容

def test_validate_old_edition_without_new_fields_passes():
    doc = make_edition()
    errors = validate.validate_edition(doc)
    assert errors == []


def test_validate_new_fields_ok_and_bad():
    doc = make_edition()
    for i, s in enumerate(doc["stories"]):
        s["scores"] = {"importance": 90 - i * 10, "heat": 80 - i * 10,
                       "impact": 4.0, "materiality": 4.0, "durability": 4.0, "market": 4.0}
        s["sources_unique"] = 3
    doc["hot"] = [0, 1, 2]
    doc["data"]["markets"] = {"world": [
        {"iso": "USA", "name": "标普500", "price": 1, "change_pct": 1.0,
         "extra": [{"name": "纳指", "price": 2, "change_pct": 1.5, "time": None}]}
    ]}
    assert validate.validate_edition(doc) == []

    doc["hot"] = [0, 0, 99]
    doc["stories"][0]["scores"]["importance"] = 150
    doc["stories"][1]["pinned"] = "yes"
    doc["data"]["markets"]["world"][0]["extra"] = [{"name": "纳指"}]
    errors = validate.validate_edition(doc)
    assert any("hot" in e for e in errors)
    assert any("importance" in e for e in errors)
    assert any("pinned" in e for e in errors)
    assert any("extra" in e for e in errors)


def test_validate_top_monotonic_warning():
    doc = make_edition()
    imps = [30, 90, 80, 70, 60]  # top[0] 的 importance 比 top[1] 低 → 应提醒
    for s, v in zip(doc["stories"], imps):
        s["scores"] = {"importance": float(v)}
    warnings = []
    errors = validate.validate_edition(doc, warnings=warnings)
    assert errors == []
    assert any("单调" in w for w in warnings)


# ---------------------------------------------------------------- build() 端到端：id 引用一致性

def test_build_end_to_end_id_refs_consistent(monkeypatch):
    geo = Geo()
    pad = "细节" * 130  # summary 够长，跳过深度正文补抓
    items = [
        {"title": "美国对伊朗实施新制裁生效", "summary": pad, "source": "Reuters", "url": "u0", "hours_ago": 2},
        {"title": "Iran new sanctions effective", "summary": pad, "source": "AP", "url": "u1", "hours_ago": 3},
        {"title": "中国央行宣布降准", "summary": pad, "source": "财联社", "url": "u2", "zh": True, "hours_ago": 1},
        {"title": "日本央行加息", "summary": pad, "source": "Nikkei", "url": "u3", "hours_ago": 5},
        {"title": "法国议会通过预算案", "summary": pad, "source": "AFP", "url": "u4", "hours_ago": 8},
        {"title": "巴西雨林火灾蔓延", "summary": pad, "source": "Globo", "url": "u5", "hours_ago": 6},
        {"title": "韩国出口创新高", "summary": pad, "source": "Yonhap", "url": "u6", "hours_ago": 4},
        {"title": "SpaceX 星舰试射成功", "summary": pad, "source": "CNBC", "url": "u7", "hours_ago": 10},
    ]
    clusters = [
        {"ids": [0, 1], "rep_idx": 0, "sources_n": 2, "min_hours_ago": 2.0, "n": 2,
         "region_hint": "mideast", "is_china_hint": False, "has_zh": False, "tightness": 0.9},
        {"ids": [2], "rep_idx": 2, "sources_n": 1, "min_hours_ago": 1.0, "n": 1,
         "region_hint": "asia", "is_china_hint": True, "has_zh": True, "tightness": 0.9},
        {"ids": [3], "rep_idx": 3, "sources_n": 1, "min_hours_ago": 5.0, "n": 1,
         "region_hint": "asia", "is_china_hint": False, "has_zh": False, "tightness": 0.9},
        {"ids": [4], "rep_idx": 4, "sources_n": 1, "min_hours_ago": 8.0, "n": 1,
         "region_hint": "europe", "is_china_hint": False, "has_zh": False, "tightness": 0.9},
        {"ids": [5], "rep_idx": 5, "sources_n": 1, "min_hours_ago": 6.0, "n": 1,
         "region_hint": "americas", "is_china_hint": False, "has_zh": False, "tightness": 0.9},
        {"ids": [6], "rep_idx": 6, "sources_n": 1, "min_hours_ago": 4.0, "n": 1,
         "region_hint": "asia", "is_china_hint": False, "has_zh": False, "tightness": 0.9},
        {"ids": [7], "rep_idx": 7, "sources_n": 1, "min_hours_ago": 10.0, "n": 1,
         "region_hint": "americas", "is_china_hint": False, "has_zh": False, "tightness": 0.9},
    ]
    monkeypatch.setattr(
        stories.local_cluster, "cluster_items",
        lambda rows: {"clusters": clusters, "gray_pairs": [], "vectors": []},
    )
    monkeypatch.setattr(stories, "JevClient", lambda: JevClient(api_key=""))

    iso_cycle = ["IRN", "CHN", "JPN", "FRA", "BRA", "KOR", "USA"]
    titles = ["美国制裁伊朗落地", "央行降准稳市场", "日本宣布加息", "法国通过预算案",
              "巴西雨林火灾", "韩国出口创新高", "星舰试射成功"]

    class FakeLLM:
        concurrency = 2

        def chat_json(self, system, user, tag=""):
            if "cards" in user or "事件 " in user:
                ids = [
                    int(line.split("事件 ", 1)[1].split()[0].split("（", 1)[0])
                    for line in user.splitlines() if line.startswith("事件 ")
                ]
                return {"cards": [
                    {"id": sid, "title": titles[sid % len(titles)], "brief": "核心事实",
                     "why": "影响链条", "cat": "politics", "place": "某城",
                     "country": "某国", "iso3": iso_cycle[sid % len(iso_cycle)]}
                    for sid in ids
                ]}
            return {
                "headline": "今天世界上的几件大事与市场和政策变化一起影响我们的生活。"
                + "各国应对不同挑战，局势持续变化中。",
                "links": [{"a": 0, "b": 1, "reason": "制裁影响能源", "kind": "cause"}],
                "threads": [{"id": "us-iran", "name": "美伊对峙", "ids": [0], "note": "继续升级"}],
                "prev": [],
                "ashare_policies": [],
                "data_notes": {"markets": "x", "ashare": "y"},
            }

    out = stories.build(FakeLLM(), geo, items, {}, None, "2026-11-24-pm", "2026-11-24T10:00:00Z")
    rows = out["stories"]
    ids = {s["id"] for s in rows}

    # 1. stories 严格按 scores.importance 降序，id 连续 0..n-1
    imps = [s["scores"]["importance"] for s in rows]
    assert imps == sorted(imps, reverse=True)
    assert sorted(ids) == list(range(len(rows)))
    # 2. 每条 story 有完整 scores + sources_unique，imp 严格单调可导
    for s in rows:
        assert 0 <= s["scores"]["importance"] <= 100
        assert 0 <= s["scores"]["heat"] <= 100
        for d in ("impact", "materiality", "durability", "market"):
            assert 1 <= s["scores"][d] <= 5
        assert s["imp"] == stories.imp_from_importance(s["scores"]["importance"])
        assert s["sources_unique"] >= 1 and s["sources"]
        assert s["status"] in ("new", "developing", "ongoing")
    # 3. links/threads/prev_map/top/hot 里的 id 全部指向存在的 story
    for link in out["links"]:
        assert link["a"] in ids and link["b"] in ids and link["a"] != link["b"]
    member = {}
    for t in out["threads"]:
        assert all(sid in ids for sid in t["story_ids"])
        for sid in t["story_ids"]:
            member[sid] = t["id"]
    for s in rows:
        assert s["thread"] == member.get(s["id"])
    assert all(sid in ids for sid in out["top"]) and len(out["top"]) == 5
    assert all(sid in ids for sid in out["hot"])
    assert set(out["prev_map"].keys()) <= ids
    # 4. top 的 scores.importance 单调不增；多源簇（伊朗制裁）应进 top 且是 deep
    top_imps = [rows[i]["scores"]["importance"] for i in out["top"]]
    assert top_imps == sorted(top_imps, reverse=True)
    multi = next(s for s in rows if s["n"] >= 2)
    assert multi["id"] in out["top"] and multi["tier"] == "deep"


def test_merge_story_lifts_single_source_cap_when_multi_source():
    """两条各自被单源封顶 56 的事件语义合并成 2 家独立媒体后，解除封顶恢复真实分数。"""
    a = {
        "title": "南航订购50架波音737 Max",
        "brief": "南航旗下厦航订购50架客机。",
        "n": 1, "sources_unique": 1, "imp": 6,
        "sources": [{"name": "CNA", "title": "China Southern orders 50 jets", "url": "u1", "zh": False}],
        "scores": {"importance": 56.0, "impact": 3.66, "materiality": 4.34, "durability": 4.03, "market": 2.79},
        "_uncapped_importance": 87.2, "_all_opinion": False,
    }
    b = {
        "title": "厦航74亿美元订购50架波音",
        "brief": "厦航订购50架737 Max。",
        "n": 1, "sources_unique": 1, "imp": 6,
        "sources": [{"name": "彭博", "title": "Boeing wins $7.4B order", "url": "u2", "zh": True}],
        "scores": {"importance": 56.0, "impact": 3.5, "materiality": 4.1, "durability": 3.8, "market": 2.6},
        "_uncapped_importance": 79.5, "_all_opinion": False,
    }
    merged = stories.merge_story(a, b)
    assert merged["sources_unique"] == 2
    assert merged["scores"]["importance"] == 87.2
    assert merged["imp"] == 9
    assert merged["title"] == a["title"]
    assert a["scores"]["importance"] == 56.0  # 不就地篡改原对象

    # 同媒体两条合并后 sources_unique 仍为 1，维持 56 分封顶
    same_media = dict(b, sources=[{"name": "CNA", "title": "Follow-up", "url": "u3", "zh": False}])
    still_single = stories.merge_story(a, same_media)
    assert still_single["sources_unique"] == 1
    assert still_single["scores"]["importance"] == 56.0
    assert still_single["imp"] == 6


def test_china_lens_raises_domestic_bonus_only_when_enabled():
    # 国常会那条的真实四维：materiality 3.03 / impact 3.13 / durability 3.97
    dims = {"impact": 3.13, "materiality": 3.03, "durability": 3.97, "market_impact": 3.0}
    base = jev_mod.weighted_importance(dims, china_relevance=0.0, lens="global")
    assert jev_mod.weighted_importance(dims, china_relevance=1.0, lens="global") == round(base + 4.0, 1)
    assert jev_mod.weighted_importance(dims, china_relevance=1.0, lens="china") == round(base + 8.0, 1)
    assert jev_mod.weighted_importance(dims, china_relevance=0.65, lens="global") == base
    assert jev_mod.weighted_importance(dims, china_relevance=0.65, lens="china") > base
    assert jev_mod.weighted_importance(dims, china_relevance=0.2, lens="china") == base
    assert not jev_mod.china_lens() and jev_mod.config.JEV_LENS == "global"  # 默认不开


def test_investor_lens_preserves_major_events_without_price_transmission(monkeypatch):
    # 高实质政治/外交大事：事件影响高、市场传导低，但 PR-4 后不再折半
    symbolic = {"impact": 4.2, "materiality": 4.0, "durability": 3.6, "market_impact": 1.8}
    # A 股指数单日大涨一类：市场传导高
    rally = {"impact": 3.4, "materiality": 4.4, "durability": 3.0, "market_impact": 4.3}
    china = [jev_mod.weighted_importance(d, china_relevance=1.0, lens="china") for d in (symbolic, rally)]
    inv = [jev_mod.weighted_importance(d, china_relevance=1.0, lens="investor") for d in (symbolic, rally)]
    assert inv[0] == china[0] and inv[1] == china[1]  # 高实质大事与市场事件都不压
    assert jev_mod.china_lens("investor")  # 涉华加成同 china 视角
    # 但 investor 视角下无市场传导的国内事件不加成（广电总局通报一类：market 1.91）
    notice = {"impact": 2.38, "materiality": 3.94, "durability": 2.88, "market_impact": 1.91}
    assert jev_mod.weighted_importance(notice, china_relevance=1.0, lens="investor") == \
        jev_mod.weighted_importance(notice, china_relevance=0.0, lens="investor")
    assert jev_mod.weighted_importance(notice, china_relevance=1.0, lens="china") > \
        jev_mod.weighted_importance(notice, china_relevance=0.0, lens="china")
    monkeypatch.setattr(jev_mod.config, "JEV_LENS", "investor")
    assert "investor in mainland China" in jev_mod.lens_suffix("market_impact")
    assert jev_mod.lens_suffix("materiality") == "" and jev_mod.lens_suffix() != ""
    monkeypatch.setattr(jev_mod.config, "JEV_LENS", "china")
    assert jev_mod.lens_suffix("market_impact") == "" and "general reader" in jev_mod.lens_suffix("impact")
    monkeypatch.setattr(jev_mod.config, "JEV_LENS", "global")
    assert jev_mod.lens_suffix("impact") == "" and jev_mod.lens_suffix() == ""


def test_compare_pair_symmetric_choice_and_legacy_fallback():
    client = JevClient(api_key="fake")
    seen_q = {}

    def choice_decide(state, questions, tag=""):
        seen_q.update(questions)
        if "Event A: tie" in state:
            return {"more_important": {"choice": "tie", "probabilities": {"A": 0.2, "B": 0.2, "tie": 0.6}}}
        return {"more_important": {"choice": "A", "probabilities": {"A": 0.7, "B": 0.1, "tie": 0.2}}}

    client.decide = choice_decide
    assert client.compare_pair("shock", "routine") == 0.8  # 0.7 + 0.5 * 0.2
    assert set(seen_q["more_important"]["criteria"]) == {"A", "B", "tie"}
    assert client.compare_pair("tie-a", "tie-b") == 0.5

    client.decide = lambda state, q, tag="": {"a_more_important": {"noul": 0.73}}
    assert client.compare_pair("legacy-a", "legacy-b") == 0.73


def test_calibrate_top_pairs_window_15_and_span_12():
    cands = [{"text": f"ev{i}"} for i in range(17)]
    client = JevClient(api_key="fake")
    calls = []

    def fake_compare(a, b, *, lens=None):
        calls.append((a, b))
        ia = int(a.removeprefix("ev"))
        ib = int(b.removeprefix("ev"))
        return 0.9 if ia < ib else 0.1

    client.compare_pair = fake_compare
    offsets = client.calibrate_top_pairs(cands)
    assert len(offsets) == 17
    assert len(calls) == 2 * 26  # capped at JEV_PAIR_CAP=26, debiased both directions
    assert all(-12.0 <= o <= 12.0 for o in offsets)
    assert offsets[15] == 0.0 and offsets[16] == 0.0
    assert offsets[0] == 4.8  # Beta(2,2): (1.8+1)/(2+2)=0.7 → (0.7-0.5)*2*12 = 4.8 (2x old span=6)


def test_china_importance_recalibrated_reach():
    high_shock = {"impact": 4.2, "materiality": 4.0, "durability": 3.9, "market_impact": 3.6, "china_investor_impact": 3.95}
    low_bank = {"impact": 2.4, "materiality": 3.4, "durability": 2.0, "market_impact": 2.1, "china_investor_impact": 2.0}
    hi = jev_mod.china_importance(high_shock, china_relevance=0.9)
    lo = jev_mod.china_importance(low_bank, china_relevance=0.8)
    assert hi >= 90.0 and hi <= 100.0
    assert lo < 50.0 and hi > lo + 40.0
    assert "trade truce" in jev_mod._DIM_CRITERIA[jev_mod.CHINA_INVESTOR_DIM][3]
    assert "bank equity offering" in jev_mod._DIM_CRITERIA[jev_mod.CHINA_INVESTOR_DIM][1]


def test_dedupe_stories_uses_adjudicate_relations_thresholds():
    class FakeRelationJev:
        def __init__(self, p_dup):
            self.p_dup = p_dup
            self.used_relations = False
            self.used_merges = False

        def available(self):
            return True

        def adjudicate_relations(self, pairs):
            self.used_relations = True
            return {(a, b): {"relation": "duplicate_or_subset", "probs": {}, "p_dup": self.p_dup} for a, b, _, _ in pairs}

        def adjudicate_merges(self, pairs):
            self.used_merges = True
            return {(a, b): 0.99 for a, b, _, _ in pairs}

    # Same slot, low overlap (< 0.5) -> needs p_dup >= 0.75
    low_pair = [_card(0, "美国加征芯片关税", imp=8), _card(1, "白宫批准新出口管制方案", imp=7)]
    j_reject = FakeRelationJev(0.73)
    assert len(stories.dedupe_stories(low_pair, jev=j_reject)) == 2
    assert j_reject.used_relations and not j_reject.used_merges
    assert len(stories.dedupe_stories(low_pair, jev=FakeRelationJev(0.76))) == 1

    # Same slot, high overlap (>= 0.5) -> needs p_dup >= 0.65
    hi_pair = [_card(0, "黄仁勋重返英伟达担任CEO", imp=9), _card(1, "英伟达宣布黄仁勋复职CEO", imp=8)]
    assert len(stories.dedupe_stories(hi_pair, jev=FakeRelationJev(0.64))) == 2
    assert len(stories.dedupe_stories(hi_pair, jev=FakeRelationJev(0.66))) == 1


def test_cluster_and_rank_filters_taxonomy_demotes_routine_and_calibrates_top15(monkeypatch):
    from jworld.stories.context import StoryMetaStore

    total = 45
    items = []
    clusters = []
    for i in range(total):
        items.append({"title": f"标题{i}a", "summary": f"摘要{i}a", "source": "Reuters", "url": f"u{i}a", "hours_ago": 1.0, "region": "americas"})
        items.append({"title": f"标题{i}b", "summary": f"摘要{i}b", "source": "AP", "url": f"u{i}b", "hours_ago": 1.5, "region": "americas"})
        clusters.append({
            "ids": [2 * i, 2 * i + 1], "rep_idx": 2 * i, "sources_n": 2, "min_hours_ago": 1.0, "n": 2,
            "region_hint": "americas", "is_china_hint": False, "has_zh": False, "tightness": 0.9,
        })

    class FakeCluster:
        @staticmethod
        def cluster_items(rows):
            return {"clusters": clusters, "gray_pairs": [], "vectors": []}

    class FakeJev:
        calls = cache_hits = 0

        def __init__(self):
            self.cal_args = []

        def available(self):
            return True

        def adjudicate_merges(self, jobs):
            return {}

        def score_clusters(self, pool, src_items):
            out = []
            for idx in range(len(pool)):
                if idx == 0:
                    atype, conf, imp = "multi_topic_digest", 0.85, 4.9
                elif idx == 1:
                    atype, conf, imp = "commentary_opinion", 0.72, 4.9
                elif idx == 2:
                    atype, conf, imp = "pr_or_noise", 0.65, 4.9
                elif idx == 3:
                    atype, conf, imp = "routine_admin_or_corp", 0.70, 4.9
                else:
                    atype, conf, imp = "single_hard_news", 0.90, 4.0 - idx * 0.02
                out.append({
                    "is_real_news": 0.9, "china_relevance": 0.2,
                    "impact": imp, "materiality": imp, "durability": imp,
                    "market_impact": imp, "china_investor_impact": imp,
                    "article_type": atype, "article_type_conf": conf,
                })
            return out

        def calibrate_top_pairs(self, candidates, *, span=12.0, lens=None, max_pairs=26):
            self.cal_args.append((len(candidates), span, lens, candidates[0]["text"]))
            return [0.0] * len(candidates)

    fake_jev = FakeJev()
    res = stories.cluster_and_rank(items, fake_jev, FakeCluster)
    titles = {c["e"] for c in res["cands"]}
    assert "标题0a" not in titles and "标题1a" not in titles and "标题2a" not in titles
    routine = next(c for c in res["cands"] if c["e"] == "标题3a")
    assert routine["routine_event"] is True and routine["article_type"] == "routine_admin_or_corp"
    routine_idx = res["cands"].index(routine)
    assert routine_idx not in res["deep_ids"]
    assert fake_jev.cal_args[0][:3] == (15, 12.0, "global")
    assert fake_jev.cal_args[1][:3] == (15, 12.0, "investor")
    assert " | " in fake_jev.cal_args[0][3]  # joined multiple items

    # pick_top demotes routine_event behind non-routine multi-source stories
    store = StoryMetaStore()
    rows = [_card(i, f"硬新闻{i}", imp=8, n=2) for i in range(6)]
    r_story = _card(99, "常规银行定增完成", imp=10, n=2)
    r_story["scores"]["importance"] = 99.0
    store.set(r_story, routine_event=True)
    top = stories.pick_top([r_story, *rows], n=5, store=store)
    assert 99 not in top
    # When fewer than 5 non-routine multi-source stories exist, routine fills in
    short_top = stories.pick_top([r_story, *rows[:4]], n=5, store=store)
    assert 99 in short_top
