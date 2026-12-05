"""抓新闻标题：自选 RSS 源（feeds.json）+ news.acity.me 中文稿。"""
from __future__ import annotations

import concurrent.futures as cf
import html
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone, tzinfo
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

from . import config
from .kit import log
from .news_roundup import is_roundup
from .news_store import merge_store

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131 Safari/537.36")
ACITY_URL = "https://news.acity.me/search.json"
ACITY_FEED_URL = "https://news.acity.me/world-feed.json"
ACITY_BASE = "https://news.acity.me"
PER_FEED = 25
OPINION_PATHS = ("/commentary/", "/opinion/", "/editorial/", "/analysis/", "/column/")
OPINION_PREFIXES = ("commentary:", "opinion:", "editorial:", "analysis:", "column:")
NOISE_RE = re.compile("|".join((
    r"\b(score|scores|fixtures?|standings?|live blog|live updates?)\b",
    r"\b(photo|photos|gallery|in pictures|week in review|weekly review)\b",
    r"\b(sports?|football|soccer|cricket|tennis|basketball|baseball)\b",
    r"(娱乐|八卦|直播|图片集锦|一周回顾|周报|推广|广告|赞助|促销)",
)), re.I)


def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif")
MEDIA_NS = "http://search.yahoo.com/mrss/"


def _xml_tag(el) -> str:
    return el.tag.split("}")[-1]


def _xml_ns(el) -> str:
    return el.tag[1:].split("}", 1)[0] if el.tag.startswith("{") else ""


def _abs_url(url: str | None, base: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    url = urllib.parse.urljoin(base, raw)
    return url if urllib.parse.urlparse(url).scheme in ("http", "https") else ""


def _image_ext(url: str) -> bool:
    return urllib.parse.urlparse(url).path.lower().endswith(IMG_EXTS)


class _FirstImgParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.src = ""

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "img" and not self.src:
            self.src = dict(attrs).get("src") or ""


def _first_img_src(markup: str | None) -> str:
    parser = _FirstImgParser()
    parser.feed(markup or "")
    return parser.src


def _width(el) -> int:
    try:
        return int(el.get("width") or 0)
    except ValueError:
        return 0


def _feed_image(item, base: str) -> str:
    nodes = list(item.iter())
    media = []
    for el in nodes:
        if _xml_ns(el) != MEDIA_NS or _xml_tag(el) != "content":
            continue
        url = _abs_url(el.get("url"), base)
        kind = (el.get("type") or "").lower()
        if url and ((el.get("medium") or "").lower() == "image" or kind.startswith("image/") or _image_ext(url)):
            media.append((_width(el), url))
    if media:
        return max(media, key=lambda row: row[0])[1]
    for el in nodes:
        if _xml_ns(el) == MEDIA_NS and _xml_tag(el) == "thumbnail":
            url = _abs_url(el.get("url"), base)
            if url:
                return url
    for el in nodes:
        if _xml_tag(el) == "enclosure" and (el.get("type") or "").lower().startswith("image/"):
            url = _abs_url(el.get("url"), base)
            if url:
                return url
    for key in ("description", "encoded"):
        for el in nodes:
            if _xml_tag(el) == key and el.text:
                url = _abs_url(_first_img_src(el.text), base)
                if url:
                    return url
    return ""


def parse_date(value: str | int | float | None, default_tz: tzinfo | None = None) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        ts = float(value) / (1000.0 if abs(float(value)) > 1e11 else 1.0)
        try:
            return datetime.fromtimestamp(ts, timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None
    text = str(value).strip()
    if text.isdigit():
        return parse_date(int(text))
    try:
        date = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            date = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    return date if date.tzinfo else date.replace(tzinfo=default_tz or timezone.utc)


def annotate(item: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    when = parse_date(item.get("time")) if item.get("time") else None
    item["hours_ago"] = round(max(0.0, (now - when).total_seconds() / 3600), 1) if when else None
    title, url = str(item.get("title") or "").strip().lower(), str(item.get("url") or "").lower()
    item["is_opinion"] = any(path in url for path in OPINION_PATHS) or title.startswith(OPINION_PREFIXES)
    item["is_roundup"] = is_roundup(item.get("title") or "", item.get("summary") or "")
    if not item["is_roundup"] and item.get("title_en"):
        item["is_roundup"] = is_roundup(item.get("title_en") or "")
    return item


def is_noise(title: str, summary: str = "") -> bool:
    return bool(NOISE_RE.search(f"{title} {summary}"))


def load_feeds(path: str | None = None) -> list[dict]:
    doc = json.loads((path or config.FEEDS_PATH).read_text(encoding="utf-8"))
    out, seen = [], set()
    for feed in doc["feeds"] if isinstance(doc, dict) else doc:
        url = (feed.get("url") or "").strip()
        if not url.startswith("http") or url in seen:
            continue
        seen.add(url)
        out.append({
            "name": feed.get("name") or url, "url": url, "topic": feed.get("topic") or "",
            "region": feed.get("region") or "global", "zh": bool(feed.get("zh")), "tz": feed.get("tz"),
            "pages": int(feed.get("pages") or 1),  # 快讯接口按 next_cursor 往前翻几页
            "max_items": int(feed.get("max_items") or PER_FEED),
            "rows": feed.get("rows"),  # JSON 快讯接口的列表路径，如 result.data.feed.list
            "link": feed.get("link"),  # 链接模板，如 https://finance.eastmoney.com/a/{code}.html
        })
    return out


def feed_tz(feed: dict) -> tzinfo | None:
    raw = str(feed.get("tz") or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat("2000-01-01T00:00:00" + raw.replace("Z", "+00:00")).tzinfo
    except ValueError:
        return None


def json_payload(raw: bytes):
    try:
        text = raw.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        return None
    if not text.startswith(("{", "[")):
        match = re.match(r"^[\w$.]+\s*\(\s*(.*)\s*\)\s*;?\s*$", text, re.S)
        if not match:
            return None
        text = match.group(1).strip()
    if not text.startswith(("{", "[")):
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _json_rows(doc, feed: dict):
    for key in (feed.get("rows") or "").split(".") if feed.get("rows") else ():
        doc = doc.get(key) if isinstance(doc, dict) else None
    rows = doc if isinstance(doc, list) else (doc or {}).get("data") or (doc or {}).get("items") or []
    if isinstance(rows, dict):
        rows = rows.get("items") or rows.get("list") or rows.get("diff") or list(rows.values())
    return list(rows.values()) if isinstance(rows, dict) else (rows if isinstance(rows, list) else [])


def parse_feed(raw: bytes, feed: dict, cutoff: datetime) -> list[dict]:
    # A few free domestic finance endpoints return a JSON array/object rather than RSS.
    default_tz = feed_tz(feed)
    doc = json_payload(raw)
    if doc is None and raw.lstrip().startswith((b"{", b"[")):
        return []
    if doc is not None:
        result = []
        for row in _json_rows(doc, feed):
            if not isinstance(row, dict):
                continue
            content = clean(row.get("content_text") or row.get("summary") or row.get("description") or row.get("brief")
                            or row.get("content") or row.get("NewsNotes") or row.get("rich_text"))
            title = clean(row.get("title") or row.get("name") or row.get("f14") or row.get("NewsTitle"))
            bracket = re.match(r"【([^】]{4,80})】", content or "")
            if not title and bracket:  # 新浪 / 东财快讯常以「【标题】正文」开头
                title = bracket.group(1)
            if not title and content:  # 快讯常无独立标题，取首句或前 60 字作标题
                title = (re.split(r"[。！？\n]", content, maxsplit=1)[0].strip() or content)[:80]
            url = str(row.get("url") or row.get("uri") or row.get("link") or row.get("docurl") or "").strip()
            if feed.get("link"):
                url = feed["link"].format_map({**row, "url": url})
            date = parse_date(row.get("display_time") or row.get("CreateDate") or row.get("showTime")
                              or row.get("create_time") or row.get("pubDate") or row.get("published")
                              or row.get("focus_date") or row.get("time"), default_tz)
            summary = content[:400] if content != title else ""
            if not title or (date and date < cutoff) or is_noise(title, summary):
                continue
            result.append(annotate({
                "title": title, "summary": summary, "url": url, "source": feed["name"],
                "zh": bool(feed.get("zh")), "time": date.isoformat() if date else None,
                "topic": feed.get("topic", ""), "region": feed.get("region", "global"),
            }))
        return result[:feed.get("max_items") or PER_FEED]

    items = []
    for el in ET.fromstring(raw).iter():
        if _xml_tag(el) not in ("item", "entry"):
            continue
        fields = {_xml_tag(child): child for child in el}
        title = clean(fields["title"].text if "title" in fields else "")
        if not title:
            continue
        link = (fields["link"].text or fields["link"].get("href", "")) if "link" in fields else ""
        summary = ""
        for key in ("description", "summary", "content"):
            if key in fields and fields[key].text:
                summary = clean(fields[key].text)[:400]
                break
        if is_noise(title, summary):
            continue
        date = None
        for key in ("pubDate", "published", "updated", "date"):
            if key in fields:
                date = parse_date(fields[key].text, default_tz)
                if date:
                    break
        if date and date < cutoff:
            continue
        item = {
            "title": title, "summary": summary, "url": (link or "").strip(), "source": feed["name"],
            "zh": bool(feed.get("zh")), "time": date.isoformat() if date else None,
            "topic": feed.get("topic", ""), "region": feed.get("region", "global"),
        }
        image = _feed_image(el, feed.get("url") or "")
        if image:
            item["image"] = image
        items.append(annotate(item))
    return items[:feed.get("max_items") or PER_FEED]


class _SnippetParser(HTMLParser):
    _skip = {"script", "style", "nav", "header", "footer", "aside", "form", "noscript", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() in self._skip:
            self.depth += 1

    def handle_endtag(self, tag):
        if tag.lower() in self._skip and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if not self.depth and (text := clean(data)):
            self.parts.append(text)


def fetch_article_snippet(url: str, max_chars: int = 800, timeout: float = 8.0) -> str:
    """Best-effort extraction of readable article text using only stdlib."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        parser = _SnippetParser()
        parser.feed(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace"))
        return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()[:max(0, max_chars)]
    except Exception:
        return ""


def _next_cursor(raw: bytes, cutoff: datetime) -> str | None:
    """快讯 JSON（华尔街见闻 lives）的 data.next_cursor 是秒级时间戳；早于 cutoff 就不必再翻。"""
    doc = json_payload(raw)
    cursor = (doc.get("data") or {}).get("next_cursor") if isinstance(doc, dict) and isinstance(doc.get("data"), dict) else None
    when = parse_date(cursor) if cursor else None
    return str(cursor) if when and when >= cutoff else None


def fetch_feed(feed: dict, cutoff: datetime, timeout: float) -> tuple[list[dict], str | None]:
    """国内快讯源只给最新一页（约 1–4 小时）：配了 pages 的按 next_cursor（或网址里的 page=1）往前翻，补满 NEWS_HOURS 窗口。"""
    try:
        items, url = [], feed["url"]
        for n in range(max(1, int(feed.get("pages") or 1))):
            raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=timeout).read()
            items.extend(parse_feed(raw, feed, cutoff))
            cursor = _next_cursor(raw, cutoff)
            if cursor:
                url = f"{feed['url']}&cursor={cursor}"
            elif "page=1&" in feed["url"]:
                url = feed["url"].replace("page=1&", f"page={n + 2}&", 1)
            else:
                break
        return items[:feed.get("max_items") or PER_FEED], None
    except Exception as exc:  # 单源失败不算整轮失败；已翻到的页照样用
        return (items, None) if items else ([], type(exc).__name__)


def fetch_rss(feeds: list[dict] | None = None, hours: int | None = None,
              workers: int | None = None, timeout: float | None = None) -> dict:
    feeds = feeds if feeds is not None else load_feeds()
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours or config.NEWS_HOURS)
    workers, timeout = workers or config.NEWS_WORKERS, timeout or config.NEWS_TIMEOUT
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
    return {"items": items, "feeds_total": len(feeds), "feeds_ok": ok, "failed": failed}


def parse_acity(rows) -> list[dict]:
    """news.acity.me 的数组 → 本站统一的新闻条目，只取今天/昨天。"""
    out = []
    for row in rows if isinstance(rows, list) else []:
        title, when = clean(row.get("t")), (row.get("dt") or "").strip()
        if not title or not when.startswith(("今天", "昨天")):
            continue
        path = (row.get("u") or "").strip()
        out.append(annotate({
            "title": title, "summary": clean(row.get("d"))[:400],
            "url": (ACITY_BASE + path) if path.startswith("/") else (ACITY_BASE + "/" + path if path else ""),
            "source": (row.get("s") or "news.acity.me").strip() + "（中文）",
            "zh": True, "time": None, "topic": "zh", "region": "global",
        }))
    return out


def parse_world_feed(doc, now: datetime | None = None, max_hours: float | None = None) -> list[dict]:
    """world-feed.json → 统一新闻条目：真实 published_at、title_en、lead_zh、is_china、topics。
    max_hours：发布时间早于 now − max_hours 的条目直接丢弃（world-feed 窗口 72h，挡 45h/72h 旧闻）。"""
    rows = doc.get("items") if isinstance(doc, dict) else doc
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(hours=float(max_hours)) if max_hours is not None else None
    out = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        title, published = clean(row.get("title_zh")), parse_date(row.get("published_at"))
        if not title or not published or (cutoff is not None and published < cutoff):
            continue  # 契约要求必有 published_at；缺时间线/超窗口的素材不进流水线
        source = (row.get("source_name") or row.get("source") or "news.acity.me").strip()
        url = (row.get("url") or row.get("canonical_url") or "").strip()
        out.append(annotate({
            "title": title, "title_en": clean(row.get("title_en")),
            "summary": (clean(row.get("lead_zh")) or clean(row.get("summary_zh")))[:900],
            "url": url if url.startswith("http") else "", "source": source + "（中文）", "zh": True,
            "time": published.isoformat(), "topic": "zh", "region": "global",
            "is_china": bool(row.get("is_china")), "topics": [str(t) for t in row.get("topics") or []],
        }, now=now))
    return out


def fetch_acity(timeout: float | None = None) -> dict:
    """news.acity.me 中文稿：优先 world-feed.json（带真实发布时间），失败回退 search.json。"""
    timeout = timeout or 30
    try:
        req = urllib.request.Request(ACITY_FEED_URL, headers={"User-Agent": UA})
        doc = json.loads(urllib.request.urlopen(req, timeout=timeout).read())
        raw_rows = doc.get("items") if isinstance(doc, dict) else doc
        max_h = config.NEWS_HOURS + config.WORLD_FEED_GRACE_HOURS
        items = parse_world_feed(doc, max_hours=max_h)
        if items:
            log(f"  news: world-feed.json {len(items)} 条（含发布时间）")
            return {"items": items, "feed": "world-feed"}
        if isinstance(raw_rows, list) and raw_rows and parse_world_feed(doc):
            log(f"  news: world-feed.json 正常但近 {max_h:g}h 无新条目，不回退无时间戳的 search.json")
            return {"items": [], "feed": "world-feed"}
        log("  news: world-feed.json 无有效条目，回退 search.json")
    except Exception as exc:
        log(f"  news: world-feed.json 不可用（{type(exc).__name__}: {exc}），回退 search.json")
    req = urllib.request.Request(ACITY_URL, headers={"User-Agent": UA})
    return {"items": parse_acity(json.loads(urllib.request.urlopen(req, timeout=timeout).read())), "feed": "search"}


def dedupe(items: list[dict]) -> list[dict]:
    seen, out = set(), []
    for item in items:
        key = re.sub(r"[\s\W_]+", "", item.get("title", "").lower())[:80]
        if key and key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def fetch_all(feeds_path: str | None = None, keep_terms=None) -> dict:
    """RSS + 中文稿；任何一边失败都不影响另一边。"""
    started = datetime.now(timezone.utc)
    rss = fetch_rss(load_feeds(feeds_path))
    items = list(rss["items"])
    zh_ok, zh_error, zh_feed = True, None, None
    try:
        zh = fetch_acity()
        zh_feed = zh.get("feed")
        items.extend(zh["items"])
        log(f"  news: news.acity.me 中文稿 {len(zh['items'])} 条（{zh_feed}）")
    except Exception as exc:
        zh_ok, zh_error = False, f"{type(exc).__name__}: {exc}"
        log(f"  news: news.acity.me 失败 {zh_error}")
    items = dedupe(items)
    # 国内源只给最新一页：把上几轮抓到、本轮已滚出源但仍在窗口内的标题合并回来
    carried = [annotate(item) for item in merge_store(items, keep_terms=keep_terms)]
    items = dedupe(items + carried)
    log(f"  news: RSS {rss['feeds_ok']}/{rss['feeds_total']} 源，标题 {len(rss['items'])} 条，"
        f"滚动库补回 {len(carried)} 条，去重后共 {len(items)} 条，"
        f"耗时 {(datetime.now(timezone.utc) - started).total_seconds():.0f}s")
    return {"items": items, "feeds_total": rss["feeds_total"], "feeds_ok": rss["feeds_ok"],
            "failed": rss["failed"], "zh_ok": zh_ok, "zh_error": zh_error, "zh_feed": zh_feed}
