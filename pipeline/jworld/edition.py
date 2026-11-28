"""组装版次 JSON、跨版次延续、原子写文件、保留策略。"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Sequence

from . import config
from .layers.basis import basis_tag, index_rows_at
from .syndication import write_syndication
from .validation import annotate_index_basis, find_violations, index_view
from .validation.normalizers import drop_conflicting_clauses, strip_report_clock

LATEST = "latest.json"
INDEX = "index.json"
EDITIONS = "editions"

_SLOT_ALIAS = {"am": 7, "pm": 17}  # 旧版次后缀折算小时档：am≈早7点，pm≈傍晚17点


def _edition_sort_key(edition_id: str) -> tuple[str, int]:
    """（日期, 档位小时）倒序键：新旧版次混排，旧 am=7、pm=17，无法解析的排最后。"""
    date_part, _, suffix = str(edition_id or "").rpartition("-")
    slot = _SLOT_ALIAS.get(suffix)
    if slot is None:
        try:
            slot = int(suffix)
        except ValueError:
            slot = -1
    return (date_part, slot)


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def atomic_write_json(path: str | Path, data) -> None:
    """同目录临时文件 + os.replace，写一半不会留下坏文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
            handle.write("\n")
        os.chmod(tmp, 0o644)  # mkstemp 默认 0600，网页服务器读不了
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load_edition(out_dir: str | Path, edition_id: str) -> dict | None:
    """读 editions/<id>.json；不存在或坏了返回 None。"""
    path = Path(out_dir) / EDITIONS / f"{edition_id}.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def load_previous(out_dir: str | Path) -> dict | None:
    path = Path(out_dir) / LATEST
    if not path.exists():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) and doc.get("stories") else None
    except (OSError, ValueError) as exc:
        _log(f"  edition: 读上一版失败（{exc}），当作没有上一版")
        return None


def apply_first_seen(
    stories: Sequence[dict], prev: dict | None, prev_map: dict[int, int], generated: str
) -> None:
    """同一件事沿用上一版的 first_seen 与 event_key；新事件用本版生成时间。

    event_key 是跨版次稳定的事件标识（RSS guid 用它，同一件事 7 档版次只推一次）：
    新事件 = 本版生成时间#重排前序号（版内唯一即可）；上一版没有 event_key 的旧事件沿用旧 guid「版次:序号」。
    """
    prev_stories = {s.get("id"): s for s in (prev or {}).get("stories", [])}
    for story in stories:
        previous = prev_stories.get(prev_map.get(story["id"]))
        if previous:
            story["first_seen"] = (
                previous.get("first_seen") or (prev or {}).get("generated") or generated
            )
            story["event_key"] = previous.get("event_key") or f"{(prev or {}).get('id')}:{previous.get('id')}"
        else:
            story["first_seen"] = generated
            story["event_key"] = f"{generated}#{story['id']}"


def _parse_dt(value) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _bigrams(text: str) -> set[str]:
    text = re.sub(r"\s+", "", str(text or ""))
    return {text[i : i + 2] for i in range(len(text) - 1)} or ({text} if text else set())


def bigram_jaccard(a: str, b: str) -> float:
    """字符二元组 Jaccard（往期回顾去重闸）。"""
    left, right = _bigrams(a), _bigrams(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _edition_index_facts(doc: dict | None) -> list[dict]:
    """某一版的股指口径（往期回顾标注用）：新版次 derived_facts 自带 basis；旧版次按生成时刻推算。"""
    data = (doc or {}).get("data") or {}
    rows = ((data.get("derived_facts") or {}).get("index_facts") or []) if isinstance(data, dict) else []
    if rows and all(isinstance(r, dict) and r.get("basis") for r in rows):
        return rows
    markets = data.get("markets") if isinstance(data, dict) else None
    return [{"id": r["id"], "name": r.get("name"), "change_pct": r.get("change_pct"), "basis": basis_tag(r)}
            for r in index_rows_at(markets, _parse_dt((doc or {}).get("generated")))]


_HIST_DROP_CHECKS = {"index_basis", "cap_basis", "streak_basis"}
_STREAK_DIR = r"(?:[一二三四五六七八九十\d]+连(?P<dir1>跌|涨)|连(?P<dir2>跌|涨)[一二三四五六七八九十\d]+)"
_HIST_END_STREAK = re.compile(r"(?:终结|结束|止住)[^。；;]{0,12}?" + _STREAK_DIR)
_HIST_REPLAY_STREAK = re.compile(r"(?:重演|再现)[^。；;]{0,12}?" + _STREAK_DIR)


def _hist_streak_dir(match) -> str | None:
    return (match.groupdict().get("dir1") or match.groupdict().get("dir2")) if match else None


def annotate_history_note(note: str, doc: dict | None) -> str:
    """往期回顾里的股指涨跌补上那一版的北京时间口径（「纳指涨6.51%」→「纳指（北京时间11月24日05:00收盘）涨6.51%」）；
    仍过不了口径检查（市值单日增减、连跌入熊没交代盘中/收盘）的旧 note 返回空串，整条不进往期回顾。"""
    if not note:
        return note
    note = strip_report_clock(note)[0]   # 旧版 note 里照抄的报道钟点一并去掉（见 normalizers）
    if not doc:
        return note
    end = _HIST_END_STREAK.search(note)
    replay = _HIST_REPLAY_STREAK.search(note)
    if end and replay and _hist_streak_dir(end) == _hist_streak_dir(replay):
        return ""   # 同一条同时说终结又重演同方向连跌/连涨，时间线自相矛盾（跨句号也拦）
    facts = _edition_index_facts(doc)
    note = annotate_index_basis(note, facts)[0]
    if any(check in _HIST_DROP_CHECKS for check, _ in find_violations(note, {"indices": index_view(facts)})):
        return ""
    return note


def apply_thread_history(
    threads: Sequence[dict], prev: dict | None, edition: str, generated: str | None = None,
    load_edition=None,
) -> None:
    """上一版同 id 主线的 note 接到 history 前面，最多 6 条，新的在前。

    去重闸（契约「往期回顾去重」）：两版 generated 相隔 <2h 不写；
    上一版 note 与本期 note 的字符二元组 Jaccard ≥0.6 不写；同一 edition 不重复。
    """
    prev_threads = {t.get("id"): t for t in (prev or {}).get("threads", [])}
    prev_gen = _parse_dt((prev or {}).get("generated"))
    cur_gen = _parse_dt(generated)
    too_soon = (
        prev_gen is not None
        and cur_gen is not None
        and abs((cur_gen - prev_gen).total_seconds()) < 2 * 3600
    )
    docs: dict = {}
    for thread in threads:
        previous = prev_threads.get(thread["id"])
        history: list[dict] = []
        if previous and (prev or {}).get("id"):
            if prev["id"] == edition:
                source = previous.get("history", [])
            else:
                prev_note = previous.get("note")
                if too_soon or bigram_jaccard(prev_note, thread.get("note")) >= 0.6:
                    source = []
                else:
                    source = [{"edition": prev["id"], "note": prev_note}] if prev_note else []
                source += previous.get("history", [])
            for item in source:
                if isinstance(item, dict) and item.get("edition") and item.get("edition") != edition and item.get("note"):
                    ed_id = item["edition"]
                    if ed_id not in docs:
                        docs[ed_id] = prev if ed_id == prev.get("id") else (load_edition(ed_id) if load_edition else None)
                    note = drop_conflicting_clauses(annotate_history_note(item["note"], docs[ed_id]), thread.get("note"))
                    if note:
                        history.append({"edition": ed_id, "note": note})
        thread["history"] = history[: config.HISTORY_MAX]


def apply_story_status(stories: Sequence[dict], prev: dict | None, prev_map: dict[int, int]) -> None:
    """标注事件相对上一版是新出现、持续中还是有实质进展。"""
    previous = {s.get("id"): s for s in (prev or {}).get("stories", [])}
    prev_generated = _parse_dt((prev or {}).get("generated"))
    for story in stories:
        old = previous.get(prev_map.get(story.get("id")))
        if not old:
            story["status"] = "new"
            continue
        published = _parse_dt(story.get("published_at"))
        if published is not None and prev_generated is not None:
            story["status"] = "developing" if published > prev_generated else "ongoing"
            continue
        title = str(story.get("title") or "")
        brief = str(story.get("brief") or "")
        old_text = str(old.get("title") or "") + str(old.get("brief") or "")
        left = set(title + brief)
        right = set(old_text)
        similarity = len(left & right) / max(len(left | right), 1)
        old_n = int(old.get("n") or 0)
        story["status"] = "developing" if similarity < 0.72 or int(story.get("n") or 0) >= old_n + 2 else "ongoing"


def _numeric(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _feed_names(value) -> set[str]:
    if not isinstance(value, (list, tuple, set)):
        return set()
    return {str(item).strip() for item in value if str(item).strip()}


def apply_heat_trend(
    stories: Sequence[dict], prev: dict | None, prev_map: dict[int, int], ok_feeds=None
) -> None:
    """给跨版次延续的事件标注可比口径热度趋势；信源口径不可比时诚实标 unknown。"""
    prev = prev if isinstance(prev, dict) else {}
    previous = {
        row.get("id"): row for row in prev.get("stories") or [] if isinstance(row, dict)
    }
    old_stats = prev.get("stats") if isinstance(prev.get("stats"), dict) else {}
    old_has_ok_feeds = "ok_feeds" in old_stats
    old_ok = _feed_names(old_stats.get("ok_feeds"))
    cur_ok = _feed_names(ok_feeds)
    old_feed_count = _numeric(old_stats.get("feeds"))
    cur_feed_count = float(len(cur_ok)) if ok_feeds is not None else None

    for story in stories:
        scores = story.get("scores") if isinstance(story, dict) else None
        if not isinstance(scores, dict):
            continue
        old = previous.get(prev_map.get(story.get("id")))
        if not old:
            scores["heat_trend"] = "new"
            scores["heat_delta_pct"] = None
            continue

        old_scores = old.get("scores") if isinstance(old.get("scores"), dict) else {}
        old_heat = _numeric(old_scores.get("heat"))
        cur_heat = _numeric(scores.get("heat"))
        comparable = old_heat is not None and old_heat > 0 and cur_heat is not None
        if comparable:
            if old_has_ok_feeds:
                comparable = bool(old_ok and cur_ok)
                if comparable:
                    overlap_ratio = len(old_ok & cur_ok) / max(len(old_ok | cur_ok), 1)
                    comparable = overlap_ratio >= 0.5
            else:
                comparable = (
                    old_feed_count is not None
                    and cur_feed_count is not None
                    and old_feed_count > 0
                    and abs(cur_feed_count - old_feed_count) / old_feed_count <= 0.4
                )

        if not comparable:
            scores["heat_trend"] = "unknown"
            scores["heat_delta_pct"] = None
            continue
        delta_pct = round((cur_heat - old_heat) / old_heat * 100, 1)
        scores["heat_delta_pct"] = delta_pct
        scores["heat_trend"] = "up" if delta_pct > 15.0 else "down" if delta_pct < -15.0 else "flat"


def build_edition(
    *,
    edition: str,
    generated: str,
    headline: str,
    top: Sequence[int],
    stories: Sequence[dict],
    links: Sequence[dict],
    threads: Sequence[dict],
    data: dict,
    data_notes: dict,
    stats: dict,
    model: str,
    version: int = 1,
    edition_type: str | None = None,
    hot: Sequence[int] | None = None,
) -> dict:
    clean_threads = [
        {
            "id": thread["id"],
            "name": thread["name"],
            "note": thread["note"],
            "story_ids": list(thread["story_ids"]),
            "history": list(thread.get("history", [])),
        }
        for thread in threads
    ]
    doc = {
        "version": version,
        "id": edition,
        "edition_type": edition_type or config.edition_kind(edition),
        "generated": generated,
        "stats": stats,
        "model": model,
        "headline": headline,
        "top": list(top),
        "stories": [dict(story) for story in stories],
        "links": [dict(link) for link in links],
        "threads": clean_threads,
        "data": data,
        "data_notes": data_notes,
    }
    if hot is not None:
        doc["hot"] = list(hot)
    return doc


def update_index(out_dir: str | Path, edition: dict, max_items: int = config.INDEX_MAX) -> list[dict]:
    path = Path(out_dir) / INDEX
    entries: list[dict] = []
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                entries = [row for row in loaded if isinstance(row, dict) and row.get("id")]
        except (OSError, ValueError):
            entries = []
    entry = {
        "id": edition["id"],
        "generated": edition["generated"],
        "headline": edition.get("headline") or "",
        "stories": edition["stories"] if isinstance(edition.get("stories"), int)
        else len(edition.get("stories") or []),
    }
    entries = [row for row in entries if row.get("id") != edition["id"]]
    entries.insert(0, entry)
    entries.sort(key=lambda row: _edition_sort_key(row.get("id")), reverse=True)
    entries = entries[:max_items]
    atomic_write_json(path, entries)
    return entries


def rebuild_index(out_dir: str | Path, max_items: int = config.INDEX_MAX) -> list[dict]:
    """扫描 editions 全量重建索引，避免旧 index 损坏时丢历史。"""
    directory = Path(out_dir) / EDITIONS
    entries = []
    for path in directory.glob("*.json") if directory.is_dir() else []:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict) or not doc.get("id"):
            continue
        entries.append({"id": doc["id"], "generated": doc.get("generated", ""), "headline": doc.get("headline", ""), "stories": len(doc.get("stories", [])) if isinstance(doc.get("stories"), list) else doc.get("stories", 0)})
    entries.sort(key=lambda row: _edition_sort_key(row["id"]), reverse=True)
    entries = entries[:max_items]
    atomic_write_json(Path(out_dir) / INDEX, entries)
    return entries


def prune_editions(
    out_dir: str | Path, days: int = config.RETENTION_DAYS, today: date | None = None
) -> list[str]:
    """删掉 editions/ 里 30 天前的文件（按版次日期；文件名解析不了就看修改时间）。"""
    directory = Path(out_dir) / EDITIONS
    if not directory.is_dir():
        return []
    today = today or datetime.now(config.BEIJING).date()
    cutoff = today - timedelta(days=days)
    removed = []
    for path in directory.glob("*.json"):
        try:
            stamp = datetime.strptime(path.stem[:10], "%Y-%m-%d").date()
        except ValueError:
            stamp = datetime.fromtimestamp(path.stat().st_mtime, config.BEIJING).date()
        if stamp < cutoff:
            path.unlink(missing_ok=True)
            removed.append(path.name)
    return removed


def recent_editions(out_dir: str | Path, edition: dict, hours: int = 24) -> list[dict]:
    """本版之前 hours 小时内、已带 event_key 的往期版次（新的在前），供 RSS 合并近一天的事件；
    更早没有 event_key 的旧版次 guid 口径不同，不混进来。"""
    now, out = _parse_dt(edition.get("generated")), []
    for path in (Path(out_dir) / EDITIONS).glob("*.json") if now else ():
        try:
            doc = json.loads(path.read_text(encoding="utf-8")) if path.stem != edition.get("id") else None
        except (OSError, ValueError):
            doc = None
        when = _parse_dt(doc.get("generated")) if isinstance(doc, dict) else None
        if when and timedelta(0) < now - when <= timedelta(hours=hours) and any(
                isinstance(s, dict) and s.get("event_key") for s in doc.get("stories") or []):
            out.append((when, doc))
    return [doc for _, doc in sorted(out, key=lambda row: row[0], reverse=True)]


def save(out_dir: str | Path, edition: dict) -> dict:
    """写 editions/<id>.json、latest.json、index.json、feed.xml、llms.txt。返回路径。"""
    out_dir = Path(out_dir)
    edition_path = out_dir / EDITIONS / f"{edition['id']}.json"
    atomic_write_json(edition_path, edition)
    atomic_write_json(out_dir / LATEST, edition)
    rebuild_index(out_dir)
    syndication = write_syndication(out_dir, edition, recent_editions(out_dir, edition))
    return {"edition": str(edition_path), "latest": str(out_dir / LATEST), **syndication}
