"""Stage 1（聚类 → Jev 打分 → 精选）与全文共用的文本、分数、衰减与排名工具。"""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Sequence

from .. import config
from .. import jev as jev_mod
from ..cluster import _media_key, count_independent_sources, is_single_state_bloc
from .context import (
    CJK, _BJ, StoryMetaStore, _is_num, _log, _parse_iso, _seconds,
    char_set, default_store, is_analysis_story, is_top_eligible_source_mix, jaccard, norm_text,
)

# 权威一手信源：预排序加成，防止刚爆发的 1-2 源重磅实质新闻被截死
_AUTHORITY_SOURCES = (
    "reuters", "bloomberg", "associated press", "ap news", "apnews", " ft ", "financial times",
    "bbc", "guardian", "nyt", "new york times", "wsj", "wall street journal", "economist",
    "cnbc", "afp", "nikkei", "财联社", "华尔街见闻", "新华社", "新华", "澎湃", "央视", "人民日报",
)
_HEAT_HALF_LIFE = {"developing": 36.0, "new": 24.0, "ongoing": 14.0}
_SUPERSEDED_FACTOR = 0.6
_SUPERSEDED_RANK_PENALTY = 25.0
_STALE_HOURS = 24.0
_DROP_ARTICLE_TYPES = ("multi_topic_digest", "commentary_opinion", "pr_or_noise")


def _imp(value, default: int = 5) -> int:
    try:
        return max(1, min(10, int(round(float(value)))))
    except (TypeError, ValueError):
        return default


def imp_from_importance(importance: float) -> int:
    """0-100 慢变量重要性 → 1-10 整数（四舍五入，单调不减，向后兼容旧 imp 字段）。"""
    try:
        return max(1, min(10, int(float(importance) / 10 + 0.5)))
    except (TypeError, ValueError):
        return 5


def _importance_of(story: dict) -> float:
    """慢变量重要性；无 scores 的旧数据退回 imp*10。"""
    scores = story.get("scores")
    if isinstance(scores, dict) and _is_num(scores.get("importance")):
        return float(scores["importance"])
    return float(story.get("imp") or 0) * 10.0


def _score_of(story: dict, perspective: str = "world") -> float:
    """按视角取排名分；中国视角缺 importance_china 时回退世界分。"""
    scores = story.get("scores")
    if perspective == "china" and isinstance(scores, dict) and _is_num(scores.get("importance_china")):
        return float(scores["importance_china"])
    return _importance_of(story)


def _uncapped_importance_of(story: dict, store: StoryMetaStore | None = None) -> float:
    """单源封顶前的真实重要性；缺该元数据时退回当前 importance。"""
    raw = (store or default_store()).get(story).uncapped_importance
    return float(raw) if _is_num(raw) else _importance_of(story)


def _heat_of(story: dict) -> float:
    scores = story.get("scores")
    return float(scores["heat"]) if isinstance(scores, dict) and _is_num(scores.get("heat")) else _importance_of(story)


def compute_heat(sources_unique, n, status, age_hours) -> float:
    """快变量热度 0-100：独立媒体数（对数缩放）+ 报道篇数（轻权重）× 状态感知指数衰减。"""
    half_life = _HEAT_HALF_LIFE.get(status, 24.0)
    decay = 0.5 ** (max(0.0, float(age_hours)) / half_life)
    volume = min(
        1.0,
        0.8 * (math.log1p(min(max(0, int(sources_unique or 0)), 30)) / math.log1p(12))
        + 0.2 * (math.log1p(min(max(0, int(n or 0)), 60)) / math.log1p(40)),
    )
    return round(min(100.0, 100.0 * volume * decay), 1)


def _is_authority(item: dict) -> bool:
    name = f" {str(item.get('source') or '').lower()} "
    return any(key in name for key in _AUTHORITY_SOURCES)


def published_age_hours(story: dict, generated: str | datetime | None) -> float | None:
    """最新一篇报道（published_at）距本版生成时刻的小时数；缺时间为 None。"""
    pub = _parse_iso(story.get("published_at"))
    gen = generated if isinstance(generated, datetime) else _parse_iso(generated)
    return max(0.0, (gen - pub).total_seconds() / 3600) if pub is not None and gen is not None else None


def _published_factor(age_h: float | None) -> float:
    """真实发布年龄衰减：最新报道已超 24h / 36h 的事件，即使本版 status=new 也要让位给新鲜大事。"""
    if age_h is None:
        return 1.0
    return 0.6 if age_h > 36 else (0.8 if age_h > 24 else 1.0)


def apply_staleness_decay(stories: list[dict], generated: str, store: StoryMetaStore | None = None) -> None:
    """旧闻衰减 + heat：同一目标折扣对 world/china 双分幂等收紧，不重复叠乘。"""
    store = store or default_store()
    gen_dt = _parse_iso(generated) or datetime.now(timezone.utc)
    for story in stories:
        scores = story.get("scores")
        if not isinstance(scores, dict):
            continue
        meta = store.get(story)
        first_dt = _parse_iso(story.get("first_seen"))
        age_h = max(0.0, (gen_dt - first_dt).total_seconds() / 3600) if first_dt else 0.0
        applied = float(meta.decay_applied or 1.0)
        target = _published_factor(published_age_hours(story, gen_dt))
        if story.get("status") == "ongoing":
            target = min(target, 0.80 if age_h > 36 else (0.88 if age_h > 16 else 1.0))
        if target < applied:
            for key, base_key in (("importance", "base_importance"), ("importance_china", "base_importance_china")):
                if not _is_num(scores.get(key)):
                    continue
                base = getattr(meta, base_key)
                if not _is_num(base):
                    base = float(scores.get(key, 0)) / applied
                setattr(meta, base_key, base)
                scores[key] = round(max(0.0, float(base) * target), 1)
            meta.decay_applied = target
        cluster_age = meta.min_hours_ago
        fresh_age = min(age_h, float(cluster_age)) if _is_num(cluster_age) else age_h
        scores["heat"] = compute_heat(story.get("sources_unique") or story.get("n") or 1, story.get("n") or 1, story.get("status"), fresh_age)
        if _is_num(scores.get("importance")):
            story["imp"] = imp_from_importance(scores["importance"])


def cluster_and_rank(items: Sequence[dict], jev, local_cluster) -> dict:
    """Stage 1：本地聚类 + Jev 合并/打分 + 双视角校准 + 双池精选 + deep 席位。"""
    started = time.time()
    clustered = local_cluster.cluster_items(items)
    clusters = clustered["clusters"]
    gray_pairs = [p for p in clustered["gray_pairs"] if not p.get("direction_conflict")]
    if jev.available() and gray_pairs:
        merge_jobs = [
            (pair["a"], pair["b"], _text_for_item(items[clusters[pair["a"]]["rep_idx"]]), _text_for_item(items[clusters[pair["b"]]["rep_idx"]]))
            for pair in gray_pairs[: config.JEV_MERGE_CAP]
        ]
        merge_probs = jev.adjudicate_merges(merge_jobs)
        for pair in gray_pairs[: config.JEV_MERGE_CAP]:
            a_idx, b_idx = pair["a"], pair["b"]
            if clusters[a_idx].get("_merged") or clusters[b_idx].get("_merged"):
                continue
            if merge_probs.get((a_idx, b_idx), 0.0) >= 0.65:
                a, b = clusters[a_idx], clusters[b_idx]
                a["ids"] = sorted(set(a["ids"]) | set(b["ids"]))
                a["n"] = len(a["ids"])
                a["sources_n"] = count_independent_sources([items[i] for i in a["ids"]])
                a["has_zh"] = a.get("has_zh") or b.get("has_zh")
                a["is_china_hint"] = a.get("is_china_hint") or b.get("is_china_hint")
                b["_merged"] = True
    clusters = [c for c in clusters if not c.get("_merged")]

    def _pre_rank(cluster: dict) -> tuple:
        authority = min(2.0, 0.7 * sum(1 for i in cluster.get("ids", []) if _is_authority(items[i])))
        fresh = max(0.0, 1.0 - float(cluster.get("min_hours_ago", 24)) / 24.0)
        return (-(cluster.get("sources_n", 1) * 3 + (1.5 if cluster.get("has_zh") else 0)
                 + (1.0 if cluster.get("is_china_hint") else 0) + authority + fresh * 2.0),
                float(cluster.get("min_hours_ago", 24)), -cluster.get("n", 1))

    clusters.sort(key=_pre_rank)
    score_pool = clusters[: config.JEV_SCORE_POOL]
    scores = jev.score_clusters(score_pool, items)
    cands = []
    for index, cluster in enumerate(score_pool):
        score = scores[index] if index < len(scores) else {}
        is_real = float(score.get("is_real_news", 0.5))
        china_rel = float(score.get("china_relevance", 0.2))
        dims = {
            "impact": float(score.get("impact", 3.0)),
            "materiality": float(score.get("materiality", 3.0)),
            "durability": float(score.get("durability", 3.0)),
            "market_impact": float(score.get("market_impact", score.get("market", 3.0))),
            "china_investor_impact": float(score.get("china_investor_impact", score.get("market_impact", score.get("market", 3.0)))),
        }
        if is_real < 0.35 and cluster.get("sources_n", 1) <= 1 and len(score_pool) > config.STORY_MAX:
            continue
        article_type = str(score.get("article_type") or "single_hard_news")
        article_type_conf = float(score.get("article_type_conf") or 0.0)
        if article_type in _DROP_ARTICLE_TYPES and article_type_conf >= 0.65 and len(score_pool) > config.STORY_MAX:
            continue
        routine_event = article_type == "routine_admin_or_corp" and article_type_conf >= 0.55
        cluster_items = [items[i] for i in cluster["ids"]]
        intl_sources = count_independent_sources([it for it in cluster_items if not it.get("zh")])
        single_bloc = is_single_state_bloc([{"name": it.get("source", "")} for it in cluster_items])
        importance = jev_mod.world_importance(dims, sources_unique=cluster["sources_n"], intl_sources=intl_sources, single_bloc=single_bloc)
        importance_china = jev_mod.china_importance(dims, china_relevance=china_rel)
        superseded = bool(cluster.get("superseded"))
        if superseded:
            importance = round(importance * _SUPERSEDED_FACTOR, 1)
            importance_china = round(importance_china * _SUPERSEDED_FACTOR, 1)
        fresh_bonus = max(0.0, 1.0 - float(cluster.get("min_hours_ago", 24)) / 24.0)
        shared = (
            min(cluster.get("sources_n", 1), 8) * 2.5 + is_real * 6.0 + fresh_bonus * 4.0
            - (10.0 if cluster.get("sources_n", 1) <= 1 else 0.0) - (_SUPERSEDED_RANK_PENALTY if superseded else 0.0)
        )
        rank_score = importance + shared
        rank_score_china = importance_china + shared + china_rel * 3.0
        cands.append({
            "e": items[cluster["rep_idx"]].get("title", ""), "ids": cluster["ids"], "imp": imp_from_importance(importance),
            "rank_score": round(rank_score, 2), "rank_score_china": round(rank_score_china, 2),
            "where": items[cluster["rep_idx"]].get("region", "global"), "region": cluster.get("region_hint", "global"),
            "sources_unique": int(cluster.get("sources_n", 1)),
            "scores": {
                "importance": importance, "importance_china": importance_china, "china_investor": dims["china_investor_impact"],
                "impact": dims["impact"], "materiality": dims["materiality"], "durability": dims["durability"], "market": dims["market_impact"],
            },
            "cluster": cluster, "superseded": superseded,
            "article_type": article_type, "routine_event": routine_event,
        })
    cluster_seconds = time.time() - started
    _log(f"  stories: 本地聚类 {len(clustered['clusters'])} 组→合并后 {len(clusters)} 组→入围 {len(cands)} 组，"
         f"Jev 调用 {jev.calls} 次（缓存 {jev.cache_hits}）（{_seconds(started)}）")
    if not cands:
        raise RuntimeError("本地聚类没有产出任何候选事件")

    def calibrate(score_key: str, rank_key: str, lens: str) -> None:
        ordered = sorted(cands, key=lambda c: -c["scores"][score_key])[:15]
        texts = [{"text": _cluster_pair_text(c["cluster"], items)} for c in ordered]
        offsets = jev.calibrate_top_pairs(texts, span=12.0, lens=lens)
        for cand, offset in zip(ordered, offsets):
            if offset:
                cand["scores"][score_key] = round(max(0.0, min(100.0, cand["scores"][score_key] + offset)), 1)
                cand[rank_key] = round(cand[rank_key] + offset, 2)
                if score_key == "importance":
                    cand["imp"] = imp_from_importance(cand["scores"]["importance"])
        if any(offsets):
            _log(f"  stories: {lens} 成对校准偏移 {offsets[:15]}")

    calibrate("importance", "rank_score", "global")
    calibrate("importance_china", "rank_score_china", "investor")

    # 双池并集：世界池与中国池轮流优先，默认 20+20 并集天然不超过 STORY_MAX=40
    world_order = sorted(cands, key=lambda c: (-c["rank_score"], -len(c["ids"])))
    china_order = sorted(cands, key=lambda c: (-c["rank_score_china"], -len(c["ids"])))
    k = max(1, int(config.DUAL_POOL_K))
    selected, seen = [], set()
    for pos in range(k):
        for order in (world_order, china_order):
            if pos < len(order) and id(order[pos]) not in seen:
                seen.add(id(order[pos]))
                selected.append(order[pos])
    selected = selected[: config.STORY_MAX]
    seen = {id(c) for c in selected}

    # 六大洲保底：有质量候选不足 2 件时，从双池外按世界排名递补；满员则替换过度集中地区的末尾项
    for region in ("asia", "europe", "mideast", "africa", "americas", "oceania"):
        while sum(1 for c in selected if c.get("region") == region) < 2:
            addition = next((c for c in world_order if id(c) not in seen and c.get("region") == region and c["imp"] >= 6), None)
            if addition is None:
                break
            if len(selected) >= config.STORY_MAX:
                counts = {}
                for cand in selected:
                    counts[cand.get("region") or "global"] = counts.get(cand.get("region") or "global", 0) + 1
                drop = next((c for c in reversed(selected) if counts.get(c.get("region") or "global", 0) > 3), None)
                if drop is None:
                    break
                selected.remove(drop)
                seen.discard(id(drop))
            selected.append(addition)
            seen.add(id(addition))

    selected.sort(key=lambda c: (-max(c["rank_score"], c["rank_score_china"]), -len(c["ids"])))
    cands = selected
    groups = [{"cands": [i], "imp": cands[i]["imp"]} for i in range(len(cands))]
    positions = {id(c): i for i, c in enumerate(cands)}

    def multi_top(order):
        multi = [c for c in order if id(c) in positions and (c.get("sources_unique", 0) >= 2 or len(c.get("ids", [])) >= 2)]
        ranked = [c for c in multi if not c.get("routine_event")] + [c for c in multi if c.get("routine_event")]
        return [positions[id(c)] for c in ranked[:5]]

    priority = list(dict.fromkeys(multi_top(world_order) + multi_top(china_order)))
    fill_order = sorted(range(len(cands)), key=lambda i: (bool(cands[i].get("routine_event")), -max(cands[i]["scores"]["importance"], cands[i]["scores"]["importance_china"])))
    deep_ids = (priority + [i for i in fill_order if i not in set(priority)])[: config.DEEP_STORIES]
    return {"cands": cands, "groups": groups, "deep_ids": set(deep_ids), "clusters": len(clustered["clusters"]), "seconds": cluster_seconds}


def _is_multi_source(story: dict) -> bool:
    """多独立媒体报道才算多源；仅旧数据缺 sources_unique 时退回归并篇数 n>=2。"""
    sources_unique = story.get("sources_unique")
    return sources_unique >= 2 if _is_num(sources_unique) and sources_unique > 0 else (story.get("n") or 0) >= 2


def _thread_lead_score(story: dict, store: StoryMetaStore, perspective: str = "world") -> float:
    """同主线代表事件优选分：重要度为主，高热度与多独立媒体加分，纯评论/分析降权。"""
    imp = _score_of(story, perspective)
    scores = story.get("scores")
    heat = float(scores["heat"]) if isinstance(scores, dict) and _is_num(scores.get("heat")) else 0.0
    coverage = 3.0 * math.log2(max(1, min(int(story.get("sources_unique") or story.get("n") or 1), 16)))
    return imp + 0.15 * heat + coverage - (8.0 if is_analysis_story(story, store) else 0.0)


def _fill(chosen: list[dict], pool, n: int, take, accept=None) -> None:
    """按顺序补满 n 席；accept 为空表示来者不拒（take 自己负责主线席位约束）。"""
    for story in pool:
        if len(chosen) >= n:
            return
        if accept is None or accept(story):
            take(story)


def _top_core(pool: list[dict], n: int, store: StoryMetaStore, perspective: str) -> tuple[list[dict], set[int], dict[str, int]]:
    chosen: list[dict] = []
    chosen_ids: set[int] = set()
    thread_count: dict[str, int] = {}

    def take(cand: dict) -> bool:
        thread = cand.get("thread")
        if thread and thread_count.get(thread, 0) >= 1:
            return False
        chosen.append(cand)
        chosen_ids.add(id(cand))
        if thread:
            thread_count[thread] = thread_count.get(thread, 0) + 1
        return True

    _fill(chosen, pool, n, take, lambda s: s.get("pinned"))
    eligible = [s for s in pool if id(s) not in chosen_ids and _is_multi_source(s) and not store.get(s).superseded]
    by_thread: dict[str, list[dict]] = {}
    multi_candidates: list[tuple[float, dict]] = []
    for story in eligible:
        thread = story.get("thread")
        if not thread:
            multi_candidates.append((_score_of(story, perspective), story))
        elif thread_count.get(thread, 0) == 0:
            by_thread.setdefault(thread, []).append(story)
    for members in by_thread.values():
        lead = max(members, key=lambda s: (_thread_lead_score(s, store, perspective), _score_of(s, perspective), -s.get("id", 0)))
        best = max((m for m in members if not is_analysis_story(m, store)), key=lambda s: _score_of(s, perspective), default=lead)
        if _score_of(best, perspective) - _score_of(lead, perspective) >= config.THREAD_LEAD_IMP_GAP:
            lead = best
        multi_candidates.append((max(_score_of(m, perspective) for m in members), lead))
    multi_candidates.sort(key=lambda pair: (not is_top_eligible_source_mix(pair[1]), store.get(pair[1]).routine_event, -pair[0], -_heat_of(pair[1]), pair[1].get("id", 0)))
    _fill(chosen, [story for _, story in multi_candidates], n, take)
    _fill(chosen, pool, n, take, lambda s: id(s) not in chosen_ids and not store.get(s).superseded and not store.get(s).routine_event)
    _fill(chosen, pool, n, take, lambda s: id(s) not in chosen_ids and not store.get(s).superseded)
    return chosen, chosen_ids, thread_count


def pick_top(
    stories: Sequence[dict], n: int = 5, store: StoryMetaStore | None = None, *,
    perspective: str = "world", domestic_floor: bool | None = None,
) -> list[int]:
    """按视角取 Top n：前 5 席严格每主线 1 席；n>5 时外延席位至多每主线 2 席。"""
    store = store or default_store()
    use_domestic_floor = (perspective == "china") if domestic_floor is None else bool(domestic_floor)
    pool = sorted(stories, key=lambda s: (-_score_of(s, perspective), -_heat_of(s), s.get("id", 0)))
    head_n = min(max(1, int(n)), 5)
    chosen, chosen_ids, thread_count = _top_core(pool, head_n, store, perspective)

    if len(chosen) >= head_n and use_domestic_floor and not any(s.get("iso3") == "CHN" for s in chosen):
        victim = min((s for s in chosen if not s.get("pinned")), key=lambda s: _score_of(s, perspective), default=None)
        others = {s.get("thread") for s in chosen if s is not victim and s.get("thread")}
        cand = next((s for s in pool if victim is not None and s.get("iso3") == "CHN" and not store.get(s).superseded
                     and _score_of(s, perspective) >= config.DOMESTIC_SLOT_MIN and s.get("thread") not in others), None)
        if cand is not None:
            chosen = [cand if s is victim else s for s in chosen]
            chosen_ids = {id(s) for s in chosen}
            thread_count = {}
            for s in chosen:
                if s.get("thread"):
                    thread_count[s["thread"]] = thread_count.get(s["thread"], 0) + 1
    head = sorted(chosen, key=lambda s: (-_score_of(s, perspective), -_heat_of(s), s.get("id", 0)))
    if n <= 5:
        return [s["id"] for s in head]

    remaining = [s for s in pool if id(s) not in {id(x) for x in head} and not store.get(s).superseded]
    extension: list[dict] = []
    counts = dict(thread_count)
    for require_multi in (True, False):
        for limit in (1, 2):
            for story in remaining:
                if len(extension) + len(head) >= n:
                    break
                if id(story) in {id(x) for x in extension}:
                    continue
                thread = story.get("thread")
                if thread and counts.get(thread, 0) >= limit:
                    continue
                if require_multi and not _is_multi_source(story):
                    continue
                extension.append(story)
                if thread:
                    counts[thread] = counts.get(thread, 0) + 1
    extension = sorted(extension, key=lambda s: (-_score_of(s, perspective), -_heat_of(s), s.get("id", 0)))
    return [s["id"] for s in head + extension[: max(0, n - len(head))]]


def pick_hot(stories: Sequence[dict], n: int = 5) -> list[int]:
    """热议榜：按 scores.heat 降序取 n 件，多源优先、同 thread 最多 2 席。"""
    pool = sorted(stories, key=lambda s: (-_heat_of(s), -_importance_of(s), s.get("id", 0)))
    chosen: list[dict] = []
    chosen_ids: set[int] = set()
    threads: dict[str, int] = {}

    def take(cand: dict) -> bool:
        thread = cand.get("thread")
        if thread and threads.get(thread, 0) >= 2:
            return False
        chosen.append(cand)
        chosen_ids.add(id(cand))
        if thread:
            threads[thread] = threads.get(thread, 0) + 1
        return True

    _fill(chosen, pool, n, take, _is_multi_source)
    _fill(chosen, pool, n, take, lambda s: id(s) not in chosen_ids)
    return [s["id"] for s in sorted(chosen, key=lambda s: -_heat_of(s))]


def _resort(stories: list[dict]) -> dict[int, int]:
    """按 scores.importance 降序就地重排并重发 id，返回旧 id → 新 id 的映射。"""
    stories.sort(key=lambda s: (-_importance_of(s), -_heat_of(s)))
    old_to_new = {s["id"]: i for i, s in enumerate(stories) if _is_num(s.get("id"))}
    for new_id, story in enumerate(stories):
        story["id"] = new_id
    return old_to_new


def _reindex_stories(stories: list[dict], links: list[dict], threads: list[dict], prev_map: dict[int, int]) -> tuple[list[dict], list[dict], dict[int, int]]:
    """最终版面：重排重发 id，同步映射 links/threads/prev_map。"""
    old_to_new = _resort(stories)
    new_links = [{**link, "a": old_to_new[link["a"]], "b": old_to_new[link["b"]]}
                 for link in links if link.get("a") in old_to_new and link.get("b") in old_to_new]
    for thread in threads:
        thread["story_ids"] = sorted(old_to_new[i] for i in thread.get("story_ids", []) if i in old_to_new)
    return new_links, threads, {old_to_new[k]: v for k, v in prev_map.items() if k in old_to_new}


def _by_rank(stories: Sequence[dict]) -> list[dict]:
    return sorted(stories, key=lambda s: (-_importance_of(s), -_heat_of(s), s.get("id", 0)))


def _text_for_item(item: dict) -> str:
    return f"{item.get('title', '')} {str(item.get('summary') or '')[:160]}"


def _cluster_pair_text(cluster: dict, items: Sequence[dict]) -> str:
    ids = cluster.get("ids") or [cluster["rep_idx"]]
    return " | ".join(_text_for_item(items[i]).strip() for i in ids[:3])[:400]
