"""PR-1 回归：历史结算油价不被事实闸门误改，版次可携带代码 SHA。"""

from __future__ import annotations

from pathlib import Path

from jworld import edition as ed
from jworld.validation import gate
from jworld.validation.rules import find_violations

ROOT = Path(__file__).resolve().parents[2]
SETTLEMENT_BRIEF = "11月30日 WTI 原油结算跌 0.82% 至 82.40 美元，月度转跌。"
OIL_TITLE = "WTI原油月度转跌"


def _oil_doc(brief: str = SETTLEMENT_BRIEF, title: str = OIL_TITLE) -> dict:
    return {
        "generated": "2026-12-01T10:00:10Z",
        "data": {
            "ashare": {"trade_date": "2026-12-01"},
            "derived_facts": {
                "commodity_facts": [
                    {"id": "brent", "name": "布伦特原油", "change_pct": 1.43,
                     "text": "布伦特原油上涨 1.43% 至 91.737 美元/桶"},
                    {"id": "wti", "name": "WTI原油", "change_pct": 1.33,
                     "text": "WTI原油上涨 1.33% 至 83.498 美元/桶"},
                ]
            },
        },
        "stories": [{
            "id": 1,
            "title": title,
            "brief": brief,
            "why": "月度转跌意味着供应紧张叙事松动。",
            "published_at": "2026-11-30T23:28:17Z",
            "tier": "brief",
        }],
        "stats": {},
    }


def test_historical_oil_settlement_has_no_violation_and_survives_gate():
    doc = _oil_doc()
    facts = gate.fact_view(doc["data"])
    assert not [hit for hit in find_violations(SETTLEMENT_BRIEF, facts) if hit[0] == "oil"]

    report = gate.apply_fact_gate(doc, client=None)
    assert report["found"] == 0
    assert doc["stories"][0]["title"] == OIL_TITLE
    assert doc["stories"][0]["brief"] == SETTLEMENT_BRIEF
    assert doc["stats"]["gate_violations"] == 0


def test_undated_same_day_oil_contradiction_is_still_caught():
    facts = gate.fact_view(_oil_doc()["data"])
    hits = find_violations("WTI原油下跌0.82%。", facts)
    assert any(check == "oil" for check, _ in hits)


def test_same_day_date_and_contract_month_do_not_bypass_oil_gate():
    from datetime import date
    facts = {**gate.fact_view(_oil_doc()["data"]), "ref_date": date(2026, 12, 1)}
    for sent in (
        "12月1日布伦特原油下跌2%。",
        "布伦特2月合约盘中下跌2%。",
        "OPEC+宣布12月起增产，布伦特原油随即下跌2%。",
    ):
        assert any(check == "oil" for check, _ in find_violations(sent, facts)), sent


def test_same_day_ashare_brief_with_prior_comparison_still_checks_volume():
    for brief in (
        "今日两市成交额1.5万亿元，较昨日放量1200亿元。",
        "沪指自11月28日以来累计上涨3%，今日两市明显放量。",
        "当前两市成交额1.5万亿元，较此前明显放量。",
        "盘中两市明显放量，此前一周持续缩量。",
        "北京时间12月1日两市明显放量，上周持续缩量。",
        "两市明显放量，此前连续三日缩量。",
        "目前天然气价格走高，两市明显放量。",
        "两市较上周放量。",
        "两市较去年同期放量。",
        "两市较上月放量。",
        "两市较11月28日放量。",
    ):
        doc = {
            "generated": "2026-12-01T10:00:00Z",
            "data": {
                "ashare": {"trade_date": "2026-12-01", "session": "closed"},
                "derived_facts": {"ashare_volume_trend": {"state": "down", "turnover_bn": 15000, "prev_turnover_bn": 19000, "delta_bn": -4000, "text": "缩量4000亿元"}},
            },
            "stories": [{"id": 0, "title": "A股收盘走低", "brief": brief, "published_at": "2026-12-01T08:00:00Z"}],
            "stats": {},
        }
        rep = gate.apply_fact_gate(doc, client=None)
        assert rep["found"] > 0
        assert doc["stories"][0]["brief"] != brief


def test_past_brief_with_beijing_time_prefix_keeps_exemption():
    brief = "北京时间11月28日晚，国家队大举进场护盘，两市放量。"
    doc = {
        "generated": "2026-12-01T10:00:00Z",
        "data": {
            "ashare": {"trade_date": "2026-12-01", "session": "closed"},
            "derived_facts": {
                "ashare_volume_trend": {"state": "down", "turnover_bn": 15000, "prev_turnover_bn": 19000, "delta_bn": -4000, "text": "缩量4000亿元"},
                "ashare_national_team": {"state": "off", "text": "未见国家队进场"},
            },
        },
        "stories": [{"id": 0, "title": "11月28日A股放量护盘", "brief": brief, "published_at": "2026-11-28T10:00:00Z"}],
        "stats": {},
    }
    rep = gate.apply_fact_gate(doc, client=None)
    assert rep["found"] == 0
    assert doc["stories"][0]["brief"] == brief


def test_volume_gate_allows_accurate_past_contrast_clauses():
    cases = (
        ("down", "两市成交缩量，上周曾持续放量。"),
        ("down", "上周两市持续放量。"),
        ("up", "两市小幅放量，上周曾连续缩量。"),
        ("up", "今日两市明显放量，此前一周持续缩量。"),
    )
    for state, brief in cases:
        doc = {
            "generated": "2026-12-01T10:00:00Z",
            "data": {
                "ashare": {"trade_date": "2026-12-01", "session": "closed"},
                "derived_facts": {"ashare_volume_trend": {"state": state, "text": "量能事实"}},
            },
            "stories": [{"id": 0, "title": "A股收盘表现", "brief": brief, "published_at": "2026-12-01T08:00:00Z"}],
            "stats": {},
        }
        rep = gate.apply_fact_gate(doc, client=None)
        assert rep["found"] == 0, (state, brief)
        assert doc["stories"][0]["brief"] == brief


def test_past_story_brief_skips_same_day_checks_but_current_brief_does_not():
    past_text = "11月30日两市成交放大，量能明显放大。"
    past = _oil_doc(brief=past_text)
    gate.apply_fact_gate(past, client=None)
    assert past["stories"][0]["brief"] == past_text

    current_text = "12月1日两市成交放大，量能明显放大。"
    current = _oil_doc(brief=current_text)
    gate.apply_fact_gate(current, client=None)
    assert current["stories"][0]["brief"] != current_text


def test_explicit_title_date_marks_story_past_for_brief_gate():
    text = "两市成交放大，量能明显放大。"
    past = _oil_doc(brief=text, title="11月30日WTI原油结算下跌")
    gate.apply_fact_gate(past, client=None)
    assert past["stories"][0]["brief"] == text

    current = _oil_doc(brief=text, title="12月1日WTI原油上涨")
    gate.apply_fact_gate(current, client=None)
    assert current["stories"][0]["brief"] != text


def _build_with_stats() -> dict:
    return ed.build_edition(
        edition="2026-12-01-18", generated="2026-12-01T10:00:00Z", headline="h",
        top=[], stories=[], links=[], threads=[], data={}, data_notes={}, stats={}, model="m",
    )


def test_git_sha_env_wins_over_marker_file(monkeypatch, tmp_path):
    monkeypatch.setattr(ed, "PIPELINE_DIR", tmp_path)
    (tmp_path / ".git_sha").write_text("beef567\n", encoding="utf-8")
    monkeypatch.setenv("JW_GIT_SHA", "abc1234")
    assert _build_with_stats()["stats"]["git_sha"] == "abc1234"


def test_git_sha_marker_file_is_used_when_env_is_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(ed, "PIPELINE_DIR", tmp_path)
    monkeypatch.delenv("JW_GIT_SHA", raising=False)
    (tmp_path / ".git_sha").write_text("beef567\n", encoding="utf-8")
    assert _build_with_stats()["stats"]["git_sha"] == "beef567"


def test_publish_syncs_git_sha_marker_and_verifies_remote_parity():
    text = (ROOT / "deploy" / "publish.sh").read_text(encoding="utf-8")
    assert "git rev-parse --short HEAD" in text
    assert "> pipeline/.git_sha" in text
    assert text.count("SHA=$(stamp_git_sha)") == 2
    assert 'actual=$(ssh "$BOX"' in text
    assert '"$actual" != "$expected"' in text
    assert "--chmod" not in text

    for remote in ("/data/home/world/app/pipeline", "/data/home/world-beta/app/pipeline"):
        rsync_line = f'pipeline/ "$BOX:{remote}/"'
        verify_line = f"verify_git_sha {remote} "
        assert rsync_line in text
        assert verify_line in text
        assert text.index(rsync_line) < text.index(verify_line)
