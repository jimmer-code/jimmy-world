"""跨轮次滚动标题库。

国内源（中新网 / 界面 / 央视 RSS、华尔街见闻快讯）只给「最新 N 条」，往往只覆盖最近 1–3 小时，
而流水线 3 小时才跑一轮：中午的大事到 15:00 / 18:00 那轮已经滚出源，国内报道整体丢失，
只剩保留 24 小时的国际源。这里把每轮抓到的标题落盘，下一轮把仍在 NEWS_HOURS 窗口内、
但本轮已抓不到的标题合并回来。高重要性延续主题可通过 keep_terms 放宽到 72 小时。
只读写自己的缓存文件，pytest 下默认关闭。
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from . import config
from .kit import parse_dt, write_text_atomic


def store_path(path=None) -> Path | None:
    """显式传路径优先；否则读 JW_NEWS_STORE（""/0/off 关闭）；pytest 下未显式开启时禁用。"""
    raw = str(path) if path is not None else os.environ.get("JW_NEWS_STORE")
    if raw is not None:
        raw = raw.strip()
        return Path(raw) if raw and raw.lower() not in ("0", "off") else None
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    return config.PIPELINE_DIR / ".cache" / "news" / "headlines.json"


_NON_WORD = re.compile(r"[\s\W_]+")


def _key(item: dict) -> str:
    title = _NON_WORD.sub("", str(item.get("title", "")).lower())[:80]
    return f"{item.get('source', '')}|{title}"


def _when(item: dict) -> datetime | None:
    for value in (item.get("time"), item.get("first_seen")):
        if value:
            when = parse_dt(value)
            if when:
                return when
    return None


def extract_keep_terms(prev: dict | None) -> list[str]:
    """从上一版高重要度事件（imp>=8）与活跃主线提取保活词，供 72h 延续窗口匹配。"""
    if not isinstance(prev, dict):
        return []
    terms: list[str] = []
    seen: set[str] = set()

    def add(raw) -> None:
        text = str(raw or "").strip()
        key = _NON_WORD.sub("", text.casefold())
        if len(key) >= 2 and key not in seen:
            seen.add(key)
            terms.append(text)

    for thread in prev.get("threads") or []:
        if isinstance(thread, dict):
            add(thread.get("name"))
    for story in prev.get("stories") or []:
        if isinstance(story, dict) and (story.get("imp") or 0) >= 8:
            add(story.get("title"))
    return terms


def _keep_patterns(keep_terms: Iterable[str] | None) -> list[tuple[str, str]]:
    patterns = []
    for term in keep_terms or ():
        simple = re.sub(r"\s+", " ", str(term).strip().casefold())
        compact = _NON_WORD.sub("", simple)
        if compact:
            patterns.append((simple, compact))
    return patterns


def _matches_keep(item: dict, patterns: list[tuple[str, str]]) -> bool:
    if not patterns:
        return False
    text = " ".join(str(item.get(key) or "") for key in ("title", "title_en", "summary", "source"))
    simple = re.sub(r"\s+", " ", text.casefold()).strip()
    compact = _NON_WORD.sub("", simple)
    return any(term in simple or compact_term in compact for term, compact_term in patterns)


def merge_store(items: list[dict], now: datetime | None = None, path=None,
                hours: float | None = None, keep_terms: Iterable[str] | None = None,
                extended_hours: float = 72.0) -> list[dict]:
    """给本轮条目补 first_seen，落盘；返回本轮没抓到、但仍在窗口内的旧条目（调用方负责重新 annotate）。"""
    target = store_path(path)
    if target is None:
        return []
    now = now or datetime.now(timezone.utc)
    base_hours = hours or config.NEWS_HOURS
    cutoff = now - timedelta(hours=base_hours)
    extended_cutoff = now - timedelta(hours=max(base_hours, extended_hours))
    patterns = _keep_patterns(keep_terms)

    def item_cutoff(item: dict) -> datetime:
        return extended_cutoff if _matches_keep(item, patterns) else cutoff

    try:
        old = json.loads(target.read_text(encoding="utf-8")).get("items") or []
    except Exception:
        old = []
    first = {_key(o): o.get("first_seen") for o in old if isinstance(o, dict)}
    stamp = now.replace(microsecond=0).isoformat()
    for item in items:
        item["first_seen"] = first.get(_key(item)) or stamp
    current = {_key(item) for item in items}
    carried = []
    for old_item in old:
        if not isinstance(old_item, dict) or _key(old_item) in current:
            continue
        item_limit = item_cutoff(old_item)
        if (_when(old_item) or item_limit) > item_limit:
            carried.append(old_item)
    try:
        keep = [x for x in items + carried if (_when(x) or now) > item_cutoff(x)]
        write_text_atomic(target, json.dumps({"saved_at": stamp, "items": keep}, ensure_ascii=False, default=str))
    except Exception:
        pass
    return carried
