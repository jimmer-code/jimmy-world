"""可比口径热度趋势、RSS 与 llms.txt 生成的回归测试。"""

from __future__ import annotations

import ast
import json
import stat
import sys
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path

import pytest

from jworld import edition as ed, validate
from jworld.syndication import build_llms_txt, build_rss, write_syndication
from testdata import make_edition

PIPELINE = Path(__file__).resolve().parents[1]


def _trend_fixture(cur_heat, old_heat=50.0, old_stats=None, cur_id=1, old_id=7):
    stories = [{"id": cur_id, "scores": {"heat": cur_heat}}]
    prev = {
        "stats": old_stats if old_stats is not None else {"feeds": 2, "ok_feeds": ["a", "b"]},
        "stories": [{"id": old_id, "scores": {"heat": old_heat}}],
    }
    return stories, prev, {cur_id: old_id}


def test_heat_trend_new_story():
    stories = [{"id": 1, "scores": {"heat": 42.0}}]
    ed.apply_heat_trend(stories, None, {}, ["a", "b"])
    assert stories[0]["scores"]["heat_trend"] == "new"
    assert stories[0]["scores"]["heat_delta_pct"] is None


@pytest.mark.parametrize(
    ("cur_heat", "trend", "delta"),
    [
        (70.0, "up", 40.0),
        (35.0, "down", -30.0),
        (57.5, "flat", 15.0),   # 阈值含端点：刚好 +15% 仍算 flat
        (42.5, "flat", -15.0),  # 刚好 -15% 仍算 flat
    ],
)
def test_heat_trend_up_down_flat_when_feeds_comparable(cur_heat, trend, delta):
    stories, prev, prev_map = _trend_fixture(cur_heat)
    ed.apply_heat_trend(stories, prev, prev_map, ["a", "b"])
    scores = stories[0]["scores"]
    assert scores["heat_trend"] == trend
    assert scores["heat_delta_pct"] == delta


def test_heat_trend_overlap_boundary_is_comparable():
    """old={a,b}、cur={a} 时 overlap=1/2，正好达到 0.5 可比下限。"""
    stories, prev, prev_map = _trend_fixture(60.0)
    ed.apply_heat_trend(stories, prev, prev_map, ["a"])
    assert stories[0]["scores"]["heat_trend"] == "up"
    assert stories[0]["scores"]["heat_delta_pct"] == 20.0


def test_heat_trend_unknown_when_feed_overlap_collapses():
    stories, prev, _ = _trend_fixture(80.0)
    prev["stats"]["ok_feeds"] = ["a", "b", "c"]
    ed.apply_heat_trend(stories, prev, {1: 7}, ["a", "x", "y"])  # 1/5 < 0.5
    assert stories[0]["scores"]["heat_trend"] == "unknown"
    assert stories[0]["scores"]["heat_delta_pct"] is None


@pytest.mark.parametrize("old_heat", [None, 0, -1, "50"])
def test_heat_trend_unknown_when_old_heat_missing_or_nonpositive(old_heat):
    stories, prev, prev_map = _trend_fixture(60.0, old_heat=old_heat)
    ed.apply_heat_trend(stories, prev, prev_map, ["a", "b"])
    assert stories[0]["scores"]["heat_trend"] == "unknown"
    assert stories[0]["scores"]["heat_delta_pct"] is None


def test_heat_trend_unknown_when_current_heat_missing():
    stories = [{"id": 1, "scores": {}}]
    prev = {
        "stats": {"feeds": 2, "ok_feeds": ["a", "b"]},
        "stories": [{"id": 7, "scores": {"heat": 50.0}}],
    }
    ed.apply_heat_trend(stories, prev, {1: 7}, ["a", "b"])
    assert stories[0]["scores"]["heat_trend"] == "unknown"
    assert stories[0]["scores"]["heat_delta_pct"] is None


def test_heat_trend_legacy_edition_uses_feed_count_fallback():
    """旧版次还没有 stats.ok_feeds：成功信源数相差不超过 40% 才可比。"""
    stories, prev, prev_map = _trend_fixture(60.0, old_stats={"feeds": 10})
    ed.apply_heat_trend(stories, prev, prev_map, [f"f{i}" for i in range(9)])
    assert stories[0]["scores"]["heat_trend"] == "up"
    assert stories[0]["scores"]["heat_delta_pct"] == 20.0


@pytest.mark.parametrize("cur_count", [5, 15])
def test_heat_trend_legacy_edition_rejects_large_feed_count_shift(cur_count):
    stories, prev, prev_map = _trend_fixture(60.0, old_stats={"feeds": 10})
    ed.apply_heat_trend(stories, prev, prev_map, [f"f{i}" for i in range(cur_count)])
    assert stories[0]["scores"]["heat_trend"] == "unknown"
    assert stories[0]["scores"]["heat_delta_pct"] is None


def test_heat_trend_legacy_edition_missing_feed_count_is_unknown():
    stories, prev, prev_map = _trend_fixture(60.0, old_stats={})
    ed.apply_heat_trend(stories, prev, prev_map, ["a", "b"])
    assert stories[0]["scores"]["heat_trend"] == "unknown"


def test_heat_trend_present_but_empty_ok_feeds_does_not_use_legacy_fallback():
    """ok_feeds 键已存在但为空，说明新口径下没有健康信源，不能倒回 feeds 数量口径。"""
    stories, prev, prev_map = _trend_fixture(
        60.0, old_stats={"feeds": 10, "ok_feeds": []}
    )
    ed.apply_heat_trend(stories, prev, prev_map, [f"f{i}" for i in range(10)])
    assert stories[0]["scores"]["heat_trend"] == "unknown"


def test_heat_trend_leaves_story_without_scores_untouched():
    stories = [{"id": 1}, {"id": 2, "scores": "bad"}]
    ed.apply_heat_trend(stories, None, {}, [])
    assert "heat_trend" not in stories[0]
    assert stories[1]["scores"] == "bad"


# ---------------------------------------------------------------- RSS / llms.txt

def make_syndication_doc(count=18) -> dict:
    stories = []
    for sid in range(count):
        stories.append({
            "id": sid,
            "title": "市场 <&> 波动" if sid == 5 else f"事件{sid}",
            "brief": f"第{sid}段。第二句不应出现在摘要。",
            "why": f"影响链条{sid}",
            "market_reaction": f"市场反应{sid}",
            "watch_next": f"后续看点{sid}",
            "cat": "economy" if sid % 2 else "conflict",
            "tier": "deep" if sid < 16 else "brief",
            "place": "北京，中国",
            "published_at": None if sid == 5 else "2026-11-24T12:00:00Z",
        })
    return {
        "id": "2026-11-24-21",
        "generated": "2026-11-24T13:00:00Z",
        "headline": "总述 & 世界 <今天>",
        "top": [5, 2, 0, 1, 3],
        "stories": stories,
        "threads": [
            {"id": "test-thread", "name": "测试主线", "note": "这条线今天继续推进", "story_ids": [5, 2]}
        ],
    }


def test_build_rss_is_parseable_escaped_ordered_and_capped():
    doc = make_syndication_doc()
    xml = build_rss(doc)
    assert xml.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    assert "市场 &lt;&amp;&gt; 波动" in xml
    assert "#e=2026-11-24-21&amp;s=5" in xml

    root = ET.fromstring(xml)
    assert root.tag == "rss" and root.get("version") == "2.0"
    channel = root.find("channel")
    assert channel is not None
    assert channel.findtext("title") == "今日世界"
    assert channel.findtext("link") == "https://world.acity.me/"
    assert channel.findtext("description") == "总述 & 世界 <今天>"
    assert channel.findtext("language") == "zh-CN"
    assert parsedate_to_datetime(channel.findtext("lastBuildDate")).isoformat() == "2026-11-24T13:00:00+00:00"

    items = channel.findall("item")
    assert len(items) == 15
    ids = [int(item.findtext("guid").rsplit(":", 1)[1]) for item in items]
    assert ids[:5] == [5, 2, 0, 1, 3]

    first = items[0]
    assert first.findtext("title") == "市场 <&> 波动"
    assert first.findtext("link") == "https://world.acity.me/#e=2026-11-24-21&s=5"
    assert first.findtext("guid") == "2026-11-24-21:5"
    assert first.find("guid").get("isPermaLink") == "false"
    assert parsedate_to_datetime(first.findtext("pubDate")).isoformat() == "2026-11-24T13:00:00+00:00"  # first_seen 缺失回退 generated
    assert first.findtext("category") == "经济"
    description = first.findtext("description")
    for expected in ("<p>第5段。", "<strong>为什么重要</strong>：影响链条5", "<strong>市场反应</strong>：市场反应5",
                     "<strong>后续看点</strong>：后续看点5", "地点：北京，中国"):
        assert expected in description
    assert channel.find("{http://www.w3.org/2005/Atom}link").get("href") == "https://world.acity.me/data/feed.xml"

    second = items[1]
    assert second.findtext("title") == "事件2"
    doc["stories"][2]["first_seen"] = "2026-11-24T07:00:00Z"   # pubDate = 首次进入本站的时间，不是原始报道时间
    second = ET.fromstring(build_rss(doc)).findall("./channel/item")[1]
    assert parsedate_to_datetime(second.findtext("pubDate")).isoformat() == "2026-11-24T07:00:00+00:00"


def test_build_rss_includes_top_first_then_only_deep_stories():
    doc = make_syndication_doc(count=10)
    for story in doc["stories"]:
        if story["id"] >= 5:
            story["tier"] = "brief"
    doc["top"] = [8]  # top 里的 brief 仍优先收录；其余 brief 不补进来
    root = ET.fromstring(build_rss(doc))
    ids = [int(item.findtext("guid").rsplit(":", 1)[1]) for item in root.findall("./channel/item")]
    assert ids == [8, 0, 1, 2, 3, 4]


def test_build_llms_txt_contains_endpoints_edition_top_and_threads():
    text = build_llms_txt(make_syndication_doc())
    assert text.startswith("# 今日世界\n")
    for endpoint in ("latest.json", "index.json", "market-live.json", "calendar-live.json", "feed.xml"):
        assert f"data/{endpoint}" in text
        assert f"https://world.acity.me/data/{endpoint}" in text
    assert "- 版次 ID：`2026-11-24-21`" in text
    assert "更新时间：2026-11-24 21:00（北京时间）" in text
    assert "总述：总述 & 世界 <今天>" in text
    assert "## 今日五件大事" in text
    assert "[市场 <&> 波动](https://world.acity.me/#e=2026-11-24-21&s=5)" in text
    assert "北京，中国：第5段。" in text
    assert "第二句不应出现在摘要" not in text
    assert "## 核心主线" in text
    assert "**测试主线**（2 件事件）：这条线今天继续推进" in text


def test_write_syndication_atomically_writes_feed_and_llms(tmp_path: Path):
    result = write_syndication(tmp_path, make_syndication_doc())
    assert result == {"feed": str(tmp_path / "feed.xml"), "llms": str(tmp_path / "llms.txt")}
    assert ET.parse(tmp_path / "feed.xml").getroot().tag == "rss"
    assert "# 今日世界" in (tmp_path / "llms.txt").read_text(encoding="utf-8")
    assert stat.S_IMODE((tmp_path / "feed.xml").stat().st_mode) == 0o644
    assert stat.S_IMODE((tmp_path / "llms.txt").stat().st_mode) == 0o644
    assert not list(tmp_path.glob("*.tmp"))


def test_save_writes_syndication_and_schema_accepts_new_fields(tmp_path: Path):
    doc = make_edition()
    doc["stats"]["ok_feeds"] = ["Reuters", "彭博（中文）"]
    for index, story in enumerate(doc["stories"]):
        story["tier"] = "deep"
        story["published_at"] = "2026-11-23T22:00:00Z"
        story["market_reaction"] = "相关资产波动有限"
        story["watch_next"] = "继续关注官方表态"
        story["scores"] = {
            "importance": 90.0 - index,
            "heat": 80.0 - index,
            "heat_trend": "up" if index == 0 else "unknown",
            "heat_delta_pct": 22.5 if index == 0 else None,
        }
    assert validate.validate_edition(doc) == []

    (tmp_path / "feed.xml").write_text("old", encoding="utf-8")
    paths = ed.save(tmp_path, doc)
    assert paths["edition"] == str(tmp_path / "editions" / f"{doc['id']}.json")
    assert paths["latest"] == str(tmp_path / "latest.json")
    assert paths["feed"] == str(tmp_path / "feed.xml")
    assert paths["llms"] == str(tmp_path / "llms.txt")
    assert (tmp_path / "index.json").exists()
    assert ET.parse(paths["feed"]).getroot().tag == "rss"
    assert "old" not in (tmp_path / "feed.xml").read_text(encoding="utf-8")
    assert "# 今日世界" in Path(paths["llms"]).read_text(encoding="utf-8")
    assert stat.S_IMODE(Path(paths["feed"]).stat().st_mode) == 0o644
    assert stat.S_IMODE(Path(paths["llms"]).stat().st_mode) == 0o644
    assert not list(tmp_path.rglob("*.tmp"))

    saved = json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))
    assert saved["stats"]["ok_feeds"] == ["Reuters", "彭博（中文）"]
    assert saved["stories"][0]["scores"]["heat_trend"] == "up"
    assert validate.validate_edition(saved) == []


def test_syndication_module_stdlib_only_and_file_size_caps():
    path = PIPELINE / "jworld" / "syndication.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    stdlib = set(sys.stdlib_module_names)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots = [alias.name.split(".")[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "syndication.py 不应反向依赖 jworld 包"
            roots = [(node.module or "").split(".")[0]]
        else:
            continue
        for root in roots:
            assert root == "__future__" or root in stdlib, f"非标准库依赖 {root}"

    caps = {
        PIPELINE / "jworld" / "syndication.py": 250,
        PIPELINE / "jworld" / "edition.py": 430,
        PIPELINE / "jworld" / "__main__.py": 230,
    }
    for file, cap in caps.items():
        assert len(file.read_text(encoding="utf-8").splitlines()) <= cap


def test_rss_one_item_per_event_across_editions_within_24h(tmp_path):
    """同一件事 7 档版次只推一次（guid = event_key），近 24 小时往期独有的事件并进来，更早的或无 event_key 的旧版次不混。"""
    from jworld import edition as ed

    def doc(eid, gen, stories):
        return {"id": eid, "generated": gen, "headline": "h", "top": [s["id"] for s in stories], "stories": stories}

    old = doc("2026-11-27-12", "2026-11-27T04:00:00Z", [
        {"id": 0, "title": "旧写法", "event_key": "k-fcc", "first_seen": "2026-11-27T01:00:00Z", "cat": "tech"},
        {"id": 1, "title": "只在午间版", "event_key": "k-noon", "first_seen": "2026-11-27T04:00:00Z", "cat": "tech"}])
    stale = doc("2026-11-26-09", "2026-11-26T01:00:00Z", [{"id": 0, "title": "超过一天", "event_key": "k-old"}])
    legacy = doc("2026-11-27-09", "2026-11-27T01:00:00Z", [{"id": 0, "title": "旧版无 key"}])
    cur = doc("2026-11-27-15", "2026-11-27T07:00:00Z", [
        {"id": 0, "title": "新写法", "event_key": "k-fcc", "first_seen": "2026-11-27T01:00:00Z", "cat": "tech"}])
    for d in (old, stale, legacy, cur):
        ed.atomic_write_json(tmp_path / "editions" / f"{d['id']}.json", d)
    recent = ed.recent_editions(tmp_path, cur)
    assert [d["id"] for d in recent] == ["2026-11-27-12"]
    items = ET.fromstring(build_rss(cur, recent=recent)).findall("./channel/item")
    assert [(i.findtext("guid"), i.findtext("title")) for i in items] == [("k-fcc", "新写法"), ("k-noon", "只在午间版")]
    assert items[1].findtext("link").endswith("#e=2026-11-27-12&s=1")


def test_first_seen_carries_event_key_and_legacy_guid():
    from jworld import edition as ed

    prev = {"id": "2026-11-27-12", "generated": "2026-11-27T04:00:00Z",
            "stories": [{"id": 3, "first_seen": "2026-11-27T01:00:00Z", "event_key": "k1"}, {"id": 4}]}
    stories = [{"id": 0}, {"id": 1}, {"id": 2}]
    ed.apply_first_seen(stories, prev, {0: 3, 1: 4}, "2026-11-27T07:00:00Z")
    assert [s["event_key"] for s in stories] == ["k1", "2026-11-27-12:4", "2026-11-27T07:00:00Z#2"]
