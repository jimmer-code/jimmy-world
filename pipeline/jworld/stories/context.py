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

import sys
import time
from dataclasses import dataclass, fields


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
    "all_opinion": "_all_opinion",
}


@dataclass
class StageMeta:
    """单件事件的阶段元数据（只在内存里流转，不落盘）。

    `decay_applied` 是已经打过的折扣系数（1.0 表示没打过），不是布尔标记：
    幂等要求记录当前折扣力度，才能算出「还差多少」而不是重复打折。
    """

    min_hours_ago: float | None = None
    superseded: bool = False
    decay_applied: float = 1.0
    uncapped_importance: float | None = None
    all_opinion: bool = False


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
            if field in ("min_hours_ago", "uncapped_importance"):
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
        return left

    def discard(self, story: dict) -> None:
        self._rows.pop(id(story), None)


# 单测直接传独立 story 字典时用的兜底存储（不会写脏字典）
_DEFAULT_STORE = StoryMetaStore()


def default_store() -> StoryMetaStore:
    return _DEFAULT_STORE
