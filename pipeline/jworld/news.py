"""抓新闻标题：自选 RSS 源（feeds.json）+ news.acity.me 中文稿。"""

from __future__ import annotations

import concurrent.futures as cf
import html
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from . import config

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131 Safari/537.36"
)
ACITY_URL = "https://news.acity.me/search.json"
ACITY_BASE = "https://news.acity.me"
PER_FEED = 25
OPINION_PATHS = ("/commentary/", "/opinion/", "/editorial/", "/analysis/", "/column/")
OPINION_PREFIXES = ("commentary:", "opinion:", "editorial:", "analysis:", "column:")


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def clean(text: str | None) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return re.sub(r"\s+", " ", text).strip()


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        date = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return date if date.tzinfo else date.replace(tzinfo=timezone.utc)


def annotate(item: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    when = parse_date(item.get("time")) if item.get("time") else None
    item["hours_ago"] = round(max(0.0, (now - when).total_seconds() / 3600), 1) if when else None
    title = str(item.get("title") or "").strip().lower()
    url = str(item.get("url") or "").lower()
    item["is_opinion"] = any(path in url for path in OPINION_PATHS) or title.startswith(OPINION_PREFIXES)
    return item


def load_feeds(path: str | None = None) -> list[dict]:
    doc = json.loads((path or config.FEEDS_PATH).read_text(encoding="utf-8"))
    feeds = doc["feeds"] if isinstance(doc, dict) else doc
    out, seen = [], set()
    for feed in feeds:
        url = (feed.get("url") or "").strip()
        if not url.startswith("http") or url in seen:
            continue
        seen.add(url)
        out.append(
            {
                "name": feed.get("name") or url,
                "url": url,
                "topic": feed.get("topic") or "",
                "region": feed.get("region") or "global",
            }
        )
    return out


def parse_feed(raw: bytes, feed: dict, cutoff: datetime) -> list[dict]:
    root = ET.fromstring(raw)
    tag = lambda el: el.tag.split("}")[-1]  # noqa: E731
    items = []
    for el in root.iter():
        if tag(el) not in ("item", "entry"):
            continue
        fields = {tag(child): child for child in el}
        title = clean(fields["title"].text if "title" in fields else "")
        if not title:
            continue
        link = ""
        if "link" in fields:
            link = fields["link"].text or fields["link"].get("href", "")
        summary = ""
        for key in ("description", "summary", "content"):
            if key in fields and fields[key].text:
                summary = clean(fields[key].text)[:400]
                break
        date = None
        for key in ("pubDate", "published", "updated", "date"):
            if key in fields:
                date = parse_date(fields[key].text)
                if date:
                    break
        if date and date < cutoff:
            continue
        items.append(annotate(
            {
                "title": title,
                "summary": summary,
                "url": (link or "").strip(),
                "source": feed["name"],
                "zh": False,
                "time": date.isoformat() if date else None,
                "topic": feed.get("topic", ""),
                "region": feed.get("region", "global"),
            }
        ))
    return items[:PER_FEED]


def fetch_feed(feed: dict, cutoff: datetime, timeout: float) -> tuple[list[dict], str | None]:
    try:
        req = urllib.request.Request(feed["url"], headers={"User-Agent": UA})
        raw = urllib.request.urlopen(req, timeout=timeout).read()
        return parse_feed(raw, feed, cutoff), None
    except Exception as exc:  # 单源失败不算整轮失败
        return [], type(exc).__name__


def fetch_rss(
    feeds: list[dict] | None = None,
    hours: int | None = None,
    workers: int | None = None,
    timeout: float | None = None,
) -> dict:
    feeds = feeds if feeds is not None else load_feeds()
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours or config.NEWS_HOURS)
    workers = workers or config.NEWS_WORKERS
    timeout = timeout or config.NEWS_TIMEOUT
    items, failed, ok = [], [], 0
    with cf.ThreadPoolExecutor(max_workers=min(workers, max(len(feeds), 1))) as pool:
        futures = [pool.submit(fetch_feed, feed, cutoff, timeout) for feed in feeds]
        for feed, future in zip(feeds, futures):
            rows, err = future.result()
            if err or not rows:
                failed.append(f"{feed['name']}({err or 'empty'})")
                continue
            ok += 1
            items.extend(rows)
    return {
        "items": items,
        "feeds_total": len(feeds),
        "feeds_ok": ok,
        "failed": failed,
    }


def parse_acity(rows) -> list[dict]:
    """news.acity.me 的数组 → 本站统一的新闻条目，只取今天/昨天。"""
    out = []
    for row in rows if isinstance(rows, list) else []:
        title = clean(row.get("t"))
        when = (row.get("dt") or "").strip()
        if not title or not when.startswith(("今天", "昨天")):
            continue
        path = (row.get("u") or "").strip()
        out.append(annotate(
            {
                "title": title,
                "summary": clean(row.get("d"))[:400],
                "url": (ACITY_BASE + path) if path.startswith("/") else (ACITY_BASE + "/" + path if path else ""),
                "source": (row.get("s") or "news.acity.me").strip() + "（中文）",
                "zh": True,
                "time": None,
                "topic": "zh",
                "region": "global",
            }
        ))
    return out


def fetch_acity(timeout: float | None = None) -> list[dict]:
    """news.acity.me 上「今天 / 昨天」的中文稿。"""
    req = urllib.request.Request(ACITY_URL, headers={"User-Agent": UA})
    raw = urllib.request.urlopen(req, timeout=timeout or 30).read()
    return parse_acity(json.loads(raw))


def dedupe(items: list[dict]) -> list[dict]:
    seen, out = set(), []
    for item in items:
        key = re.sub(r"[\s\W_]+", "", item.get("title", "").lower())[:80]
        if key and key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def fetch_all(feeds_path: str | None = None) -> dict:
    """RSS + 中文稿；任何一边失败都不影响另一边。"""
    started = datetime.now(timezone.utc)
    feeds = load_feeds(feeds_path)
    rss = fetch_rss(feeds)
    items = list(rss["items"])
    zh_ok, zh_error = True, None
    try:
        zh = fetch_acity()
        items.extend(zh)
        _log(f"  news: news.acity.me 中文稿 {len(zh)} 条")
    except Exception as exc:
        zh_ok, zh_error = False, f"{type(exc).__name__}: {exc}"
        _log(f"  news: news.acity.me 失败 {zh_error}")
    items = dedupe(items)
    _log(
        f"  news: RSS {rss['feeds_ok']}/{rss['feeds_total']} 源，"
        f"标题 {len(rss['items'])} 条，去重后共 {len(items)} 条，"
        f"耗时 {(datetime.now(timezone.utc) - started).total_seconds():.0f}s"
    )
    return {
        "items": items,
        "feeds_total": rss["feeds_total"],
        "feeds_ok": rss["feeds_ok"],
        "failed": rss["failed"],
        "zh_ok": zh_ok,
        "zh_error": zh_error,
    }
