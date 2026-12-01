"""PR-4：媒体集团归并、投资者双轨评分、头部跨阵营 corroboration 与跨日保活。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from jworld import cluster, jev
from jworld.jev import JevClient, SCORE_DIMS
from jworld.news_store import extract_keep_terms, merge_store
from jworld.stories import pick_top
from jworld.stories.context import is_top_eligible_source_mix


def _entry(source: str, title: str) -> dict:
    return {"source": source, "title": title}


def _source(name: str, title: str | None = None) -> dict:
    return {"name": name, "title": title or f"{name} 报道", "url": "", "zh": any("\u4e00" <= ch <= "\u9fff" for ch in name)}


def test_media_group_aliases_count_same_parent_as_one_source():
    cmg = [
        _entry("央视新闻", "东盟合作框架迎来新一轮集中报道"),
        _entry("CGTN", "China and ASEAN officials discuss cooperation upgrade"),
        _entry("央视新闻", "多方继续解读区域合作前景"),
    ]
    assert cluster.count_independent_sources(cmg) == 1

    across_parents = cmg[:2] + [_entry("中国新闻网", "中国与东盟合作议题持续受到关注")]
    assert cluster.count_independent_sources(across_parents) == 2


def test_source_blocs_identify_single_chinese_state_bloc():
    state_only = [
        _entry("央视新闻", "东盟合作框架迎来新一轮集中报道"),
        _entry("CGTN", "China and ASEAN officials discuss cooperation upgrade"),
        _entry("中国新闻网", "中国与东盟合作议题持续受到关注"),
    ]
    assert cluster.count_source_blocs(state_only) == 1
    assert cluster.is_single_state_bloc(state_only)

    for independent in ("Reuters", "Bloomberg", "SCMP", "第一财经"):
        mixed = state_only + [_entry(independent, f"{independent} independent report on the agreement")]
        assert not cluster.is_single_state_bloc(mixed)
        assert cluster.count_source_blocs(mixed) == 2


def test_investor_lens_preserves_major_landed_political_events():
    dims = {"impact": 4.2, "materiality": 4.0, "durability": 4.0, "market_impact": 2.0}
    investor = jev.weighted_importance(dims, lens="investor")
    assert investor == jev.weighted_importance(dims, lens="global")
    assert investor >= 90.0

    routine = {"impact": 4.2, "materiality": 3.2, "durability": 3.0, "market_impact": 1.5}
    assert jev.weighted_importance(routine, lens="investor") < jev.weighted_importance(routine, lens="global")


def test_investor_lens_china_bonus_major_politics_but_not_domestic_trivia():
    taiwan = {"impact": 4.0, "materiality": 3.8, "durability": 4.0, "market_impact": 1.8}
    plain = jev.weighted_importance(taiwan, china_relevance=0.0, lens="investor")
    boosted = jev.weighted_importance(taiwan, china_relevance=0.9, lens="investor")
    assert boosted > plain

    trivia = {"impact": 2.4, "materiality": 3.9, "durability": 2.8, "market_impact": 1.9}
    assert jev.weighted_importance(trivia, china_relevance=1.0, lens="investor") == \
        jev.weighted_importance(trivia, china_relevance=0.0, lens="investor")


def test_score_clusters_prompts_downgrade_ceremonial_state_media_roundups(monkeypatch):
    client = JevClient(api_key="secret")
    seen = {}

    def fake_decide(state, questions, tag=""):
        seen.update(questions)
        return {"is_real_news": 0.2, "china_relevance": 0.5, **{dim: {"score": 1} for dim in SCORE_DIMS}}

    monkeypatch.setattr(client, "decide", fake_decide)
    client.score_clusters([{"ids": [0], "sources_n": 2, "min_hours_ago": 1}], [{"title": "密集发声、共赴3.0之约"}])

    materiality = seen["materiality"]["instructions"] + " " + " ".join(seen["materiality"]["criteria"])
    real_news = seen["is_real_news"]["instructions"]
    for text in (materiality, real_news):
        assert "ceremonial" in text
        assert "state-media" in text
        assert "concrete new decision" in text
        assert "named action" in text
    assert "must score only 1-2" in materiality


def _rank_story(sid: int, importance: float, sources: list[dict], title: str, brief: str, *, iso3: str = "USA") -> dict:
    return {
        "id": sid,
        "title": title,
        "brief": brief,
        "iso3": iso3,
        "thread": None,
        "n": len(sources),
        "sources_unique": 2,
        "imp": int(importance / 10 + 0.5),
        "scores": {"importance": importance, "heat": 50.0},
        "sources": sources,
    }


def _ceremonial_story(sid: int = 0, importance: float = 95.0) -> dict:
    return _rank_story(
        sid,
        importance,
        [
            _source("央视新闻", "密集发声、共赴中国东盟3.0之约"),
            _source("CGTN", "China, ASEAN voices on 3.0 cooperation"),
            _source("中国新闻网", "多方密集发声共赴3.0之约"),
        ],
        "密集发声、共赴中国东盟3.0之约",
        "多方围绕合作愿景集中发声，表示愿共同推进关系发展。",
        iso3="CHN",
    )


def _cross_bloc_story(sid: int, importance: float, *, iso3: str = "USA") -> dict:
    return _rank_story(
        sid,
        importance,
        [_source("Reuters", "Government announces election result"), _source("CGTN", "Election result confirmed")],
        f"重大事件 {sid}",
        "官方宣布选举结果并公布生效日期。",
        iso3=iso3,
    )


def test_top_eligible_source_mix_flags_state_only_ceremonial_roundup():
    assert not is_top_eligible_source_mix(_ceremonial_story())

    # 开头带报道日期（如 12月1日）但无具体量化指标或落地动作，仍属仪式稿
    dated_ceremonial = _ceremonial_story()
    dated_ceremonial["title"] = "中国—东盟自贸区3.0版升级受关注"
    dated_ceremonial["brief"] = "12月1日，中国与东盟方面围绕中国—东盟自贸区3.0版升级议定书密集发声，中方媒体称双方正共赴“3.0之约”。已举办23年的中国—东盟博览会继续作为主要平台。"
    assert not is_top_eligible_source_mix(dated_ceremonial)

    landed = _ceremonial_story()
    landed["brief"] = "双方12月1日签署协议，涉及120亿美元投资。"
    assert is_top_eligible_source_mix(landed)


def test_pick_top_demotes_single_state_bloc_ceremonial_roundup():
    ceremonial = _ceremonial_story()
    cross = [
        _cross_bloc_story(1, 90.0),
        _cross_bloc_story(2, 89.0),
        _cross_bloc_story(3, 88.0),
        _cross_bloc_story(4, 87.0),
        _cross_bloc_story(5, 86.0, iso3="CHN"),
    ]
    assert pick_top([ceremonial, *cross], n=5) == [1, 2, 3, 4, 5]


def test_pick_top_uses_state_bloc_story_when_cross_bloc_candidates_are_short():
    ceremonial = _ceremonial_story(importance=85.0)
    cross = [_cross_bloc_story(i, 90.0 - i, iso3="CHN" if i == 1 else "USA") for i in range(1, 5)]
    singles = []
    for sid, importance in ((6, 99.0), (7, 98.0)):
        row = _cross_bloc_story(sid, importance)
        row["sources_unique"] = 1
        row["n"] = 1
        row["sources"] = row["sources"][:1]
        singles.append(row)
    assert pick_top([ceremonial, *cross, *singles], n=5) == [1, 2, 3, 4, 0]


def test_merge_store_keep_terms_extend_major_threads_to_72_hours(tmp_path):
    final = datetime(2026, 12, 3, 12, tzinfo=timezone.utc)
    path = tmp_path / "headlines.json"
    terms = ["台湾选举"]

    first = final - timedelta(hours=48)
    major = {"title": "台湾选举结果进入认证程序", "source": "Reuters", "time": first.isoformat()}
    assert merge_store([major], now=first, path=path, keep_terms=terms) == []

    second = final - timedelta(hours=30)
    routine = {"title": "地方交通例行调整", "source": "Bloomberg", "time": second.isoformat()}
    merge_store([routine], now=second, path=path, keep_terms=terms)

    carried = merge_store([], now=final, path=path, keep_terms=terms)
    assert [item["title"] for item in carried] == ["台湾选举结果进入认证程序"]
    stored = json.loads(path.read_text(encoding="utf-8"))["items"]
    assert [item["title"] for item in stored] == ["台湾选举结果进入认证程序"]

    expired = merge_store([], now=final + timedelta(hours=25), path=path, keep_terms=terms)
    assert expired == []


def test_extract_keep_terms_reads_threads_and_high_imp_stories():
    prev = {
        "threads": [{"id": "taiwan-election", "name": "台湾地方选举"}],
        "stories": [
            {"id": 0, "imp": 8, "title": "台湾县市长选举揭晓",
             "sources": [{"name": "Reuters", "title": "Taiwan opposition wins key posts in local elections"}]},
            {"id": 1, "imp": 6, "title": "普通行业消息"},
        ],
    }
    terms = extract_keep_terms(prev)
    assert "台湾地方选举" in terms
    assert "台湾县市长选举揭晓" in terms
    assert "Taiwan opposition wins key posts in local elections" in terms
    assert not any("普通行业消息" in t for t in terms)


def test_extract_keep_terms_end_to_end_matches_zh_and_en_followups(tmp_path):
    prev = {
        "threads": [{"id": "taiwan-election", "name": "台湾地方选举"}],
        "stories": [
            {"id": 0, "imp": 8, "title": "台湾县市长选举揭晓",
             "sources": [{"name": "Reuters", "title": "Taiwan opposition wins key posts in local elections"}]},
        ],
    }
    terms = extract_keep_terms(prev)
    now = datetime(2026, 12, 3, 12, tzinfo=timezone.utc)
    t48 = now - timedelta(hours=48)
    path = tmp_path / "headlines.json"
    items = [
        {"title": "台湾选举结果进入认证程序", "source": "CNA", "time": t48.isoformat()},
        {"title": "台湾县市长选举结果出炉 国民党大胜", "source": "SCMP", "time": t48.isoformat()},
        {"title": "China hosts Taiwan opposition after election setback", "source": "Reuters", "time": t48.isoformat()},
        {"title": "台湾列车元旦加开", "source": "Focus Taiwan", "time": t48.isoformat()},
        {"title": "地方交通例行调整", "source": "Bloomberg", "time": t48.isoformat()},
        {"title": "New race to embrace trace technology - Reuters", "source": "Reuters", "time": t48.isoformat()},
        {"title": "欧元区通胀五个月来首次放缓", "source": "Bloomberg", "time": t48.isoformat()},
    ]
    merge_store(items, now=t48, path=path, keep_terms=terms)
    kept = {x["title"] for x in merge_store([], now=now, path=path, keep_terms=terms)}
    assert kept == {
        "台湾选举结果进入认证程序",
        "台湾县市长选举结果出炉 国民党大胜",
        "China hosts Taiwan opposition after election setback",
    }
