from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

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


def parse_image_item(extra: str) -> dict:
    raw = f"""<?xml version="1.0"?>
    <rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
    <item><title>Image story</title><link>https://example.com/a</link>{extra}<pubDate>Sun, 22 Nov 2026 10:00:00 GMT</pubDate></item>
    </channel></rss>""".encode()
    feed = {"name": "Test", "url": "https://example.com/rss", "topic": "politics", "region": "europe"}
    return news.parse_feed(raw, feed, cutoff=datetime(2026, 11, 20, tzinfo=timezone.utc))[0]


def test_parse_feed_media_content_picks_widest_image():
    item = parse_image_item(
        '<media:content url="https://img.example.com/small.jpg" width="300" medium="image"/>'
        '<media:content url="https://img.example.com/large.jpg" width="1200" type="image/jpeg"/>'
    )
    assert item["image"] == "https://img.example.com/large.jpg"


def test_parse_feed_media_thumbnail_fallback():
    item = parse_image_item('<media:thumbnail url="https://img.example.com/thumb.jpg"/>')
    assert item["image"] == "https://img.example.com/thumb.jpg"


def test_parse_feed_image_enclosure_fallback():
    item = parse_image_item('<enclosure url="https://img.example.com/photo.jpg" type="image/jpeg"/>')
    assert item["image"] == "https://img.example.com/photo.jpg"


def test_parse_feed_img_inside_description_and_content_encoded():
    item = parse_image_item('<description><![CDATA[<p>Text</p><img src="https://img.example.com/desc.jpg">]]></description>')
    assert item["image"] == "https://img.example.com/desc.jpg"
    item = parse_image_item(
        '<description>Text</description><content:encoded><![CDATA[<p><img src="https://img.example.com/body.jpg"></p>]]></content:encoded>'
    )
    assert item["image"] == "https://img.example.com/body.jpg"


def test_parse_feed_omits_image_when_none_exists():
    item = parse_image_item("<description>Text without markup</description>")
    assert "image" not in item


def test_dedupe_titles():
    items = [
        {"title": "Iran says it will respond"},
        {"title": "Iran  says it will respond "},
        {"title": "Another story"},
    ]
    out = news.dedupe(items)
    assert [i["title"] for i in out] == ["Iran says it will respond", "Another story"]


def test_parse_feed_jsonp_data_list_and_feed_timezone():
    """央视 JSONP：剥 callback 壳，读 data.list/brief/focus_date，无时区时间按 feed tz 解析。"""
    payload = json.dumps({"data": {"total": 2, "list": [
        {"title": "国际快讯", "brief": "摘要", "url": "https://example.com/a", "focus_date": "2026-11-25 23:23:02"},
        {"title": "旧闻", "brief": "摘要", "url": "https://example.com/old", "focus_date": "2026-11-25 22:59:59"},
    ]}}, ensure_ascii=False).encode()
    raw = b"news(" + payload + b")"
    feed = {"name": "央视新闻", "url": "https://example.com/feed.jsonp", "topic": "politics", "region": "asia", "zh": True, "tz": "+08:00"}
    items = news.parse_feed(raw, feed, cutoff=datetime(2026, 11, 25, 15, 0, tzinfo=timezone.utc))
    assert len(items) == 1
    assert items[0]["title"] == "国际快讯"
    assert items[0]["summary"] == "摘要"
    assert items[0]["time"] == "2026-11-25T23:23:02+08:00"


def test_feed_timezone_does_not_override_explicit_offsets():
    tz = news.feed_tz({"tz": "+08:00"})
    assert tz is not None and tz.utcoffset(None) == timedelta(hours=8)
    assert news.parse_date("2026-11-25 23:23:02").isoformat() == "2026-11-25T23:23:02+00:00"
    assert news.parse_date("2026-11-25 23:23:02", tz).isoformat() == "2026-11-25T23:23:02+08:00"
    assert news.parse_date("2026-11-25T23:23:02+02:00", tz).isoformat() == "2026-11-25T23:23:02+02:00"


def test_load_feeds_dedupes_by_url_not_name(tmp_path):
    path = tmp_path / "feeds.json"
    path.write_text(json.dumps({"feeds": [
        {"name": "央视新闻", "url": "https://example.com/china.jsonp", "topic": "politics", "region": "asia", "zh": True, "tz": "+08:00"},
        {"name": "央视新闻", "url": "https://example.com/world.jsonp", "topic": "politics", "region": "asia", "zh": True, "tz": "+08:00"},
        {"name": "央视新闻", "url": "https://example.com/china.jsonp", "topic": "politics", "region": "asia", "zh": True, "tz": "+08:00"},
    ]}, ensure_ascii=False), encoding="utf-8")
    feeds = news.load_feeds(path)
    assert len(feeds) == 2
    assert [feed["name"] for feed in feeds] == ["央视新闻", "央视新闻"]
    assert feeds[0]["tz"] == "+08:00"


def test_default_feeds_include_bloomberg_wsj_and_drop_broken_urls():
    feeds = news.load_feeds()
    actual = {(feed["name"], feed["url"], feed["topic"], feed["region"]) for feed in feeds}
    expected = {
        ("Bloomberg", "https://feeds.bloomberg.com/markets/news.rss", "economy", "global"),
        ("Bloomberg", "https://feeds.bloomberg.com/politics/news.rss", "politics", "global"),
        ("Bloomberg", "https://feeds.bloomberg.com/economics/news.rss", "economy", "global"),
        ("Bloomberg", "https://feeds.bloomberg.com/technology/news.rss", "tech", "global"),
        ("Bloomberg", "https://news.google.com/rss/search?q=site%3Abloomberg.com%20china%20when%3A1d&hl=en-US&gl=US&ceid=US:en", "politics", "asia"),
        ("WSJ", "https://feeds.content.dowjones.io/public/rss/RSSWorldNews", "politics", "global"),
        ("WSJ", "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain", "economy", "americas"),
        ("WSJ", "https://feeds.content.dowjones.io/public/rss/WSJcomUSBusiness", "economy", "americas"),
    }
    assert expected <= actual
    urls = {feed["url"] for feed in feeds}
    assert "https://www.france24.com/en/rss" not in urls
    assert "https://mainichi.jp/rss/etc/english_latest.rss" not in urls
    assert "https://www.france24.com/en/americas/rss" in urls
    assert "https://www.france24.com/en/africa/rss" in urls
    assert "https://www.france24.com/en/asia-pacific/rss" in urls


def test_fetch_all_uses_rss_and_rolling_store_without_acity(monkeypatch, tmp_path):
    feed_url = "https://example.com/feed.xml"
    feeds_path = tmp_path / "feeds.json"
    feeds_path.write_text(json.dumps({"feeds": [
        {"name": "Test", "url": feed_url, "topic": "politics", "region": "global"},
    ]}), encoding="utf-8")
    now = datetime.now(timezone.utc)
    store_path = tmp_path / "headlines.json"
    store_path.write_text(json.dumps({"items": [{
        "title": "Carried store story", "source": "Old",
        "time": (now - timedelta(hours=5)).replace(microsecond=0).isoformat(),
    }]}), encoding="utf-8")
    monkeypatch.setenv("JW_NEWS_STORE", str(store_path))
    pub_date = format_datetime(now - timedelta(hours=1))
    rss = f"""<?xml version="1.0"?>
    <rss version="2.0"><channel><item>
      <title>Fresh RSS story</title><link>https://example.com/fresh</link><pubDate>{pub_date}</pubDate>
    </item></channel></rss>""".encode()
    requested = []

    class Resp:
        def read(self):
            return rss

    def fake_open(req, timeout=None):
        requested.append(req.full_url)
        return Resp()

    monkeypatch.setattr(news.urllib.request, "urlopen", fake_open)
    out = news.fetch_all(str(feeds_path))
    assert requested == [feed_url]
    assert all("news.acity.me" not in url for url in requested)
    assert set(out) == {"items", "feeds_total", "feeds_ok", "failed"}
    assert out["feeds_total"] == 1 and out["feeds_ok"] == 1 and out["failed"] == []
    assert [item["title"] for item in out["items"]] == ["Fresh RSS story", "Carried store story"]


def test_parse_feed_invalid_json_still_returns_empty():
    feed = {"name": "Test", "url": "https://example.com/json", "topic": "politics", "region": "asia"}
    assert news.parse_feed(b"{not-json", feed, datetime(2026, 11, 25, tzinfo=timezone.utc)) == []


def test_parse_feed_domestic_flash_endpoints():
    """新浪 / 东财 / 第一财经快讯：按 rows 路径取列表，「【标题】」取标题，链接模板补全，北京时间解析。"""
    cutoff = datetime(2026, 11, 28, 0, 0, tzinfo=timezone.utc)
    sina = json.dumps({"result": {"data": {"feed": {"list": [
        {"rich_text": "【央行开展逆回购操作】央行今日开展1000亿元逆回购。", "create_time": "2026-11-28 21:35:36",
         "docurl": "https://finance.sina.cn/7x24/a.html"}]}}}}, ensure_ascii=False).encode()
    rows = news.parse_feed(sina, {"name": "新浪财经·7x24", "zh": True, "tz": "+08:00", "rows": "result.data.feed.list"}, cutoff)
    assert rows[0]["title"] == "央行开展逆回购操作" and rows[0]["url"] == "https://finance.sina.cn/7x24/a.html"
    assert rows[0]["time"] == "2026-11-28T21:35:36+08:00"
    em = json.dumps({"data": {"sortEnd": "1", "fastNewsList": [
        {"title": "沪指收涨1%", "summary": "【沪指收涨1%】两市成交额超1万亿。", "code": "2026", "showTime": "2026-11-28 15:00:00"}]}},
        ensure_ascii=False).encode()
    rows = news.parse_feed(em, {"name": "东方财富·7x24", "zh": True, "tz": "+08:00", "rows": "data.fastNewsList",
                                "link": "https://finance.eastmoney.com/a/{code}.html"}, cutoff)
    assert rows[0]["title"] == "沪指收涨1%" and rows[0]["url"] == "https://finance.eastmoney.com/a/2026.html"
    yicai = json.dumps([{"NewsTitle": "水利部：强化防范", "NewsNotes": "水利部：强化防范", "CreateDate": "2026-11-28T21:33:00",
                         "pubDate": "2分钟前", "url": "/news/1.html"}], ensure_ascii=False).encode()
    rows = news.parse_feed(yicai, {"name": "第一财经", "zh": True, "tz": "+08:00", "link": "https://www.yicai.com{url}"}, cutoff)
    assert rows[0]["title"] == "水利部：强化防范" and rows[0]["url"] == "https://www.yicai.com/news/1.html"
    assert rows[0]["time"] == "2026-11-28T21:33:00+08:00"


def test_fetch_feed_pages_by_page_param(monkeypatch):
    """新浪 7x24 没有 next_cursor：按网址里的 page=1 往后翻页。"""
    seen = []

    class Resp:
        def __init__(self, body): self.body = body
        def read(self): return self.body

    def fake_open(req, timeout=None):
        seen.append(req.full_url)
        page = int(req.full_url.split("page=")[1].split("&")[0])
        row = {"rich_text": f"【第{page}页快讯标题】正文", "create_time": "2026-11-28 21:00:00"}
        return Resp(json.dumps({"result": {"data": {"feed": {"list": [row]}}}}, ensure_ascii=False).encode())

    monkeypatch.setattr(news.urllib.request, "urlopen", fake_open)
    feed = {"name": "新浪财经·7x24", "url": "https://x/feed?page=1&page_size=100", "zh": True, "tz": "+08:00",
            "rows": "result.data.feed.list", "pages": 3, "max_items": 300}
    items, err = news.fetch_feed(feed, datetime(2026, 11, 28, tzinfo=timezone.utc), 5)
    assert err is None and [i["title"] for i in items] == ["第1页快讯标题", "第2页快讯标题", "第3页快讯标题"]
    assert seen[1] == "https://x/feed?page=2&page_size=100"


def test_fetch_all_logs_failed_feed_names(monkeypatch, tmp_path):
    feeds_path = tmp_path / "feeds.json"
    feeds_path.write_text(json.dumps({"feeds": [
        {"name": "BrokenSSL", "url": "https://bad.example.com/rss", "topic": "politics", "region": "asia"},
    ]}), encoding="utf-8")
    logs = []
    monkeypatch.setattr(news, "log", lambda msg: logs.append(msg))
    monkeypatch.setattr(news.urllib.request, "urlopen", lambda req, timeout=None: (_ for _ in ()).throw(OSError("ssl")))
    out = news.fetch_all(str(feeds_path))
    assert out["feeds_ok"] == 0 and out["failed"] == ["BrokenSSL(OSError)"]
    assert any("BrokenSSL(OSError)" in line for line in logs)
