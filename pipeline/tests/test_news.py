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
