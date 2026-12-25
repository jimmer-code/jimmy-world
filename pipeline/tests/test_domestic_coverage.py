"""国内报道覆盖与国内大事保底席（2026-11-27 国常会「国家队」稳市漏收复盘）。

漏收原因：国内源只给最新一页（1–3 小时），中午的大事到 15:00 / 18:00 已滚出源；
A 股大涨那条只靠路透 / 金融时报 / CNA 撑着，又以 0.9–1.2 分之差落出五件大事。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from jworld import news
from jworld.news_store import merge_store
from jworld.stories import name_thread_causes, pick_top

NOW = datetime(2026, 11, 27, 10, tzinfo=timezone.utc)


def lives_page(start_ts: int, n: int, cursor: int | None) -> bytes:
    items = [{"content_text": f"快讯{start_ts - i * 60}。正文", "display_time": start_ts - i * 60} for i in range(n)]
    return json.dumps({"data": {"items": items, "next_cursor": cursor}}).encode()


def test_lives_feed_follows_cursor_until_cutoff(monkeypatch):
    now = int(NOW.timestamp())
    pages = {
        "https://x.test/lives?limit=100": lives_page(now, 100, now - 100 * 60),
        f"https://x.test/lives?limit=100&cursor={now - 100 * 60}": lives_page(now - 100 * 60, 100, now - 30 * 3600),
    }
    seen = []

    class Resp:
        def __init__(self, raw):
            self.raw = raw

        def read(self):
            return self.raw

    def fake_urlopen(req, timeout=0):
        seen.append(req.full_url)
        return Resp(pages[req.full_url])

    monkeypatch.setattr(news.urllib.request, "urlopen", fake_urlopen)
    feed = {"name": "华尔街见闻·A股快讯", "url": "https://x.test/lives?limit=100", "zh": True, "pages": 3, "max_items": 200}
    items, err = news.fetch_feed(feed, NOW - timedelta(hours=24), timeout=5)
    assert err is None and len(items) == 200
    # 第二页的 next_cursor 已早于 24 小时窗口，不再翻第三页
    assert seen == ["https://x.test/lives?limit=100", f"https://x.test/lives?limit=100&cursor={now - 100 * 60}"]
    # 没配 pages 的源维持老行为：一页、最多 25 条
    seen.clear()
    items, _ = news.fetch_feed({"name": "x", "url": "https://x.test/lives?limit=100", "zh": True}, NOW - timedelta(hours=24), timeout=5)
    assert len(seen) == 1 and len(items) == news.PER_FEED


def test_wscn_feeds_configured_to_page():
    wscn = [f for f in news.load_feeds() if f["name"].startswith("华尔街见闻")]
    assert wscn and all(f["pages"] >= 2 and f["max_items"] >= 200 and "limit=100" in f["url"] for f in wscn)


def test_rolling_store_carries_items_that_scrolled_off(tmp_path):
    path = tmp_path / "headlines.json"
    noon = [{"title": "国常会：强化国家队稳市作用", "source": "中国新闻网", "time": "2026-11-27T04:30:00+00:00"},
            {"title": "无时间戳的快讯", "source": "界面新闻", "time": None}]
    assert merge_store(noon, now=NOW - timedelta(hours=6), path=path) == []
    later = [{"title": "晚间新稿", "source": "中国新闻网", "time": "2026-11-27T09:50:00+00:00"}]
    carried = merge_store(later, now=NOW, path=path)
    assert {c["title"] for c in carried} == {"国常会：强化国家队稳市作用", "无时间戳的快讯"}
    assert later[0]["first_seen"] == NOW.isoformat()
    # 超出 NEWS_HOURS 的不再补回，也从库里清掉
    assert merge_store([], now=NOW + timedelta(hours=25), path=path) == []
    assert json.loads(path.read_text())["items"] == []


def test_rolling_store_disabled_under_pytest_by_default(monkeypatch):
    monkeypatch.delenv("JW_NEWS_STORE", raising=False)
    assert merge_store([{"title": "x", "source": "y"}], now=NOW) == []


def story(sid, imp, iso3="USA", thread=None, **kw):
    return {"id": sid, "imp": 8, "scores": {"importance": imp}, "sources_unique": 3, "iso3": iso3, "thread": thread, **kw}


def test_domestic_slot_replaces_fifth_when_top_has_no_china_story():
    # 2026-11-27-18 的真实分数：A 股大涨 80.8 落在第五名 81.7 之后
    stories = [story(0, 96.6), story(1, 88.8, thread="mideast"), story(2, 86.9), story(3, 86.6, thread="eu"),
               story(6, 81.7, thread="ai"), story(7, 80.8, iso3="CHN", thread="ashare"), story(18, 67.1, iso3="CHN")]
    assert pick_top(stories, perspective="china") == [0, 1, 2, 3, 7]
    assert pick_top(stories, perspective="world") == [0, 1, 2, 3, 6]  # 世界视角无国内保底


def test_domestic_slot_respects_threshold_existing_china_and_threads():
    weak = [story(i, 90 - i) for i in range(5)] + [story(9, 74.0, iso3="CHN")]
    assert pick_top(weak, perspective="china") == [0, 1, 2, 3, 4]  # 国内事件不到 75 分不保底
    has_cn = [story(0, 95, iso3="CHN")] + [story(i, 90 - i) for i in range(1, 6)] + [story(9, 80, iso3="CHN")]
    assert pick_top(has_cn, perspective="china") == [0, 1, 2, 3, 4]  # 前五已有国内事件不动
    clash = [story(i, 90 - i, thread=f"t{i}") for i in range(5)] + [story(9, 80, iso3="CHN", thread="t1"), story(8, 78, iso3="CHN")]
    assert pick_top(clash, perspective="china") == [0, 1, 2, 3, 8]  # 同主线已占席位的国内事件跳过，换下一件


class FakeCause:
    concurrency = 2

    def __init__(self, reply):
        self.reply, self.tags = reply, []

    def chat_json(self, system, user, tag=""):
        self.tags.append(tag)
        return self.reply


def cause_stories():
    return [
        {"id": 7, "cat": "economy", "thread": "ashare-rally", "title": "A股科技股大涨科创50涨4.2%",
         "brief": "北京时间11月27日收盘，科创50涨4.2%。", "why": "科技股领涨。", "scores": {"importance": 82.9}},
        {"id": 20, "cat": "economy", "thread": "ashare-rally", "title": "国常会部署资本市场改革首提国家队",
         "brief": "国务院常务会议首次提出发挥国家队稳市作用。", "why": "", "scores": {"importance": 73.1}},
        {"id": 3, "cat": "politics", "thread": "eu", "title": "欧盟峰会", "brief": "", "why": "", "scores": {"importance": 86}},
    ]


def test_top_market_story_names_same_thread_policy_cause():
    stories = cause_stories()
    client = FakeCause({"id": 7, "cause_id": 20, "brief": "国常会首提国家队稳市后，北京时间11月27日收盘科创50涨4.2%。",
                        "why": "政策托底预期推动资金回流科技股。"})
    assert name_thread_causes(client, stories, top=[3, 7]) == 1
    assert stories[0]["brief"].startswith("国常会首提国家队稳市") and stories[0]["why"].startswith("政策托底")
    assert client.tags == ["D-cause-7"]  # 非经济卡、无同主线卡的不调用


def test_cause_rewrite_rejected_on_new_figures_or_no_cause():
    stories = cause_stories()
    bad = FakeCause({"id": 7, "cause_id": 20, "brief": "国常会后科创50涨5.8%，成交额2.1万亿元。", "why": ""})
    assert name_thread_causes(bad, stories, top=[7]) == 0 and stories[0]["brief"] == "北京时间11月27日收盘，科创50涨4.2%。"
    none = FakeCause({"id": 7, "cause_id": None, "brief": "", "why": ""})
    assert name_thread_causes(none, stories, top=[7]) == 0


def test_cause_rewrite_skipped_when_no_policy_sibling_or_already_has_cause():
    no_policy = [
        {"id": 1, "cat": "economy", "thread": "t1", "title": "美股反弹", "brief": "纳指涨1%。", "why": "科技股走强。", "scores": {"importance": 85}},
        {"id": 2, "cat": "economy", "thread": "t1", "title": "芯片股领涨", "brief": "半导体板块上涨。", "why": "", "scores": {"importance": 75}},
    ]
    c1 = FakeCause({"id": 1, "cause_id": 2, "brief": "x", "why": "y"})
    assert name_thread_causes(c1, no_policy, top=[1]) == 0 and c1.tags == []

    already = cause_stories()
    already[0]["brief"] = "国常会表态后，科创50涨4.2%。"
    c2 = FakeCause({"id": 7, "cause_id": 20, "brief": "x", "why": "y"})
    assert name_thread_causes(c2, already, top=[7]) == 0 and c2.tags == []
