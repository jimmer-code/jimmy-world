"""按 docs/data-contract.md 校验一份版次 JSON，返回错误列表。

纯结构校验：只判断字段在不在、类型对不对、跨字段是否自洽，不看语义。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import config
from ..geo import Geo
# 类型判断定义在最底层 normalizers（它也要用），这里再导出，保持 schema 作为字段校验入口
from .normalizers import _is_int, _is_num, _title_needs_repair

ID_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-(am|pm|\d{2})$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")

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
        for key in ("published_at", "first_published_at"):
            if story.get(key) is not None and not _iso(story.get(key)):
                err(f"{where}.{key} 必须是 ISO 时间或 null")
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
                if source.get("published_at") is not None and not _iso(source.get("published_at")):
                    err(f"{where}.sources[{position}].published_at 必须是 ISO 时间或 null")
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
    for key in ("yields", "fx", "markets", "ashare", "calendar", "us_macro"):
        if data.get(key) is not None and not isinstance(data[key], dict):
            err(f"data.{key} 必须是对象或 null")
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
    us_macro = data.get("us_macro")
    if isinstance(us_macro, dict) and (not isinstance(us_macro.get("items"), list) or any(not isinstance(r, dict) or not isinstance(r.get("id"), str) or not _is_num(r.get("value")) for r in us_macro["items"])):
        err("data.us_macro.items 必须是数组，且每项含 id 与数值 value")
    fed_rates = data.get("fed_rates")
    if fed_rates is not None:
        if not isinstance(fed_rates, dict): err("data.fed_rates 必须是对象或 null")
        else:
            if fed_rates.get("current") is not None and not isinstance(fed_rates["current"], dict): err("data.fed_rates.current 必须是对象或 null")
            next_meeting = fed_rates.get("next_meeting")
            if not isinstance(next_meeting, dict): err("data.fed_rates.next_meeting 必须是对象")
            else:
                missing = [key for key in ("id", "date", "release_at", "time_bj") if not isinstance(next_meeting.get(key), str) or not next_meeting[key]]
                if missing: err("data.fed_rates.next_meeting 缺少非空字符串字段：" + ",".join(missing))
                outcomes = next_meeting.get("outcomes")
                if not isinstance(outcomes, list) or not outcomes: err("data.fed_rates.next_meeting.outcomes 必须是非空数组")
                else:
                    for index, row in enumerate(outcomes):
                        where = f"data.fed_rates.next_meeting.outcomes[{index}]"
                        if not isinstance(row, dict) or not isinstance(row.get("key"), str): err(f"{where} 缺少 key")
                        elif not _is_num(row.get("prob")) or not 0 <= row["prob"] <= 100: err(f"{where}.prob 必须是 0-100 的数字")
                        elif row.get("bp") not in (-50, -25, 0, 25, 50): err(f"{where}.bp 必须是 -50/-25/0/25/50")
                if not isinstance(next_meeting.get("consensus"), dict): err("data.fed_rates.next_meeting.consensus 必须是对象")
            meetings = fed_rates.get("meetings")
            if not isinstance(meetings, list): err("data.fed_rates.meetings 必须是数组")
            else:
                for index, row in enumerate(meetings):
                    if not isinstance(row, dict) or not row.get("id") or not row.get("date"): err(f"data.fed_rates.meetings[{index}] 缺少 id/date")
                    elif row.get("consensus_prob") is not None and not _is_num(row["consensus_prob"]): err(f"data.fed_rates.meetings[{index}].consensus_prob 必须是数字或 null")
            if any(fed_rates.get(k) is not None and not isinstance(fed_rates[k], dict) for k in ("last_decision", "dot_plot")): err("data.fed_rates.last_decision/dot_plot 必须是对象或 null")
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
