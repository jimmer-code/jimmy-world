"""C 步之后的重复事件合并：字面重合、同槽实体重合与 Jev 语义仲裁。"""

from __future__ import annotations

import re
from typing import Iterable

from .. import config
from ..cluster import count_independent_sources
from ..jev import JevClient
from .context import StoryMetaStore, _is_num, _log, default_store, merge_time_values
from .rank import (
    CJK,
    _importance_of,
    _media_key,
    _uncapped_importance_of,
    imp_from_importance,
    jaccard,
    norm_text,
)
from .write import _cap_source_list


def _keep_first(keep: dict, drop: dict, keys: Iterable[str]) -> None:
    """keep 里为空的文字字段用 drop 的非空值补上，不覆盖已有内容。"""
    for key in keys:
        if not norm_text(str(keep.get(key) or "")):
            keep[key] = norm_text(str(drop.get(key) or "")) or keep.get(key) or ""


def _uncapped_china(story: dict, store: StoryMetaStore) -> float:
    meta = store.get(story)
    if _is_num(meta.uncapped_importance_china):
        return float(meta.uncapped_importance_china)
    scores = story.get("scores")
    if isinstance(scores, dict) and _is_num(scores.get("importance_china")):
        return float(scores["importance_china"])
    return _uncapped_importance_of(story, store)


def merge_story(a: dict, b: dict, store: StoryMetaStore | None = None) -> dict:
    """两件重复的事件合成一件（保留未封顶重要性高者的标题、简介与四维评分；合并后若变为多源则自动解除单源封顶）。"""
    store = store or default_store()
    meta_a, meta_b = store.get(a), store.get(b)
    ka = (_uncapped_importance_of(a, store), _importance_of(a))
    kb = (_uncapped_importance_of(b, store), _importance_of(b))
    keep, drop = (a, b) if ka >= kb else (b, a)
    keep_meta, drop_meta = (meta_a, meta_b) if keep is a else (meta_b, meta_a)
    merged = dict(keep)
    for key in ("_min_hours_ago", "_superseded", "_decay_applied", "_uncapped_importance", "_all_opinion"):
        merged.pop(key, None)   # 旧版内部字段不再随 dict 复制扩散；运行时状态改走 StoryMetaStore
    meta = store.copy_to(merged, keep)   # 元数据跟着保留的那一件走
    if isinstance(keep.get("scores"), dict):
        merged["scores"] = dict(keep["scores"])
    merged["n"] = int(a.get("n", 0)) + int(b.get("n", 0))
    if not norm_text(str(merged.get("brief") or "")) and norm_text(str(drop.get("brief") or "")):
        merged["brief"] = drop["brief"]
    pool = _cap_source_list(list(a.get("sources", [])) + list(b.get("sources", [])), limit=10**6)
    for source in pool:
        source.setdefault("published_at", None)
    merged["sources"] = pool[:8]
    merged["sources_unique"] = count_independent_sources(pool)
    raw_imp = _uncapped_importance_of(keep, store)
    raw_china = max(_uncapped_china(a, store), _uncapped_china(b, store))
    all_opinion = bool(meta_a.all_opinion) and bool(meta_b.all_opinion)
    meta.uncapped_importance = raw_imp
    meta.uncapped_importance_china = raw_china
    meta.all_opinion = all_opinion
    if isinstance(merged.get("scores"), dict):
        cap = 45.0 if all_opinion else 56.0
        factor = merged["sources_unique"] <= 1
        merged["scores"]["importance"] = round(min(raw_imp, cap) if factor else raw_imp, 1)
        merged["scores"]["importance_china"] = round(min(raw_china, cap) if factor else raw_china, 1)
        investor = [x.get("scores", {}).get("china_investor") for x in (a, b) if isinstance(x.get("scores"), dict)]
        investor = [float(x) for x in investor if _is_num(x)]
        if investor:
            merged["scores"]["china_investor"] = max(investor)
        merged["imp"] = imp_from_importance(merged["scores"]["importance"])
        # 合并后重要性是按未封顶值重算的，衰减基数必须重新取（下次衰减再按当前值/折扣反推）
        meta.base_importance = meta.base_importance_china = None
    else:
        merged["imp"] = max(a.get("imp", 0), b.get("imp", 0))
    ages = [x for x in (meta_a.min_hours_ago, meta_b.min_hours_ago) if _is_num(x)]
    meta.min_hours_ago = min(ages) if ages else None
    merged["first_published_at"] = merge_time_values(
        (a.get("first_published_at"), b.get("first_published_at")), newest=False
    )
    merged["published_at"] = merge_time_values(
        (a.get("published_at"), b.get("published_at")), newest=True
    )
    merged["is_china"] = bool(a.get("is_china") or b.get("is_china"))
    # 深度字段保真：任一方是 deep 或有非空 market_reaction / watch_next / why，不被另一方的空串冲掉
    _keep_first(merged, drop, ("market_reaction", "watch_next", "why"))
    if "deep" in (a.get("tier"), b.get("tier")):
        merged["tier"] = "deep"
    # 两边都被反转才算被反转；任一方是最新走势就保留
    meta.superseded = bool(keep_meta.superseded and drop_meta.superseded)
    return merged


def _dedupe_rep(story: dict) -> str:
    return f"{story.get('title', '')} :: {str(story.get('brief') or '')[:160]}"


def _core_grams(text: str) -> set[str]:
    """核心实体近似：中文二元组 + 拉丁词（小写）。"""
    text = str(text or "").lower()
    latin = {w for w in re.findall(r"[a-z][a-z0-9]+", text) if len(w) >= 3}
    chars = "".join(CJK.findall(text))
    return latin | {chars[i : i + 2] for i in range(max(0, len(chars) - 1))}


def slot_overlap(a: dict, b: dict) -> float:
    """同槽事件的核心实体重叠：标题二元组的重叠系数（|A∩B|/min）与 标题+简介 二元组 Jaccard 取大。"""
    ta, tb = _core_grams(a.get("title")), _core_grams(b.get("title"))
    title_cover = len(ta & tb) / min(len(ta), len(tb)) if ta and tb else 0.0
    fa = _core_grams(f"{a.get('title', '')} {str(a.get('brief') or '')[:160]}")
    fb = _core_grams(f"{b.get('title', '')} {str(b.get('brief') or '')[:160]}")
    full = len(fa & fb) / len(fa | fb) if fa and fb else 0.0
    return max(title_cover, full * 2)


_SLOT_HIGH_OVERLAP = 0.5      # 同槽高重合：Jev 合并阈值放宽（relation 0.65 / legacy 0.62）
_SLOT_FALLBACK_OVERLAP = 0.6  # 无 Jev 时同槽确定性兜底合并（要求标题与正文都高度重合）


def _same_slot(a: dict, b: dict) -> bool:
    return bool(a.get("iso3")) and a.get("iso3") == b.get("iso3") and a.get("cat") == b.get("cat")


def dedupe_stories(
    stories: list[dict],
    threshold: float = 0.6,
    jev: JevClient | None = None,
    store: StoryMetaStore | None = None,
) -> list[dict]:
    """标题字面重合高的先合并；Jev 可用时优先用 relation 语义仲裁（p_dup>=0.75，同槽高重合>=0.65），
    旧版替身仅实现 adjudicate_merges 时回退 >=0.72 / >=0.62；无 Jev 时同槽高重合确定性兜底。"""
    store = store or default_store()
    out: list[dict] = []
    for story in sorted(stories, key=lambda s: (-_uncapped_importance_of(s, store), -_importance_of(s))):
        for position, kept in enumerate(out):
            if jaccard(story.get("title"), kept.get("title")) > threshold:
                out[position] = merge_story(kept, story, store)
                _log(f"  stories: 合并重复事件「{out[position].get('title')}」←「{story.get('title')}」")
                break
        else:
            out.append(story)
    if len(out) < 2:
        return out
    use_jev = jev is not None and jev.available()

    pairs: list[tuple[bool, float, int, int, float]] = []
    for i in range(len(out)):
        for j in range(i + 1, len(out)):
            a, b = out[i], out[j]
            jac = jaccard(a.get("title"), b.get("title"))
            same_slot = _same_slot(a, b)
            if jac >= 0.22 or same_slot:
                overlap = slot_overlap(a, b) if same_slot else 0.0
                pairs.append((same_slot, jac + (0.3 if same_slot else 0.0) + overlap, i, j, overlap))
    pairs.sort(key=lambda row: (not row[0], -row[1]))   # 同槽优先进仲裁队列
    pairs = pairs[: config.JEV_DEDUP_CAP]
    probs: dict = {}
    use_relations = use_jev and hasattr(jev, "adjudicate_relations")
    if use_jev:
        jobs = [(i, j, _dedupe_rep(out[i]), _dedupe_rep(out[j])) for _, _, i, j, _ in pairs]
        probs = jev.adjudicate_relations(jobs) if use_relations else jev.adjudicate_merges(jobs)
    alive = [True] * len(out)
    for same_slot, _, i, j, overlap in pairs:
        if not (alive[i] and alive[j]):
            continue
        if use_jev:
            if use_relations:
                need = 0.65 if same_slot and overlap >= _SLOT_HIGH_OVERLAP else 0.75
                raw = probs.get((i, j)) or {}
                prob = float(raw.get("p_dup", 0.0)) if isinstance(raw, dict) else float(raw or 0.0)
            else:
                need = 0.62 if same_slot and overlap >= _SLOT_HIGH_OVERLAP else 0.72
                prob = probs.get((i, j), 0.0)
            if prob < need:
                continue
            why = f"{prob:.2f}"
        else:
            if not (same_slot and overlap >= _SLOT_FALLBACK_OVERLAP):
                continue
            why = f"同槽兜底 重合{overlap:.2f}"
        ki = (_uncapped_importance_of(out[i], store), _importance_of(out[i]))
        kj = (_uncapped_importance_of(out[j], store), _importance_of(out[j]))
        keep_i, drop_i = (i, j) if ki >= kj else (j, i)
        _log(f"  stories: 语义合并「{out[keep_i].get('title')}」←「{out[drop_i].get('title')}」（{why}）")
        out[keep_i] = merge_story(out[keep_i], out[drop_i], store)
        alive[drop_i] = False
    return [story for story, ok in zip(out, alive) if ok]
