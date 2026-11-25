"""按 docs/data-contract.md 校验一份版次 JSON，返回错误列表。

另含「语义事实闸门」（见契约同名小节）：对给人看的文字做确定性事实检查，
命中先局部重写、仍命中则删句降级，并计数 stats.gate_violations / gate_fixed。
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config
from .geo import Geo


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)

ID_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-(am|pm|\d{2})$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


_BJ = timezone(timedelta(hours=8))


def _parse_dt(value) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _iso(value) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return True
    except ValueError:
        return False


def validate_edition(
    doc, geo: Geo | None = None, warnings: list[str] | None = None
) -> list[str]:
    """返回错误列表；空列表 = 通过。可选的 warnings 收集不影响通过的问题。"""
    errors: list[str] = []
    warns = warnings if warnings is not None else []
    geo = geo or Geo()

    def err(msg: str) -> None:
        errors.append(msg)

    def warn(msg: str) -> None:
        warns.append(msg)

    if not isinstance(doc, dict):
        return ["根节点不是对象"]

    # 顶层
    if doc.get("version") != 1:
        err("version 必须是 1")
    edition = doc.get("id")
    if not isinstance(edition, str) or not ID_RE.match(edition):
        err("id 必须是 YYYY-MM-DD-HH / YYYY-MM-DD-am / YYYY-MM-DD-pm")
    elif edition.rsplit("-", 1)[-1].isdigit() and not 0 <= int(edition.rsplit("-", 1)[-1]) <= 23:
        err("id 的小时段必须在 00-23")
    edition_type = doc.get("edition_type")
    if edition_type is not None and edition_type not in ("am", "pm"):
        err("edition_type 必须是 am 或 pm")
    if (
        edition_type is not None
        and isinstance(edition, str)
        and ID_RE.match(edition)
        and config.edition_kind(edition) != edition_type
    ):
        err("edition_type 与 id 后缀不一致")
    if not _iso(doc.get("generated")):
        err("generated 必须是 ISO 时间")
    stats = doc.get("stats")
    if not isinstance(stats, dict):
        err("stats 必须是对象")
    else:
        for key in ("headlines", "feeds", "stories", "links"):
            if not _is_int(stats.get(key)):
                err(f"stats.{key} 必须是整数")
        for key in ("clusters", "jev_calls", "deep_stories", "gate_violations", "gate_fixed"):
            if key in stats and (not _is_int(stats[key]) or stats[key] < 0):
                err(f"stats.{key} 必须是非负整数")
    if not isinstance(doc.get("model"), str) or not doc["model"]:
        err("model 必须是非空字符串")

    headline = doc.get("headline")
    if not isinstance(headline, str) or not headline.strip():
        err("headline 必须是非空字符串")
    elif not 40 <= len(headline.strip()) <= 80:
        warn(f"headline 长度 {len(headline)}，约定 40-80 字")

    # stories
    stories = doc.get("stories")
    if not isinstance(stories, list) or not stories:
        err("stories 必须是非空数组")
        stories = []
    if stories and not config.STORY_MIN <= len(stories) <= config.STORY_MAX:
        warn(f"stories 有 {len(stories)} 件，约定 {config.STORY_MIN}-{config.STORY_MAX} 件")

    story_ids: set[int] = set()
    for index, story in enumerate(stories):
        where = f"stories[{index}]"
        if not isinstance(story, dict):
            err(f"{where} 不是对象")
            continue
        sid = story.get("id")
        if not _is_int(sid):
            err(f"{where}.id 必须是整数")
        elif sid in story_ids:
            err(f"{where}.id={sid} 重复")
        else:
            story_ids.add(sid)
        title = story.get("title")
        if not isinstance(title, str) or not title.strip():
            err(f"{where}.title 必须是非空字符串")
        else:
            if _title_needs_repair(title):
                err(f"{where}.title 不能只是时间口径或以逗号/顿号/冒号/分号结尾：{title}")
            if len(title) > 24:
                warn(f"{where}.title 超过 24 字：{title}")
        for key in ("brief", "why", "place", "country"):
            if not isinstance(story.get(key), str):
                err(f"{where}.{key} 必须是字符串")
        if not isinstance(story.get("cat"), str) or story["cat"] not in config.CATS:
            err(f"{where}.cat 不在 {config.CATS}")
        imp = story.get("imp")
        if not _is_int(imp) or not 1 <= imp <= 10:
            err(f"{where}.imp 必须是 1-10 的整数")
        iso3 = story.get("iso3")
        if not isinstance(iso3, str) or not geo.has(iso3):
            err(f"{where}.iso3={iso3!r} 不在 countries.json 里")
        else:
            region = story.get("region")
            expected = geo.region_for(iso3)
            if region not in config.REGIONS:
                err(f"{where}.region={region!r} 不在 {config.REGIONS}")
            elif region != expected:
                err(f"{where}.region={region} 与国家 {iso3} 的地区 {expected} 不一致")
            if story.get("country") != geo.name_for(iso3):
                err(f"{where}.country={story.get('country')!r} 应为 {geo.name_for(iso3)!r}")
            lat, lng = story.get("lat"), story.get("lng")
            if not _is_num(lat) or not _is_num(lng):
                err(f"{where}.lat/lng 必须是数字")
            elif not (-90 <= lat <= 90 and -180 <= lng <= 180):
                err(f"{where}.lat/lng 超出范围")
            elif not geo.point_ok(iso3, lat, lng):
                warn(f"{where} 坐标 ({lat},{lng}) 离 {iso3} 较远")
        if not isinstance(story.get("thread"), (str, type(None))):
            err(f"{where}.thread 必须是主线 id 或 null")
        if story.get("status") is not None and story.get("status") not in ("new", "developing", "ongoing"):
            err(f"{where}.status 不在 new/developing/ongoing")
        if not isinstance(story.get("is_china"), bool):
            err(f"{where}.is_china 必须是布尔值")
        if story.get("pinned") is not None and not isinstance(story.get("pinned"), bool):
            err(f"{where}.pinned 必须是布尔值")
        if story.get("sources_unique") is not None and (
            not _is_int(story["sources_unique"]) or story["sources_unique"] < 1
        ):
            err(f"{where}.sources_unique 必须是正整数")
        scores = story.get("scores")
        if scores is not None:
            if not isinstance(scores, dict):
                err(f"{where}.scores 必须是对象")
            else:
                for key in ("importance", "heat"):
                    value = scores.get(key)
                    if value is not None and (not _is_num(value) or not 0 <= value <= 100):
                        err(f"{where}.scores.{key} 必须是 0-100 的数字")
                for key in ("impact", "materiality", "durability", "market"):
                    value = scores.get(key)
                    if value is not None and (not _is_num(value) or not 1 <= value <= 5):
                        err(f"{where}.scores.{key} 必须是 1-5 的数字")
        if story.get("tier") is not None and story.get("tier") not in ("deep", "brief"):
            err(f"{where}.tier 必须是 deep 或 brief")
        if story.get("severity") is not None and story.get("severity") not in ("urgent", "major", "normal"):
            err(f"{where}.severity 必须是 urgent/major/normal")
        if story.get("published_at") is not None and not _iso(story.get("published_at")):
            err(f"{where}.published_at 必须是 ISO 时间或 null")
        for key in ("market_reaction", "watch_next"):
            if story.get(key) is not None and not isinstance(story.get(key), str):
                err(f"{where}.{key} 必须是字符串")
        if not _is_int(story.get("n")) or story["n"] < 1:
            err(f"{where}.n 必须是正整数")
        sources = story.get("sources")
        if not isinstance(sources, list) or not sources:
            err(f"{where}.sources 必须是非空数组")
        else:
            if len(sources) > 8:
                warn(f"{where}.sources 有 {len(sources)} 条，最多 8 条")
            for position, source in enumerate(sources):
                if not isinstance(source, dict):
                    err(f"{where}.sources[{position}] 不是对象")
                    continue
                for key in ("name", "title", "url"):
                    if not isinstance(source.get(key), str):
                        err(f"{where}.sources[{position}].{key} 必须是字符串")
                if not isinstance(source.get("zh"), bool):
                    err(f"{where}.sources[{position}].zh 必须是布尔值")
                if source.get("url") and not str(source["url"]).startswith("http"):
                    err(f"{where}.sources[{position}].url 不是 http 链接")
        if not _iso(story.get("first_seen")):
            err(f"{where}.first_seen 必须是 ISO 时间")

    # links
    links = doc.get("links")
    if not isinstance(links, list):
        err("links 必须是数组")
        links = []
    if not 20 <= len(links) <= 35:
        warn(f"links 有 {len(links)} 条，约定 20-35 条")
    seen_pairs: set[tuple[int, int]] = set()
    for index, link in enumerate(links):
        where = f"links[{index}]"
        if not isinstance(link, dict):
            err(f"{where} 不是对象")
            continue
        a, b = link.get("a"), link.get("b")
        if not _is_int(a) or not _is_int(b):
            err(f"{where}.a/b 必须是整数")
            continue
        if a == b:
            err(f"{where}.a 与 b 相同")
        if a not in story_ids or b not in story_ids:
            err(f"{where} 引用了不存在的事件 {a} / {b}")
        pair = tuple(sorted((a, b)))
        if pair in seen_pairs:
            err(f"{where} 与前面的关联重复：{pair}")
        seen_pairs.add(pair)
        if link.get("kind") not in config.LINK_KINDS:
            err(f"{where}.kind 不在 {config.LINK_KINDS}")
        reason = link.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            err(f"{where}.reason 必须是非空字符串")
        elif len(reason) > 30:
            warn(f"{where}.reason 超过 30 字：{reason}")

    # threads
    threads = doc.get("threads")
    if not isinstance(threads, list):
        err("threads 必须是数组")
        threads = []
    if not 3 <= len(threads) <= 6:
        warn(f"threads 有 {len(threads)} 条，约定 3-6 条")
    thread_ids: set[str] = set()
    for index, thread in enumerate(threads):
        where = f"threads[{index}]"
        if not isinstance(thread, dict):
            err(f"{where} 不是对象")
            continue
        tid = thread.get("id")
        if not isinstance(tid, str) or not SLUG_RE.match(tid):
            err(f"{where}.id 必须是英文小写 slug：{tid!r}")
        elif tid in thread_ids:
            err(f"{where}.id={tid} 重复")
        else:
            thread_ids.add(tid)
        name = thread.get("name")
        if not isinstance(name, str) or not name.strip():
            err(f"{where}.name 必须是非空字符串")
        elif len(name) > 8:
            warn(f"{where}.name 超过 8 字：{name}")
        if not isinstance(thread.get("note"), str):
            err(f"{where}.note 必须是字符串")
        ids = thread.get("story_ids")
        if not isinstance(ids, list) or not ids:
            err(f"{where}.story_ids 必须是非空数组")
        else:
            for sid in ids:
                if not _is_int(sid) or sid not in story_ids:
                    err(f"{where}.story_ids 含不存在的事件 {sid!r}")
        history = thread.get("history")
        if not isinstance(history, list):
            err(f"{where}.history 必须是数组")
        else:
            if len(history) > config.HISTORY_MAX:
                warn(f"{where}.history 超过 {config.HISTORY_MAX} 条")
            for position, item in enumerate(history):
                if not isinstance(item, dict) or not isinstance(item.get("edition"), str) \
                        or not isinstance(item.get("note"), str):
                    err(f"{where}.history[{position}] 必须是 {{edition,note}}")

    for index, story in enumerate(stories):
        if not isinstance(story, dict):
            continue
        thread = story.get("thread")
        if isinstance(thread, str) and thread not in thread_ids:
            err(f"stories[{index}].thread={thread} 不在 threads 里")
        expected = next((t["id"] for t in threads if isinstance(t, dict)
                         and story.get("id") in (t.get("story_ids") or [])), None)
        if thread != expected:
            warn(f"stories[{index}].thread={thread} 与主线成员关系不一致（应为 {expected}）")

    # top / hot
    top = doc.get("top")
    if not isinstance(top, list) or len(top) != 5:
        err("top 必须是 5 个事件 id")
    else:
        if len(set(top)) != 5:
            err("top 里有重复 id")
        for sid in top:
            if not _is_int(sid) or sid not in story_ids:
                err(f"top 含不存在的事件 {sid!r}")
        # 非 pinned 的 top 项应按 scores.importance 单调不增
        by_id = {s.get("id"): s for s in stories if isinstance(s, dict)}
        ranks = [
            (by_id[sid].get("scores") or {}).get("importance")
            for sid in top
            if sid in by_id and not by_id[sid].get("pinned")
        ]
        ranks = [r for r in ranks if _is_num(r)]
        if len(ranks) >= 2 and any(ranks[k] < ranks[k + 1] for k in range(len(ranks) - 1)):
            warn("top 未按 scores.importance 单调不增")
    hot = doc.get("hot")
    if hot is not None:
        if not isinstance(hot, list) or not all(_is_int(sid) for sid in hot):
            err("hot 必须是事件 id 数组")
        else:
            if len(set(hot)) != len(hot):
                err("hot 里有重复 id")
            for sid in hot:
                if sid not in story_ids:
                    err(f"hot 含不存在的事件 {sid!r}")

    # data
    data = doc.get("data")
    if not isinstance(data, dict):
        err("data 必须是对象")
        data = {}
    for key in ("quakes", "disasters", "chokepoints", "yields", "fx"):
        if key not in data:
            err(f"data.{key} 缺失（抓不到就是 null）")
    for index, quake in enumerate(data.get("quakes") or []):
        if not isinstance(quake, dict) or not _is_num(quake.get("mag")) \
                or not _is_num(quake.get("lat")) or not _is_num(quake.get("lng")):
            err(f"data.quakes[{index}] 缺少 lat/lng/mag")
    for index, item in enumerate(data.get("disasters") or []):
        if not isinstance(item, dict) or not item.get("type"):
            err(f"data.disasters[{index}] 缺少 type")
        elif item.get("level_zh") is not None and item.get("level_zh") not in ("红色预警", "橙色预警", "绿色关注"):
            err(f"data.disasters[{index}].level_zh 不合法")
    for index, item in enumerate(data.get("chokepoints") or []):
        if not isinstance(item, dict) or not item.get("name") or not item.get("name_zh"):
            err(f"data.chokepoints[{index}] 缺少 name/name_zh")
        elif item.get("lag_days") is not None and (not _is_int(item["lag_days"]) or item["lag_days"] < 0):
            err(f"data.chokepoints[{index}].lag_days 必须是非负整数")
    if data.get("yields") is not None and not isinstance(data["yields"], dict):
        err("data.yields 必须是对象或 null")
    if data.get("fx") is not None and not isinstance(data["fx"], dict):
        err("data.fx 必须是对象或 null")
    if data.get("markets") is not None and not isinstance(data["markets"], dict):
        err("data.markets 必须是对象或 null")
    if data.get("ashare") is not None and not isinstance(data["ashare"], dict):
        err("data.ashare 必须是对象或 null")
    if data.get("calendar") is not None and not isinstance(data["calendar"], dict):
        err("data.calendar 必须是对象或 null")
    ashare = data.get("ashare")
    if isinstance(ashare, dict):
        if ashare.get("session") is not None and ashare.get("session") not in ("closed", "intraday", "prev_close"):
            err("data.ashare.session 不在 closed/intraday/prev_close")
        for key in ("turnover_bn", "turnover_delta_bn"):
            if ashare.get(key) is not None and not _is_num(ashare[key]):
                err(f"data.ashare.{key} 必须是数字或 null")
        if ashare.get("indices") is not None and not isinstance(ashare["indices"], list):
            err("data.ashare.indices 必须是数组")
        if ashare.get("breadth") is not None and not isinstance(ashare["breadth"], dict):
            err("data.ashare.breadth 必须是对象或 null")
        for key in ("leaders", "laggards", "policy_highlights"):
            if ashare.get(key) is not None and not isinstance(ashare[key], list):
                err(f"data.ashare.{key} 必须是数组")
    calendar = data.get("calendar")
    if isinstance(calendar, dict):
        for key in ("economic", "fed_speakers", "earnings"):
            if calendar.get(key) is not None and not isinstance(calendar[key], list):
                err(f"data.calendar.{key} 必须是数组")
    markets = data.get("markets")
    if isinstance(markets, dict):
        for key in ("commodities", "indices", "crypto", "world"):
            if key in markets and not isinstance(markets[key], list):
                err(f"data.markets.{key} 必须是数组")
        for index, item in enumerate(markets.get("world") or []):
            if not isinstance(item, dict) or not item.get("iso") or not _is_num(item.get("change_pct")):
                err(f"data.markets.world[{index}] 缺少 iso/change_pct")
                continue
            extra = item.get("extra")
            if extra is not None:
                if not isinstance(extra, list):
                    err(f"data.markets.world[{index}].extra 必须是数组")
                else:
                    for pos, row in enumerate(extra):
                        if not isinstance(row, dict) or not isinstance(row.get("name"), str) \
                                or not _is_num(row.get("price")) or not _is_num(row.get("change_pct")):
                            err(f"data.markets.world[{index}].extra[{pos}] 缺少 name/price/change_pct")
                        elif row.get("time") is not None and not isinstance(row.get("time"), str):
                            err(f"data.markets.world[{index}].extra[{pos}].time 必须是字符串或 null")
    derived = data.get("derived_facts")
    if derived is not None and not isinstance(derived, dict):
        err("data.derived_facts 必须是对象或 null")
    fx = data.get("fx")
    if isinstance(fx, dict) and "usd" in fx:
        if not isinstance(fx["usd"], list):
            err("data.fx.usd 必须是数组")
        else:
            for index, item in enumerate(fx["usd"]):
                if not isinstance(item, dict) or not item.get("code") or not _is_num(item.get("rate")):
                    err(f"data.fx.usd[{index}] 缺少 code/rate")

    notes = doc.get("data_notes")
    if not isinstance(notes, dict):
        err("data_notes 必须是对象")
    else:
        for key in ("markets", "chokepoints", "yields", "fx", "quakes"):
            if key in notes and not isinstance(notes[key], str):
                err(f"data_notes.{key} 必须是字符串")
        for key in ("ashare", "calendar"):
            if key in notes and not isinstance(notes[key], str):
                err(f"data_notes.{key} 必须是字符串")
        for key, value in notes.items():
            if not isinstance(value, str):
                err(f"data_notes.{key} 必须是字符串")

    return errors


def validate_file(path: str | Path, geo: Geo | None = None) -> tuple[list[str], list[str]]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    warnings: list[str] = []
    errors = validate_edition(doc, geo=geo, warnings=warnings)
    return errors, warnings


# ---------------------------------------------------------------- severity（语义化紧急程度）
# 契约：urgent 只给真正的突发高危；cat ∈ conflict/disaster/economy 且 imp ≥ 8 才有资格，每版 0-3 件。
# 按类别分流各用各的词表（不再跨类共享一个大正则）：「核」只认完整短语，东京核心区 / 核心PCE / 核实 / 审核都不算
_URGENT_BY_CAT = {
    "conflict": re.compile(
        r"核武器|核弹|核打击|核威胁|核试验|核泄漏|核设施|核危机|核威慑|拥核"
        r"|空袭|轰炸|导弹|大规模袭击|大规模冲突|入侵|开战|宣战|遇袭|恐袭|爆炸|人质|屠杀|政变|戒严|宵禁"
        r"|\b(?:nuclear (?:weapons?|strikes?|threats?|tests?|attacks?)|airstrikes?|air strikes?|missiles?|bombing|"
        r"invasion|invaded?|declares? war|terror(?:ist)? attacks?|explosions?|hostages?|massacre|coup|martial law|curfew)\b",
        re.I,
    ),
    "disaster": re.compile(
        r"红色预警|紧急状态|死亡|遇难|身亡|丧生|死伤|失联|地震|强震|海啸|台风|飓风|特大洪水|洪水|洪灾|火山喷发|火山|野火|山火|坠机|坠毁|沉船|坍塌"
        r"|\b(?:red alert|state of emergency|killed|death toll|dead|missing|tsunami|(?:major )?earthquake|typhoon|hurricane|"
        r"catastrophic flood(?:ing)?|volcanic eruption|wildfires?|plane crash|crashed|shipwreck|capsized|collapsed?)\b",
        re.I,
    ),
    "economy": re.compile(
        r"熔断|崩盘|闪崩|主权违约|债务违约|金融危机|货币危机|银行挤兑|流动性危机"
        r"|\b(?:circuit breakers?|sovereign default|debt default|financial crisis|currency crisis|bank run|"
        r"liquidity crisis|market crash|meltdown)\b",
        re.I,
    ),
}
# 经济类另认「单日幅度 ≥5% 的剧烈涨跌」，限市场语境，排除 CPI/GDP 之类宏观同比增速
_URGENT_MOVE = re.compile(r"(暴跌|暴涨|重挫|大跌|大涨|飙升|跳水|崩跌|下挫|下跌|上涨|跌|涨)(?:幅)?\s*(?:超过|超|逾|达)?\s*(\d+(?:\.\d+)?)\s*[%％]")
_URGENT_MARKET_CTX = re.compile(r"股|指数|大盘|汇率|货币|币|债|原油|油价|金价|期货|市值")
_URGENT_MACRO_CTX = re.compile(r"CPI|PPI|GDP|PMI|PCE|通胀|物价|价格指数|同比|环比|增速|增长率|失业率|房价|租金", re.I)
_URGENT_MOVE_MIN = 5.0


def _extreme_move(text: str) -> bool:
    for clause in re.split(r"[，,。；;！？!?\n]", text):
        if _URGENT_MACRO_CTX.search(clause) or not _URGENT_MARKET_CTX.search(clause):
            continue
        for match in _URGENT_MOVE.finditer(clause):
            if float(match.group(2)) >= _URGENT_MOVE_MIN:
                return True
    return False


def urgent_eligible(story: dict) -> bool:
    """是否具备 urgent 资格：高危类别 + imp≥8 + 该类别自己的突发高危信号。"""
    cat = story.get("cat")
    if cat not in _URGENT_BY_CAT:
        return False
    try:
        if int(story.get("imp") or 0) < 8:
            return False
    except (TypeError, ValueError):
        return False
    text = f"{story.get('title') or ''} {story.get('brief') or ''}"
    if _URGENT_BY_CAT[cat].search(text):
        return True
    return cat == "economy" and _extreme_move(text)


def severity_of(story: dict) -> str:
    try:
        imp = int(story.get("imp") or 0)
    except (TypeError, ValueError):
        imp = 0
    if urgent_eligible(story):
        return "urgent"
    return "major" if imp >= 7 else "normal"


def apply_severity(stories: list[dict]) -> None:
    """就地标注 severity；urgent 每版封顶 3 件（按重要性保留），其余降 major。"""
    for story in stories:
        story["severity"] = severity_of(story)
    urgent = sorted(
        (s for s in stories if s["severity"] == "urgent"),
        key=lambda s: -float((s.get("scores") or {}).get("importance") or (s.get("imp") or 0) * 10),
    )
    for story in urgent[3:]:
        story["severity"] = "major"


# ---------------------------------------------------------------- 语义事实闸门
GATE_META_RE = re.compile(r"材料未提供|行情快照|暂无可用|不在当日[^。；，]{0,12}范围内|根据(?:提供的)?材料")
_EN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z\-']{2,}")
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
_VOL_CTX = re.compile(r"成交|两市|A股|沪深|沪指|上证|创业板|大盘|量能|盘面|成交额")
_VOL_CLAIM = re.compile(r"放量|缩量|成交放大|成交萎缩|量能放大|量能萎缩")
_TEAM_WORD = re.compile(r"国家队|中央汇金|汇金|平准基金|护盘资金")
_PAST_MARK = re.compile(r"上周|上个?月|昨[日天]|前[日天]|此前|去年")   # 明确指向过去的句子不算当日断言
_TEAM_ACT = re.compile(r"进场|入场|托底|护盘|买入|增持|出手|救市|上班")
_INV_SCOPE = re.compile(r"美债|国债|债券|收益率|利率|曲线|近端|远端|长端|短端|期限|中美|利差")
_FX_LABELS = {"欧元兑美元": "EUR/USD", "英镑兑美元": "GBP/USD"}
_FX_BARE_PAIRS = {"欧元": "EUR/USD", "英镑": "GBP/USD"}
# 「英镑0.7625」「欧元报 0.9121」「英镑汇率为0.76」：币名后（不接「兑」「区」）直接跟报价；
# 后面接 %、元、人民币、美元以外的计价单位都不算（「1欧元合7.30元」「欧元涨0.5%」）
_FX_BARE = re.compile(
    r"(欧元|英镑)(?!兑|区)(?:汇率)?\s*(?:报|为|在|至|到|跌至|升至|涨至|=|：|:)?\s*"
    r"(\d+\.\d+)(?![\d.]|\s*(?:[%％]|元|人民币|日元|港元|韩元|港币))")
_DIR_DOWN_WORD = re.compile(r"跌|下跌|贬值|走弱|回落|重挫|走低")
_DIR_UP_WORD = re.compile(r"涨|上涨|升值|走强|反弹|走高|升")
_NEG_TAIL = re.compile(r"(?:未|没|无|不|否认|并非|尚未|别)[^。；，]{0,8}$")
# 8. 油价方向：在同一分句里断言涨 / 跌，与当期布伦特（缺则 WTI）方向相反即违规
_OIL_WORD = re.compile(r"油价|原油|布油|布伦特|WTI|美油", re.I)
_OIL_DOWN = re.compile(r"跌|回落|走低|下挫|跳水|下行|走弱")
_OIL_UP = re.compile(r"涨|走高|反弹|攀升|飙升|上行|走强")
_OIL_HYPO = re.compile(r"若|如果|一旦|或将|可能|恐将|料将|预计|有望|担忧|风险")
_OIL_MIN_PCT = 0.3   # 小于这个幅度视为横盘，不判方向

# 正文里允许残留的拉丁词：机构/指数/公司/币种/单位等专有名词与通行缩写
_EN_ALLOW = {
    "ai", "etf", "etfs", "gdp", "cpi", "ppi", "pmi", "ipo", "ceo", "cfo", "coo", "cto",
    "fed", "fomc", "sec", "nato", "opec", "un", "eu", "uk", "us", "usa", "imf", "wto", "who",
    "nasa", "noaa", "usgs", "faa", "fda", "opec+", "eu3", "dxy", "spx", "ndx", "dji", "vix",
    "brent", "wti", "henry", "hub", "lng", "lpg", "qe", "qt", "usd", "eur", "jpy", "gbp",
    "cny", "cnh", "krw", "hkd", "twd", "aud", "cad", "chf", "brl", "inr", "rub", "mxn",
    "btc", "eth", "sol", "nft", "defi", "web3", "bitcoin", "ethereum", "stablecoin", "meme",
    "app", "api", "gpu", "cpu", "ev", "suv", "nvidia", "amd", "intel", "tsmc", "asml", "arm",
    "qualcomm", "tesla", "spacex", "starlink", "openai", "chatgpt", "deepseek", "anthropic",
    "claude", "gemini", "copilot", "google", "alphabet", "meta", "facebook", "instagram",
    "whatsapp", "microsoft", "apple", "amazon", "netflix", "iphone", "ipad", "macbook",
    "android", "tiktok", "shein", "temu", "byd", "nio", "xpeng", "huawei", "xiaomi",
    "tencent", "alibaba", "baidu", "boeing", "airbus", "pfizer", "moderna", "biontech",
    "davos", "brexit", "covid", "mers", "sars", "rna", "dna", "mrna", "hiv", "aids", "h5n1",
    "yoy", "mom", "qoq", "mmbtu", "henry hub",
}

_GATE_SYS = """你是中文事实校对。下面这段给普通读者看的文字里，有被确定性数据证伪或违反写作规范的地方。
按给出的「已核实事实」改写：只允许与事实一致的表述，删不掉的就整句删除。
禁止出现「材料未提供」「行情快照」「暂无可用」「根据材料」等元语言；
除机构名/指数名/币种/通行缩写外不得残留英文单词；不要新增任何事实。
时间一律以北京时间为准：股指涨跌照抄已核实事实括号里的口径（如「北京时间11月25日01:06盘中」）；不同交易日的涨跌不得写成「同日」「当天」；
市值增减、连跌连涨、入熊这类说法分不清盘中还是收盘时，宁可删掉这一说法，也不要猜。
只输出 JSON：{"text":"改写后的完整文字（可以为空串）"}"""


def fact_view(data: dict | None) -> dict:
    """闸门/提示词共用的事实视图：derived_facts 优先，缺失时从原始数据层推导。"""
    data = data or {}
    facts = data.get("derived_facts") if isinstance(data.get("derived_facts"), dict) else {}
    view: dict = {"volume": None, "team": None, "near_inverted": None, "fx": {}, "natgas": None, "lines": []}

    def add_line(value) -> None:
        if isinstance(value, dict) and isinstance(value.get("text"), str) and value["text"]:
            view["lines"].append(value["text"])

    for key in ("ashare_volume_trend", "ashare_national_team", "us_yield_curve"):
        add_line(facts.get(key))
    for row in facts.get("fx_facts") or []:
        add_line(row)
    for row in facts.get("commodity_facts") or []:
        add_line(row)
    for row in facts.get("macro_releases") or []:
        add_line(row)
    for row in facts.get("index_facts") or []:
        add_line(row)
    view["indices"] = index_view(facts.get("index_facts"))

    # 量能：derived → ashare.turnover_delta_bn 推导 → ashare 缺层时 None（跳过检查）
    vol = facts.get("ashare_volume_trend")
    if isinstance(vol, dict):
        view["volume"] = vol.get("state") or "unknown"
    elif data.get("ashare") is not None:
        view["volume"] = "unknown"
        ashare = data.get("ashare") or {}
        delta = ashare.get("turnover_delta_bn")
        prev = ashare.get("prev_turnover_bn")
        if _is_num(delta):
            if _is_num(prev) and prev and abs(delta) < abs(prev) * 0.01:
                view["volume"] = "flat"
            else:
                view["volume"] = "up" if delta > 0 else "down"

    # 国家队：derived → ashare.national_team.level；缺层时 None
    team = facts.get("ashare_national_team")
    if isinstance(team, dict):
        view["team"] = team.get("state") or "unknown"
    elif data.get("ashare") is not None:
        raw = (data.get("ashare") or {}).get("national_team")
        view["team"] = (raw.get("level") if isinstance(raw, dict) else None) or "unknown"

    # 美债曲线近端倒挂：derived → yields.US.curve 推导；都没有为 None（跳过检查）
    curve_fact = facts.get("us_yield_curve")
    if isinstance(curve_fact, dict) and curve_fact.get("near_inverted") is not None:
        view["near_inverted"] = bool(curve_fact.get("near_inverted"))
    else:
        us = (data.get("yields") or {}).get("US") or {}
        curve = us.get("curve") or []
        if curve:
            levels = {str(label): value for label, _, value in curve if _is_num(value)}
            short = None
            for label, tenor, value in curve:
                if _is_num(tenor) and tenor <= 1 and _is_num(value):
                    if short is None or tenor < short[0]:
                        short = (tenor, value)
            view["near_inverted"] = bool(
                (short and _is_num(levels.get("2Y")) and short[1] > levels["2Y"])
                or (_is_num(levels.get("2Y")) and _is_num(levels.get("10Y")) and levels["2Y"] > levels["10Y"])
            )

    # 汇率对：derived fx_facts → fx.pairs → fx.usd 反推（EUR/USD = 1/usd_EUR）
    for row in facts.get("fx_facts") or []:
        if isinstance(row, dict) and row.get("pair"):
            view["fx"][str(row["pair"])] = {"rate": row.get("rate"), "change_pct": row.get("change_pct")}
    if not view["fx"]:
        for row in ((data.get("fx") or {}).get("pairs") or []):
            if isinstance(row, dict) and row.get("pair"):
                view["fx"][str(row["pair"])] = {"rate": row.get("rate"), "change_pct": row.get("change_pct")}
    if not view["fx"]:
        for row in ((data.get("fx") or {}).get("usd") or []):
            if isinstance(row, dict) and row.get("code") in ("EUR", "GBP") and _is_num(row.get("rate")) and row["rate"]:
                cp = row.get("change_pct")
                inv = ((1 / (1 + cp / 100)) - 1) * 100 if _is_num(cp) else None
                view["fx"][f"{row['code']}/USD"] = {"rate": 1.0 / float(row["rate"]), "change_pct": inv}

    # 美国 Henry Hub 天然气：derived commodity_facts → markets.commodities
    rows = facts.get("commodity_facts") if isinstance(facts.get("commodity_facts"), list) else []
    if not rows:
        rows = (data.get("markets") or {}).get("commodities") or []
    for row in rows:
        if isinstance(row, dict) and row.get("id") == "natgas":
            view["natgas"] = {"price": row.get("price"), "change_pct": row.get("change_pct")}
            break
    # 原油方向：布伦特优先，没有用 WTI；都没有为 None（跳过检查）
    view["oil"] = None
    by_id = {row.get("id"): row for row in rows if isinstance(row, dict)}
    for oid in ("brent", "wti"):
        row = by_id.get(oid)
        if row and _is_num(row.get("change_pct")):
            view["oil"] = {"id": oid, "name": row.get("name") or oid, "change_pct": float(row["change_pct"])}
            break
    return view


def _negated(sentence: str, match: re.Match) -> bool:
    return bool(_NEG_TAIL.search(sentence[: match.start()]))


# 「当日盘面」类检查：标题所属事件本身是旧闻（正文写上周 / 此前，或发布早于当期交易日）时不对标题套用
SAME_DAY_CHECKS = frozenset({"volume", "team", "oil"})


def _check_sentence(sent: str, facts: dict, skip: frozenset = frozenset()) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    # 1. 放量/缩量断言 vs 量能事实（unknown 一律禁止）
    if "volume" not in skip and _VOL_CTX.search(sent) and facts.get("volume") is not None:
        state = facts["volume"]
        for match in _VOL_CLAIM.finditer(sent):
            if _negated(sent, match):
                continue
            word = match.group(0)
            wants_up = "放" in word
            if state == "unknown" or (wants_up and state != "up") or (not wants_up and state != "down"):
                out.append(("volume", f"「{word}」与两市量能事实不符（state={state}）"))
                break
    # 2. 国家队当日进场断言（off/unknown 禁止）
    if "team" not in skip and _TEAM_WORD.search(sent) and facts.get("team") in ("off", "unknown") and not _PAST_MARK.search(sent):
        for match in _TEAM_ACT.finditer(sent):
            if _negated(sent, match):
                continue
            out.append(("team", f"国家队当日「{match.group(0)}」断言与事实不符（state={facts['team']}）"))
            break
    # 3. 「（近端）倒挂」断言 vs us_yield_curve.near_inverted
    if "倒挂" in sent and _INV_SCOPE.search(sent) \
            and not re.search(r"(?:未|无|没有|不|不再|走出|结束|修复)[^。；，]{0,6}倒挂", sent):
        if facts.get("near_inverted") is not True:
            out.append(("inversion", f"倒挂断言与美债曲线不符（near_inverted={facts.get('near_inverted')}）"))
    # 4. 欧元/英镑兑美元方向与报价
    for label, pair in _FX_LABELS.items():
        pos = sent.find(label)
        if pos < 0:
            continue
        fact = facts.get("fx", {}).get(pair)
        if not fact:
            continue
        win = sent[pos : pos + 30]
        rate, cp = fact.get("rate"), fact.get("change_pct")
        if _is_num(cp) and abs(cp) >= 0.05:
            down = _DIR_DOWN_WORD.search(win)
            up = _DIR_UP_WORD.search(win)
            if down and not _negated(win, down) and cp > 0:
                out.append(("fx", f"「{label}」方向与事实相反（change_pct={cp}）"))
            elif up and not _negated(win, up) and cp < 0:
                out.append(("fx", f"「{label}」方向与事实相反（change_pct={cp}）"))
        quote = re.search(r"(?:至|到|报|为|在|=|：|:)\s*(\d+\.\d+|\d+)", win)
        if quote and _is_num(rate) and rate:
            value = float(quote.group(1))
            if (rate > 1) != (value > 1) or abs(value - rate) / abs(rate) > 0.2:
                out.append(("fx", f"「{label}」报价 {value} 与实际 {rate} 不符"))
    # 4b. 省略「兑美元」的倒数报价（「英镑0.7625」「欧元报0.9121」= fx.usd 的 1 美元换多少）；人民币计价（…元）不算
    for match in _FX_BARE.finditer(sent):
        fact = facts.get("fx", {}).get(_FX_BARE_PAIRS[match.group(1)])
        rate = (fact or {}).get("rate")
        if not _is_num(rate) or not rate:
            continue
        value = float(match.group(2))
        if (rate > 1) != (value > 1) or abs(value - rate) / abs(rate) > 0.2:
            out.append(("fx", f"「{match.group(0).strip()}」像是倒数报价，与{match.group(1)}兑美元实际 {rate} 不符"))
    # 5. 「欧洲天然气」不得配 Henry Hub 价格/涨跌/单位
    if "欧洲天然气" in sent:
        hit = bool(re.search(r"百万英热|mmbtu", sent, re.I))
        natgas = facts.get("natgas")
        if natgas:
            for match in _NUM_RE.finditer(sent):
                value = float(match.group(0))
                if _is_num(natgas.get("price")) and abs(value - natgas["price"]) <= max(0.02, abs(natgas["price"]) * 0.01):
                    hit = True
                if _is_num(natgas.get("change_pct")) and abs(value - natgas["change_pct"]) <= 0.05:
                    hit = True
        if hit:
            out.append(("natgas", "「欧洲天然气」误用美国 Henry Hub 价格/涨跌/单位"))
    # 8. 油价涨跌方向 vs 当期布伦特 / WTI（主线 note 沿用上一版旧方向时会撞上）
    oil = facts.get("oil")
    if "oil" not in skip and oil and abs(oil["change_pct"]) >= _OIL_MIN_PCT and not _PAST_MARK.search(sent):
        for clause in re.split(r"[，,、；;。：:]", sent):
            hit = _OIL_WORD.search(clause)
            if not hit or _OIL_HYPO.search(clause):
                continue
            tail = clause[hit.start():]
            down, up = _OIL_DOWN.search(tail), _OIL_UP.search(tail)
            if bool(down) == bool(up):
                continue   # 没断言方向，或「涨跌互现」之类两头都有
            word = down or up
            if _negated(tail, word):
                continue
            if (down and oil["change_pct"] > 0) or (up and oil["change_pct"] < 0):
                out.append(("oil", f"油价「{word.group(0)}」与当期{oil['name']} {oil['change_pct']:+.2f}% 方向相反"))
                break
    # 9. 股指涨跌口径：涨跌幅对不上本版行情又没写时间（多是沿用旧版次的数字，如「纳指涨6.51%」实为前一日收盘）
    for hit in _index_moves(sent):
        fact = (facts.get("indices") or {}).get(hit["id"])
        if not fact or hit["dated"] or not _is_num(fact.get("change_pct")):
            continue
        cp = float(fact["change_pct"])
        if hit["pct"] is not None and not _pct_close(hit, cp):
            out.append(("index_basis", f"「{hit['text']}」与本版行情（{fact['name']} {cp:+.2f}%，{fact.get('basis') or '口径未知'}）不符，"
                                       "沿用旧数字必须写明北京时间交易日与盘中/收盘，否则改成本版数字"))
        elif hit["pct"] is None and abs(cp) >= 1 and hit["sign"] * cp < 0:
            out.append(("index_basis", f"「{hit['text']}」方向与本版行情（{fact['name']} {cp:+.2f}%）相反"))
    # 10. 市值单日增减：必须分清盘中峰值与收盘（同日指数大跌时「单日增加近万亿」会误导）
    cap = _CAP_DAY.search(sent)
    if cap and not (_CAP_BASIS.search(_clause_of(sent, cap)) or _DATE_MARK.search(sent)):
        out.append(("cap_basis", f"「{cap.group(0)}」没交代是盘中峰值还是收盘：写成「盘中一度…」或「收盘…」，分不清就删掉这一说法"))
    # 11. 连跌 / 入熊这类判断：须带时间限定（盘中一度 / 收盘 / 此前），同一天常有早盘终结、尾盘再现的反转
    streak = _STREAK.search(sent)
    if streak and not (_STREAK_BASIS.search(_clause_of(sent, streak)) or _DATE_MARK.search(sent)):
        out.append(("streak_basis", f"「{streak.group(0)}」没有时间限定：补上「盘中一度」「收盘」「此前」等口径，分不清就删掉这一说法"))
    # 6a. 穿帮词
    meta = GATE_META_RE.search(sent)
    if meta:
        out.append(("meta", f"穿帮词「{meta.group(0)}」"))
    # 6b. 非专有名词残留英文
    for match in _EN_TOKEN_RE.finditer(sent):
        word = match.group(0)
        if word.lower() in _EN_ALLOW or (len(word) <= 6 and word.isupper()) or word[0].isupper():
            continue   # 契约只拦非专有名词：首字母大写的按专有名词放过（Workday、Anthropic、Netanyahu）
        out.append(("english", f"残留英文「{word}」"))
    return out


def find_violations(text: str, facts: dict, skip: frozenset = frozenset()) -> list[tuple[str, str]]:
    """对一段文字跑全部确定性检查，返回 [(check, detail)]；skip 为本段豁免的检查名。"""
    out: list[tuple[str, str]] = []
    for sent in _split_sentences(text):
        out.extend(_check_sentence(sent, facts, skip))
    return out


def _split_sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[。！？；!?;])|\n+", text or "") if s.strip()]


def _drop_violating_sentences(text: str, facts: dict, skip: frozenset = frozenset()) -> str:
    kept = [s for s in re.split(r"(?<=[。！？；!?;])|\n+", text or "")
            if s.strip() and not _check_sentence(s, facts, skip)]
    return "".join(kept).strip()


def _text_targets(doc: dict):
    """所有给人看的文字字段：(obj, field)。sources[].title 属原文不查。"""
    yield doc, "headline"
    for story in doc.get("stories") or []:
        if not isinstance(story, dict):
            continue
        for field in ("brief", "why", "market_reaction", "watch_next", "title"):
            yield story, field
    for thread in doc.get("threads") or []:
        if isinstance(thread, dict):
            yield thread, "note"
    notes = doc.get("data_notes")
    if isinstance(notes, dict):
        for key, value in notes.items():
            if isinstance(value, str):
                yield notes, key
    for link in doc.get("links") or []:
        if isinstance(link, dict):
            yield link, "reason"
    data = doc.get("data")
    ashare = data.get("ashare") if isinstance(data, dict) else None
    for row in (ashare.get("policy_highlights") if isinstance(ashare, dict) else None) or []:
        if isinstance(row, dict):
            yield row, "title"
            yield row, "impact"


# ---------- 股指口径（全站以北京时间为准） ----------
# 本版主要股指的叫法 → indices.id；只认 INDEX_IDS 里有确定性事实的几只
_INDEX_ALIAS = (
    ("ndx", r"纳斯达克综合指数|纳斯达克指数|纳斯达克(?!\s*100)|纳指(?!\s*100)"),
    ("spx", r"标普500指数|标普500|标普指数|标普(?!全球)"),
    ("dji", r"道琼斯工业平均指数|道琼斯指数|道琼斯|道指"),
    ("sse", r"上证指数|上证综指|沪指"),
    ("hsi", r"恒生指数|恒指(?!科技)"),
    ("n225", r"日经225指数|日经225|日经指数|日经"),
    ("dax", r"德国DAX指数|德国DAX|DAX指数"),
)
_IDX_RE = re.compile("|".join(f"(?P<{i}>{pat})" for i, pat in _INDEX_ALIAS))
_MOVE_RE = re.compile(r"^(?P<gap>[^，,。；;、]{0,6}?)(?P<dir>大涨|大跌|暴涨|暴跌|飙升|飙涨|重挫|上涨|下跌|收涨|收跌|涨|跌)(?:幅)?\s*(?P<pct>\d+(?:\.\d+)?)?\s*(?P<unit>[%％])?")
# 句子里已有时间口径：北京时间、盘中/收盘、具体日期、前一日等
_BASIS_MARK = re.compile(r"北京时间|盘中|收盘|盘初|早盘|尾盘|午盘|开盘|一度|\d{1,2}月\d{1,2}日|\d{1,2}日|昨[日天晚夜]?|前一?[日天交]|隔夜|此前|上周|上一交易日|当时")
# 整句有效的日期类限定（「11月24日美股开盘，…道指跌0.20%」「上周五…已进入熊市」）；盘中 / 一度这类只在同一分句里才算
_DATE_MARK = re.compile(r"北京时间|\d{1,2}月\d{1,2}日|上周[一二三四五六日末]?|周[一二三四五六日]|昨[日天晚夜]|前一?[日天]|前一交易日|上一交易日|此前|隔夜")
_CAP_DAY = re.compile(
    r"市值[^。；;，,]{0,12}?(?:(?:单日|一天|当日|一日|当天)[^。；;，,]{0,8}?)?"
    r"(?:增加|增长|暴增|大增|飙升|蒸发|缩水|减少|跌去|增)[^。；;，,]{0,8}?(?:万亿|千亿|百亿|\d{3,}(?:\.\d+)?亿)"
)
_CAP_BASIS = re.compile(r"盘中|一度|峰值|最高|收盘|盘初|早盘|尾盘")
_STREAK = re.compile(r"(?:[二三四五六七八九十两]|\d{1,2})连(?:跌|涨|阴|阳)|(?:进入|步入|陷入|跌入|入|转)熊(?:市)?|(?:进入|步入|入|转)牛(?:市)?")
_STREAK_BASIS = re.compile(r"盘中|一度|收盘|盘初|早盘|尾盘|开盘|此前|曾|一度|\d{1,2}月\d{1,2}日|\d{1,2}日|势将|或将|恐将|逼近|濒临|终结|结束|止住")


def _clause_of(sent: str, m: re.Match) -> str:
    """匹配所在的分句（逗号 / 顿号 / 分号之间）：口径限定要写在同一分句里才算数。"""
    start = max(sent.rfind(c, 0, m.start()) for c in "，,；;、") + 1
    ends = [i for i in (sent.find(c, m.end()) for c in "，,；;、。") if i >= 0]
    return sent[start: min(ends) if ends else len(sent)]


def _pct_close(hit: dict, cp: float) -> bool:
    """文字里的幅度与事实一致（允许按文字的小数位四舍五入：写「跌2%」对 -2.02 也算一致）。"""
    tol = 0.5 * 10 ** -hit["digits"] + 0.011
    return abs(hit["pct"] * hit["sign"] - cp) <= tol


def index_view(index_facts) -> dict:
    """index_facts → {id: {name, change_pct, basis}}；basis 是「北京时间11月25日05:00收盘」。"""
    out = {}
    for row in index_facts or []:
        if isinstance(row, dict) and row.get("id"):
            out[str(row["id"])] = {"name": row.get("name") or row["id"], "change_pct": row.get("change_pct"),
                                   "basis": row.get("basis") or ""}
    return out


def _index_moves(sent: str):
    """句子里每处「指数 + 涨/跌（+幅度）」：id、带符号的幅度、是否已有时间口径、插入点。"""
    for m in _IDX_RE.finditer(sent):
        ident = m.lastgroup
        move = _MOVE_RE.match(sent[m.end():])
        if not move:
            continue
        word = move.group("dir")
        sign = -1 if "跌" in word or word == "重挫" else 1
        pct = float(move.group("pct")) if move.group("pct") and move.group("unit") else None
        clause_start = max(sent.rfind(c, 0, m.start()) for c in "，,。；;、") + 1
        clause = sent[clause_start: m.end() + move.end()]
        # 调用方可能传整段文字：日期类限定只看本句
        s0 = max(sent.rfind(c, 0, m.start()) for c in "。！？；!?;\n") + 1
        ends = [i for i in (sent.find(c, m.end()) for c in "。！？；!?;\n") if i >= 0]
        dated = bool(_BASIS_MARK.search(clause) or _DATE_MARK.search(sent[s0: min(ends) if ends else len(sent)]))
        yield {"id": ident, "sign": sign, "pct": pct, "dated": dated, "digits": len((move.group("pct") or "").partition(".")[2]),
               "at": m.end(), "text": sent[m.start(): m.end() + move.end()]}


def annotate_index_basis(text: str, index_facts) -> tuple[str, int]:
    """确定性补口径：「纳指跌2.02%」且幅度与本版行情一致、没写时间 → 「纳指（北京时间11月25日01:06盘中）跌2.02%」。
    对不上的数字不动（交给闸门检查 9）。返回 (新文字, 补了几处)。"""
    view = index_view(index_facts) if isinstance(index_facts, list) else (index_facts or {})
    if not text or not view:
        return text, 0
    inserts, seen = [], set()   # 同一句里同一口径只标第一处（「道指（…）涨、纳指跌、标普跌」）
    for hit in _index_moves(text):
        fact = view.get(hit["id"])
        if not fact or hit["dated"] or hit["pct"] is None or not fact.get("basis") or not _is_num(fact.get("change_pct")):
            continue
        sent_no = len(re.findall(r"[。！？；!?;\n]", text[:hit["at"]]))
        if (sent_no, fact["basis"]) in seen:
            continue
        if _pct_close(hit, float(fact["change_pct"])):
            seen.add((sent_no, fact["basis"]))
            inserts.append((hit["at"], f"（{fact['basis']}）"))
    for at, tag in sorted(inserts, reverse=True):
        text = text[:at] + tag + text[at:]
    return text, len(inserts)


# 指数点位误加百分号（「美元指数跌0.49%至103.82%」）：指数名后同一句里（可跨逗号）「至 / 报 / 收于…」紧跟的数字是点位，
# 点位 ≥ 50 才认定（涨跌幅、国债收益率都远小于 50，不会误伤），确定性去掉多余的 %
_INDEX_NAMES = (r"美元指数|上证指数|上证综指|沪指|深证成指|深成指|创业板指|科创50|沪深300|标普500|标普|"
                r"纳斯达克(?:综合指数|100指数|100)?|纳指|道琼斯(?:工业)?(?:指数)?|道指|恒生指数|恒指|恒生科技指数|"
                r"日经225|日经指数|日经|韩国综合指数|KOSPI|德国DAX|DAX|富时100|法国CAC40|CAC40|欧洲斯托克50")
_INDEX_PCT = re.compile(
    rf"((?:{_INDEX_NAMES})[^。；;！？!?\n]{{0,24}}?(?:至|报|收于|收报|收在|升至|涨至|跌至|回落至|站上|跌破|失守|逼近)\s*)"
    r"(\d{1,6}(?:,\d{3})*(?:\.\d+)?)\s*[%％]")


def fix_index_percent(text: str) -> tuple[str, int]:
    """返回 (清洗后的文字, 修掉几处)。"""
    count = 0

    def repl(m: re.Match) -> str:
        nonlocal count
        try:
            value = float(m.group(2).replace(",", ""))
        except ValueError:
            return m.group(0)
        if value < 50:
            return m.group(0)
        count += 1
        return m.group(1) + m.group(2)

    return _INDEX_PCT.sub(repl, text), count


_TITLE_TIME_LEAD = re.compile(
    r"^\s*(?:\(?北京时间\)?\s*)?\d{1,2}月\d{1,2}日(?:\d{1,2}:\d{2})?(?:盘中|收盘|开盘|早盘|尾盘)?[，,：:\s]*"
    r"|^\s*(?:昨日|今日|当天|上周[一二三四五六日末]?|此前|据报道)[，,：:\s]*"
)
_TITLE_TIME_ONLY = re.compile(
    r"^\s*(?:\(?北京时间\)?\s*)?\d{1,2}月\d{1,2}日(?:\d{1,2}:\d{2})?(?:盘中|收盘|开盘|早盘|尾盘)?[，,：:\s]*$"
)
_TITLE_TRAIL = re.compile(r"[，,、；;：:。！？!?\s]+$")


def _strip_title_lead(text: str) -> str:
    """反复剥离句首时间 / 口径 / 报道腔前缀（只剥前缀，不动事件主体）。"""
    out = str(text or "")
    while True:
        new = _TITLE_TIME_LEAD.sub("", out, count=1)
        if new == out:
            return out.strip()
        out = new


def _fallback_title(brief: str) -> str:
    """标题兜底：从 brief 里取第一个有实质事件语义的分句，绝不把北京时间口径截成标题。"""
    text = str(brief or "").strip()
    for raw in re.split(r"(?<=[。！？!?；;])|[\n\r]+", text):
        clause = _strip_title_lead(raw).strip()
        if not clause or _TITLE_TIME_ONLY.match(clause + "，"):
            continue
        # 纯时间 / 纯口径分句跳过；第一个带事件主体的分句才作标题胚子
        filler = _TITLE_TIME_LEAD.sub("", clause).strip()
        if not filler or _TITLE_TIME_ONLY.match(filler + "，"):
            continue
        # 先按逗号 / 顿号 / 冒号 / 分号切开，取第一个不是纯时间的短句
        parts = [p.strip() for p in re.split(r"[，,、；;：:]", filler) if p.strip()]
        picked = ""
        for part in parts:
            part = _strip_title_lead(part).strip()
            if part and not _TITLE_TIME_ONLY.match(part + "，"):
                picked = part
                break
        if not picked:
            continue
        chars = list(picked)
        if len(chars) > 20:
            # 优先在 8–20 字之间的空格或轻标点处收尾；断不出完整短语才硬截 20 字
            cut = 0
            for i in range(min(20, len(chars)), 7, -1):
                if chars[i - 1] in " \t/·—-":
                    cut = i - 1
                    break
            picked = "".join(chars[:cut or 20])
        picked = _TITLE_TRAIL.sub("", picked).strip()
        if picked == "要闻" and str(brief or "").strip() == "今日要闻":
            return "今日要闻"
        if picked:
            return picked
    return "今日要闻"


def _title_needs_repair(title: str) -> bool:
    """异常标题：只是时间口径，或以逗号 / 顿号 / 冒号 / 分号收尾。"""
    text = str(title or "").strip()
    return not text or bool(_TITLE_TIME_ONLY.match(text)) or bool(re.search(r"[，,、；;：:]$", text))


def _repair_title_text(title: str, brief: str = "") -> str:
    """确定性清洗标题形状；剥完只剩时间口径时走 brief 语义兜底。"""
    text = _TITLE_TRAIL.sub("", str(title or "").strip()).strip()
    if not text or _TITLE_TIME_ONLY.match(text):
        text = _fallback_title(brief)
    return text or "今日要闻"


# 有硬性字数上限的字段：闸门改写不得超过（标题与契约检查一致，>24 字即违规）
_FIELD_MAX = {"title": 24}


def _gate_rewrite(client, text: str, problems: list[tuple[str, str]], facts: dict, field: str = "",
                  context: str = "") -> str | None:
    user = "已核实事实：\n" + "\n".join(f"- {line}" for line in facts.get("lines") or ["（无）"])
    user += "\n\n违规点：\n" + "\n".join(f"- [{check}] {detail}" for check, detail in problems)
    cap = _FIELD_MAX.get(field)
    if cap:
        user += f"\n\n这是事件标题：改写后仍是一句简短标题，不超过 {cap} 字，不要罗列具体价格和百分比。"
    if context:
        user += ("\n\n该事件的正文（参考原文）：\n" + context
                 + "\n改写后的标题必须忠于正文主旨、与正文意思一致；只修掉违规表述，"
                   "严禁把与本事件无关的「已核实事实」（今日量能、国家队、油价等）塞进标题去改变原事件。")
    user += "\n\n原文：\n" + text
    try:
        doc = client.chat_json(_GATE_SYS, user, "gate-fix")
        value = doc.get("text")
        return value if isinstance(value, str) else None
    except Exception:
        return None


def _story_is_past(story: dict, doc: dict) -> bool:
    """事件本身是旧闻：正文带明确过去时间标记，或最新报道早于当期交易日（北京时间）/ 距本版超 24 小时。"""
    if _PAST_MARK.search(str(story.get("brief") or "")):
        return True
    pub = _parse_dt(story.get("published_at"))
    if pub is None:
        return False
    data = doc.get("data") if isinstance(doc.get("data"), dict) else {}
    ashare = data.get("ashare") if isinstance(data.get("ashare"), dict) else {}
    trade_date = str(ashare.get("trade_date") or "")[:10]
    if trade_date and pub.astimezone(_BJ).date().isoformat() < trade_date:
        return True
    generated = _parse_dt(doc.get("generated"))
    return bool(generated and (generated - pub).total_seconds() > 24 * 3600)


def apply_fact_gate(doc: dict, client=None) -> dict:
    """对 doc 就地执行语义事实闸门，返回报告并写 stats.gate_violations/gate_fixed。"""
    report = {"found": 0, "fixed": 0, "rewrites": 0, "drops": 0, "residual": 0}
    if not isinstance(doc, dict):
        return report
    facts = fact_view(doc.get("data") if isinstance(doc.get("data"), dict) else {})

    # severity 合法性先走确定性修复；tier 完整性（契约检查 7）放在文字闸门之后（删句可能清空深度字段）
    stories = [s for s in doc.get("stories") or [] if isinstance(s, dict)]
    story_ids = {id(s) for s in stories}
    if stories and any("severity" in s for s in stories):
        before = [s.get("severity") for s in stories]
        apply_severity(stories)
        for story, old in zip(stories, before):
            if story.get("severity") != old:
                report["found"] += 1
                report["fixed"] += 1

    bad_links: set[int] = set()
    for obj, field in _text_targets(doc):
        text = obj.get(field)
        if not isinstance(text, str) or not text.strip():
            continue
        is_title = field == "title" and id(obj) in story_ids
        skip = SAME_DAY_CHECKS if is_title and _story_is_past(obj, doc) else frozenset()
        context = str(obj.get("brief") or "") if is_title else ""
        if is_title and _title_needs_repair(text):
            repaired = _repair_title_text(text, context)
            if repaired != text:
                text = repaired
                obj[field] = repaired
                report["found"] += 1
                report["fixed"] += 1
        text, n_pct = fix_index_percent(text)
        if field != "title":   # 标题有字数上限、本就不该罗列百分比，不补口径
            text, n_basis = annotate_index_basis(text, facts.get("indices"))
            n_pct += n_basis
        if n_pct:
            obj[field] = text
            report["found"] += n_pct
            report["fixed"] += n_pct
        problems = find_violations(text, facts, skip)
        if not problems:
            continue
        report["found"] += len(problems)
        fixed_text = _gate_rewrite(client, text, problems, facts, field, context) if client else None
        if fixed_text and field != "title":
            fixed_text = annotate_index_basis(fixed_text, facts.get("indices"))[0]
        cap = _FIELD_MAX.get(field)
        if cap and fixed_text is not None and len(fixed_text.strip()) > cap:
            fixed_text = None   # 超长的改写不算修好（曾把标题改成 49 字的行情罗列）
        if fixed_text is not None and is_title:
            fixed_text = _repair_title_text(fixed_text, context)
        if fixed_text is not None and fixed_text.strip() and not (is_title and _title_needs_repair(fixed_text)) and not find_violations(fixed_text, facts, skip):   # 空串不算修好
            obj[field] = fixed_text
            report["fixed"] += len(problems)
            report["rewrites"] += 1
            continue
        cleaned = _drop_violating_sentences(text, facts, skip)
        report["drops"] += 1
        report["fixed"] += len(problems)
        if cleaned:
            obj[field] = cleaned
        elif field in ("market_reaction", "watch_next", "why"):
            obj[field] = ""
        elif field == "brief":
            obj[field] = str(obj.get("title") or "").strip() or "见标题"
        elif field == "title":
            obj[field] = _fallback_title(str(obj.get("brief") or ""))
        elif field == "reason":
            obj[field] = ""
            bad_links.add(id(obj))
        else:
            obj[field] = ""
        if find_violations(obj.get(field) or "", facts, skip):
            report["residual"] += len(find_violations(obj[field], facts, skip))

    if bad_links:
        doc["links"] = [link for link in doc.get("links") or [] if id(link) not in bad_links]
        stats = doc.get("stats")
        if isinstance(stats, dict) and isinstance(stats.get("links"), int):
            stats["links"] = len(doc["links"])

    demoted = 0
    for story in stories:
        if story.get("tier") == "deep" and not story.get("market_reaction") and not story.get("watch_next"):
            story["tier"] = "brief"
            demoted += 1
    report["found"] += demoted
    report["fixed"] += demoted

    stats = doc.setdefault("stats", {})
    if isinstance(stats, dict):
        if demoted or "deep_stories" in stats:   # 统计值与实际 stories 严格一致
            stats["deep_stories"] = sum(1 for s in stories if s.get("tier") == "deep")
        stats["gate_violations"] = int(report["residual"])
        stats["gate_fixed"] = int(report["fixed"])
    if report["found"]:
        _log(f"  gate: 命中 {report['found']} 处（重写 {report['rewrites']}，删句 {report['drops']}，残留 {report['residual']}）")
    return report
