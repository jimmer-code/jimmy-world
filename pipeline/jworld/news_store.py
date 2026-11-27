"""跨轮次滚动标题库。

国内源（中新网 / 界面 / 央视 RSS、华尔街见闻快讯）只给「最新 N 条」，往往只覆盖最近 1–3 小时，
而流水线 3 小时才跑一轮：中午的大事到 15:00 / 18:00 那轮已经滚出源，国内报道整体丢失，
只剩保留 24 小时的国际源。这里把每轮抓到的标题落盘，下一轮把仍在 NEWS_HOURS 窗口内、
但本轮已抓不到的标题合并回来。只读写自己的缓存文件，pytest 下默认关闭。
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config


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
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


def merge_store(items: list[dict], now: datetime | None = None, path=None,
                hours: float | None = None) -> list[dict]:
    """给本轮条目补 first_seen，落盘；返回本轮没抓到、但仍在窗口内的旧条目（调用方负责重新 annotate）。"""
    target = store_path(path)
    if target is None:
        return []
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=hours or config.NEWS_HOURS)
    try:
        old = json.loads(target.read_text(encoding="utf-8")).get("items") or []
    except Exception:
        old = []
    first = {_key(o): o.get("first_seen") for o in old if isinstance(o, dict)}
    stamp = now.replace(microsecond=0).isoformat()
    for item in items:
        item["first_seen"] = first.get(_key(item)) or stamp
    current = {_key(item) for item in items}
    carried = [o for o in old if isinstance(o, dict) and _key(o) not in current
               and (_when(o) or cutoff) > cutoff]
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        keep = [x for x in items + carried if (_when(x) or now) > cutoff]
        tmp.write_text(json.dumps({"saved_at": stamp, "items": keep}, ensure_ascii=False, default=str), encoding="utf-8")
        os.replace(tmp, target)
    except Exception:
        pass
    return carried
