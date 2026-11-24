from __future__ import annotations

from datetime import datetime, timezone

from jworld import news

RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel>
<item>
  <title>Ceasefire talks resume in Cairo</title>
  <link>https://example.com/a</link>
  <description>&lt;p&gt;Talks &amp;quot;resumed&amp;quot; today.&lt;/p&gt;</description>
  <pubDate>Sun, 22 Nov 2026 10:00:00 GMT</pubDate>
</item>
<item>
  <title>Old story from last week</title>
  <link>https://example.com/old</link>
  <pubDate>Sun, 15 Nov 2026 10:00:00 GMT</pubDate>
</item>
</channel></rss>"""


def test_parse_feed_cuts_old_items():
    feed = {"name": "Test", "url": "https://example.com/rss", "topic": "politics", "region": "europe"}
    items = news.parse_feed(RSS, feed, cutoff=datetime(2026, 11, 20, tzinfo=timezone.utc))
    assert len(items) == 1
    item = items[0]
    assert item["title"] == "Ceasefire talks resume in Cairo"
    assert item["summary"] == 'Talks "resumed" today.'
    assert item["source"] == "Test" and item["zh"] is False
    assert item["region"] == "europe"


def test_parse_acity_filters_and_links():
    rows = [
        {"t": "今天的大事", "s": "新华网", "d": "摘要", "dt": "今天 19:00", "u": "/a/1/"},
        {"t": "昨天的大事", "s": "BBC 中文", "d": "", "dt": "昨天 08:00", "u": "/a/2/"},
        {"t": "上周的大事", "s": "x", "d": "", "dt": "11月18日", "u": "/a/3/"},
        {"t": "", "s": "x", "d": "", "dt": "今天 10:00", "u": "/a/4/"},
    ]
    items = news.parse_acity(rows)
    assert [i["title"] for i in items] == ["今天的大事", "昨天的大事"]
    assert items[0]["url"] == "https://news.acity.me/a/1/"
    assert items[0]["zh"] is True
    assert items[0]["source"] == "新华网（中文）"


def test_dedupe_titles():
    items = [
        {"title": "Iran says it will respond"},
        {"title": "Iran  says it will respond "},
        {"title": "Another story"},
    ]
    out = news.dedupe(items)
    assert [i["title"] for i in out] == ["Iran says it will respond", "Another story"]


def test_parse_world_feed_full_fields():
    """world-feed.json：真实 published_at → time/hours_ago，lead_zh 作摘要，title_en/is_china/topics 保留。"""
    doc = {
        "generated": "2026-11-24T11:05:00Z",
        "window_hours": 72,
        "items": [
            {
                "slug": "armenia-corridor",
                "source": "bloomberg",
                "source_name": "彭博",
                "url": "https://news.acity.me/a/armenia-corridor/",
                "canonical_url": "https://www.bloomberg.com/x",
                "published_at": "2026-11-24T03:12:00Z",
                "title_zh": "亚美尼亚启动美国支持的过境走廊项目",
                "title_en": "Armenia Begins Trump-Backed Project",
                "summary_zh": "一句话摘要",
                "lead_zh": "正文前两段译文，信息更全。",
                "is_china": False,
                "topics": ["Armenia", "Infrastructure"],
            },
            {"slug": "no-time", "source_name": "x", "title_zh": "没时间的条目"},  # 契约：必有 published_at
        ],
    }
    now = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)
    items = news.parse_world_feed(doc, now=now)
    assert len(items) == 1
    item = items[0]
    assert item["title"] == "亚美尼亚启动美国支持的过境走廊项目"
    assert item["title_en"] == "Armenia Begins Trump-Backed Project"
    assert item["time"] == "2026-11-24T03:12:00+00:00"
    assert 8.5 < item["hours_ago"] < 9.5
    assert item["summary"].startswith("正文前两段")  # lead_zh 优先于 summary_zh
    assert item["is_china"] is False and item["topics"] == ["Armenia", "Infrastructure"]
    assert item["zh"] is True


def test_parse_world_feed_summary_fallback_and_array_input():
    """lead_zh 缺时回退 summary_zh；接受顶层数组。"""
    items = news.parse_world_feed([{
        "source": "guardian", "published_at": "2026-11-24T05:00:00Z",
        "title_zh": "某事件", "summary_zh": "一句话摘要",
    }], now=datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc))
    assert items[0]["summary"] == "一句话摘要"
    assert items[0]["source"] == "guardian（中文）"
