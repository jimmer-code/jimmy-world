"""Stage 2/3：深度素材补抓、C 步卡片生成与来源、时间线整理。"""

from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import re
import threading
import time
from pathlib import Path
from typing import Iterable, Sequence

from .. import config
from ..cluster import count_independent_sources
from ..geo import Geo, is_china
from ..llm import LLMClient, LLMError
from .context import StoryMetaStore, _is_num, _log, default_store, is_opinion_title, publication_bounds, published_at as _source_published_at, source_pick_key, source_sort_key
from .prompts import SYS_C, SYS_C_DEEP
from .rank import _BJ, _STALE_HOURS, _imp, _media_key, _parse_iso, imp_from_importance, norm_text
from .synthesize import (
    _apply_fill,
    _bj_stamp,
    _market_context,
    deep_fields_empty,
    fill_deep_fields,
)


def _item_marker(item: dict) -> str:
    ago = item.get("hours_ago")
    if isinstance(ago, (int, float)):
        freshness = "[旧闻] " if ago >= _STALE_HOURS else f"[{ago:.0f}h前] "
    else:
        freshness = "[时间未知] "
    return freshness + ("[评论] " if item.get("is_opinion") else "")


def _item_time_label(item: dict) -> str:
    """C 步素材的北京时间标注：[旧闻·11-23 08:12] / [11-24 21:05] / [时间未知]。"""
    when = _parse_iso(item.get("time"))
    if when is None:
        return "[时间未知]"
    ago = item.get("hours_ago")
    tag = "旧闻·" if isinstance(ago, (int, float)) and ago >= _STALE_HOURS else ""
    return f"[{tag}北京时间{when.astimezone(_BJ):%m-%d %H:%M}]"


def _iso_list(geo: Geo) -> str:
    return "、".join(f"{c['zh']}={c['iso']}" for c in geo.countries.values())


def _count_bucket(n: int) -> str:
    """报道篇数桶：量级明显跃升时卡片指纹变化、缓存自然 miss 重写。"""
    for cap, label in ((1, "1"), (3, "2-3"), (7, "4-7"), (15, "8-15")):
        if n <= cap: return label
    return "16+"


def normalize_card(card: dict, geo: Geo, plan: str) -> dict | None:
    """把模型卡片收拾干净：iso3 必须真实，坐标不合规就换质心。"""
    if not isinstance(card, dict):
        return None
    title = norm_text(str(card.get("title") or ""))[:24]
    if not title:
        return None
    place = norm_text(str(card.get("place") or ""))
    country_text = norm_text(str(card.get("country") or ""))
    iso3 = str(card.get("iso3") or "").strip().upper()
    if not geo.has(iso3):
        iso3 = geo.iso_for_text(f"{country_text} {place} {title}") or ""

    lat, lng = card.get("lat"), card.get("lng")
    try:
        lat, lng = float(lat), float(lng)
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise ValueError
    except (TypeError, ValueError):
        lat = lng = None

    if not iso3 and lat is not None and lng is not None:
        iso3 = geo.country_at(lat, lng) or ""
    if not iso3:
        iso3 = geo.iso_for_text(plan) or ""
    if not iso3:
        _log(f"  stories: 卡片「{title}」找不到国家，跳过")
        return None

    known = geo.known_point(place)
    if known:
        lat, lng = known
    elif lat is None or lng is None:
        lat, lng = geo.centroid(iso3)
    lat, lng, changed = geo.fix_point(iso3, lat, lng)
    if changed:
        _log(f"  stories: 「{title}」坐标不在 {iso3} 范围内，改用该国质心 ({lat}, {lng})")

    country = geo.name_for(iso3)
    cat = str(card.get("cat") or "").strip().lower()
    if cat not in config.CATS:
        cat = "society"
    brief = norm_text(str(card.get("brief") or ""))
    why = norm_text(str(card.get("why") or ""))
    if not brief:
        brief = plan
    if not why or any(phrase in why for phrase in ("主要影响当地和周边地区", "暂时看不出和我们的直接关系", "暂无直接关系")):
        why = ""

    return {
        "title": title,
        "brief": brief,
        "why": why,
        "cat": cat,
        "imp": _imp(card.get("imp")),
        "place": place or country,
        "country": country,
        "iso3": iso3,
        "lat": round(lat, 2),
        "lng": round(lng, 2),
        "region": geo.region_for(iso3),
        "thread": None,
        "is_china": is_china(iso3, title, brief),
        "market_reaction": norm_text(str(card.get("market_reaction") or "")),
        "watch_next": norm_text(str(card.get("watch_next") or "")),
    }


def step_c(
    client: LLMClient,
    geo: Geo,
    cands: Sequence[dict],
    items: Sequence[dict],
    groups: Sequence[dict],
    layers: dict | None = None,
    deep_ids: set[int] | None = None,
    store: StoryMetaStore | None = None,
    generated: str | None = None,
) -> list[dict]:
    store = store or default_store()
    system = SYS_C.replace("__ISO_LIST__", _iso_list(geo))

    # 事件级卡片缓存：同一事件（模型+tier+头部源指纹+篇数桶）直接复用卡片，
    # 只把没命中的送给 LLM。client 没开磁盘缓存（如单测 mock）时整体不启用。
    use_card_cache = bool(getattr(client, "use_cache", False))
    card_dir = Path(config.CARD_CACHE_DIR)

    def is_deep(sid: int) -> bool:
        return deep_ids is None or sid in deep_ids

    def _card_key(sid: int) -> str:
        group = groups[sid]
        deep = is_deep(sid)
        tier = "deep" if deep else "brief"
        prompt_hash = hashlib.sha256((SYS_C + (SYS_C_DEEP if deep else "")).encode("utf-8")).hexdigest()[:12]
        source_ids = sorted({i for c in group["cands"] for i in cands[c]["ids"]})
        markers = sorted(str(items[i].get("url") or items[i].get("title") or "") for i in source_ids)
        raw = "\x00".join(
            [str(getattr(client, "model", "") or ""), tier, prompt_hash, _count_bucket(len(source_ids))]
            + markers[:6]
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _card_ttl(sid: int) -> float:
        deep = deep_ids is None or sid in deep_ids
        return config.CARD_CACHE_DEEP_TTL_HOURS if deep else config.CARD_CACHE_TTL_HOURS

    def _read_card(sid: int) -> dict | None:
        if not use_card_cache:
            return None
        try:
            path = card_dir / f"{_card_key(sid)}.json"
            if not path.exists() or time.time() - path.stat().st_mtime > _card_ttl(sid) * 3600:
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
            card = data.get("card") if isinstance(data, dict) else None
            if not isinstance(card, dict) or (is_deep(sid) and deep_fields_empty(card)):
                return None   # 残次深度卡视为 miss，重新生成
            return dict(card)
        except (OSError, ValueError):
            return None

    def _write_card(sid: int, card: dict) -> None:
        if not use_card_cache or (is_deep(sid) and deep_fields_empty(card)):
            return   # 空壳深度卡绝不落盘，免得污染 6 小时缓存
        try:
            card_dir.mkdir(parents=True, exist_ok=True)
            path = card_dir / f"{_card_key(sid)}.json"
            tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
            tmp.write_text(
                json.dumps({"card": card, "ts": time.time()}, ensure_ascii=False), encoding="utf-8"
            )
            tmp.replace(path)
        except OSError:
            pass  # 缓存写失败不影响主流程

    def _plan(group: dict) -> str:
        """候选里最长的一句概括，作为卡片的地名与主体线索。"""
        return max((cands[c]["e"] for c in group["cands"]), key=len, default="")

    def render(chunk: list[int]) -> str:
        parts = []
        for sid in chunk:
            group = groups[sid]
            plan = _plan(group)
            is_deep = deep_ids is None or sid in deep_ids
            cap = 700 if is_deep else 220
            source_ids = sorted({i for c in group["cands"] for i in cands[c]["ids"]})
            lines = [
                f"  - {_item_time_label(items[i])} [{items[i].get('source', '')}] {items[i]['title']} :: {(items[i].get('summary') or '')[:cap]}"
                for i in source_ids[:8]
            ]
            label = "[深度]" if is_deep else "[快讯]"
            parts.append(f"事件 {sid} {label}（参考概括：{plan}）\n" + "\n".join(lines))
        return "\n\n".join(parts)

    def _render_c_payload(chunk: list[int]) -> str:
        """首次、拆半、单条重试统一走这里：素材 + 数据摘要 + 确定性事实 + 必填 id 清单。"""
        return render(chunk) + _market_context(layers) + f"\n\n本批必填 {len(chunk)} 张卡片，id：{chunk}。"

    def _card_id(value) -> int | None:
        if isinstance(value, bool): return None
        if isinstance(value, (int, float)): return int(value)
        return int(value.strip()) if isinstance(value, str) and value.strip().isdigit() else None

    def run(chunk: list[int], tag: str, deep: bool) -> dict[int, dict]:
        sys_prompt = system + (SYS_C_DEEP if deep else "")
        try:
            doc = client.chat_json(sys_prompt, _render_c_payload(chunk), tag)
            cards = {cid: c for c in doc.get("cards", []) if isinstance(c, dict) and (cid := _card_id(c.get("id"))) is not None}
            missing = [sid for sid in chunk if sid not in cards]
            if missing:
                _log(f"  stories: {tag} 缺少事件 {missing}，拆半重跑")
                if len(missing) == 1:
                    try:
                        retry = client.chat_json(sys_prompt, _render_c_payload(missing), tag + "-retry")
                        cards.update({cid: c for c in retry.get("cards", []) if isinstance(c, dict) and (cid := _card_id(c.get("id"))) == missing[0]})
                    except LLMError:
                        pass
                else:
                    # A response with zero or several omitted ids is commonly
                    # caused by an oversized prompt. Re-run the missing ids
                    # as their own smaller batch, including when all ids were
                    # omitted in the first response.
                    mid = max(1, len(missing) // 2)
                    cards.update(run(missing[:mid], tag + "-missing-a", deep))
                    cards.update(run(missing[mid:], tag + "-missing-b", deep))
            return cards
        except LLMError as exc:
            if len(chunk) <= 1:
                _log(f"  stories: {tag} 放弃事件 {chunk}（{exc}）")
                return {}
            mid = len(chunk) // 2
            return {**run(chunk[:mid], tag + "a", deep), **run(chunk[mid:], tag + "b", deep)}

    raw_cards: dict[int, dict] = {}
    todo: list[int] = []
    for sid in range(len(groups)):
        hit = _read_card(sid)
        if hit is None:
            todo.append(sid)
        else:
            hit["id"] = sid  # 指纹是内容级的，sid 可能换过，绑回当前编号
            raw_cards[sid] = hit
    cache_hits = len(raw_cards)

    # 深度与快讯分批：深度批更小、提示词更严，不再靠行内 [深度]/[快讯] 混在一批里区分
    deep_todo = [sid for sid in todo if is_deep(sid)]
    brief_todo = [sid for sid in todo if not is_deep(sid)]
    deep_size = max(1, config.BATCH_C_DEEP)
    jobs = [(deep_todo[i : i + deep_size], f"C-deep-{i // deep_size}", True) for i in range(0, len(deep_todo), deep_size)]
    jobs += [(brief_todo[i : i + config.BATCH_C], f"C-{i // config.BATCH_C}", False)
             for i in range(0, len(brief_todo), config.BATCH_C)]
    with cf.ThreadPoolExecutor(max_workers=client.concurrency) as pool:
        futures = [pool.submit(run, chunk, tag, deep) for chunk, tag, deep in jobs]
        for future in futures:
            raw_cards.update(future.result())

    # 深度卡返回空壳（market_reaction 与 watch_next 都空）→ 单条定向补写一次
    hollow = [sid for sid in deep_todo if sid in raw_cards and deep_fields_empty(raw_cards[sid])]
    if hollow:
        def fill_block(sid: int) -> str:
            card = raw_cards[sid]
            return (render([sid]) + f"\n当前卡片：标题「{norm_text(str(card.get('title') or ''))}」；"
                    f"简介：{norm_text(str(card.get('brief') or ''))}；why：{norm_text(str(card.get('why') or ''))}")

        for sid, fields in fill_deep_fields(client, [(sid, fill_block(sid)) for sid in hollow], layers).items():
            _apply_fill(raw_cards[sid], fields)

    for sid in todo:
        if sid in raw_cards:
            _write_card(sid, raw_cards[sid])

    stories = []
    for sid, group in enumerate(groups):
        card = raw_cards.get(sid)
        if not card:
            _log(f"  stories: 事件 {sid} 没有卡片，跳过")
            continue
        card.setdefault("imp", group["imp"])
        story = normalize_card(card, geo, _plan(group))
        if not story:
            continue
        source_ids = sorted({i for c in group["cands"] for i in cands[c]["ids"]})
        story["n"] = len(source_ids)
        story["sources"] = _sources(source_ids, items, generated=generated)
        story["first_published_at"], story["published_at"] = publication_bounds(
            source_ids, items, generated=generated
        )
        indep = count_independent_sources([items[i] for i in source_ids])
        story["sources_unique"] = max(1, indep) if source_ids else 0
        best = max(
            (cands[c] for c in group["cands"]),
            key=lambda c: float((c.get("scores") or {}).get("importance", (c.get("imp") or 0) * 10)),
        )
        if isinstance(best.get("scores"), dict):
            story["scores"] = dict(best["scores"])
        else:
            story["scores"] = {
                "importance": float((best.get("imp") or 5) * 10),
                "impact": 3.0, "materiality": 3.0, "durability": 3.0, "market": 3.0,
            }
        age = [
            float(cands[c]["cluster"]["min_hours_ago"])
            for c in group["cands"]
            if isinstance(cands[c].get("cluster"), dict) and _is_num(cands[c]["cluster"].get("min_hours_ago"))
        ]
        if age:
            store.set(story, min_hours_ago=min(age))
        if any(cands[c].get("superseded") for c in group["cands"]):
            store.set(story, superseded=True)   # 被后续反转走势取代的旧簇：不进 top、不进大标题
        raw_imp = float(story["scores"].get("importance", 0))
        raw_china = story["scores"].get("importance_china")
        all_opinion = bool(source_ids) and all(
            items[i].get("is_opinion") or is_opinion_title(items[i].get("title_en") or items[i].get("title"))
            for i in source_ids
        )
        store.set(story, uncapped_importance=raw_imp, uncapped_importance_china=float(raw_china) if _is_num(raw_china) else None,
                  all_opinion=all_opinion, article_type=best.get("article_type", "single_hard_news"), routine_event=bool(best.get("routine_event")))
        if story["sources_unique"] <= 1:
            cap = 45.0 if all_opinion else 56.0
            story["scores"]["importance"] = min(raw_imp, cap)
            if _is_num(raw_china): story["scores"]["importance_china"] = round(min(float(raw_china), cap), 1)
        story["imp"] = imp_from_importance(story["scores"]["importance"])
        story["tier"] = "deep" if deep_ids is None or sid in deep_ids else "brief"
        if story["tier"] == "brief":
            story["market_reaction"] = ""
            story["watch_next"] = ""
        stories.append(story)
    _log(f"  stories: C 步卡片 {len(stories)} 件（缓存命中 {cache_hits}，新生成 {len(todo)}）")
    return stories


def _published_at(source_ids: Iterable[int], items: Sequence[dict], generated: str | None = None) -> str | None:
    """归并素材里最新一篇的真实发布时间（UTC ISO），没有则 None。"""
    return publication_bounds(source_ids, items, generated=generated)[1]


def _first_published_at(source_ids: Iterable[int], items: Sequence[dict], generated: str | None = None) -> str | None:
    """归并素材里最早一篇的真实发布时间（UTC ISO），没有则 None。"""
    return publication_bounds(source_ids, items, generated=generated)[0]


def _cap_source_list(sources: Iterable[dict], limit: int = 8) -> list[dict]:
    """来源列表去重截断：中文排前、权威优先；每媒体先取 1 条，不足 limit 再补第 2 条。"""
    per_media: dict[str, list[dict]] = {}
    seen: set[str] = set()
    for source in sorted(sources, key=source_pick_key):
        key = source.get("url") or source.get("title")
        if not key or key in seen:
            continue
        seen.add(key)
        per_media.setdefault(_media_key(source.get("name")), []).append(source)
    reps = sorted((entries[0] for entries in per_media.values()), key=source_sort_key)
    out = reps[:limit]
    if len(out) < limit:
        second = sorted((entries[1] for entries in per_media.values() if len(entries) > 1), key=source_sort_key)
        out.extend(second[: limit - len(out)])
    out.sort(key=source_sort_key)
    return out[:limit]


def _sources(
    source_ids: Iterable[int], items: Sequence[dict], limit: int = 8, generated: str | None = None
) -> list[dict]:
    def item_key(index: int) -> tuple[bool, int, bool]:
        item = items[index]
        base = source_sort_key({"zh": item.get("zh"), "name": item.get("source", ""), "url": item.get("url", "")})
        opinion = bool(item.get("is_opinion")) or is_opinion_title(item.get("title_en") or item.get("title"))
        zh_key, tier = base
        return (opinion, tier, zh_key)

    entries = []
    for index in sorted(source_ids, key=item_key):
        item = items[index]
        name = re.sub(
            r"\s*[（(](?:中文|英文|EN|CN)[）)]\s*$", "", str(item.get("source", "")), flags=re.I
        ).strip()
        entries.append(
            {
                "name": name,
                # 契约：sources[].title 保留原文标题（world-feed 提供 title_en）
                "title": str(item.get("title_en") or item["title"]),
                "url": item.get("url", ""),
                "zh": bool(item.get("zh")),
                "published_at": _source_published_at(item.get("time"), generated),
            }
        )
    return _cap_source_list(entries, limit)


def _enrich_deep_items(items: Sequence[dict], cands: Sequence[dict], groups: Sequence[dict], deep_ids: set[int]) -> None:
    """为深度事件补抓短正文，失败时保留 RSS 摘要。"""
    from ..news import fetch_article_snippet

    jobs: list[tuple[dict, str]] = []
    seen: set[str] = set()
    for sid in deep_ids:
        if sid >= len(groups):
            continue
        source_ids = sorted({i for c in groups[sid]["cands"] for i in cands[c]["ids"]})
        for index in source_ids[:6]:
            item = items[index]
            url = str(item.get("url") or "").strip()
            if url and url not in seen and len(str(item.get("summary") or "")) < 600:
                seen.add(url)
                jobs.append((item, url))
    if not jobs:
        return
    with cf.ThreadPoolExecutor(max_workers=min(10, len(jobs))) as pool:
        futures = {pool.submit(fetch_article_snippet, url, 2600, 8.0): item for item, url in jobs}
        for future, item in ((future, item) for future, item in futures.items()):
            try:
                text = future.result()
            except Exception:
                text = ""
            if text and len(text) > len(str(item.get("summary") or "")):
                item["summary"] = text


def _story_block(story: dict) -> str:
    """已成型 story 的深度补写素材：标题、简介、地点、发布时间与原文标题。"""
    lines = [f"  - [{src.get('name', '')}] {src.get('title', '')}" for src in (story.get("sources") or [])[:6]
             if isinstance(src, dict)]
    return (f"事件 {story['id']} [深度]（{_bj_stamp(story.get('published_at'))}）\n"
            f"当前卡片：标题「{story.get('title', '')}」；简介：{story.get('brief', '')}；why：{story.get('why', '')}；"
            f"地点：{story.get('place', '')}\n原始报道标题：\n" + "\n".join(lines))
