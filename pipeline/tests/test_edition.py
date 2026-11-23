from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from jworld import edition as ed


def test_atomic_write(tmp_path: Path):
    path = tmp_path / "x.json"
    ed.atomic_write_json(path, {"a": 1})
    assert json.loads(path.read_text()) == {"a": 1}
    ed.atomic_write_json(path, {"a": 2})
    assert json.loads(path.read_text()) == {"a": 2}
    assert not list(tmp_path.glob("*.tmp"))


def test_prune_editions(tmp_path: Path):
    directory = tmp_path / "editions"
    directory.mkdir()
    old = directory / "2026-01-01-am.json"
    fresh = directory / "2026-11-24-am.json"
    old.write_text("{}")
    fresh.write_text("{}")
    removed = ed.prune_editions(tmp_path, days=30, today=date(2026, 11, 24))
    assert removed == ["2026-01-01-am.json"]
    assert fresh.exists() and not old.exists()


def test_index_trimmed_to_30(tmp_path: Path):
    existing = [
        {"id": f"2026-01-{i:02d}-am", "generated": "x", "headline": "h", "stories": 1}
        for i in range(1, 31)
    ] + [{"id": "2025-12-31-pm"}]
    (tmp_path / "index.json").write_text(json.dumps(existing, ensure_ascii=False))
    entries = ed.update_index(tmp_path, {"id": "2026-11-24-am", "generated": "g", "headline": "新", "stories": 48})
    assert len(entries) == 30
    assert entries[0]["id"] == "2026-11-24-am"
    assert len({e["id"] for e in entries}) == 30


def test_index_replaces_same_id(tmp_path: Path):
    (tmp_path / "index.json").write_text(json.dumps([{"id": "2026-11-24-am", "stories": 1}]))
    entries = ed.update_index(tmp_path, {"id": "2026-11-24-am", "generated": "g", "headline": "h", "stories": 2})
    assert len(entries) == 1 and entries[0]["stories"] == 2


def test_thread_history_concat():
    prev = {
        "id": "2026-11-23-pm",
        "threads": [
            {
                "id": "us-iran",
                "name": "美伊对峙",
                "note": "上一版的说明",
                "history": [
                    {"edition": f"2026-11-{d:02d}-am", "note": f"更早 {d}"} for d in range(22, 16, -1)
                ],
            }
        ],
    }
    threads = [{"id": "us-iran", "name": "美伊对峙", "note": "本版", "story_ids": [1], "history": []}]
    ed.apply_thread_history(threads, prev, "2026-11-24-am")
    history = threads[0]["history"]
    assert len(history) == 6
    assert history[0] == {"edition": "2026-11-23-pm", "note": "上一版的说明"}
    assert history[1]["edition"] == "2026-11-22-am"


def test_thread_history_new_thread_empty():
    threads = [{"id": "new-line", "name": "新主线", "note": "本版", "story_ids": [1], "history": []}]
    ed.apply_thread_history(threads, {"id": "2026-11-23-pm", "threads": []}, "2026-11-24-am")
    assert threads[0]["history"] == []


def test_first_seen_carried_over():
    stories = [{"id": 0}, {"id": 1}, {"id": 2}]
    prev = {
        "id": "2026-11-23-pm",
        "generated": "2026-11-23T11:00:00Z",
        "stories": [{"id": 3, "first_seen": "2026-11-20T01:00:00Z"}, {"id": 4}],
    }
    ed.apply_first_seen(stories, prev, {0: 3, 1: 4}, "2026-11-24T00:00:00Z")
    assert stories[0]["first_seen"] == "2026-11-20T01:00:00Z"
    assert stories[1]["first_seen"] == "2026-11-23T11:00:00Z"
    assert stories[2]["first_seen"] == "2026-11-24T00:00:00Z"  # 没对上上一版就是本版时间


def test_first_seen_without_previous_edition():
    stories = [{"id": 0}]
    ed.apply_first_seen(stories, None, {}, "2026-11-24T00:00:00Z")
    assert stories[0]["first_seen"] == "2026-11-24T00:00:00Z"


def test_load_previous_tolerates_bad_file(tmp_path: Path):
    (tmp_path / "latest.json").write_text("{broken")
    assert ed.load_previous(tmp_path) is None
    (tmp_path / "latest.json").write_text('{"stories": [{"id": 1}]}')
    assert ed.load_previous(tmp_path)["stories"][0]["id"] == 1
