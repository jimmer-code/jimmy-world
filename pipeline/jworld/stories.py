"""A/B/C/D 四步：标题归并 → 全局挑选 → 中文卡片 → 关联与主线。"""

from __future__ import annotations

import concurrent.futures as cf
import json
import re
import sys
import time
from typing import Iterable, Sequence

from . import config
from .geo import Geo, is_china
from .llm import LLMClient, LLMError
from .edition import apply_story_status

CJK = re.compile(r"[\u4e00-\u9fff]")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _seconds(started: float) -> str:
    return f"{time.time() - started:.1f}s"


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


def _imp(value, default: int = 5) -> int:
    try:
        return max(1, min(10, int(round(float(value)))))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- prompts
SYS_A = """你是国际新闻编辑，为一个给中国家庭看的「今日世界」网站整理新闻。
给你一批带编号的新闻标题（多语种，英文为主）。把讲同一件事的标题合并成一个「事件」。
只保留对普通人理解今天世界有意义的事：战争冲突、外交、选举与政局、重大经济与市场、科技与AI、灾害事故、重大社会事件、科学突破。
去掉：体育比分、娱乐八卦、明星、地方小事（某地交通事故、个别案件）、评论软文、广告、图片集锦、一周回顾、重复的直播贴、纯个股涨跌。
输出 JSON：
{"events":[{"e":"一句中文概括（30字内，说清谁做了什么）","ids":[标题编号],"imp":1到10的整数,"where":"最主要发生地，中文「城市，国家」"}]}
要求：ids 只能用给你的编号；同一件事的不同报道必须放进同一组；每组至少一个编号；不要漏掉重要新闻。带[评论]或明显旧闻回顾的材料不能单独当作今天突发事件。"""

SYS_B = """你是「今日世界」网站的总编辑。下面是今天全球的候选事件（候选编号 + 概括 + 重要性 + 地点）。
任务：
1) 跨批次合并同一件事：同一事件在不同候选里重复出现（换个说法、不同城市、同一方的最新进展）必须合进一组。宁可合并，不要重复。
   但只是同属一个话题的不同事件不要硬并（例如两起不同的停电/事故/袭击，各自成组）。
2) 选出今天最值得看的 45-55 件事。标准：对世界有影响、对普通中国家庭有意义（物价、油价、汇率、出行、科技产品、安全）、信息量足。
3) 各大洲要均衡：亚洲、欧洲、中东、非洲、美洲、大洋洲，候选里有的地区至少留 3 件。
4) 每件给最终重要性 imp（1-10 整数）。
5) 不要选体育比分、娱乐八卦、地方小事、软文、纯个股行情、图片集锦、一周回顾、单一来源的重大传闻和纯评论。
输出 JSON：{"stories":[{"ids":[候选编号],"imp":8}]}
ids 只能用给你的候选编号；同一候选编号只能出现在一组里；按重要性从高到低排。"""

SYS_C = """你为家庭版「今日世界」地图写事件卡片，读者是不看英文新闻的普通中国家人（父母、伴侣），要用大白话。
每个事件给你若干原始标题和摘要。只根据给的材料写，材料里没有的事实不要编；不确定的细节就略过。地点填写事件实际发生地，不要把媒体或评论员所在地当成事件地点。
写这些字段：
- title：中文标题，16 字以内，像人说话，不要标题党，不要引号
- brief：2-3 句大白话：发生了什么、为什么重要；不用术语；不要提新闻机构的名字，不要写「据报道」「外媒称」，直接说发生了什么
- why：一句话「跟我们有什么关系」；没有直接关系就写对世界的影响，不要硬扯
- cat：conflict(冲突战争) politics(政治外交) economy(经济市场) tech(科技AI) disaster(灾害事故) society(社会民生) science(科学健康)
- place：中文「城市，国家」；country：中文国名
- iso3：国家三字代码，必须从下面这份真实列表里选，不要自造：
__ISO_LIST__
- lat/lng：该事件主要发生地的经纬度（小数，东经为正、西经为负）
输出 JSON：{"cards":[{"id":事件编号,"title":"","brief":"","why":"","cat":"","place":"","country":"","iso3":"","lat":0,"lng":0}]}
每件事一张卡，id 用给你的事件编号，不要漏。"""

SYS_D = """你是「今日世界」网站的总编辑。给你本版的事件卡片（编号、标题、简介、地点）和几项世界数据，另外给你上一版的主线和事件标题。
做这几件事：
1) links：20-35 对真正相关的事件（因果、同一条主线、市场传导、一方回应另一方）。只连真有关系的，不要因为同属经济就连。
   kind 只能取 cause（因果）/same_thread（同一条线）/market（市场传导）/response（回应反制）；reason 一句中文说明怎么连（20 字内）；两端编号必须不同。
2) headline：40-70 字，「今天的世界」一句话总述，像跟家人说话，具体一点（点到两三件大事），不要空话套话。
3) threads：今天最主要的 3-6 条主线。id 用稳定的英文小写 slug（例如 us-iran、russia-ukraine、ai-race），
   如果是上一版已有的主线，必须沿用上一版的 id（看给你的上一版主线）；name 中文 8 字内；ids 是相关事件编号；note 一句话说这条线今天走到哪了。
4) prev：把本版和上一版讲同一件事的卡片对上，输出 [{"id":本版编号,"prev":上一版编号}]；没有对应就不写。
最后 data_notes：对给你的每一项数据写一句给普通人看的解读（key 用给你的数据名），没什么特别就写「今天比较平稳」。数据滞后超过2天时，严禁把旧数据变化归因于今天的新闻突发，必须说清截至日期。
输出 JSON：
{"headline":"","links":[{"a":1,"b":2,"kind":"cause","reason":""}],
 "threads":[{"id":"","name":"","ids":[],"note":""}],
 "prev":[{"id":1,"prev":3}],
 "data_notes":{"markets":"","chokepoints":"","yields":"","fx":"","quakes":""}}"""


# ---------------------------------------------------------------- A
def _cluster_key(item: dict) -> set[str]:
    text = f"{item.get('title', '')} {item.get('summary', '')}".lower()
    text = re.sub(r"https?://\S+|[^\w\u4e00-\u9fff]+", " ", text)
    words = {w for w in text.split() if len(w) >= 2}
    words.update(CJK.findall(text))
    return words


def _precluster_items(items: Sequence[dict]) -> list[tuple[int, dict]]:
    """按标题实体和关键词把相近报道排在相邻位置，保持原编号不变。"""
    remaining = list(enumerate(items))
    result: list[tuple[int, dict]] = []
    while remaining:
        seed = remaining.pop(0)
        result.append(seed)
        seed_words = _cluster_key(seed[1])
        scored = []
        for pos, (_, item) in enumerate(remaining):
            words = _cluster_key(item)
            score = len(seed_words & words) / max(len(seed_words | words), 1)
            if score >= 0.18:
                scored.append((score, pos))
        chosen = {pos for _, pos in sorted(scored, reverse=True)[:8]}
        result.extend(remaining[pos] for pos in sorted(chosen))
        remaining = [row for pos, row in enumerate(remaining) if pos not in chosen]
    return result


def _item_marker(item: dict) -> str:
    ago = item.get("hours_ago")
    freshness = f"[{ago:.0f}h前] " if isinstance(ago, (int, float)) else ""
    return freshness + ("[评论] " if item.get("is_opinion") else "")


def step_a(client: LLMClient, items: Sequence[dict]) -> list[dict]:
    numbered = _precluster_items(items)
    batches = [
        numbered[i : i + config.BATCH_A] for i in range(0, len(numbered), config.BATCH_A)
    ]

    def render(part: Sequence) -> str:
        lines = []
        for index, item in part:
            summary = (item.get("summary") or "")[:120]
            lines.append(f"{index}. {_item_marker(item)}[{item.get('source', '')}] {item['title']}" + (f" :: {summary}" if summary else ""))
        return "\n".join(lines)

    def run(batch: list, tag: str) -> list[dict]:
        return client.chat_json_split(
            SYS_A, batch, render, tag, extract=lambda doc: doc.get("events", [])
        )

    results: list[dict] = []
    with cf.ThreadPoolExecutor(max_workers=client.concurrency) as pool:
        futures = [pool.submit(run, batch, f"A-{i}") for i, batch in enumerate(batches)]
        for future in futures:
            results.extend(future.result())

    out = []
    for event in results:
        if not isinstance(event, dict):
            continue
        text = norm_text(str(event.get("e") or ""))
        if not text:
            continue
        ids = sorted(
            {
                int(i)
                for i in event.get("ids", [])
                if isinstance(i, (int, float)) and 0 <= int(i) < len(items)
            }
        )
        if not ids:
            continue
        out.append(
            {
                "e": text,
                "ids": ids,
                "imp": _imp(event.get("imp")),
                "where": norm_text(str(event.get("where") or "")),
            }
        )
    return out


# ---------------------------------------------------------------- B
def _merge_shared(groups: list[dict]) -> list[dict]:
    """共享候选编号的组并成一组（防止模型把同一候选放进多组）。"""
    merged = True
    while merged:
        merged = False
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                if set(groups[i]["cands"]) & set(groups[j]["cands"]):
                    groups[i]["cands"] = sorted(set(groups[i]["cands"]) | set(groups[j]["cands"]))
                    groups[i]["imp"] = max(groups[i]["imp"], groups[j]["imp"])
                    groups.pop(j)
                    merged = True
                    break
            if merged:
                break
    return groups


def _text_dedupe(groups: list[dict], text_of, threshold: float = 0.6) -> list[dict]:
    """标题字符 Jaccard 超过阈值的两组，并进重要性高的那组。"""
    out: list[dict] = []
    for group in sorted(groups, key=lambda g: -g["imp"]):
        text = text_of(group)
        for kept in out:
            if jaccard(text, text_of(kept)) > threshold:
                kept.setdefault("merged_texts", []).append(text)
                kept["cands"] = sorted(set(kept["cands"]) | set(group["cands"]))
                kept["imp"] = max(kept["imp"], group["imp"])
                break
        else:
            out.append({**group, "text": text})
    return out


def _group_text(group: dict, cands: Sequence[dict]) -> str:
    return max((cands[c]["e"] for c in group["cands"]), key=len, default="")


def _candidate_region(cands: Sequence[dict], group: dict, geo: Geo) -> str | None:
    texts = " ".join(cands[c]["where"] + " " + cands[c]["e"] for c in group["cands"])
    return geo.region_for_text(texts)


def _balance_regions(
    groups: list[dict], cands: Sequence[dict], geo: Geo, log: bool = True
) -> list[dict]:
    """每个地区至少 3 件（候选里有的话），总数不超过 55。"""
    def region_of(group):
        return _candidate_region(cands, group, geo)

    picked = {c for g in groups for c in g["cands"]}
    by_region: dict[str, list[int]] = {}
    for index, cand in enumerate(cands):
        region = geo.region_for_text(cand["where"] + " " + cand["e"])
        if region:
            by_region.setdefault(region, []).append(index)

    for region, pool in by_region.items():
        count = sum(1 for g in groups if region_of(g) == region)
        if count >= 3:
            continue
        need = 3 - count
        available = [i for i in sorted(pool, key=lambda i: -cands[i]["imp"]) if i not in picked]
        for index in available[:need]:
            groups.append({"cands": [index], "imp": cands[index]["imp"]})
            picked.add(index)
        if log:
            _log(f"  stories: region {region} 只有 {count} 件，补了 {min(need, len(available))} 件")

    def trim(groups: list[dict]) -> list[dict]:
        while len(groups) > config.STORY_MAX:
            counts: dict[str, int] = {}
            for group in groups:
                region = region_of(group) or "global"
                counts[region] = counts.get(region, 0) + 1
            removable = [
                (group["imp"], position)
                for position, group in enumerate(groups)
                if counts[region_of(group) or "global"] > 3 and group["imp"] < 10
            ]
            if not removable:
                break
            groups.pop(min(removable)[1])
        return groups

    return trim(groups)


def step_b(client: LLMClient, geo: Geo, cands: Sequence[dict]) -> list[dict]:
    ranked = sorted(
        range(len(cands)),
        key=lambda i: -(cands[i]["imp"] * 10 + min(len(cands[i].get("ids", [])), 10) * 3),
    )[: config.CANDIDATE_CAP]
    kept = ranked
    if len(cands) > config.CANDIDATE_CAP:
        _log(f"  stories: 候选 {len(cands)} 条，按重要性截断到 {len(kept)} 条")
    lines = "\n".join(
        f"{pos}. ({cands[index]['imp']}) {cands[index]['e']} @ {cands[index]['where']}"
        for pos, index in enumerate(kept)
    )
    raw_groups: list[dict] = []
    try:
        doc = client.chat_json(SYS_B, lines, "B")
        for group in doc.get("stories", []):
            if not isinstance(group, dict):
                continue
            ids = sorted(
                {
                    kept[int(pos)]
                    for pos in group.get("ids", [])
                    if isinstance(pos, (int, float)) and 0 <= int(pos) < len(kept)
                }
            )
            if ids:
                raw_groups.append({"cands": ids, "imp": _imp(group.get("imp"))})
    except LLMError as exc:
        _log(f"  stories: B 步失败，退回按重要性取前 50（{exc}）")

    if not raw_groups:  # 兜底：按重要性各成一组
        raw_groups = [{"cands": [index], "imp": cands[index]["imp"]} for index in kept[:50]]

    groups = _merge_shared(raw_groups)
    groups = _text_dedupe(groups, lambda g: _group_text(g, cands))
    groups = sorted(groups, key=lambda g: -g["imp"])[: config.STORY_MAX]
    groups = _balance_regions(groups, cands, geo)
    _log(f"  stories: B 步选出 {len(groups)} 组")
    return groups


# ---------------------------------------------------------------- C
def _iso_list(geo: Geo) -> str:
    return "、".join(f"{c['zh']}={c['iso']}" for c in geo.countries.values())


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
    }


def step_c(
    client: LLMClient,
    geo: Geo,
    cands: Sequence[dict],
    items: Sequence[dict],
    groups: Sequence[dict],
) -> list[dict]:
    system = SYS_C.replace("__ISO_LIST__", _iso_list(geo))

    def render(chunk: list[int]) -> str:
        parts = []
        for sid in chunk:
            group = groups[sid]
            plan = _group_text(group, cands)
            source_ids = sorted({i for c in group["cands"] for i in cands[c]["ids"]})
            lines = [
                f"  - [{items[i].get('source', '')}] {items[i]['title']} :: {(items[i].get('summary') or '')[:200]}"
                for i in source_ids[:8]
            ]
            parts.append(f"事件 {sid}（参考概括：{plan}）\n" + "\n".join(lines))
        return "\n\n".join(parts)

    def run(chunk: list[int], tag: str) -> dict[int, dict]:
        try:
            doc = client.chat_json(system, render(chunk), tag)
            return {c["id"]: c for c in doc.get("cards", []) if isinstance(c.get("id"), (int, float))}
        except LLMError as exc:
            if len(chunk) <= 1:
                _log(f"  stories: {tag} 放弃事件 {chunk}（{exc}）")
                return {}
            mid = len(chunk) // 2
            return {**run(chunk[:mid], tag + "a"), **run(chunk[mid:], tag + "b")}

    chunks = [list(range(i, min(i + config.BATCH_C, len(groups)))) for i in range(0, len(groups), config.BATCH_C)]
    raw_cards: dict[int, dict] = {}
    with cf.ThreadPoolExecutor(max_workers=client.concurrency) as pool:
        futures = [pool.submit(run, chunk, f"C-{i}") for i, chunk in enumerate(chunks)]
        for future in futures:
            raw_cards.update(future.result())

    stories = []
    for sid, group in enumerate(groups):
        card = raw_cards.get(sid)
        if not card:
            _log(f"  stories: 事件 {sid} 没有卡片，跳过")
            continue
        card.setdefault("imp", group["imp"])
        story = normalize_card(card, geo, _group_text(group, cands))
        if not story:
            continue
        source_ids = sorted({i for c in group["cands"] for i in cands[c]["ids"]})
        story["n"] = len(source_ids)
        story["sources"] = _sources(source_ids, items)
        if story["n"] <= 1:
            story["imp"] = min(story["imp"], 5 if all(items[i].get("is_opinion") for i in source_ids) else 6)
        stories.append(story)
    return stories


def _sources(source_ids: Iterable[int], items: Sequence[dict]) -> list[dict]:
    out, seen_urls, counts = [], set(), {}
    ordered_ids = sorted(source_ids, key=lambda index: not bool(items[index].get("zh")))
    for index in ordered_ids:
        item = items[index]
        url = item.get("url") or ""
        if url and url in seen_urls:
            continue
        name = re.sub(r"\s*[（(](?:中文|英文|EN|CN)[）)]\s*$", "", str(item.get("source", "")), flags=re.I).strip()
        key = re.sub(r"[^\w\u4e00-\u9fff]+", "", name).lower() or name.lower()
        if counts.get(key, 0) >= 2:
            continue
        seen_urls.add(url or item["title"])
        counts[key] = counts.get(key, 0) + 1
        out.append(
            {
                "name": name,
                "title": item["title"],
                "url": item.get("url", ""),
                "zh": bool(item.get("zh")),
            }
        )
    out.sort(key=lambda s: not s["zh"])  # 中文源排前面
    return out[:6]


# ---------------------------------------------------------------- 合并
def merge_story(a: dict, b: dict) -> dict:
    """两件重复的事件合成一件（保留重要性高的标题/简介）。"""
    keep, drop = (a, b) if a.get("imp", 0) >= b.get("imp", 0) else (b, a)
    merged = dict(keep)
    merged["n"] = int(a.get("n", 0)) + int(b.get("n", 0))
    merged["imp"] = max(a.get("imp", 0), b.get("imp", 0))
    if len(b.get("brief") or "") > len(merged.get("brief") or ""):
        merged["brief"] = b["brief"]
    seen, media_counts, sources = set(), {}, []
    merged_sources = sorted(list(a.get("sources", [])) + list(b.get("sources", [])), key=lambda s: not bool(s.get("zh")))
    for source in merged_sources:
        key = source.get("url") or source.get("title")
        if key in seen:
            continue
        media = re.sub(r"\s*[（(](?:中文|英文|EN|CN)[）)]\s*$", "", str(source.get("name", "")), flags=re.I).strip().lower()
        if media_counts.get(media, 0) >= 2:
            continue
        seen.add(key)
        media_counts[media] = media_counts.get(media, 0) + 1
        sources.append(source)
    merged["sources"] = sources[:6]
    merged["is_china"] = bool(a.get("is_china") or b.get("is_china"))
    return merged


def dedupe_stories(stories: list[dict], threshold: float = 0.6) -> list[dict]:
    """标题字符重合度高的两件合并，避免同一件事出现多次。"""
    out: list[dict] = []
    for story in sorted(stories, key=lambda s: -s.get("imp", 0)):
        for position, kept in enumerate(out):
            if jaccard(story.get("title"), kept.get("title")) > threshold:
                out[position] = merge_story(kept, story)
                _log(f"  stories: 合并重复事件「{kept.get('title')}」←「{story.get('title')}」")
                break
        else:
            out.append(story)
    return out


# ---------------------------------------------------------------- D
def data_summary(layers: dict) -> dict:
    """给 D 步看的世界数据（短）。"""
    out: dict = {}
    chokes = layers.get("chokepoints") or []
    if chokes:
        moved = sorted(chokes, key=lambda c: -abs(c["week"] - c["base"]) / max(c["base"], 1))[:5]
        out["chokepoints"] = [
            f"{c['name_zh']}近7天日均{c['week']}艘，前4周{c['base']}艘，截至{c.get('asof')}，滞后{c.get('lag_days', 0)}天" for c in moved
        ]
    yields_ = layers.get("yields") or {}
    if yields_:
        out["yields"] = {
            code: {"date": data.get("date"), "curve": {label: value for label, _, value in (data.get("curve") or [])}}
            for code, data in yields_.items()
        }
    fx_ = layers.get("fx")
    if fx_:
        out["fx"] = {"from": fx_.get("from"), "to": fx_.get("to"),
                     "change": fx_.get("change"), "rate": fx_.get("rate")}
        out["fx"]["cny_rates"] = fx_.get("cny_rates")
    markets_ = layers.get("markets")
    if markets_:
        out["markets"] = {
            "asof": markets_.get("asof"),
            "commodities": [{"id": x.get("id"), "price": x.get("price"), "change_pct": x.get("change_pct")} for x in (markets_.get("commodities") or [])],
            "indices": [{"id": x.get("id"), "price": x.get("price"), "change_pct": x.get("change_pct")} for x in (markets_.get("indices") or [])],
            "crypto": markets_.get("crypto"), "dxy": markets_.get("dxy"),
        }
    quakes_ = layers.get("quakes") or []
    if quakes_:
        out["quakes"] = [
            f"M{q['mag']} {q.get('place_zh') or q['place']}" for q in quakes_[:5]
        ]
    return out


def previous_context(prev: dict | None, max_stories: int = 60) -> dict:
    if not prev:
        return {"threads": [], "stories": []}
    return {
        "threads": [
            {"id": t.get("id"), "name": t.get("name"), "note": t.get("note")}
            for t in prev.get("threads", [])[:8]
        ],
        "stories": [
            {"id": s.get("id"), "title": s.get("title")}
            for s in prev.get("stories", [])[:max_stories]
        ],
    }


def filter_links(links: Iterable[dict], ids: set[int], limit: int = 35) -> list[dict]:
    out, seen = [], set()
    for link in links:
        if not isinstance(link, dict):
            continue
        a, b = link.get("a"), link.get("b")
        if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
            continue
        a, b = int(a), int(b)
        if a == b or a not in ids or b not in ids:
            continue
        key = tuple(sorted((a, b)))
        if key in seen:
            continue
        kind = str(link.get("kind") or "").strip()
        if kind not in config.LINK_KINDS:
            kind = "same_thread"
        reason = norm_text(str(link.get("reason") or ""))[:30]
        if not reason:
            continue
        seen.add(key)
        out.append({"a": a, "b": b, "reason": reason, "kind": kind})
        if len(out) >= limit:
            break
    return out


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return slug[:40]


def normalize_threads(
    raw_threads: Iterable[dict], story_ids: set[int], prev_threads: Sequence[dict]
) -> list[dict]:
    prev_by_id = {t.get("id"): t for t in prev_threads}
    out, used = [], set()
    for thread in raw_threads:
        if not isinstance(thread, dict):
            continue
        name = norm_text(str(thread.get("name") or ""))[:8]
        if not name:
            continue
        thread_id = slugify(str(thread.get("id") or ""))
        if not thread_id:
            # 没给 id 时，用上一版同名的 id，否则退回稳定序号
            for prev in prev_threads:
                if prev.get("name") == name and prev.get("id"):
                    thread_id = prev["id"]
                    break
        if not thread_id:
            thread_id = f"thread-{len(out) + 1}"
        base, suffix = thread_id, 2
        while thread_id in used:
            thread_id = f"{base}-{suffix}"
            suffix += 1
        used.add(thread_id)
        ids = sorted(
            {
                int(i)
                for i in thread.get("ids", [])
                if isinstance(i, (int, float)) and int(i) in story_ids
            }
        )
        if not ids:
            continue
        out.append(
            {
                "id": thread_id,
                "name": name,
                "note": norm_text(str(thread.get("note") or "")),
                "story_ids": ids,
                "history": [],
                "continued": thread_id in prev_by_id,
            }
        )
        if len(out) >= 6:
            break
    return out


def pick_top(stories: Sequence[dict], n: int = 5) -> list[int]:
    """按重要性挑几件大事，尽量不同地区、不同主线。"""
    remaining = list(stories)
    chosen: list[dict] = []
    regions: set[str] = set()
    threads: set[str] = set()
    while remaining and len(chosen) < n:
        best = max(
            remaining,
            key=lambda s: s.get("imp", 0) * 10
            - (30 if (s.get("n") or 0) <= 1 else 0)  # 只有一篇报道的不当头条
            - (25 if s.get("region") in regions else 0)
            - (12 if s.get("thread") and s["thread"] in threads else 0),
        )
        remaining.remove(best)
        chosen.append(best)
        regions.add(best.get("region"))
        if best.get("thread"):
            threads.add(best["thread"])
    return [s["id"] for s in chosen]


def fit_headline(text: str, low: int = 40, high: int = 70) -> str:
    """超过 70 字时在标点处收尾，不把句子拦腰截断。"""
    text = norm_text(text)
    if len(text) <= high:
        return text
    cut = text[:high]
    for separator in ("；", "。", "！", "？", "，", "、", " "):
        position = cut.rfind(separator)
        if low <= position <= high:
            return cut[:position].strip("，、； ")
    return cut


def ensure_headline(client: LLMClient, headline: str, stories: Sequence[dict]) -> str:
    headline = norm_text(headline)
    if 40 <= len(headline) <= 70:
        return headline
    titles = "；".join(s["title"] for s in sorted(stories, key=lambda s: -s.get("imp", 0))[:6])
    try:
        doc = client.chat_json(
            "你是中文编辑。把给定的一句话改写成 40-70 个汉字的「今天世界」总述，"
            "像跟家人说话，具体、平实，不要标题党。只输出 JSON：{\"headline\":\"\"}",
            f"原标题：{headline}\n今天的大事：{titles}",
            "D-headline",
        )
        text = norm_text(str(doc.get("headline") or ""))
        if text:
            headline = text
    except LLMError as exc:
        _log(f"  stories: 改写 headline 失败（{exc}）")
    headline = fit_headline(headline)
    _log(f"  stories: headline {len(headline)} 字")
    return headline


def step_d(
    client: LLMClient,
    stories: Sequence[dict],
    layers: dict,
    prev: dict | None,
) -> dict:
    lines = "\n".join(
        f"{s['id']}. {s['title']}｜{s['brief'][:120]}｜{s['place']}" for s in stories
    )
    context = previous_context(prev)
    payload = (
        lines
        + "\n\n数据：\n"
        + json.dumps(data_summary(layers), ensure_ascii=False)
        + "\n\n上一版主线：\n"
        + json.dumps(context["threads"], ensure_ascii=False)
        + "\n\n上一版事件标题：\n"
        + json.dumps(context["stories"], ensure_ascii=False)
    )
    return client.chat_json(SYS_D, payload, "D")


# ---------------------------------------------------------------- quakes
def translate_quake_places(client: LLMClient, quakes: Sequence[dict]) -> list[dict]:
    """USGS 的英文地名翻成中文，一次小调用。"""
    if not quakes:
        return list(quakes)
    places = sorted({q.get("place") or "" for q in quakes if q.get("place")})
    try:
        doc = client.chat_json(
            "把地震的英文地名翻成自然的中文说法（如「南桑威奇群岛附近」「巴布亚新几内亚芬什港西南 30 公里」）。"
            "只输出 JSON：{\"places\":{\"英文原名\":\"中文\"}}",
            json.dumps(places, ensure_ascii=False),
            "quake-zh",
        )
        mapping = doc.get("places") or {}
    except LLMError as exc:
        _log(f"  layers: 地震地名翻译失败（{exc}）")
        mapping = {}
    out = []
    for quake in quakes:
        item = dict(quake)
        item["place_zh"] = mapping.get(item.get("place")) or None
        out.append(item)
    return out


def translate_hazards(client: LLMClient, quakes: Sequence[dict], disasters: Sequence[dict]) -> tuple[list[dict], list[dict]]:
    """一次调用翻译地震和 GDACS 灾害，预警等级用固定中文映射。"""
    if not quakes and not disasters:
        return [], []
    quake_places = sorted({q.get("place") for q in quakes if q.get("place")})
    hazard_names = sorted({(d.get("name") or "") for d in disasters if d.get("name")})
    countries = sorted({(d.get("country") or "") for d in disasters if d.get("country")})
    mapping = {}
    if quake_places or hazard_names or countries:
        prompt = {"quakes": quake_places, "disasters": hazard_names, "countries": countries}
        try:
            doc = client.chat_json(
                "把输入中的英文地震地名和灾害名称、国家名翻成自然简体中文。只输出 JSON："
                "{\"quakes\":{英文:中文},\"disasters\":{英文:中文},\"countries\":{英文:中文}}",
                json.dumps(prompt, ensure_ascii=False), "hazards-zh",
            )
            mapping = doc if isinstance(doc, dict) else {}
        except LLMError as exc:
            _log(f"  layers: 灾害翻译失败（{exc}）")
    qout = []
    for quake in quakes:
        item = dict(quake)
        item["place_zh"] = (mapping.get("quakes") or {}).get(item.get("place")) or item.get("place_zh") or None
        qout.append(item)
    dout = []
    levels = {"Red": "红色预警", "Orange": "橙色预警", "Green": "绿色关注"}
    for disaster in disasters:
        item = dict(disaster)
        item["name_zh"] = (mapping.get("disasters") or {}).get(item.get("name")) or item.get("name") or ""
        item["country_zh"] = (mapping.get("countries") or {}).get(item.get("country")) or item.get("country") or ""
        item["level_zh"] = levels.get(item.get("level"), item.get("level") or "")
        dout.append(item)
    return qout, dout


# ---------------------------------------------------------------- 总流程
def build(
    client: LLMClient,
    geo: Geo,
    items: Sequence[dict],
    layers: dict,
    prev: dict | None,
    edition: str,
    generated: str,
) -> dict:
    """跑 A-D，返回 {stories, links, threads, headline, top, data_notes, stats}。"""
    timings: dict[str, float] = {}

    started = time.time()
    cands = step_a(client, items)
    timings["A"] = time.time() - started
    _log(f"  stories: A 步候选 {len(cands)} 件（{_seconds(started)}）")
    if not cands:
        raise RuntimeError("A 步没有产出任何候选事件")

    started = time.time()
    groups = step_b(client, geo, cands)
    timings["B"] = time.time() - started
    _log(f"  stories: B 步 {len(groups)} 组（{_seconds(started)}）")

    started = time.time()
    stories = step_c(client, geo, cands, items, groups)
    timings["C"] = time.time() - started
    _log(f"  stories: C 步卡片 {len(stories)} 件（{_seconds(started)}）")

    stories = dedupe_stories(stories)
    stories = sorted(stories, key=lambda s: -s.get("imp", 0))
    for index, story in enumerate(stories):
        story["id"] = index
        story["first_seen"] = generated
    _log(f"  stories: 去重后 {len(stories)} 件")
    if len(stories) < config.STORY_MIN:
        _log(f"  stories: 警告：只有 {len(stories)} 件，少于 {config.STORY_MIN}")

    started = time.time()
    meta = step_d(client, stories, layers, prev)
    timings["D"] = time.time() - started

    ids = {s["id"] for s in stories}
    links = filter_links(meta.get("links", []), ids)
    threads = normalize_threads(meta.get("threads", []), ids, (prev or {}).get("threads", []))
    for story in stories:
        story["thread"] = next(
            (t["id"] for t in threads if story["id"] in t["story_ids"]), None
        )
    top = pick_top(stories)
    headline = ensure_headline(client, str(meta.get("headline") or ""), stories)

    notes = meta.get("data_notes") or {}
    data_notes = {
        key: norm_text(str(notes.get(key) or "")) for key in ("markets", "chokepoints", "yields", "fx", "quakes")
    }

    prev_map = {
        int(row["id"]): int(row["prev"])
        for row in meta.get("prev", [])
        if isinstance(row, dict)
        and isinstance(row.get("id"), (int, float))
        and isinstance(row.get("prev"), (int, float))
        and int(row["id"]) in ids
    }
    apply_story_status(stories, prev, prev_map)
    _log(
        f"  stories: D 步关联 {len(links)} 条、主线 {len(threads)} 条、"
        f"对上上一版 {len(prev_map)} 件（{_seconds(started)}）"
    )

    return {
        "stories": stories,
        "links": links,
        "threads": threads,
        "headline": headline,
        "top": top,
        "data_notes": data_notes,
        "prev_map": prev_map,
        "candidates": len(cands),
        "timings": timings,
    }
