"""Stage 1（聚类 → Jev 打分 → 24-36 精选）与全文共用的文本、分数、衰减与排名工具。"""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Sequence

from .. import config
from .. import jev as jev_mod
from ..cluster import _media_key, count_independent_sources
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


def _imp(value, default: int = 5) -> int:
    try:
        return max(1, min(10, int(round(float(value)))))
    except (TypeError, ValueError):
        return default


def imp_from_importance(importance: float) -> int:
    """0-100 慢变量重要性 → 1-10 整数（四舍五入，单调不减，向后兼容旧 imp 字段）。

    连续的 0-100 压成 10 个桶，按鸽笼原理不可能严格单调：同一桶里的不同重要性给出同一个 imp。
    """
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


def _uncapped_importance_of(story: dict, store: StoryMetaStore | None = None) -> float:
    """单源封顶前的真实重要性；缺该元数据时退回当前 importance。"""
    raw = (store or default_store()).get(story).uncapped_importance
    if _is_num(raw):
        return float(raw)
    return _importance_of(story)


def _heat_of(story: dict) -> float:
    scores = story.get("scores")
    if isinstance(scores, dict) and _is_num(scores.get("heat")):
        return float(scores["heat"])
    return _importance_of(story)


_HEAT_HALF_LIFE = {"developing": 36.0, "new": 24.0, "ongoing": 14.0}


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
    if pub is None or gen is None:
        return None
    return max(0.0, (gen - pub).total_seconds() / 3600)


def _published_factor(age_h: float | None) -> float:
    """真实发布年龄衰减：最新报道已超 24h / 36h 的事件，即使本版 status=new 也要让位给新鲜大事。"""
    if age_h is None:
        return 1.0
    return 0.6 if age_h > 36 else (0.8 if age_h > 24 else 1.0)


def apply_staleness_decay(
    stories: list[dict], generated: str, store: StoryMetaStore | None = None
) -> None:
    """旧闻衰减 + heat：
    ① 真实发布年龄（published_at）超 24h / 36h 打折 importance，与 status 无关；
    ② ongoing 且距 first_seen 超龄时打折；两者取较强的一个，不叠乘。
    幂等：每件事每种衰减只打一次（build 在 D 步前后各调用一次）。同时计算 heat 并重导 imp。
    折扣力度与衰减前重要性存在 StoryMetaStore 里，不写进 story 字典；多次收紧都从
    `base_importance × target` 一次算到位，不在上一轮的中间值上继续乘除。"""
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
            base = meta.base_importance if _is_num(meta.base_importance) \
                else float(scores.get("importance", 0)) / applied
            meta.base_importance = base
            scores["importance"] = round(max(0.0, base * target), 1)
            meta.decay_applied = target
        cluster_age = meta.min_hours_ago
        fresh_age = min(age_h, float(cluster_age)) if _is_num(cluster_age) else age_h
        scores["heat"] = compute_heat(
            story.get("sources_unique") or story.get("n") or 1,
            story.get("n") or 1,
            story.get("status"),
            fresh_age,
        )
        if _is_num(scores.get("importance")):
            story["imp"] = imp_from_importance(scores["importance"])


_SUPERSEDED_FACTOR = 0.6         # 被反转旧簇的 importance 折扣
_SUPERSEDED_RANK_PENALTY = 25.0  # 被反转旧簇的预选综合分扣减
_STALE_HOURS = 24.0  # 早于本版交易日收盘前 24h 的报道只当背景，不得解释当日行情


def cluster_and_rank(items: Sequence[dict], jev, local_cluster) -> dict:
    """Stage 1：本地聚类 + Jev 灰区合并仲裁 + 四维打分 + Top10 校准 + 24-36 精选 + deep 席位。"""
    started = time.time()
    clustered = local_cluster.cluster_items(items)
    clusters = clustered["clusters"]
    # 方向相反且跨转折点的簇对不进入 Jev 合并（「反弹前暴跌」≠「反弹后大涨」）
    gray_pairs = [p for p in clustered["gray_pairs"] if not p.get("direction_conflict")]
    if jev.available() and gray_pairs:
        merge_jobs = [
            (
                pair["a"],
                pair["b"],
                _text_for_item(items[clusters[pair["a"]]["rep_idx"]]),
                _text_for_item(items[clusters[pair["b"]]["rep_idx"]]),
            )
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
    # 预排序：多源覆盖 + 中文信源 + 涉华 + 权威一手信源 + 新鲜度，再把前 260 簇交给 Jev 打分
    def _pre_rank(cluster: dict) -> tuple:
        authority = min(2.0, 0.7 * sum(1 for i in cluster.get("ids", []) if _is_authority(items[i])))
        fresh = max(0.0, 1.0 - float(cluster.get("min_hours_ago", 24)) / 24.0)
        return (
            -(cluster.get("sources_n", 1) * 3 + (1.5 if cluster.get("has_zh") else 0)
              + (1.0 if cluster.get("is_china_hint") else 0) + authority + fresh * 2.0),
            float(cluster.get("min_hours_ago", 24)),
            -cluster.get("n", 1),
        )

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
        }
        # 剔除单源低质量非新闻（软文/八卦/琐碎地方新闻）
        if is_real < 0.35 and cluster.get("sources_n", 1) <= 1 and len(score_pool) > config.STORY_MAX:
            continue
        importance = jev_mod.weighted_importance(dims, china_relevance=china_rel)
        superseded = bool(cluster.get("superseded"))
        if superseded:   # 同主题方向相反、已被更新走势反转的旧簇：大幅降权，禁止进 top
            importance = round(importance * _SUPERSEDED_FACTOR, 1)
        fresh_bonus = max(0.0, 1.0 - float(cluster.get("min_hours_ago", 24)) / 24.0)
        rank_score = (
            importance
            + min(cluster.get("sources_n", 1), 8) * 2.5
            + is_real * 6.0
            + china_rel * 3.0
            + fresh_bonus * 4.0
            - (10.0 if cluster.get("sources_n", 1) <= 1 else 0.0)
            - (_SUPERSEDED_RANK_PENALTY if superseded else 0.0)
        )
        cands.append({
            "e": items[cluster["rep_idx"]].get("title", ""),
            "ids": cluster["ids"],
            "imp": imp_from_importance(importance),
            "rank_score": round(rank_score, 2),
            "where": items[cluster["rep_idx"]].get("region", "global"),
            "region": cluster.get("region_hint", "global"),
            "sources_unique": int(cluster.get("sources_n", 1)),
            "scores": {"importance": importance,
                       "impact": dims["impact"], "materiality": dims["materiality"],
                       "durability": dims["durability"], "market": dims["market_impact"]},
            "cluster": cluster,
            "superseded": superseded,
        })
    cluster_seconds = time.time() - started
    _log(
        f"  stories: 本地聚类 {len(clustered['clusters'])} 组→合并后 {len(clusters)} 组→入围 {len(cands)} 组，"
        f"Jev 调用 {jev.calls} 次（缓存 {jev.cache_hits}）（{_seconds(started)}）"
    )
    if not cands:
        raise RuntimeError("本地聚类没有产出任何候选事件")

    # Top 10 候选做 Jev 成对校准，校准偏移直接加到 importance（clamp 到 [0,100]）
    cands.sort(key=lambda c: -c["scores"]["importance"])
    offsets = jev.calibrate_top_pairs(
        [{"text": _text_for_item(items[c["cluster"]["rep_idx"]])} for c in cands[:10]]
    )
    for cand, offset in zip(cands, offsets):
        if offset:
            cand["scores"]["importance"] = round(
                max(0.0, min(100.0, cand["scores"]["importance"] + offset)), 1
            )
            cand["rank_score"] = round(cand["rank_score"] + offset, 2)
            cand["imp"] = imp_from_importance(cand["scores"]["importance"])
    if any(offsets):
        _log(f"  stories: 成对校准偏移 {offsets[:10]}")

    # 精选 24-36 条：先按综合分排，同时保证各主要大洲至少留 2 件有质量的候选
    cands.sort(key=lambda row: (-row["rank_score"], -len(row["ids"])))
    selected_idx: list[int] = list(range(min(config.STORY_MAX, len(cands))))
    selected_set = set(selected_idx)
    for region in ("asia", "europe", "mideast", "africa", "americas", "oceania"):
        have = sum(1 for i in selected_idx if cands[i].get("region") == region)
        if have >= 2:
            continue
        pool_r = [i for i in range(len(cands)) if i not in selected_set and cands[i].get("region") == region and cands[i]["imp"] >= 6]
        for idx_r in pool_r[: 2 - have]:
            if len(selected_idx) >= config.STORY_MAX:
                # 换掉当前选中里数量最多地区的末尾项
                reg_counts: dict[str, int] = {}
                for i in selected_idx:
                    r = cands[i].get("region") or "global"
                    reg_counts[r] = reg_counts.get(r, 0) + 1
                drop_pos = next(
                    (pos for pos in range(len(selected_idx) - 1, -1, -1)
                     if reg_counts.get(cands[selected_idx[pos]].get("region") or "global", 0) > 3),
                    None,
                )
                if drop_pos is not None:
                    selected_set.discard(selected_idx.pop(drop_pos))
            if len(selected_idx) < config.STORY_MAX:
                selected_idx.append(idx_r)
                selected_set.add(idx_r)

    selected_idx.sort(key=lambda i: (-cands[i]["rank_score"], -len(cands[i]["ids"])))
    cands = [cands[i] for i in selected_idx]
    groups = [{"cands": [i], "imp": cands[i]["imp"]} for i in range(len(cands))]

    # deep 深度要闻：多源优先的 importance 前 DEEP_STORIES 名，保证 top 事件一定是 deep
    deep_order = sorted(range(len(groups)), key=lambda i: -cands[i]["scores"]["importance"])
    multi_deep = [
        i for i in deep_order
        if cands[i].get("sources_unique", 0) >= 2 or len(cands[i].get("ids", [])) >= 2
    ]
    ranked_deep = (multi_deep + [i for i in deep_order if i not in set(multi_deep)])[: config.DEEP_STORIES]

    return {
        "cands": cands,
        "groups": groups,
        "deep_ids": set(ranked_deep),
        "clusters": len(clustered["clusters"]),
        "seconds": cluster_seconds,
    }


def _is_multi_source(story: dict) -> bool:
    """多独立媒体报道才算多源：提供 sources_unique（正整数）时严格要求 >=2，
    同一家媒体连发多条不算；仅旧数据缺该字段时退回归并篇数 n>=2。"""
    sources_unique = story.get("sources_unique")
    if _is_num(sources_unique) and sources_unique > 0:
        return sources_unique >= 2
    return (story.get("n") or 0) >= 2


def _thread_lead_score(story: dict, store: StoryMetaStore) -> float:
    """同主线代表事件优选分：重要度为主，高热度与多独立媒体加分，纯评论/分析降权。"""
    imp = _importance_of(story)
    scores = story.get("scores")
    has_heat = isinstance(scores, dict) and _is_num(scores.get("heat"))
    heat = float(scores["heat"]) if has_heat else 0.0
    unique = int(story.get("sources_unique") or story.get("n") or 1)
    coverage = 3.0 * math.log2(max(1, min(unique, 16)))
    penalty = 8.0 if is_analysis_story(story, store) else 0.0
    return imp + (0.15 * heat if has_heat else 0.0) + coverage - penalty


def _fill(chosen: list[dict], pool, n: int, take, accept=None) -> None:
    """按顺序补满 n 席；accept 为空表示来者不拒（take 自己负责主线席位约束）。"""
    for story in pool:
        if len(chosen) >= n:
            return
        if accept is None or accept(story):
            take(story)


def pick_top(
    stories: Sequence[dict], n: int = 5, store: StoryMetaStore | None = None
) -> list[int]:
    """今日大事：按 scores.importance（无则退回 imp）与来源阵营资格取 n 件。

    硬约束：① 优先多源（sources_unique>=2，缺该字段时退回 n>=2，单源仅在全版不足时补位），纯单一官方阵营仪式稿让位跨阵营多源；
    ② 同一 thread 最多占 1 席（pinned=True 优先），同主线多条多源事件先选高覆盖一手主新闻代表该主线；
    ③ 落盘顺序按 importance 单调不增；④ 国内大事保底一席（config.DOMESTIC_SLOT_MIN）。
    """
    store = store or default_store()
    pool = sorted(stories, key=lambda s: (-_importance_of(s), -_heat_of(s), s.get("id", 0)))
    chosen: list[dict] = []
    chosen_ids: set[int] = set()
    used_threads: set[str] = set()

    def take(cand: dict) -> bool:
        thread = cand.get("thread")
        if thread and thread in used_threads:
            return False
        chosen.append(cand)
        chosen_ids.add(id(cand))
        if thread:
            used_threads.add(thread)
        return True

    _fill(chosen, pool, n, take, lambda s: s.get("pinned"))   # pinned 优先，仍占主线席位

    # 多源候选：同主线多条事件先选出最具代表性的主新闻，并沿用该主线最高多源重要度参与全版竞争
    eligible = [s for s in pool if id(s) not in chosen_ids and _is_multi_source(s) and not store.get(s).superseded]
    by_thread: dict[str, list[dict]] = {}
    multi_candidates: list[tuple[float, dict]] = []
    for story in eligible:
        thread = story.get("thread")
        if not thread:
            multi_candidates.append((_importance_of(story), story))
        elif thread not in used_threads:
            by_thread.setdefault(thread, []).append(story)
    for members in by_thread.values():
        lead = max(members, key=lambda s: (_thread_lead_score(s, store), _importance_of(s), -s.get("id", 0)))
        best = max((m for m in members if not is_analysis_story(m, store)), key=_importance_of, default=lead)
        lead = best if _importance_of(best) - _importance_of(lead) >= config.THREAD_LEAD_IMP_GAP else lead  # 起因政策明显更重要时不被热度/媒体数更高的行情结果抢走
        multi_candidates.append((max(_importance_of(m) for m in members), lead))
    multi_candidates.sort(key=lambda pair: (not is_top_eligible_source_mix(pair[1]), -pair[0], -_heat_of(pair[1]), pair[1].get("id", 0)))
    _fill(chosen, [story for _, story in multi_candidates], n, take)

    # 全版多源不足时单源补位（被反转的旧走势不补位）
    _fill(chosen, pool, n, take, lambda s: id(s) not in chosen_ids and not store.get(s).superseded)
    if len(chosen) >= n and not any(s.get("iso3") == "CHN" for s in chosen):  # ④ 前五没有国内事件：最强国内事件换下第五名
        victim = min((s for s in chosen if not s.get("pinned")), key=_importance_of, default=None)
        others = {s.get("thread") for s in chosen if s is not victim and s.get("thread")}
        cand = next((s for s in pool if victim is not None and s.get("iso3") == "CHN" and not store.get(s).superseded
                     and _importance_of(s) >= config.DOMESTIC_SLOT_MIN and s.get("thread") not in others), None)
        chosen = [cand if s is victim else s for s in chosen] if cand is not None else chosen
    return [s["id"] for s in sorted(chosen, key=lambda s: -_importance_of(s))]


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
    """按 scores.importance 降序就地重排并重发 id，返回旧 id → 新 id 的映射（尚无 id 的事件不参与映射）。"""
    stories.sort(key=lambda s: (-_importance_of(s), -_heat_of(s)))
    old_to_new = {s["id"]: i for i, s in enumerate(stories) if _is_num(s.get("id"))}
    for new_id, story in enumerate(stories):
        story["id"] = new_id
    return old_to_new


def _reindex_stories(
    stories: list[dict], links: list[dict], threads: list[dict], prev_map: dict[int, int]
) -> tuple[list[dict], list[dict], dict[int, int]]:
    """最终版面：重排重发 id，同步映射 links/threads/prev_map。"""
    old_to_new = _resort(stories)
    new_links = [
        {**link, "a": old_to_new[link["a"]], "b": old_to_new[link["b"]]}
        for link in links
        if link.get("a") in old_to_new and link.get("b") in old_to_new
    ]
    for thread in threads:
        thread["story_ids"] = sorted(
            old_to_new[i] for i in thread.get("story_ids", []) if i in old_to_new
        )
    new_prev = {old_to_new[k]: v for k, v in prev_map.items() if k in old_to_new}
    return new_links, threads, new_prev


def _by_rank(stories: Sequence[dict]) -> list[dict]:
    return sorted(stories, key=lambda s: (-_importance_of(s), -_heat_of(s), s.get("id", 0)))


def _text_for_item(item: dict) -> str:
    return f"{item.get('title', '')} {str(item.get('summary') or '')[:160]}"
