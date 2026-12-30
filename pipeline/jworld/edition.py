"""组装版次 JSON、跨版次延续、原子写文件、保留策略。"""

from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Sequence

from . import config
from .kit import jaccard, log, parse_dt, read_json, write_json_atomic
from .layers.basis import basis_tag, index_rows_at
from .syndication import write_syndication
from .validation import annotate_index_basis, find_violations, index_view
from .validation.normalizers import drop_conflicting_clauses, strip_report_clock
LATEST = "latest.json"
INDEX = "index.json"
EDITIONS = "editions"
PIPELINE_DIR = Path(__file__).resolve().parents[1]

_SLOT_ALIAS = {"am": 7, "pm": 17}  # 旧版次后缀折算小时档：am≈早7点，pm≈傍晚17点
_parse_dt = parse_dt


def _clean_git_sha(value) -> str | None:
    text = str(value or "").strip().lower()
    return text if re.fullmatch(r"[0-9a-f]{7,40}", text) else None


def _git_sha() -> str | None:
    """本版代码短 SHA：环境变量优先，其次部署标记，最后本地 git；都拿不到就省略。"""
    sha = _clean_git_sha(os.environ.get("JW_GIT_SHA"))
    if sha:
        return sha
    try:
        sha = _clean_git_sha((PIPELINE_DIR / ".git_sha").read_text(encoding="utf-8"))
    except OSError:
        sha = None
    if sha:
        return sha
    try:
        proc = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=PIPELINE_DIR, capture_output=True, text=True, timeout=2, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return _clean_git_sha(proc.stdout) if proc.returncode == 0 else None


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


def atomic_write_json(path: str | Path, data) -> None:
    """同目录临时文件 + os.replace，写一半不会留下坏文件。"""
    write_json_atomic(path, data)


def load_edition(out_dir: str | Path, edition_id: str) -> dict | None:
    """读 editions/<id>.json；不存在或坏了返回 None。"""
    doc = read_json(Path(out_dir) / EDITIONS / f"{edition_id}.json")
    return doc if isinstance(doc, dict) else None


def load_previous(out_dir: str | Path) -> dict | None:
    path = Path(out_dir) / LATEST
    if not path.exists():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) and doc.get("stories") else None
    except (OSError, ValueError) as exc:
        log(f"  edition: 读上一版失败（{exc}），当作没有上一版")
        return None


def apply_first_seen(
    stories: Sequence[dict], prev: dict | None, prev_map: dict[int, int], generated: str
) -> None:
    """同一件事沿用上一版的 first_seen 与 event_key；新事件用本版生成时间。

    event_key 是跨版次稳定的事件标识（RSS guid 用它，同一件事 4 档版次只推一次）：
    新事件 = 本版生成时间#重排前序号（版内唯一即可）；上一版没有 event_key 的旧事件沿用旧 guid「版次:序号」。
    上一版的 first_seen 若晚于本版 generated（时钟回拨/乱序跑批），钳到 generated，保证 first_seen <= generated。
    """
    prev_stories = {s.get("id"): s for s in (prev or {}).get("stories", [])}
    gen_dt = _parse_dt(generated)
    for story in stories:
        previous = prev_stories.get(prev_map.get(story["id"]))
        if previous:
            seen = previous.get("first_seen") or (prev or {}).get("generated") or generated
            seen_dt = _parse_dt(seen)
            if gen_dt is not None and seen_dt is not None and seen_dt > gen_dt:
                seen = generated
            story["first_seen"] = seen
            story["event_key"] = previous.get("event_key") or f"{(prev or {}).get('id')}:{previous.get('id')}"
        else:
            story["first_seen"] = generated
            story["event_key"] = f"{generated}#{story['id']}"


def bigram_jaccard(a: str, b: str) -> float:
    """字符二元组 Jaccard（往期回顾去重闸）。"""
    return jaccard(a, b)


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
    prev_gen, cur_gen = _parse_dt((prev or {}).get("generated")), _parse_dt(generated)
    too_soon = prev_gen is not None and cur_gen is not None and abs((cur_gen - prev_gen).total_seconds()) < 2 * 3600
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


def apply_story_status(stories: Sequence[dict], prev: dict | None, prev_map: dict[int, int], jev=None) -> None:
    """标注事件相对上一版是新出现、持续中还是有实质进展。"""
    previous = {s.get("id"): s for s in (prev or {}).get("stories", [])}
    prev_generated = _parse_dt((prev or {}).get("generated"))
    jobs, matched = [], []
    for story in stories:
        sid = story.get("id")
        old = previous.get(prev_map.get(sid))
        if not old:
            story["status"] = "new"
            continue
        published = _parse_dt(story.get("published_at"))
        if published is not None and prev_generated is not None:
            story["status"] = "developing" if published > prev_generated else "ongoing"
        else:
            left = set(str(story.get("title") or "") + str(story.get("brief") or ""))
            right = set(str(old.get("title") or "") + str(old.get("brief") or ""))
            sim = len(left & right) / max(len(left | right), 1)
            story["status"] = "developing" if sim < 0.72 or int(story.get("n") or 0) >= int(old.get("n") or 0) + 2 else "ongoing"
        if sid is not None:
            jobs.append((sid, f"{old.get('title', '')}\n{old.get('brief', '')}"[:500], f"{story.get('title', '')}\n{story.get('brief', '')}"[:500]))
            matched.append(story)
    if not (jobs and jev is not None and hasattr(jev, "adjudicate_deltas") and jev.available()):
        return
    try:
        res = jev.adjudicate_deltas(jobs)
    except Exception as exc:
        log(f"  edition: Jev 跨版进展裁决失败（{type(exc).__name__}: {exc}），保留确定性状态")
        return
    if not isinstance(res, dict):
        return
    changed = 0
    for story in matched:
        row = res.get(story.get("id"))
        p_dev = _numeric(row.get("p_dev")) if isinstance(row, dict) else None
        target = "developing" if p_dev is not None and p_dev >= 0.65 else "ongoing" if p_dev is not None and p_dev <= 0.35 else None
        if target and target != story.get("status"):
            story["status"], changed = target, changed + 1
    if changed:
        log(f"  edition: Jev 跨版进展裁决 {len(jobs)} 件，改判 {changed} 件")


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
    previous = {row.get("id"): row for row in prev.get("stories") or [] if isinstance(row, dict)}
    old_stats = prev.get("stats") if isinstance(prev.get("stats"), dict) else {}
    old_ok, cur_ok = _feed_names(old_stats.get("ok_feeds")), _feed_names(ok_feeds)
    old_feed_count, cur_feed_count = _numeric(old_stats.get("feeds")), float(len(cur_ok)) if ok_feeds is not None else None

    for story in stories:
        scores = story.get("scores") if isinstance(story, dict) else None
        if not isinstance(scores, dict):
            continue
        old = previous.get(prev_map.get(story.get("id")))
        if not old:
            scores["heat_trend"], scores["heat_delta_pct"] = "new", None
            continue
        old_heat = _numeric((old.get("scores") if isinstance(old.get("scores"), dict) else {}).get("heat"))
        cur_heat = _numeric(scores.get("heat"))
        comparable = old_heat is not None and old_heat > 0 and cur_heat is not None
        if comparable and "ok_feeds" in old_stats:
            comparable = bool(old_ok and cur_ok) and len(old_ok & cur_ok) / max(len(old_ok | cur_ok), 1) >= 0.5
        elif comparable:
            comparable = bool(old_feed_count and cur_feed_count and abs(cur_feed_count - old_feed_count) / old_feed_count <= 0.4)
        if not comparable:
            scores["heat_trend"], scores["heat_delta_pct"] = "unknown", None
            continue
        delta_pct = round((cur_heat - old_heat) / old_heat * 100, 1)
        scores["heat_delta_pct"] = delta_pct
        scores["heat_trend"] = "up" if delta_pct > 15.0 else "down" if delta_pct < -15.0 else "flat"


def build_edition(
    *, edition: str, generated: str, headline: str, top: Sequence[int], stories: Sequence[dict],
    links: Sequence[dict], threads: Sequence[dict], data: dict, data_notes: dict, stats: dict,
    model: str, version: int = 1, edition_type: str | None = None, hot: Sequence[int] | None = None,
    top_world: Sequence[int] | None = None, top_china: Sequence[int] | None = None,
    headline_china: str | None = None,
) -> dict:
    edition_stats = dict(stats)
    git_sha = _git_sha()
    if git_sha:
        edition_stats["git_sha"] = git_sha
    doc = {
        "version": version, "id": edition, "edition_type": edition_type or config.edition_kind(edition),
        "generated": generated, "stats": edition_stats, "model": model, "headline": headline,
        "top": list(top), "stories": [dict(story) for story in stories], "links": [dict(link) for link in links],
        "threads": [
            {
                "id": t["id"], "name": t["name"], "note": t["note"], "story_ids": list(t["story_ids"]),
                "history": list(t.get("history", [])),
                **({"report": t["report"]} if t.get("report") else {}),
            }
            for t in threads
        ],
        "data": data, "data_notes": data_notes,
    }
    if hot is not None:
        doc["hot"] = list(hot)
    if top_world is not None: doc["top_world"] = list(top_world)
    if top_china is not None: doc["top_china"] = list(top_china)
    if headline_china: doc["headline_china"] = headline_china
    return doc


def update_index(out_dir: str | Path, edition: dict, max_items: int = config.INDEX_MAX) -> list[dict]:
    path = Path(out_dir) / INDEX
    entries: list[dict] = []
    if path.exists():
        loaded = read_json(path)
        if isinstance(loaded, list):
            entries = [row for row in loaded if isinstance(row, dict) and row.get("id")]
    entry = {
        "id": edition["id"], "generated": edition["generated"], "headline": edition.get("headline") or "",
        "stories": edition["stories"] if isinstance(edition.get("stories"), int) else len(edition.get("stories") or []),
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
        doc = read_json(path)
        if not isinstance(doc, dict) or not doc.get("id"):
            continue
        stories = doc.get("stories")
        entries.append({"id": doc["id"], "generated": doc.get("generated", ""), "headline": doc.get("headline", ""),
                        "stories": len(stories) if isinstance(stories, list) else stories or 0})
    entries.sort(key=lambda row: _edition_sort_key(row["id"]), reverse=True)
    entries = entries[:max_items]
    atomic_write_json(Path(out_dir) / INDEX, entries)
    return entries


def _refresh_index(out_dir: Path, edition: dict) -> None:
    """index.json 可读就增量更新，并用 editions/ 目录文件名集合 O(N) 剔除已删除的过期条目。"""
    existing = read_json(out_dir / INDEX)
    if isinstance(existing, list) and all(isinstance(row, dict) and row.get("id") for row in existing):
        ed_dir = out_dir / EDITIONS
        live_ids = {p.stem for p in ed_dir.glob("*.json")} if ed_dir.is_dir() else set()
        entries = [row for row in existing if row.get("id") in live_ids and row.get("id") != edition["id"]]
        entries.insert(0, {"id": edition["id"], "generated": edition["generated"], "headline": edition.get("headline") or "",
                           "stories": edition["stories"] if isinstance(edition.get("stories"), int) else len(edition.get("stories") or [])})
        entries.sort(key=lambda row: _edition_sort_key(row.get("id")), reverse=True)
        atomic_write_json(out_dir / INDEX, entries[:config.INDEX_MAX])
    else:
        rebuild_index(out_dir)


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
    更早没有 event_key 的旧版次 guid 口径不同，不混进来。

    先用文件名日期（版次 id 的北京日期）粗筛，只解析窗口内那十几个文件，不再遍历全部归档。
    """
    now, out = _parse_dt(edition.get("generated")), []
    directory = Path(out_dir) / EDITIONS
    if not now or not directory.is_dir():
        return []
    # 版次 id 的日期是生成时刻的北京日期：窗口两端各留一天余量，覆盖时区跨界
    start = (now - timedelta(hours=hours)).astimezone(config.BEIJING).date() - timedelta(days=1)
    end = now.astimezone(config.BEIJING).date() + timedelta(days=1)
    for path in directory.glob("*.json"):
        if path.stem == edition.get("id"):
            continue
        try:
            stamp = date.fromisoformat(path.stem[:10])
        except ValueError:
            stamp = None
        if stamp is not None and not (start <= stamp <= end):
            continue
        doc = read_json(path)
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
    _refresh_index(out_dir, edition)
    syndication = write_syndication(out_dir, edition, recent_editions(out_dir, edition))
    return {"edition": str(edition_path), "latest": str(out_dir / LATEST), **syndication}
