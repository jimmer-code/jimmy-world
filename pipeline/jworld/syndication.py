"""生成静态 RSS 2.0（feed.xml）与 Agent 清单（llms.txt）。只用 Python 标准库。"""

from __future__ import annotations

import os
import re
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from html import escape
from pathlib import Path

MAX_RSS_ITEMS = 15          # 每一版取 top + deep 最多 15 条
MAX_FEED_ITEMS = 60         # 合并近 24 小时后整个 feed 的上限
DEFAULT_SITE_URL = "https://world.acity.me"
BEIJING = timezone(timedelta(hours=8))
ATOM_NS = "http://www.w3.org/2005/Atom"
CAT_ZH = {"conflict": "冲突", "politics": "政治", "economy": "经济", "tech": "科技",
          "disaster": "灾害", "society": "社会", "science": "科学"}
ET.register_namespace("atom", ATOM_NS)


def _xml_text(value) -> str:
    """去掉 XML 1.0 不允许的控制字符；其余转义交给 ElementTree。"""
    out = []
    for char in str(value or ""):
        code = ord(char)
        if code in (9, 10, 13) or 32 <= code <= 0xD7FF or 0xE000 <= code <= 0xFFFD or code >= 0x10000:
            out.append(char)
    return "".join(out)


def _inline(value) -> str:
    return re.sub(r"\s+", " ", _xml_text(value)).strip()


def _parse_dt(value) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _rfc2822(*values) -> str:
    for value in values:
        when = _parse_dt(value)
        if when:
            return format_datetime(when.astimezone(timezone.utc), usegmt=True)
    return ""


def _beijing_minute(value) -> str:
    when = _parse_dt(value)
    if not when:
        return "未知"
    return when.astimezone(BEIJING).strftime("%Y-%m-%d %H:%M")


def _site(site_url: str | None) -> str:
    return str(site_url or DEFAULT_SITE_URL).strip().rstrip("/") or DEFAULT_SITE_URL


def _sub(parent, tag: str, text) -> object:
    node = ET.SubElement(parent, tag)
    node.text = _xml_text(text)
    return node


def _stories(edition: dict) -> list[dict]:
    return [row for row in (edition or {}).get("stories") or [] if isinstance(row, dict)]


def _rss_stories(edition: dict) -> list[dict]:
    """top 在前、其余 deep 补足，按 id 去重。"""
    stories = _stories(edition)
    by_id = {story.get("id"): story for story in stories}
    picks: dict = {}
    for story in [by_id.get(i) for i in (edition or {}).get("top") or []] + [s for s in stories if s.get("tier") == "deep"]:
        if story:
            picks.setdefault(story.get("id"), story)
    return list(picks.values())[:MAX_RSS_ITEMS]


def _story_link(site: str, edition_id: str, story: dict) -> str:
    return f"{site}/#e={edition_id}&s={story.get('id')}"


def _description(story: dict) -> str:
    """HTML 正文（阅读器按 HTML 渲染，段落不会挤成一团）；文字先转义再拼标签。"""
    parts = []
    brief = _inline(story.get("brief"))
    if brief:
        parts.append(f"<p>{escape(brief, quote=False)}</p>")
    for key, label in (("why", "为什么重要"), ("market_reaction", "市场反应"), ("watch_next", "后续看点")):
        text = _inline(story.get(key))
        if text:
            parts.append(f"<p><strong>{label}</strong>：{escape(text, quote=False)}</p>")
    place = _inline(story.get("place") or story.get("country"))
    if place:
        parts.append(f"<p><small>地点：{escape(place, quote=False)}</small></p>")
    return "".join(parts)


def _guid(edition_id: str, story: dict) -> str:
    """跨版次稳定：同一件事沿用 event_key，7 档版次只推一次；旧版次没有 event_key 时退回「版次:序号」。"""
    return str(story.get("event_key") or f"{edition_id}:{story.get('id')}")


def feed_items(edition: dict, recent: list[dict] | None = None) -> list[tuple[str, str, dict]]:
    """本版（top 在前）+ 近 24 小时往期版次（新的在前）的 (guid, 版次 id, 事件)；同一 guid 只留最新一版的写法。"""
    seen: set[str] = set()
    rows: list[tuple[str, str, dict]] = []
    for doc in [edition or {}, *(recent or [])]:
        edition_id = str(doc.get("id") or "")
        for story in _rss_stories(doc):
            guid = _guid(edition_id, story)
            if guid not in seen:
                seen.add(guid)
                rows.append((guid, edition_id, story))
    return rows[:MAX_FEED_ITEMS]


def build_rss(edition: dict, site_url: str = DEFAULT_SITE_URL, recent: list[dict] | None = None) -> str:
    """近 24 小时各版 top 优先、deep 补足的事件合成一个 RSS 2.0：一件事一条，guid 跨版次稳定。"""
    site = _site(site_url)
    root = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(root, "channel")
    _sub(channel, "title", "今日世界")
    _sub(channel, "link", site + "/")
    ET.SubElement(channel, f"{{{ATOM_NS}}}link",
                  {"href": f"{site}/data/feed.xml", "rel": "self", "type": "application/rss+xml"})
    _sub(channel, "description", (edition or {}).get("headline") or "今日世界上发生了什么")
    _sub(channel, "language", "zh-CN")
    built = _rfc2822((edition or {}).get("generated"))
    if built:
        _sub(channel, "lastBuildDate", built)
    for guid_text, edition_id, story in feed_items(edition or {}, recent):
        item = ET.SubElement(channel, "item")
        _sub(item, "title", story.get("title") or "未命名事件")
        _sub(item, "link", _story_link(site, edition_id, story))
        guid = ET.SubElement(item, "guid", {"isPermaLink": "false"})
        guid.text = _xml_text(guid_text)
        # 首次进入本站的时间：原始报道时间可能早一天，阅读器里会被排到后面像旧闻
        published = _rfc2822(story.get("first_seen"), (edition or {}).get("generated"))
        if published:
            _sub(item, "pubDate", published)
        if story.get("cat"):
            _sub(item, "category", CAT_ZH.get(story.get("cat"), story.get("cat")))
        _sub(item, "description", _description(story))

    ET.indent(root, space="  ")
    xml = ET.tostring(root, encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + xml + "\n"


def _md(value) -> str:
    text = _inline(value)
    return text.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def _md_table(value) -> str:
    return _md(value).replace("|", "\\|")


def _one_sentence(value) -> str:
    text = _inline(value)
    match = re.match(r"^[^。！？!?]*[。！？!?]?", text)
    return match.group(0).strip() if match else text


def build_llms_txt(edition: dict, site_url: str = DEFAULT_SITE_URL) -> str:
    """按 llms.txt 约定生成面向 Agent 的 Markdown 站点清单。"""
    site = _site(site_url)
    edition_id = str((edition or {}).get("id") or "")
    generated = (edition or {}).get("generated")
    lines = [
        "# 今日世界",
        "",
        "> 今日世界是一份以亚洲为中心的每日全球要闻静态站：交互式地球标注当天大事、事件关联、核心主线，并配市场、宏观日程、海上咽喉、国债收益率、地震灾害等结构化数据。",
        "",
        "## 数据入口",
        "",
        "| 文件 | 内容 |",
        "|---|---|",
        f"| [`data/latest.json`]({site}/data/latest.json) | 最新完整版次 JSON |",
        f"| [`data/index.json`]({site}/data/index.json) | 版次归档索引，新的在前 |",
        f"| [`data/market-live.json`]({site}/data/market-live.json) | 实时大盘快轨，独立于版次高频刷新 |",
        f"| [`data/calendar-live.json`]({site}/data/calendar-live.json) | 宏观数据与美股日程快轨，独立于版次高频刷新 |",
        f"| [`data/feed.xml`]({site}/data/feed.xml) | 本期要闻 RSS 2.0 |",
        "",
        "## 本期版次",
        "",
        f"- 版次 ID：`{_md(edition_id)}`",
        f"- 更新时间：{_beijing_minute(generated)}（北京时间）",
        f"- 总述：{_md((edition or {}).get('headline'))}",
        "",
        "## 今日五件大事",
        "",
    ]

    stories = _stories(edition or {})
    by_id = {story.get("id"): story for story in stories}
    for story_id in (edition or {}).get("top") or []:
        story = by_id.get(story_id)
        if not story:
            continue
        title = _md(story.get("title") or "未命名事件")
        place = _md(story.get("place") or story.get("country") or "地点未知")
        summary = _md(_one_sentence(story.get("brief") or story.get("why")))
        link = _story_link(site, edition_id, story)
        suffix = f"：{summary}" if summary else ""
        lines.append(f"- [{title}]({link}) — {place}{suffix}")

    lines.extend(["", "## 核心主线", ""])
    for thread in (edition or {}).get("threads") or []:
        if not isinstance(thread, dict):
            continue
        name = _md(thread.get("name") or thread.get("id") or "未命名主线")
        note = _md(thread.get("note"))
        count = len(thread.get("story_ids") or [])
        count_text = f"（{count} 件事件）" if count else ""
        note_text = f"：{note}" if note else ""
        lines.append(f"- **{name}**{count_text}{note_text}")
    return "\n".join(lines).rstrip() + "\n"


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_syndication(out_dir: str | Path, edition: dict, recent: list[dict] | None = None) -> dict:
    """原子写出 out_dir/feed.xml 与 out_dir/llms.txt，返回路径；recent 是近 24 小时往期版次（新的在前）。"""
    out_dir = Path(out_dir)
    feed_path = out_dir / "feed.xml"
    llms_path = out_dir / "llms.txt"
    _atomic_write_text(feed_path, build_rss(edition, recent=recent))
    _atomic_write_text(llms_path, build_llms_txt(edition))
    return {"feed": str(feed_path), "llms": str(llms_path)}
