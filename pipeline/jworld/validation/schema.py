from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import config
from ..geo import Geo
from .normalizers import _is_int, _is_num, _title_needs_repair

ID_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-(am|pm|\d{2})$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
IMG_SRC_RE = re.compile(r"^data/img/([0-9a-f]{12})\.webp$")
IMG_SM_RE = re.compile(r"^data/img/([0-9a-f]{12})-320\.webp$")
_BJ = timezone(timedelta(hours=8)); _DEFAULT_GEO: Geo | None = None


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


def _default_geo() -> Geo:
    global _DEFAULT_GEO
    if _DEFAULT_GEO is None:
        _DEFAULT_GEO = Geo()
    return _DEFAULT_GEO


def _is_str(value) -> bool: return isinstance(value, str)


def _check_obj(obj: dict, where: str, err, *spec) -> None:
    for keys, ok, msg, *required in spec:
        for key in keys:
            if (required and required[0]) or key in obj:
                if not ok(obj.get(key)):
                    err(f"{where}.{key} {msg}")


def _check_list(value, where: str, err, item) -> list:
    if not isinstance(value, list):
        err(f"{where} 必须是数组")
        return []
    for index, row in enumerate(value):
        item(index, row)
    return value


_STORY_SPEC = (
    (("brief", "why", "place", "country"), _is_str, "必须是字符串", True),
    (("cat",), lambda v: isinstance(v, str) and v in config.CATS, f"不在 {config.CATS}", True),
    (("imp",), lambda v: _is_int(v) and 1 <= v <= 10, "必须是 1-10 的整数", True),
    (("thread",), lambda v: isinstance(v, (str, type(None))), "必须是主线 id 或 null", True),
    (("status",), lambda v: v is None or v in ("new", "developing", "ongoing"), "不在 new/developing/ongoing"),
    (("is_china",), lambda v: isinstance(v, bool), "必须是布尔值", True),
    (("pinned",), lambda v: v is None or isinstance(v, bool), "必须是布尔值"),
    (("sources_unique",), lambda v: v is None or (_is_int(v) and v >= 1), "必须是正整数"),
    (("tier",), lambda v: v is None or v in ("deep", "brief"), "必须是 deep 或 brief"),
    (("severity",), lambda v: v is None or v in ("urgent", "major", "normal"), "必须是 urgent/major/normal"),
    (("published_at", "first_published_at"), lambda v: v is None or _iso(v), "必须是 ISO 时间或 null"),
    (("market_reaction", "watch_next"), lambda v: v is None or isinstance(v, str), "必须是字符串"),
    (("n",), lambda v: _is_int(v) and v >= 1, "必须是正整数", True),
)
_SCORE_SPEC = (
    (("importance", "importance_china", "heat"), lambda v: v is None or (_is_num(v) and 0 <= v <= 100), "必须是 0-100 的数字"),
    (("china_investor",), lambda v: v is None or (_is_num(v) and 1 <= v <= 5), "必须是 1-5 的数字"),
    (("impact", "materiality", "durability", "market"),
     lambda v: v is None or (_is_num(v) and 1 <= v <= 5), "必须是 1-5 的数字"),
)
_SOURCE_SPEC = (
    (("name", "title", "url"), _is_str, "必须是字符串", True),
    (("zh",), lambda v: isinstance(v, bool), "必须是布尔值", True),
    (("published_at",), lambda v: v is None or _iso(v), "必须是 ISO 时间或 null"),
)


def _check_story(index: int, story, geo: Geo, story_ids: set[int], err, warn) -> None:
    where = f"stories[{index}]"
    if not isinstance(story, dict):
        return err(f"{where} 不是对象")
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
    _check_obj(story, where, err, *_STORY_SPEC)
    scores = story.get("scores")
    if scores is not None and not isinstance(scores, dict):
        err(f"{where}.scores 必须是对象")
    elif scores:
        _check_obj(scores, f"{where}.scores", err, *_SCORE_SPEC)
    iso3 = story.get("iso3")
    if not isinstance(iso3, str) or not geo.has(iso3):
        err(f"{where}.iso3={iso3!r} 不在 countries.json 里")
    else:
        region, expected = story.get("region"), geo.region_for(iso3)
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
    sources = story.get("sources")
    if not isinstance(sources, list) or not sources:
        err(f"{where}.sources 必须是非空数组")
    else:
        if len(sources) > 8:
            warn(f"{where}.sources 有 {len(sources)} 条，最多 8 条")
        for position, source in enumerate(sources):
            swhere = f"{where}.sources[{position}]"
            if not isinstance(source, dict):
                err(f"{swhere} 不是对象")
                continue
            _check_obj(source, swhere, err, *_SOURCE_SPEC)
            if source.get("url") and not str(source["url"]).startswith("http"):
                err(f"{swhere}.url 不是 http 链接")
    img = story.get("img")
    if "img" in story:
        if not isinstance(img, dict): err(f"{where}.img 必须是对象")
        else:
            _check_obj(img, f"{where}.img", err, ("src", str, True), ("sm", str, True), ("w", int, True), ("h", int, True), ("credit", str, True), ("alt", str, True))
            src, sm = img.get("src"), img.get("sm")
            src_m = IMG_SRC_RE.fullmatch(src) if isinstance(src, str) else None
            sm_m = IMG_SM_RE.fullmatch(sm) if isinstance(sm, str) else None
            if not src_m: err(f"{where}.img.src 必须是 data/img/<12位小写哈希>.webp")
            if not sm_m or (src_m and sm_m.group(1) != src_m.group(1)): err(f"{where}.img.sm 必须与 src 同哈希且以 -320.webp 结尾")
            if not _is_int(img.get("w")) or img.get("w") <= 0 or not _is_int(img.get("h")) or img.get("h") <= 0: err(f"{where}.img.w/h 必须是正整数")
            names = {source.get("name") for source in sources if isinstance(source, dict)} if isinstance(sources, list) else set()
            if img.get("credit") not in names: err(f"{where}.img.credit 必须是本条事件的一个来源名")
    if not _iso(story.get("first_seen")):
        err(f"{where}.first_seen 必须是 ISO 时间")


def _check_link(index: int, link, story_ids: set[int], seen_pairs: set[tuple[int, int]], err, warn) -> None:
    where = f"links[{index}]"
    if not isinstance(link, dict):
        return err(f"{where} 不是对象")
    a, b = link.get("a"), link.get("b")
    if not _is_int(a) or not _is_int(b):
        return err(f"{where}.a/b 必须是整数")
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


def _check_thread(index: int, thread, story_ids: set[int], thread_ids: set[str], err, warn) -> None:
    where = f"threads[{index}]"
    if not isinstance(thread, dict):
        return err(f"{where} 不是对象")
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
        return err(f"{where}.history 必须是数组")
    if len(history) > config.HISTORY_MAX:
        warn(f"{where}.history 超过 {config.HISTORY_MAX} 条")
    for position, item in enumerate(history):
        if not isinstance(item, dict) or not isinstance(item.get("edition"), str) \
                or not isinstance(item.get("note"), str):
            err(f"{where}.history[{position}] 必须是 {{edition,note}}")


def _rows(rows, where: str, err, *spec) -> None:
    for index, row in enumerate(rows or []):
        if not isinstance(row, dict):
            err(f"{where}[{index}] 不是对象")
            continue
        _check_obj(row, f"{where}[{index}]", err, *spec)


def _check_fed_rates(fed_rates, err) -> None:
    if not isinstance(fed_rates, dict):
        return err("data.fed_rates 必须是对象或 null")
    _check_obj(fed_rates, "data.fed_rates", err,
               (("current", "last_decision", "dot_plot"), lambda v: v is None or isinstance(v, dict), "必须是对象或 null"))
    meeting = fed_rates.get("next_meeting")
    if not isinstance(meeting, dict):
        err("data.fed_rates.next_meeting 必须是对象")
    else:
        _check_obj(meeting, "data.fed_rates.next_meeting", err,
                   (("id", "date", "release_at", "time_bj"), lambda v: isinstance(v, str) and bool(v),
                    "缺少非空字符串", True),
                   (("consensus",), lambda v: isinstance(v, dict), "必须是对象", True))
        outcomes = meeting.get("outcomes")
        if not isinstance(outcomes, list) or not outcomes:
            err("data.fed_rates.next_meeting.outcomes 必须是非空数组")
        _rows(outcomes, "data.fed_rates.next_meeting.outcomes", err,
              (("key",), lambda v: isinstance(v, str), "缺少 key", True),
              (("prob",), lambda v: _is_num(v) and 0 <= v <= 100, "必须是 0-100 的数字"),
              (("bp",), lambda v: v in (-50, -25, 0, 25, 50), "必须是 -50/-25/0/25/50"))
    meetings = fed_rates.get("meetings")
    if not isinstance(meetings, list):
        err("data.fed_rates.meetings 必须是数组")
    _rows(meetings, "data.fed_rates.meetings", err,
          (("id", "date"), bool, "缺少 id/date", True),
          (("consensus_prob",), lambda v: v is None or _is_num(v), "必须是数字或 null"))


def _check_data(data: dict, err) -> None:
    for key in ("quakes", "disasters", "chokepoints", "yields", "fx"):
        if key not in data:
            err(f"data.{key} 缺失（抓不到就是 null）")
    _rows(data.get("quakes"), "data.quakes", err,
          (("mag", "lat", "lng"), _is_num, "必须是数字", True))
    _rows(data.get("disasters"), "data.disasters", err,
          (("type",), bool, "缺少 type", True),
          (("level_zh",), lambda v: v is None or v in ("红色预警", "橙色预警", "绿色关注"), "不合法"))
    _rows(data.get("chokepoints"), "data.chokepoints", err,
          (("name", "name_zh"), bool, "缺少 name/name_zh", True),
          (("lag_days",), lambda v: v is None or (_is_int(v) and v >= 0), "必须是非负整数"))
    _check_obj(data, "data", err,
               (("yields", "fx", "markets", "ashare", "calendar", "us_macro", "fed_hawk_dove"),
                lambda v: v is None or isinstance(v, dict), "必须是对象或 null"),
               (("derived_facts",), lambda v: v is None or isinstance(v, dict), "必须是对象或 null"),
               (("sources_used",), lambda v: v is None or (isinstance(v, list) and all(map(_is_str, v))), "必须是字符串数组或 null"))
    if isinstance(data.get("ashare"), dict):
        _check_obj(data["ashare"], "data.ashare", err,
                   (("session",), lambda v: v in (None, "closed", "intraday", "prev_close"),
                    "不在 closed/intraday/prev_close"),
                   (("turnover_bn", "turnover_delta_bn"), lambda v: v is None or _is_num(v), "必须是数字或 null"),
                   (("indices", "leaders", "laggards", "policy_highlights"), lambda v: v is None or isinstance(v, list),
                    "必须是数组"),
                   (("breadth",), lambda v: v is None or isinstance(v, dict), "必须是对象或 null"))
    if isinstance(data.get("calendar"), dict):
        _check_obj(data["calendar"], "data.calendar", err,
                   (("economic", "fed_speakers", "earnings"), lambda v: v is None or isinstance(v, list), "必须是数组"))
    us_macro = data.get("us_macro")
    if isinstance(us_macro, dict) and (not isinstance(us_macro.get("items"), list) or any(
            not isinstance(r, dict) or not isinstance(r.get("id"), str) or not _is_num(r.get("value"))
            for r in us_macro["items"])):
        err("data.us_macro.items 必须是数组，且每项含 id 与数值 value")
    hawk_dove = data.get("fed_hawk_dove")
    if isinstance(hawk_dove, dict) and (not _is_num(hawk_dove.get("index")) or not isinstance(hawk_dove.get("history"), list)):
        err("data.fed_hawk_dove 必须含数值 index 与 history 数组")
    if data.get("fed_rates") is not None:
        _check_fed_rates(data["fed_rates"], err)
    markets = data.get("markets")
    if isinstance(markets, dict):
        _check_obj(markets, "data.markets", err,
                   (("commodities", "indices", "crypto", "world"), lambda v: v is None or isinstance(v, list), "必须是数组"))
        _rows(markets.get("world"), "data.markets.world", err,
              (("iso",), bool, "缺少 iso/change_pct", True),
              (("change_pct",), _is_num, "缺少 iso/change_pct", True))
        for index, item in enumerate(markets.get("world") or []):
            extra = item.get("extra") if isinstance(item, dict) else None
            if extra is not None and not isinstance(extra, list):
                err(f"data.markets.world[{index}].extra 必须是数组")
            _rows(extra, f"data.markets.world[{index}].extra", err,
                  (("name",), lambda v: isinstance(v, str), "缺少 name/price/change_pct", True),
                  (("price", "change_pct"), _is_num, "缺少 name/price/change_pct", True),
                  (("time",), lambda v: v is None or isinstance(v, str), "必须是字符串或 null"))
    fx = data.get("fx")
    if isinstance(fx, dict) and "usd" in fx:
        if not isinstance(fx["usd"], list):
            err("data.fx.usd 必须是数组")
        _rows(fx["usd"], "data.fx.usd", err,
              (("code",), bool, "缺少 code/rate", True),
              (("rate",), _is_num, "缺少 code/rate", True))


def validate_edition(doc, geo: Geo | None = None, warnings: list[str] | None = None) -> list[str]:
    errors: list[str] = []
    warns = warnings if warnings is not None else []
    geo = geo or _default_geo()

    def err(msg: str) -> None:
        errors.append(msg)

    def warn(msg: str) -> None:
        warns.append(msg)

    if not isinstance(doc, dict):
        return ["根节点不是对象"]
    if doc.get("version") != 1:
        err("version 必须是 1")
    edition, edition_type = doc.get("id"), doc.get("edition_type")
    if not isinstance(edition, str) or not ID_RE.match(edition):
        err("id 必须是 YYYY-MM-DD-HH / YYYY-MM-DD-am / YYYY-MM-DD-pm")
    elif edition.rsplit("-", 1)[-1].isdigit() and not 0 <= int(edition.rsplit("-", 1)[-1]) <= 23:
        err("id 的小时段必须在 00-23")
    elif edition_type is not None and config.edition_kind(edition) != edition_type:
        err("edition_type 与 id 后缀不一致")
    if edition_type is not None and edition_type not in ("am", "pm"):
        err("edition_type 必须是 am 或 pm")
    if not _iso(doc.get("generated")):
        err("generated 必须是 ISO 时间")
    stats = doc.get("stats")
    if not isinstance(stats, dict):
        err("stats 必须是对象")
    else:
        _check_obj(stats, "stats", err,
                   (("headlines", "feeds", "stories", "links"), _is_int, "必须是整数", True),
                   (("clusters", "jev_calls", "deep_stories", "gate_violations", "gate_fixed"),
                    lambda v: _is_int(v) and v >= 0, "必须是非负整数"))
    if not isinstance(doc.get("model"), str) or not doc["model"]:
        err("model 必须是非空字符串")
    headline = doc.get("headline")
    if not isinstance(headline, str) or not headline.strip():
        err("headline 必须是非空字符串")
    elif not 40 <= len(headline.strip()) <= 80:
        warn(f"headline 长度 {len(headline)}，约定 40-80 字")
    headline_china = doc.get("headline_china")
    if headline_china is not None and (not isinstance(headline_china, str) or not headline_china.strip()):
        err("headline_china 必须是非空字符串")
    elif isinstance(headline_china, str) and not 40 <= len(headline_china.strip()) <= 80:
        warn(f"headline_china 长度 {len(headline_china)}，约定 40-80 字")

    stories = doc.get("stories")
    if not isinstance(stories, list) or not stories:
        err("stories 必须是非空数组")
        stories = []
    if stories and not config.STORY_MIN <= len(stories) <= config.STORY_MAX:
        warn(f"stories 有 {len(stories)} 件，约定 {config.STORY_MIN}-{config.STORY_MAX} 件")
    story_ids: set[int] = set()
    for index, story in enumerate(stories):
        _check_story(index, story, geo, story_ids, err, warn)

    seen_pairs: set[tuple[int, int]] = set()
    links = _check_list(doc.get("links"), "links", err,
                        lambda i, row: _check_link(i, row, story_ids, seen_pairs, err, warn))
    if not 20 <= len(links) <= 35:
        warn(f"links 有 {len(links)} 条，约定 20-35 条")

    thread_ids: set[str] = set()
    threads = _check_list(doc.get("threads"), "threads", err,
                          lambda i, row: _check_thread(i, row, story_ids, thread_ids, err, warn))
    if not 3 <= len(threads) <= 6:
        warn(f"threads 有 {len(threads)} 条，约定 3-6 条")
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

    top = doc.get("top")
    if not isinstance(top, list) or len(top) != 5:
        err("top 必须是 5 个事件 id")
    else:
        if len(set(top)) != 5:
            err("top 里有重复 id")
        for sid in top:
            if not _is_int(sid) or sid not in story_ids:
                err(f"top 含不存在的事件 {sid!r}")
        by_id = {s.get("id"): s for s in stories if isinstance(s, dict)}
        ranks = [r for r in ((by_id[sid].get("scores") or {}).get("importance") for sid in top
                             if sid in by_id and not by_id[sid].get("pinned")) if _is_num(r)]
        if len(ranks) >= 2 and any(ranks[k] < ranks[k + 1] for k in range(len(ranks) - 1)):
            warn("top 未按 scores.importance 单调不增")
    for key in ("top_world", "top_china"):
        ids = doc.get(key)
        if ids is not None and (not isinstance(ids, list) or len(ids) > 10
                                or any(not _is_int(sid) or sid not in story_ids for sid in ids)
                                or len(set(ids)) != len(ids)):
            err(f"{key} 必须是最多 10 个不重复且存在的事件 id")
    tw = doc.get("top_world")
    if isinstance(top, list) and len(top) == 5 and isinstance(tw, list) and len(tw) >= 5 and tw[:5] != top:
        err("top_world 前 5 项必须等于 top")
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

    data = doc.get("data")
    if not isinstance(data, dict):
        err("data 必须是对象")
        data = {}
    _check_data(data, err)

    notes = doc.get("data_notes")
    if not isinstance(notes, dict):
        err("data_notes 必须是对象")
    else:
        for key, value in notes.items():
            if not isinstance(value, str):
                err(f"data_notes.{key} 必须是字符串")
    return errors


def validate_file(path: str | Path, geo: Geo | None = None) -> tuple[list[str], list[str]]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    warnings: list[str] = []
    errors = validate_edition(doc, geo=geo, warnings=warnings)
    return errors, warnings
