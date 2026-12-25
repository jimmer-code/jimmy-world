"""阶段公用运行时：事件内部元数据的旁路存储 + 进度日志。

story 字典对外只保留契约字段；`min_hours_ago`、`superseded`、`decay_applied`、
`uncapped_importance`、`all_opinion` 这些只在流水线内部流转的状态放进
`StoryMetaStore`，用 `id(story)` 作为键旁路存放，不再写进最终版次 JSON。

旧版本把这些状态写成 `story["_min_hours_ago"]` 之类的 `_` 前缀字段，不少单测
仍会直接把带旧字段的独立 story 字典喂给 `apply_staleness_decay` / `pick_top` /
`merge_story`。因此 `StoryMetaStore` 保留了 legacy 读回退：没有显式登记过的字典
先按旧字段初始化元数据；写入一律只落在旁路存储里，不会再往字典里塞 `_` 键。
"""

from __future__ import annotations

import re
import sys
import time
from dataclasses import dataclass, fields
from datetime import datetime, timedelta, timezone
from typing import Iterable, Sequence
from urllib.parse import urlparse

from ..cluster import is_single_state_bloc

CJK = re.compile(r"[\u4e00-\u9fff]")
_BJ = timezone(timedelta(hours=8))
_FUTURE_GRACE = timedelta(minutes=10)

_OPINION_TITLE_EN_RE = re.compile(
    r"^(?:opinion|analysis|commentary|editorial|column|explainer|perspective|breakingviews|view)\s*[:\-–—|]"
    r"|^why\s+\S+"
    r"|^for\s+[a-z][a-z\s.'-]{1,28},\s+.+\s+is\s+about\s+.+\bnot\b",
    re.I,
)
_ANALYSIS_TITLE_ZH_RE = re.compile(
    r"(?:为何|为什么|缘何|何以|背后的|背后逻辑|透视|深度解析|深度分析|如何看待|社评|社论|"
    r"^(?:评论|观察|解读|分析)[：:])"
)


def norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def char_set(text: str | None) -> set[str]:
    text = text or ""
    chars = set(CJK.findall(text))
    if not chars:
        chars = set(re.findall(r"[0-9a-z]", text.lower()))
    return chars


def jaccard(a: str | None, b: str | None) -> float:
    left, right = char_set(a), char_set(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _parse_iso(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


_STAMP_FMT = "%Y-%m-%dT%H:%M:%SZ"


def _utc(value) -> datetime | None:
    """解析成 UTC 时刻：无时区的按 UTC 解释，解析不了返回 None。"""
    when = _parse_iso(value)
    if when is None:
        return None
    return when.replace(tzinfo=timezone.utc) if when.tzinfo is None else when.astimezone(timezone.utc)


def _valid_published_time(value, generated=None) -> datetime | None:
    when = _utc(value)
    if when is None:
        return None
    run_at = _utc(generated)
    return None if run_at is not None and when > run_at + _FUTURE_GRACE else when


def published_at(value, generated=None) -> str | None:
    """规范化报道时间，超过本轮生成时刻 10 分钟的脏时间视为缺失。"""
    when = _valid_published_time(value, generated)
    return when.strftime(_STAMP_FMT) if when else None


def publication_bounds(
    source_ids: Iterable[int], items: Sequence[dict], generated=None
) -> tuple[str | None, str | None]:
    """返回归并素材中最早、最新的有效报道时间。"""
    stamps = [
        _valid_published_time(items[index].get("time"), generated)
        for index in source_ids
        if isinstance(items[index], dict)
    ]
    stamps = [when for when in stamps if when is not None]
    if not stamps:
        return None, None
    return min(stamps).strftime(_STAMP_FMT), max(stamps).strftime(_STAMP_FMT)


def merge_time_values(values: Iterable[object], newest: bool) -> str | None:
    """在去重合并时按时间取最早或最新值，并统一输出格式。"""
    stamps = [when for when in (_utc(value) for value in values) if when is not None]
    if not stamps:
        return None
    return (max(stamps) if newest else min(stamps)).strftime(_STAMP_FMT)


def is_opinion_title(title: str | None) -> bool:
    """判断单条原报道标题是否明显属于评论/分析/解读体裁。"""
    text = norm_text(str(title or ""))
    if not text:
        return False
    return bool(_OPINION_TITLE_EN_RE.search(text) or _ANALYSIS_TITLE_ZH_RE.search(text))


def is_analysis_story(story: dict, store: "StoryMetaStore | None" = None) -> bool:
    """判断成型事件卡是否属于评论/分析侧写，而非一手突发实事。"""
    meta = (store or default_store()).get(story)
    if meta.all_opinion:
        return True
    if _ANALYSIS_TITLE_ZH_RE.search(str(story.get("title") or "")):
        return True
    sources = [s for s in (story.get("sources") or []) if isinstance(s, dict) and s.get("title")]
    return bool(sources) and all(is_opinion_title(s.get("title")) for s in sources)


_TIER0_ALIASES = (
    "reuters", "路透", "bloomberg", "彭博", "associated press", "ap news", "ap", "美联社",
    "afp", "agence france presse", "法新", "新华社", "新华网", "xinhua", "央视", "cctv", "cgtn",
    "financial times", "ft", "金融时报", "wall street journal", "wsj", "华尔街日报",
    "new york times", "nyt", "纽约时报", "bbc", "british broadcasting corporation", "英国广播公司",
    "the economist", "economist", "经济学人", "财联社", "华尔街见闻", "wallstreetcn", "wallstreet cn", "wscn",
)
_TIER1_ALIASES = (
    "cnbc", "cnn", "guardian", "the guardian", "卫报", "nikkei", "日经", "澎湃新闻", "澎湃", "the paper",
    "第一财经", "cbn", "yicai", "人民日报", "people's daily", "al jazeera", "半岛电视台",
    "dw", "deutsche welle", "德国之声", "cna", "channel news asia", "straits times", "海峡时报",
    "scmp", "south china morning post", "南华早报", "联合早报", "france 24", "npr", "pbs",
    "japan times", "yonhap", "rthk", "abc australia", "axios", "politico", "中国新闻网", "中新网",
)
_OFFICIAL_DOMAINS = ("imf.org", "un.org", "who.int", "worldbank.org", "oecd.org", "europa.eu")


def _media_text(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "").lower()).strip()


def _has_alias(text: str, alias: str) -> bool:
    if CJK.search(alias):
        return alias in text
    parts = [re.escape(part) for part in alias.split()]
    pattern = r"(?<![a-z0-9])" + r"[\s._\-]+".join(parts) + r"(?![a-z0-9])"
    return re.search(pattern, text, re.I) is not None


def _url_host(url: str) -> str:
    text = str(url or "").strip().lower()
    if not text:
        return ""
    host = urlparse(text if "://" in text else "//" + text).netloc.split("@")[-1].split(":")[0].strip(".")
    return host[4:] if host.startswith("www.") else host


def _is_official_host(host: str) -> bool:
    if not host:
        return False
    if host.endswith(".gov") or host.endswith(".int") or re.search(r"(?:^|\.)gov(?:\.[a-z]{2})+$", host):
        return True
    return any(host == domain or host.endswith("." + domain) for domain in _OFFICIAL_DOMAINS)


def source_authority_tier(name: str, url: str = "") -> int:
    """来源权威等级（纯函数）：数字越小越接近一手权威来源。"""
    if _is_official_host(_url_host(url)):
        return 0
    text = _media_text(name)
    if any(_has_alias(text, alias) for alias in _TIER0_ALIASES):
        return 0
    if any(_has_alias(text, alias) for alias in _TIER1_ALIASES):
        return 1
    return 2


def source_sort_key(source: dict) -> tuple[bool, int]:
    """契约排序键：中文源排前；中文/英文各自内部按权威等级升序。"""
    return (not bool(source.get("zh")), source_authority_tier(source.get("name", ""), source.get("url", "")))


def source_pick_key(source: dict) -> tuple[bool, int, bool]:
    """同媒体代表稿选择键：先避开评论分析稿，再看权威等级与中文偏好。"""
    zh_key, tier = source_sort_key(source)
    return (is_opinion_title(source.get("title")), tier, zh_key)


_HARD_FACT_METRIC_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|亿美元|亿元|万亿|千亿|百亿|万|席|票|人|美元|人民币|港元|元|"
    r"吨|桶|架|艘|枚|公里|平方千米|percent|percentage points?|basis points?|bp)",
    re.I,
)
_HARD_FACT_ACTION_RE = re.compile(
    r"生效|施行|实施|签署|批准|当选|就任|就职|辞职|被捕|逮捕|空袭|袭击|入侵|封关|关闭边境|"
    r"降息|降准|加息|选举结果|认证结果|出台[^。；，]{0,8}?(?:条例|新规|办法|措施)|"
    r"signed|approved|elected|inaugurated|arrested|"
    r"struck|invaded|closed the border|cut rates?|raised rates?|took effect",
    re.I,
)


def is_top_eligible_source_mix(story: dict) -> bool:
    """头部来源组合是否合格：纯单一中国官方阵营且缺具体量化指标或落地动作的仪式稿不合格（开头报道日期不算硬事实）。"""
    sources = [s for s in (story.get("sources") or []) if isinstance(s, dict)]
    if not sources or not is_single_state_bloc(sources):
        return True
    text = f"{story.get('title') or ''} {story.get('brief') or ''}"
    return any(regex.search(text) for regex in (_HARD_FACT_METRIC_RE, _HARD_FACT_ACTION_RE))


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _seconds(started: float) -> str:
    return f"{time.time() - started:.1f}s"


def _is_num(value) -> bool:
    """真数字（排除 bool）。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# 内部字段 → 旧版 story 字典里的键名（只读回退，不再写入）
_LEGACY_KEYS = {
    "min_hours_ago": "_min_hours_ago",
    "superseded": "_superseded",
    "decay_applied": "_decay_applied",
    "uncapped_importance": "_uncapped_importance",
    "uncapped_importance_china": "_uncapped_importance_china",
    "all_opinion": "_all_opinion",
}


@dataclass
class StageMeta:
    """单件事件的阶段元数据（只在内存里流转，不落盘）。

    `decay_applied` 是已经打过的折扣系数（1.0 表示没打过），不是布尔标记：
    幂等要求记录当前折扣力度，才能算出「还差多少」而不是重复打折。
    `base_importance` 是**衰减前**的重要性：多次衰减（25h 打 0.8、37h 再收紧到 0.6）都按
    `base_importance × target` 一次算到位，避免在中间结果上乘除、把四舍五入误差越滚越大。
    """

    min_hours_ago: float | None = None
    superseded: bool = False
    decay_applied: float = 1.0
    base_importance: float | None = None
    base_importance_china: float | None = None
    uncapped_importance: float | None = None
    uncapped_importance_china: float | None = None
    all_opinion: bool = False
    article_type: str = "single_hard_news"
    routine_event: bool = False


class StoryMetaStore:
    """`id(story)` → `StageMeta` 的旁路存储。

    同时持有 story 引用，避免字典被回收后 id 复用导致元数据串到别的事件上。
    """

    def __init__(self) -> None:
        self._rows: dict[int, tuple[dict, StageMeta]] = {}

    def get(self, story: dict) -> StageMeta:
        """取元数据；未登记的字典按旧版 `_` 前缀字段初始化一次。"""
        row = self._rows.get(id(story))
        if row is not None and row[0] is story:
            return row[1]
        meta = self._from_legacy(story)
        self._rows[id(story)] = (story, meta)
        return meta

    @staticmethod
    def _from_legacy(story: dict) -> StageMeta:
        meta = StageMeta()
        for field, key in _LEGACY_KEYS.items():
            value = story.get(key)
            if value is None:
                continue
            if field in ("min_hours_ago", "uncapped_importance", "uncapped_importance_china"):
                if _is_num(value):
                    setattr(meta, field, float(value))
            elif field == "decay_applied":
                if _is_num(value) and float(value) > 0:
                    meta.decay_applied = min(1.0, float(value))
            else:
                setattr(meta, field, bool(value))
        return meta

    def set(self, story: dict, **values) -> StageMeta:
        """登记/更新一件事件的元数据，返回更新后的副本。"""
        meta = self.get(story)
        for key, value in values.items():
            setattr(meta, key, value)
        return meta

    def copy_to(self, target: dict, source: dict) -> StageMeta:
        """把 source 的元数据复制给新字典 target（`merged = dict(keep)` 之后调用）。"""
        origin = self.get(source)
        clone = StageMeta(**{field.name: getattr(origin, field.name) for field in fields(StageMeta)})
        self._rows[id(target)] = (target, clone)
        return clone

    def merge(self, target: dict, source: dict) -> StageMeta:
        """两件事件并成一件后的元数据：时间取更早，反转/全评论标记取交集。"""
        left, right = self.get(target), self.get(source)
        ages = [value for value in (left.min_hours_ago, right.min_hours_ago) if _is_num(value)]
        left.min_hours_ago = min(ages) if ages else None
        left.superseded = bool(left.superseded and right.superseded)
        left.all_opinion = bool(left.all_opinion and right.all_opinion)
        left.routine_event = bool(left.routine_event and right.routine_event)
        return left

    def discard(self, story: dict) -> None:
        self._rows.pop(id(story), None)


# 单测直接传独立 story 字典时用的兜底存储（不会写脏字典）
_DEFAULT_STORE = StoryMetaStore()


def default_store() -> StoryMetaStore:
    return _DEFAULT_STORE
