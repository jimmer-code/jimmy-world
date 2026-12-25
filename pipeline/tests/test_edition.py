from __future__ import annotations

import json
from datetime import date, datetime, timezone

from pathlib import Path

from jworld import config, edition as ed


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
    entries = ed.update_index(tmp_path, {"id": "2026-11-24-am", "generated": "g", "headline": "新", "stories": 48}, max_items=30)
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


def test_thread_history_skipped_when_editions_close():
    """相隔 38 分钟的两版不写 history（<2h 闸）。"""
    prev = {
        "id": "2026-11-24-18",
        "generated": "2026-11-24T10:00:00Z",
        "threads": [{"id": "us-iran", "note": "上一版说明", "history": []}],
    }
    threads = [{"id": "us-iran", "note": "本版新说明", "story_ids": [1], "history": []}]
    ed.apply_thread_history(threads, prev, "2026-11-24-19", "2026-11-24T10:38:00Z")
    assert threads[0]["history"] == []
    # 相隔 ≥2h 正常写入
    ed.apply_thread_history(threads, prev, "2026-11-24-21", "2026-11-24T12:30:00Z")
    assert threads[0]["history"][0] == {"edition": "2026-11-24-18", "note": "上一版说明"}


def test_thread_history_skipped_when_note_similar():
    """上一版 note 与本期 note 字符二元组 Jaccard ≥0.6 不写。"""
    prev = {
        "id": "2026-11-24-15",
        "generated": "2026-11-24T07:00:00Z",
        "threads": [{"id": "us-iran", "note": "美伊谈判仍陷僵局，双方互相指责对方缺乏诚意", "history": []}],
    }
    threads = [{"id": "us-iran", "note": "美伊谈判仍陷僵局，双方互相指责对方缺乏诚意", "story_ids": [1], "history": []}]
    ed.apply_thread_history(threads, prev, "2026-11-24-21", "2026-11-24T13:00:00Z")
    assert threads[0]["history"] == []
    # note 有实质变化就写
    threads[0]["note"] = "谈判破裂，美军宣布扩大海湾部署"
    ed.apply_thread_history(threads, prev, "2026-11-24-21", "2026-11-24T13:00:00Z")
    assert threads[0]["history"][0]["edition"] == "2026-11-24-15"


def test_thread_history_never_repeats_same_edition():
    """同一 edition 不重复出现。"""
    prev = {
        "id": "2026-11-24-18",
        "generated": "2026-11-24T10:00:00Z",
        "threads": [{
            "id": "us-iran",
            "note": "当前说明",
            "history": [{"edition": "2026-11-24-21", "note": "未来版次"}],  # 异常数据
        }],
    }
    threads = [{"id": "us-iran", "note": "本版新说明", "story_ids": [1], "history": []}]
    ed.apply_thread_history(threads, prev, "2026-11-24-21", "2026-11-24T13:30:00Z")
    assert all(item["edition"] != "2026-11-24-21" for item in threads[0]["history"])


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


# ---------------------------------------------------------------- 每日 4 档版次

def test_edition_id_aligns_to_four_slots():
    """00/07→08（早于首档回落 08），08/11→08，12/15→12，16/20→16，21/23→21。"""
    expected = {0: "08", 7: "08", 8: "08", 11: "08",
                12: "12", 15: "12", 16: "16", 20: "16", 21: "21", 23: "21"}
    for hour, slot in expected.items():
        now = datetime(2026, 11, 24, hour, 30, tzinfo=config.BEIJING)
        assert config.edition_id(now) == f"2026-11-24-{slot}", f"hour={hour}"
    # 跨时区输入也按北京时间对齐：UTC 16:30 = 北京次日 00:30
    assert config.edition_id(datetime(2026, 11, 23, 16, 30, tzinfo=timezone.utc)) == "2026-11-24-08"
    assert config.EDITION_SLOTS == (8, 12, 16, 21)


def test_edition_kind_old_and_new_formats():
    assert config.edition_kind("2026-11-24-am") == "am"
    assert config.edition_kind("2026-11-24-pm") == "pm"
    assert config.edition_kind("2026-11-24-00") == "am"
    assert config.edition_kind("2026-11-24-09") == "am"
    assert config.edition_kind("2026-11-24-12") == "pm"
    assert config.edition_kind("2026-11-24-21") == "pm"
    assert config.edition_kind(None) == "am"  # 兜底不炸


def test_build_edition_derives_edition_type_from_hh():
    doc = ed.build_edition(
        edition="2026-11-24-21", generated="g", headline="h", top=[], stories=[],
        links=[], threads=[], data={}, data_notes={}, stats={}, model="m",
    )
    assert doc["edition_type"] == "pm"
    doc = ed.build_edition(
        edition="2026-11-24-06", generated="g", headline="h", top=[], stories=[],
        links=[], threads=[], data={}, data_notes={}, stats={}, model="m",
    )
    assert doc["edition_type"] == "am"


def test_rebuild_index_sorts_mixed_old_and_new_ids(tmp_path: Path):
    directory = tmp_path / "editions"
    directory.mkdir()
    ids = [
        "2026-11-24-00", "2026-11-24-06", "2026-11-24-am", "2026-11-24-09",
        "2026-11-24-12", "2026-11-24-15", "2026-11-24-pm", "2026-11-24-18",
        "2026-11-24-21", "2026-11-23-pm",
    ]
    for eid in ids:
        (directory / f"{eid}.json").write_text(
            json.dumps({"id": eid, "generated": "g", "headline": "h", "stories": []})
        )
    entries = ed.rebuild_index(tmp_path)
    assert [e["id"] for e in entries] == [
        "2026-11-24-21", "2026-11-24-18", "2026-11-24-pm", "2026-11-24-15",
        "2026-11-24-12", "2026-11-24-09", "2026-11-24-am", "2026-11-24-06",
        "2026-11-24-00", "2026-11-23-pm",
    ]


def test_update_index_sorts_mixed_ids(tmp_path: Path):
    existing = [{"id": "2026-11-24-am"}, {"id": "2026-11-24-15"}, {"id": "2026-11-23-pm"}]
    (tmp_path / "index.json").write_text(json.dumps(existing))
    entries = ed.update_index(
        tmp_path, {"id": "2026-11-24-21", "generated": "g", "headline": "h", "stories": 2}
    )
    assert [e["id"] for e in entries] == [
        "2026-11-24-21", "2026-11-24-15", "2026-11-24-am", "2026-11-23-pm",
    ]


def test_index_max_is_120():
    assert config.INDEX_MAX == 120


def test_thread_note_report_clock_stripped_in_gate_and_history():
    """卡片报道钟点（FCC 04:16/11:03、英伟达 17:42/20:04）不是事件时刻：note 与往期回顾都去掉，事实口径保留。"""
    from jworld.validation import apply_fact_gate
    from jworld.validation.normalizers import strip_report_clock

    text, n = strip_report_clock("11-27 01:03 特朗普拟加税；06:22 分析认为利好加拿大；美联储12月10日03:00 决议，比分 3:1")
    assert n == 2
    assert text == "11月27日特朗普拟加税；分析认为利好加拿大；美联储12月10日03:00 决议，比分 3:1"
    doc = {"headline": "", "stories": [], "threads": [{"id": "ai", "note": "11:03 美国联邦通信委员会批准 SpaceX 部署百万颗卫星"}]}
    apply_fact_gate(doc)
    assert doc["threads"][0]["note"] == "美国联邦通信委员会批准 SpaceX 部署百万颗卫星"
    threads = [{"id": "ai", "note": "新进展"}]
    prev = {"id": "2026-11-27-12", "generated": "2026-11-27T04:00:00Z",
            "threads": [{"id": "ai", "note": "17:42 英伟达暂停向东南亚供货", "history": []}]}
    ed.apply_thread_history(threads, prev, "2026-11-27-15", "2026-11-27T07:00:00Z")
    assert threads[0]["history"] == [{"edition": "2026-11-27-12", "note": "英伟达暂停向东南亚供货"}]


def test_turnover_figures_synced_to_volume_fact_in_gate():
    """卡片缓存带着 15:00 收盘初值（1.99 万亿 / 放量 6732 亿）：闸门按当日量能事实改写，上一交易日数字不动。"""
    from jworld.validation import apply_fact_gate
    from jworld.validation.normalizers import sync_turnover_figures

    vol = {"state": "up", "turnover_bn": 19997.94, "prev_turnover_bn": 13173.8, "delta_bn": 6824.14,
           "text": "两市成交 2.00 万亿元，较上一交易日放量 6824 亿元"}
    assert sync_turnover_figures("上一交易日两市成交1.32万亿元，今日两市成交1.99万亿元，放量6,732亿", vol) == (
        "上一交易日两市成交1.32万亿元，今日两市成交2.00万亿元，放量6824亿", 2)
    assert sync_turnover_figures("两市成交约2万亿元，放量6824亿元", vol)[1] == 0
    assert sync_turnover_figures("两市成交1.99万亿元", {"state": "unknown", "turnover_bn": 19905.8})[1] == 0
    doc = {"headline": "两市成交1.99万亿元，放量6732亿元", "stories": [],
           "threads": [{"id": "a", "note": "科创50大涨，两市成交1.99万亿元。"}],
           "data": {"derived_facts": {"ashare_volume_trend": vol}}}
    apply_fact_gate(doc)
    assert doc["headline"] == "两市成交2.00万亿元，放量6824亿元"
    assert doc["threads"][0]["note"] == "科创50大涨，两市成交2.00万亿元。"


def test_breadth_figures_synced_and_conflicting_history_clause_dropped():
    """「超5300只个股上涨」对不上同页涨跌图 5025 家：按数据层改写；往期回顾 170 万工人与本期 370 万打架：删那一分句。"""
    from jworld.validation import apply_fact_gate
    from jworld.validation.normalizers import drop_conflicting_clauses, sync_breadth_figures

    b = {"up": 5025, "down": 181}
    assert sync_breadth_figures("今日A股全线走高、超5300只个股上涨", b) == ("今日A股全线走高、5025只个股上涨", 1)
    for ok in ("超5000只个股上涨", "近5100家上涨", "半导体板块超100只个股上涨", "昨日超3000只个股下跌", "上涨5025家"):
        assert sync_breadth_figures(ok, b)[1] == 0
    doc = {"headline": "", "stories": [], "threads": [],
           "data": {"ashare": {"session": "closed", "breadth": b, "policy_highlights": [
               {"title": "国常会加力稳市", "impact": "今日A股全线走高、超5300只个股上涨"}]}}}
    apply_fact_gate(doc)
    assert doc["data"]["ashare"]["policy_highlights"][0]["impact"] == "今日A股全线走高、5025只个股上涨"

    cur = "德国金属业工会达成加薪协议，覆盖约370万名工人；德科斯将接任欧洲央行行长。"
    old = "11月27日德国金属业工会达成工资协议，覆盖约170万工人；欧元区领导人支持德科斯接任，拉加德2月7日离任。"
    assert drop_conflicting_clauses(old, cur) == "欧元区领导人支持德科斯接任，拉加德2月7日离任。"
    # 钟点、指数名里的数字、不同名词都不算同一量
    assert drop_conflicting_clauses("17:42 英伟达停供；科创50涨15%；5艘船", "20:04 英伟达停供；科创50涨11%；370万名工人") \
        == "17:42 英伟达停供；科创50涨15%；5艘船"


def test_fill_prev_map_rescues_missed_same_event():
    """总编漏配：标题一字不差或共享原文链接的事件补配到上一版，first_seen / event_key 不重置。"""
    from jworld.stories import _fill_prev_map

    prev = {"id": "2026-11-27-15", "generated": "2026-11-27T08:31:36Z", "stories": [
        {"id": 0, "title": "缅甸称不执行国际法院裁决部分", "first_seen": "2026-11-26T22:00:09Z", "event_key": "k-mm"},
        {"id": 1, "title": "澳立法要求LNG出口商预留20%内销", "sources": [{"url": "https://a/lng"}], "event_key": "k-lng"},
        {"id": 2, "title": "另一件事", "event_key": "k-other"}]}
    stories = [{"id": 5, "title": "缅甸称不执行国际法院裁决部分"},
               {"id": 6, "title": "澳大利亚通过液化天然气储备法", "sources": [{"url": "https://a/lng"}]},
               {"id": 7, "title": "全新事件"}, {"id": 8, "title": "另一件事的后续", "sources": []}]
    prev_map = {8: 2}
    _fill_prev_map(stories, prev, prev_map)
    assert prev_map == {8: 2, 5: 0, 6: 1}
    ed.apply_first_seen(stories, prev, prev_map, "2026-11-27T08:57:59Z")
    assert [s["event_key"] for s in stories] == ["k-mm", "k-lng", "2026-11-27T08:57:59Z#7", "k-other"]
    assert stories[0]["first_seen"] == "2026-11-26T22:00:09Z"
