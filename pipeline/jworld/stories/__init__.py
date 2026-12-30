"""今日世界的事件流水线：Stage 1 聚类排名 → Stage 2 深度素材 → Stage 3 卡片 → 去重 → Stage 4 关联与主线。

拆包后各阶段分文件，`build()` 只做编排：

| 模块 | 职责 |
|---|---|
| `prompts` | C/D 步与深度补写提示词 |
| `context` | `StageMeta` / `StoryMetaStore`：只在内存里流转的事件元数据 + 进度日志 |
| `rank` | 文本/分数/衰减/排名工具与 Stage 1 `cluster_and_rank` |
| `write` | Stage 2/3：深度素材补抓、`step_c` 卡片生成、来源与时间线 |
| `dedupe` | 重复事件合并（字面、同槽与 Jev 语义仲裁） |
| `synthesize` | Stage 4 `step_d`、数据摘要、关联/主线/大标题、深度字段补写 |
| `translate` | 地震/灾害地名与日程汉化 |

本模块同时把全部对外符号原样导出，保证 `jworld.stories` 的老用法（含单测
monkeypatch `stories.config` / `stories.JevClient` / `stories.local_cluster` /
`stories.build_data_notes`）继续成立。
"""

from __future__ import annotations

import concurrent.futures as cf
import re
import time
from typing import Sequence

from .. import cluster as local_cluster
from .. import config
from ..cluster import count_independent_sources
from ..data_notes import build_data_notes
from ..edition import apply_first_seen, apply_story_status, bigram_jaccard
from ..geo import Geo
from ..jev import JevClient
from ..llm import LLMClient
from ..validate import apply_severity
from ..validation.rules import find_ungrounded_figures
from .context import StageMeta, StoryMetaStore, _log, _seconds, is_analysis_story, is_opinion_title
from .deep import write_deep_reports
from .dedupe import _core_grams, _dedupe_rep, _same_slot, dedupe_stories, merge_story, slot_overlap
from .prompts import SYS_C, SYS_C_DEEP, SYS_CAUSE, SYS_D, SYS_FILL
from .rank import (
    CJK, _BJ, _STALE_HOURS, _SUPERSEDED_FACTOR, _SUPERSEDED_RANK_PENALTY, _by_rank, _heat_of, _imp,
    _importance_of, _is_multi_source, _is_num, _media_key, _parse_iso, _published_factor,
    _reindex_stories, _resort, _score_of, _text_for_item, _uncapped_importance_of, apply_staleness_decay, char_set,
    cluster_and_rank, compute_heat, imp_from_importance, jaccard, norm_text, pick_hot, pick_top,
    published_age_hours,
)
from .synthesize import (
    SLUG, _apply_fill, _bj_stamp, _d_line, _market_context, _provisional_status, data_summary,
    deep_fields_empty, ensure_headline, fill_deep_fields, filter_links, fit_headline,
    normalize_threads, previous_context, slugify, step_d, write_ashare_policies,
)
from .translate import _CALENDAR_TERMS, _CALENDAR_ZH_VERSION, _has_cjk, translate_calendar, translate_hazards
from .write import (
    _cap_source_list, _count_bucket, _enrich_deep_items, _iso_list, _item_marker, _item_time_label,
    _first_published_at, _published_at, _sources, _story_block, normalize_card, step_c,
)

# 版次 JSON 里不允许出现的流水线内部字段（正常路径已由 StoryMetaStore 承载）
_INTERNAL_KEYS = ("_min_hours_ago", "_superseded", "_decay_applied", "_uncapped_importance", "_all_opinion")


def _strip_internal_keys(stories: Sequence[dict]) -> None:
    """兜底清理：确保返回的 story 字典不含任何 `_` 前缀内部字段。"""
    for story in stories:
        for key in _INTERNAL_KEYS:
            story.pop(key, None)


def _fill_prev_map(stories: list[dict], prev: dict | None, prev_map: dict[int, int]) -> None:
    """总编的 prev 对应偶有漏配（同一件事标题一字不差也被当成新事件，first_seen 与 RSS guid 跟着重置）：
    对没配上的事件按「共享原文链接」或「标题字符二元组 Jaccard ≥0.8」确定性补配，每个上一版事件只配一次。"""
    olds = [s for s in (prev or {}).get("stories") or [] if isinstance(s, dict) and isinstance(s.get("id"), int)]
    taken = set(prev_map.values())
    for story in stories:
        if story["id"] in prev_map:
            continue
        urls = {src.get("url") for src in story.get("sources") or [] if isinstance(src, dict) and src.get("url")}
        for old in olds:
            if old["id"] in taken:
                continue
            old_urls = {src.get("url") for src in old.get("sources") or [] if isinstance(src, dict)}
            if urls & old_urls or bigram_jaccard(old.get("title"), story.get("title")) >= 0.8:
                prev_map[story["id"]] = old["id"]
                taken.add(old["id"])
                break


_POLICY_CAUSE_RE = re.compile(r"央行|美联储|国常会|证监会|财政部|发改委|关税|制裁")


def name_thread_causes(client, stories: list[dict], top: Sequence[int]) -> int:
    """五件大事里的经济 / 行情卡若自身缺少政策起因且同主线有政策起因（国常会、央行、证监会……），改写 brief / why 点明它。
    只换不新增数字：改写稿里出现原卡与同主线卡都没有的数字就整条作废，保留原文。返回改写件数。"""
    by_id = {s["id"]: s for s in stories}
    jobs = []
    for sid in top:
        story = by_id.get(sid)
        if not story or story.get("cat") != "economy" or not story.get("thread"):
            continue
        if _POLICY_CAUSE_RE.search(f"{story.get('brief', '')} {story.get('why', '')}"):
            continue
        sibs = sorted((s for s in stories if s.get("thread") == story["thread"] and s["id"] != sid),
                      key=lambda s: -_importance_of(s))[:5]
        if any(_POLICY_CAUSE_RE.search(f"{s.get('title', '')} {s.get('brief', '')}") for s in sibs):
            jobs.append((story, sibs))

    def one(job):
        story, sibs = job
        block = (f"事件 {story['id']}：标题「{story.get('title', '')}」\n简介：{story.get('brief', '')}\nwhy：{story.get('why', '')}\n\n同主线其他事件：\n"
                 + "\n".join(f"- 事件 {s['id']}：「{s.get('title', '')}」{s.get('brief', '')}" for s in sibs))
        try:
            doc = client.chat_json(SYS_CAUSE, block, f"D-cause-{story['id']}")
        except Exception as exc:  # 尽力而为，失败保留原文
            _log(f"  stories: 事件 {story['id']} 起因点明失败（{exc}）")
            return 0
        doc = doc if isinstance(doc, dict) else {}
        brief, why = norm_text(str(doc.get("brief") or "")), norm_text(str(doc.get("why") or ""))
        cid = doc.get("cause_id")
        if not brief or not _is_num(cid) or int(cid) not in {s["id"] for s in sibs}:
            return 0
        corpus = " ".join(str(x.get(k) or "") for x in [story, *sibs] for k in ("title", "brief", "why"))
        if find_ungrounded_figures(brief + " " + why, corpus):
            _log(f"  stories: 事件 {story['id']} 起因改写带了新数字，弃用")
            return 0
        story["brief"] = brief
        story["why"] = why or story.get("why", "")
        return 1

    if not jobs:
        return 0
    with cf.ThreadPoolExecutor(max_workers=max(1, int(getattr(client, "concurrency", 1) or 1))) as pool:
        done = sum(pool.map(one, jobs))
    _log(f"  stories: 五件大事起因点明 {len(jobs)} 件候选，改写 {done} 件")
    return done


def build(
    client: LLMClient,
    geo: Geo,
    items: Sequence[dict],
    layers: dict,
    prev: dict | None,
    edition: str,
    generated: str,
) -> dict:
    """跑聚类→A 股线索→C→去重→D→终排，返回 {stories, links, threads, headline, headline_china, top, top_world, top_china, data_notes, stats}。"""
    store = StoryMetaStore()
    jev = JevClient()

    staged = cluster_and_rank(items, jev, local_cluster)
    cands, groups, deep_ids = staged["cands"], staged["groups"], staged["deep_ids"]
    timings: dict[str, float] = {"cluster": staged["seconds"]}

    started = time.time()
    _enrich_deep_items(items, cands, groups, deep_ids)
    stories = step_c(
        client, geo, cands, items, groups, layers=layers, deep_ids=deep_ids, store=store,
        generated=generated,
    )
    timings["C"] = time.time() - started

    stories = dedupe_stories(stories, jev=jev, store=store)
    for story in stories:
        story["first_seen"] = generated
    # D 步之前先按真实发布年龄衰减并重排，排名与 headline 候选才反映新鲜度（衰减幂等，D 后不会重复打折）
    apply_staleness_decay(stories, generated, store=store)
    _resort(stories)
    _log(f"  stories: 去重后 {len(stories)} 件")
    if len(stories) < config.STORY_MIN:
        _log(f"  stories: 警告：只有 {len(stories)} 件，少于 {config.STORY_MIN}")

    ashare_clues = [
        f"[{it.get('source', '')}] {it.get('title', '')}"
        for it in items
        if it.get("topic") == "ashare" or (it.get("zh") and any(w in str(it.get("title") or "") for w in ("A股", "央行", "证监会", "沪深", "科创", "政策", "降息", "降准", "财政", "发改委", "两市")))
    ][:20]

    started = time.time()
    meta = step_d(client, stories, layers, prev, edition=edition, ashare_clues=ashare_clues, generated=generated, store=store)
    timings["D"] = time.time() - started
    write_ashare_policies(layers, meta.get("ashare_policies"))

    ids = {s["id"] for s in stories}
    links = filter_links(meta.get("links", []), ids)
    threads = normalize_threads(meta.get("threads", []), ids, (prev or {}).get("threads", []))
    for story in stories:
        story["thread"] = next(
            (t["id"] for t in threads if story["id"] in t["story_ids"]), None
        )

    # data_notes 100% 确定性生成（不经 LLM），口径与前端表格一致
    data_notes = build_data_notes(layers, config.edition_kind(edition), now=_parse_iso(generated))

    prev_map = {
        int(row["id"]): int(row["prev"])
        for row in meta.get("prev", [])
        if isinstance(row, dict)
        and isinstance(row.get("id"), (int, float))
        and isinstance(row.get("prev"), (int, float))
        and int(row["id"]) in ids
    }
    _fill_prev_map(stories, prev, prev_map)
    apply_first_seen(stories, prev, prev_map, generated)
    apply_story_status(stories, prev, prev_map, jev=jev)
    delta = {
        "new": sum(1 for s in stories if s.get("status") == "new"),
        "developing": sum(1 for s in stories if s.get("status") == "developing"),
        "ongoing": sum(1 for s in stories if s.get("status") == "ongoing"),
    }
    # 隔日 ongoing 旧闻温和衰减 importance + 计算 heat + 重导 imp，然后统一重排重发 id
    apply_staleness_decay(stories, generated, store=store)
    links, threads, prev_map = _reindex_stories(stories, links, threads, prev_map)

    top_world = pick_top(stories, n=config.TOP_EXPANDED_MAX, store=store, perspective="world")
    top = top_world[:5]
    top_china = pick_top(stories, n=config.TOP_EXPANDED_MAX, store=store, perspective="china")
    hot = pick_hot(stories)
    lead_ids = set(top) | set(top_china[:5])

    # 最终 deep 席位：双视角前 5 必占深卡，其余按双视角高分、非例行公事与多源优先补足至 DEEP_STORIES
    final_order = sorted(stories, key=lambda s: -max(_importance_of(s), _score_of(s, "china")))
    extra = [s for s in final_order if s["id"] not in lead_ids]
    non_routine = [s for s in extra if not getattr(store.get(s), "routine_event", False)]
    routine = [s for s in extra if getattr(store.get(s), "routine_event", False)]
    ordered_extra = (
        [s for s in non_routine if _is_multi_source(s)]
        + [s for s in non_routine if not _is_multi_source(s)]
        + [s for s in routine if _is_multi_source(s)]
        + [s for s in routine if not _is_multi_source(s)]
    )
    deep_final = set(lead_ids) | {s["id"] for s in ordered_extra[: max(0, config.DEEP_STORIES - len(lead_ids))]}
    for story in stories:
        tier = "deep" if story["id"] in deep_final else "brief"
        if tier == "brief" and story.get("tier") == "deep":
            story["market_reaction"] = ""
            story["watch_next"] = ""
        story["tier"] = tier
    # 重排后新晋 deep / top、但卡片是按 brief 写的（两个深度字段都空）→ 定向补写，不留空壳等闸门降级
    hollow = [s for s in stories if s.get("tier") == "deep" and deep_fields_empty(s)]
    if hollow:
        filled = fill_deep_fields(client, [(s["id"], _story_block(s)) for s in hollow], layers, tag="D-fill")
        for story in hollow:
            _apply_fill(story, filled.get(story["id"], {}))
    name_thread_causes(client, stories, list(dict.fromkeys([*top, *top_china[:5]])))  # 行情卡点明同主线的政策起因
    apply_severity(stories)  # 语义化紧急程度，与 imp 解耦，urgent 每版封顶 3 件
    deep_started = time.time()
    write_deep_reports(client, stories, threads, items, layers=layers, prev=prev)
    timings["deep"] = time.time() - deep_started
    headline = ensure_headline(client, str(meta.get("headline") or ""), stories, top=top, layers=layers)
    headline_china = ensure_headline(
        client, str(meta.get("headline_china") or ""), stories, top=top_china[:5], layers=layers,
        label="中国视角与市场", tag="D-headline-china",
    )
    _log(
        f"  stories: D 步关联 {len(links)} 条、主线 {len(threads)} 条、"
        f"对上上一版 {len(prev_map)} 件（{_seconds(started)}）"
    )
    _strip_internal_keys(stories)

    return {
        "stories": stories,
        "links": links,
        "threads": threads,
        "headline": headline,
        "headline_china": headline_china,
        "top": top,
        "top_world": top_world,
        "top_china": top_china,
        "hot": hot,
        "delta": delta,
        "data_notes": data_notes,
        "prev_map": prev_map,
        "candidates": len(cands),
        "timings": timings,
        "clusters": staged["clusters"],
        "jev_calls": jev.calls,
        "deep_stories": sum(1 for story in stories if story.get("tier") == "deep"),
    }
