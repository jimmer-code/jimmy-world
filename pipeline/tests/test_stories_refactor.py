"""stories/ 包结构守护：阶段拆分、死代码清除、内部元数据不外泄。"""

from __future__ import annotations

from pathlib import Path

from jworld import cluster, config
from jworld import data_notes as data_notes_mod
from jworld import stories
from jworld.geo import Geo
from jworld.jev import JevClient
from jworld.stories.context import StageMeta, StoryMetaStore

# 拆分前 A/B 两组旧流程与只服务于它们的辅助函数，已确认无调用方，彻底删除
DEAD_SYMBOLS = (
    "SYS_A",
    "SYS_B",
    "step_a",
    "step_b",
    "_cluster_key",
    "_precluster_items",
    "_merge_shared",
    "_text_dedupe",
    "_group_text",
    "_candidate_region",
    "_balance_regions",
    "translate_quake_places",
)
DEAD_CONFIG = ("BATCH_A", "CANDIDATE_CAP")
PACKAGE_MODULES = {
    "__init__.py",
    "context.py",
    "dedupe.py",
    "prompts.py",
    "rank.py",
    "synthesize.py",
    "translate.py",
    "write.py",
}
MAX_LINES = 450


def _package_files() -> list[Path]:
    return sorted(Path(stories.__file__).parent.glob("*.py"))


def test_dead_symbols_are_gone():
    for name in DEAD_SYMBOLS:
        assert not hasattr(stories, name), name
    for name in DEAD_CONFIG:
        assert not hasattr(config, name), name


def test_dead_symbols_absent_from_sources():
    for path in _package_files():
        text = path.read_text(encoding="utf-8")
        for name in DEAD_SYMBOLS:
            assert name not in text, f"{path.name} 仍残留 {name}"


def test_package_layout_and_line_budget():
    files = _package_files()
    assert {path.name for path in files} == PACKAGE_MODULES
    for path in files:
        lines = len(path.read_text(encoding="utf-8").splitlines())
        assert lines <= MAX_LINES, f"{path.name} 有 {lines} 行，超过 {MAX_LINES}"


def test_package_reexports_legacy_surface():
    """单测与调用方的老用法（含 monkeypatch 目标）必须原样可用。"""
    assert stories.config is config
    assert stories.local_cluster is cluster
    assert stories.JevClient is JevClient
    assert stories.build_data_notes is data_notes_mod.build_data_notes
    for name in (
        "build", "step_c", "step_d", "dedupe_stories", "merge_story", "pick_top", "pick_hot",
        "apply_staleness_decay", "published_age_hours", "compute_heat", "imp_from_importance",
        "normalize_card", "deep_fields_empty", "fill_deep_fields", "filter_links", "normalize_threads",
        "data_summary", "fit_headline", "ensure_headline", "translate_hazards", "translate_calendar",
        "slot_overlap", "_is_multi_source", "_reindex_stories", "_sources", "_published_at",
        "_item_marker", "_item_time_label", "_CALENDAR_ZH_VERSION", "SYS_C", "SYS_C_DEEP", "SYS_D",
        "SYS_FILL", "SLUG", "cluster_and_rank", "StoryMetaStore", "StageMeta",
    ):
        assert hasattr(stories, name), name


def test_story_meta_store_keeps_story_dicts_clean():
    store = StoryMetaStore()
    story = {
        "id": 0,
        "scores": {"importance": 80.0},
        "sources_unique": 3,
        "n": 3,
        "first_seen": "2026-11-24T06:00:00Z",
        "published_at": "2026-11-24T08:00:00Z",
    }
    store.set(story, min_hours_ago=2.0, superseded=True, uncapped_importance=88.0, all_opinion=False)
    assert not [key for key in story if key.startswith("_")]
    assert stories._uncapped_importance_of(story, store) == 88.0
    assert 0 not in stories.pick_top([story], store=store)   # 被反转的旧走势不进 top
    stories.apply_staleness_decay([story], "2026-11-24T10:00:00Z", store=store)
    assert story["scores"]["heat"] == stories.compute_heat(3, 3, None, 2.0)
    assert not [key for key in story if key.startswith("_")]


def test_legacy_internal_keys_still_honored():
    """外部单测直接把带旧 `_` 字段的独立字典传给排名/合并函数时行为不变。"""
    legacy = {
        "id": 0,
        "title": "旧走势",
        "scores": {"importance": 80.0},
        "sources_unique": 3,
        "n": 3,
        "_min_hours_ago": 2.0,
        "_superseded": True,
        "_uncapped_importance": 88.0,
        "_all_opinion": False,
    }
    assert stories._uncapped_importance_of(legacy) == 88.0
    assert 0 not in stories.pick_top([legacy])
    assert legacy["_superseded"] is True   # 只读回退，不改写调用方字典


def test_merge_story_output_has_no_internal_keys():
    a = {
        "title": "利比亚扣押俄船", "brief": "b", "n": 3, "scores": {"importance": 80.0},
        "sources": [], "_uncapped_importance": 80.0, "_all_opinion": False,
        "_min_hours_ago": 5.0, "_superseded": False,
    }
    b = {
        "title": "班加西港扣船", "brief": "bb", "n": 2, "scores": {"importance": 70.0},
        "sources": [], "_min_hours_ago": 3.0,
    }
    store = StoryMetaStore()
    merged = stories.merge_story(a, b, store)
    assert not [key for key in merged if key.startswith("_")]
    assert store.get(merged).min_hours_ago == 3.0
    assert stories._uncapped_importance_of(merged, store) == 80.0


def _run_build(monkeypatch) -> dict:
    pad = "细节" * 130   # summary 够长，跳过深度正文补抓（不打网络）
    items = [
        {"title": f"标题{i}", "summary": pad, "source": f"S{i}", "url": f"u{i}",
         "hours_ago": 2 + i, "time": "2026-11-24T08:00:00Z"}
        for i in range(3)
    ]
    clusters = [
        {"ids": [i], "rep_idx": i, "sources_n": 2, "min_hours_ago": 2.0 + i, "n": 1,
         "region_hint": "asia", "is_china_hint": False, "has_zh": False, "tightness": 0.9}
        for i in range(3)
    ]
    monkeypatch.setattr(
        stories.local_cluster, "cluster_items",
        lambda rows: {"clusters": clusters, "gray_pairs": [], "vectors": []},
    )
    monkeypatch.setattr(stories, "JevClient", lambda: JevClient(api_key=""))

    class FakeLLM:
        concurrency = 1

        def chat_json(self, system, user, tag=""):
            ids = [int(line.split("事件 ", 1)[1].split()[0].split("（", 1)[0])
                   for line in user.splitlines() if line.startswith("事件 ")]
            if ids:
                return {"cards": [
                    {"id": sid, "title": f"大事{sid}", "brief": "核心事实。", "why": "影响链条。",
                     "cat": "politics", "place": "某城", "country": "某国",
                     "iso3": ("JPN", "KOR", "FRA")[sid % 3]}
                    for sid in ids
                ]}
            return {
                "headline": "今天世界上的几件大事与市场和政策变化一起影响我们的生活，各国应对不同挑战，局势持续变化中。",
                "links": [], "threads": [], "prev": [], "ashare_policies": [],
            }

    return stories.build(FakeLLM(), Geo(), items, {}, None, "2026-11-24-pm", "2026-11-24T10:00:00Z")


def test_build_returns_no_internal_keys(monkeypatch):
    out = _run_build(monkeypatch)
    assert out["stories"]
    for story in out["stories"]:
        leaked = [key for key in story if key.startswith("_")]
        assert not leaked, (story.get("title"), leaked)
    assert sum(1 for s in out["stories"] if s.get("tier") == "deep") == out["deep_stories"]
    assert out["delta"] == {"new": len(out["stories"]), "developing": 0, "ongoing": 0}


def test_step_d_four_slot_edition_hints():
    seen = []

    class CaptureLLM:
        def chat_json(self, system, user, tag=""):
            seen.append((tag, user.splitlines()[0]))
            return {}

    sample = [{"id": 0, "title": "测试事件", "brief": "简介", "place": "北京", "scores": {"importance": 80}, "sources_unique": 2}]
    for eid, needle in [
        ("2026-12-25-08", "盘前早报（08点档）"),
        ("2026-12-25-12", "午间快报（12点档）"),
        ("2026-12-25-16", "收盘复盘（16点档）"),
        ("2026-12-25-21", "晚报（21点档）"),
        ("2026-12-25-am", "这是早报（am）"),
        ("2026-12-25-pm", "这是晚报（pm）"),
    ]:
        seen.clear()
        stories.step_d(CaptureLLM(), sample, {}, None, edition=eid)
        assert seen[0][0] == "D" and needle in seen[0][1], (eid, seen)
