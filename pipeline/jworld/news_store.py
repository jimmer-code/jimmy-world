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


_LATIN_RE = re.compile(r"[a-z][a-z0-9]{2,}")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_LATIN_STOP = frozenset(
    "the and for with from that this will have has are was were been after over into says said new not "
    "its but more about amid under out off all how why who what when where could would should may might "
    "report reports news reuters bloomberg cnbc bbc nyt wsj afp cgtn scmp china usa south north east west "
    "global world market markets economy economic price prices rate rates stock stocks bank trade year "
    "month week day first key plan plans talk talks deal deals".split()
)
_CJK_STOP = frozenset((
    "中国", "美国", "全球", "世界", "今日", "今天", "最新", "报道", "表示", "宣布", "消息",
    "市场", "今年", "明年", "昨日", "进行", "方面", "相关", "继续", "正式", "公布", "发布",
    "时间", "北京", "地方", "主要", "成为", "开始", "可能", "已经", "目前", "显示", "经济",
    "政策", "上涨", "下跌", "增长", "下降", "通胀", "放缓", "加速", "回升", "首次", "以来",
))


def _norm_latin(word: str) -> str:
    w = word.lower()
    if len(w) >= 5 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def _latin_tokens(text: str) -> frozenset[str]:
    out = set()
    for m in _LATIN_RE.findall(text.lower()):
        norm = _norm_latin(m)
        if m not in _LATIN_STOP and norm not in _LATIN_STOP:
            out.add(norm)
    return frozenset(out)


def _cjk_bigrams(text: str) -> frozenset[str]:
    out = set()
    for run in _CJK_RUN_RE.findall(text):
        for i in range(len(run) - 1):
            bg = run[i : i + 2]
            if bg not in _CJK_STOP:
                out.add(bg)
    return frozenset(out)


def _count_cjk_hits(text: str, targets: frozenset[str]) -> int:
    if not targets:
        return 0
    matched: set[str] = set()
    for run in _CJK_RUN_RE.findall(text):
        i = 0
        while i < len(run) - 1:
            bg = run[i : i + 2]
            if bg in targets:
                matched.add(bg)
                i += 2
            else:
                i += 1
    return len(matched)


def extract_keep_terms(prev: dict | None) -> list[str]:
    """从上一版高重要度事件（imp>=8）与活跃主线提取独立保活条目（不拼接多条标题），供 72h 延续窗口匹配。"""
    if not isinstance(prev, dict):
        return []
    terms: list[str] = []
    seen: set[str] = set()

    def add(raw) -> None:
        text = re.sub(r"\s+", " ", str(raw or "")).strip()
        key = _NON_WORD.sub("", text.casefold())
        if len(key) >= 2 and key not in seen:
            seen.add(key)
            terms.append(text)

    for thread in prev.get("threads") or []:
        if isinstance(thread, dict):
            add(thread.get("name"))
    for story in prev.get("stories") or []:
        if not isinstance(story, dict) or (story.get("imp") or 0) < 8:
            continue
        add(story.get("title"))
        for src in (story.get("sources") or [])[:2]:
            if isinstance(src, dict) and src.get("title"):
                add(src["title"])
    return terms


def _keep_patterns(keep_terms: Iterable[str] | None) -> list[tuple[str, re.Pattern | None, frozenset[str], frozenset[str]]]:
    patterns = []
    for term in keep_terms or ():
        raw = re.sub(r"\s+", " ", str(term).strip())
        compact = _NON_WORD.sub("", raw.casefold())
        if not compact:
            continue
        has_cjk = bool(_CJK_RUN_RE.search(raw))
        cjk_short = compact if has_cjk and len(compact) <= 8 else ""
        latin_exact = (re.compile(r"\b" + re.escape(raw.lower()) + r"\b")
                       if (not has_cjk and len(raw) >= 4 and len(raw.split()) <= 3) else None)
        latin = _latin_tokens(raw)
        cjk = _cjk_bigrams(raw)
        if cjk_short or latin_exact or len(latin) >= 2 or len(cjk) >= 2:
            patterns.append((cjk_short, latin_exact, latin, cjk))
    return patterns


def _matches_keep(item: dict, patterns: list[tuple[str, re.Pattern | None, frozenset[str], frozenset[str]]]) -> bool:
    if not patterns:
        return False
    text = " ".join(str(item.get(key) or "") for key in ("title", "title_en", "summary"))
    lower = text.lower()
    compact = _NON_WORD.sub("", lower)
    latin = _latin_tokens(lower)
    for cjk_short, latin_exact, p_latin, p_cjk in patterns:
        if cjk_short and cjk_short in compact:
            return True
        if latin_exact and latin_exact.search(lower):
            return True
        if p_latin:
            lh = len(latin & p_latin)
            need = max(2, (len(p_latin) + 1) // 2) if len(p_latin) <= 6 else 3
            if lh >= need:
                return True
        if p_cjk:
            ch = _count_cjk_hits(text, p_cjk)
            need = max(2, (len(p_cjk) + 1) // 2) if len(p_cjk) <= 6 else max(3, int(len(p_cjk) * 0.45))
            if ch >= need:
                return True
    return False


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
