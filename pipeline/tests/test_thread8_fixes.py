"""Muse 走查 8 项问题的流水线回归测试（自包含，不读线上产物）。"""

from __future__ import annotations

from datetime import datetime, timezone

from jworld import layers, validate
from jworld.edition import annotate_history_note


def test_fallback_title_strips_beijing_time_basis_and_trailing_punctuation():
    brief = "北京时间11月25日05:00收盘，纳斯达克跌1.48%至23733.54点，科技股承压。"
    title = validate._fallback_title(brief)
    assert title == "纳斯达克跌1.48%至23733.54点"
    assert len(title) <= 20
    assert not title.endswith(("，", ",", "、", "；", ";", "：", ":", "。"))
    assert validate._fallback_title("北京时间11月25日05:00收盘，") == "今日要闻"


def test_fact_gate_repairs_time_only_title_from_brief():
    doc = {
        "generated": "2026-11-25T01:00:00Z",
        "stories": [{
            "id": 30,
            "title": "北京时间11月25日05:00收盘，",
            "brief": "北京时间11月25日05:00收盘，纳斯达克跌1.48%至23733.54点，科技股承压。",
            "published_at": "2026-11-24T21:00:00Z",
        }],
        "links": [],
        "data": {"derived_facts": {"index_facts": [
            {"id": "ndx", "name": "纳斯达克", "change_pct": -1.48, "basis": "北京时间11月25日05:00收盘"},
        ]}},
        "stats": {},
    }
    validate.apply_fact_gate(doc)
    assert doc["stories"][0]["title"] == "纳斯达克跌1.48%至23733.54点"


def test_fact_gate_failed_rewrite_does_not_use_time_prefix_as_title():
    class EmptyRewrite:
        def chat_json(self, system, user, tag=""):
            return {"text": ""}

    doc = {
        "generated": "2026-11-25T01:00:00Z",
        "stories": [{
            "id": 30,
            "title": "纳指上涨1.48%",
            "brief": "北京时间11月25日05:00收盘，纳斯达克跌1.48%至23733.54点，科技股承压。",
            "published_at": "2026-11-24T21:00:00Z",
        }],
        "links": [],
        "data": {"derived_facts": {"index_facts": [
            {"id": "ndx", "name": "纳斯达克", "change_pct": -1.48, "basis": "北京时间11月25日05:00收盘"},
        ]}},
        "stats": {},
    }
    validate.apply_fact_gate(doc, client=EmptyRewrite())
    assert doc["stories"][0]["title"] == "纳斯达克跌1.48%至23733.54点"
    assert not doc["stories"][0]["title"].startswith("北京时间")


def test_cap_wide_wording_requires_intraday_or_close_basis():
    assert any(check == "cap_basis" for check, _ in validate.find_violations("复职消息令英伟达市值增加约1万亿美元。", {}))
    assert any(check == "cap_basis" for check, _ in validate.find_violations("芯片股下跌令博通市值蒸发约2000亿美元。", {}))
    assert not any(check == "cap_basis" for check, _ in validate.find_violations("复职消息令英伟达市值盘中一度增加约1万亿美元。", {}))
    assert not any(check == "cap_basis" for check, _ in validate.find_violations("11月24日复职消息令英伟达市值增加约1万亿美元。", {}))


def test_nasdaq_100_is_not_aliased_to_composite_ndx():
    facts = {"indices": {"ndx": {"name": "纳斯达克", "change_pct": -2.02, "basis": "北京时间11月25日05:00收盘"}}}
    assert not any(check == "index_basis" for check, _ in validate.find_violations("纳斯达克100上涨1%。", facts))


def test_history_note_drop_self_contradictory_streak_timeline():
    note = "英伟达终结八连跌，随后尾盘再度下跌，重演八连跌。"
    doc = {"generated": "2026-11-25T01:00:00Z", "data": {}}
    assert annotate_history_note(note, doc) == ""
    assert annotate_history_note("英伟达终结八连跌。随后尾盘再度下跌，重演八连跌。", doc) == ""
    assert annotate_history_note("英伟达终结八连跌，随后反弹延续。", doc) != ""


def _sse_fields(price="3548.10", prev_close="3548.37", day="2026-11-25", hm="09:19:00"):
    fields = ["上证指数", "0", prev_close, price] + ["0"] * 26 + [day, hm, "00"]
    return fields


def test_markets_preopen_reuses_previous_close_instead_of_reset_price(monkeypatch):
    """09:19 盘前源返回当天重置价时，有上一版收盘快照就不用它冒充昨收。"""
    monkeypatch.setattr(layers, "_sina_market_fields", lambda: {"sh000001": _sse_fields()})
    monkeypatch.setattr(layers, "_east_index_rows", lambda: {})
    monkeypatch.setattr(layers, "get", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    now = datetime(2026, 11, 25, 1, 19, tzinfo=timezone.utc)  # 北京时间 09:19，A 股盘前
    prev = {"indices": [{"id": "sse", "name": "上证指数", "price": 3548.37, "change_pct": 0.27,
                         "trade_date": "2026-11-24", "session": "close", "bj_time": "2026-11-24 15:00"}]}
    out = layers.markets(now, prev_markets=prev)
    sse = next(x for x in out["indices"] if x["id"] == "sse")
    assert sse["price"] == 3548.37
    assert sse["change_pct"] == 0.27
    assert sse["trade_date"] == "2026-11-24"
    assert sse["session"] == "close"
    assert sse["bj_time"] == "2026-11-24 15:00"


def test_fetch_layers_syncs_sse_single_truth_into_markets_and_world(monkeypatch):
    ashare = {"trade_date": "2026-11-24", "session": "prev_close",
              "indices": [{"id": "sse", "name": "上证指数", "price": 3548.37, "change_pct": 0.27}]}
    markets = {"indices": [{"id": "sse", "name": "上证指数", "price": 3548.10, "change_pct": -0.01,
                            "trade_date": "2026-11-24", "session": "close"}],
               "world": [{"iso": "CHN", "label": "中", "name": "上证指数", "price": 3548.10, "change_pct": -0.01,
                          "trade_date": "2026-11-24", "session": "close"}]}
    monkeypatch.setattr(layers, "LAYERS", [("ashare", lambda: ashare, "dict"), ("markets", lambda: markets, "dict")])
    out = layers.fetch_layers(log=False)
    sse = out["markets"]["indices"][0]
    chn = out["markets"]["world"][0]
    assert (sse["price"], sse["change_pct"]) == (3548.37, 0.27)
    assert (chn["price"], chn["change_pct"]) == (3548.37, 0.27)
