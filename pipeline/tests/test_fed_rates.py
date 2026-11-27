"""美联储利率预期数据层、确定性事实、契约与前端纯函数回归。"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from datetime import datetime, timezone

import pytest

from jworld import validate
from jworld.data_notes import build_data_notes
from jworld.layers.facts import compute_derived_facts
from jworld.layers.fed_dotplot import latest_sep_url, parse_dot_plot
from jworld.layers.fed_rates import (
    build_fed_rates,
    parse_fomc_calendar,
    parse_kalshi_open,
    parse_kalshi_settled,
    parse_nyfed_effr,
    parse_polymarket_fed,
)

from testdata import make_edition

NOW = datetime(2026, 11, 26, tzinfo=timezone.utc)
NYFED = json.dumps({"refRates": [{"effectiveDate": "2026-11-24", "type": "EFFR", "percentRate": 3.88,
                                  "targetRateFrom": 3.75, "targetRateTo": 4.0}]}).encode()
FOMC_HTML = '''
<div class="panel panel-default"><div class="panel-heading"><h4><a>2026 FOMC Meetings</a></h4></div>
<div class="row fomc-meeting"><div class="fomc-meeting__month"><strong>June</strong></div><div class="fomc-meeting__date">16-17*</div></div>
<div class="row fomc-meeting"><div class="fomc-meeting__month"><strong>December</strong></div><div class="fomc-meeting__date">8-9*</div></div>
<a href="/monetarypolicy/fomcprojtabl20260617.htm">June</a>
<a href="/monetarypolicy/fomcprojtabl20260916.htm">Sept</a>
<div class="row fomc-meeting"><div class="fomc-meeting__month"><strong>August</strong></div><div class="fomc-meeting__date">22 (notation vote)</div></div>
</div>
<div class="panel panel-default"><div class="panel-heading"><h4><a>2024 FOMC Meetings</a></h4></div>
<div class="row fomc-meeting"><div class="fomc-meeting__month"><strong>Apr/May</strong></div><div class="fomc-meeting__date">30-1*</div></div>
</div>'''
ORDER = ["cut_50p", "cut_25", "hold", "hike_25", "hike_50p"]
POLY_TITLES = {"cut_50p": "50+ bps decrease", "cut_25": "25 bps decrease", "hold": "No change",
               "hike_25": "25 bps increase", "hike_50p": "50+ bps increase"}
KALSHI_STRIKES = {"cut_50p": {"Cut": ">25"}, "cut_25": {"Cut": "25"}, "hold": {"Hike": "0"},
                  "hike_25": {"Hike": "25"}, "hike_50p": {"Hike": ">25"}}


def poly_doc(probs=(0.0, 0.01, 0.05, 0.91, 0.03), deltas=(0, 0, 0.015, -0.02, -0.001)):
    markets = []
    for key, prob, delta in zip(ORDER, probs, deltas):
        markets.append({"groupItemTitle": POLY_TITLES[key], "outcomePrices": json.dumps([str(prob), str(1 - prob)]),
                        "oneDayPriceChange": delta})
    return json.dumps([
        {"title": "Fed decisions (Sep–Dec)", "endDate": "2026-12-10T04:59:00Z", "markets": markets},
        {"title": "How many dissent at the December Fed meeting?", "endDate": "2026-12-10T04:59:00Z", "markets": markets},
        {"title": "Fed Decision in December?", "slug": "fed-decision-in-december", "endDate": "2026-12-10T04:59:00Z",
         "volume": 60787385, "markets": markets},
    ]).encode()


def kalshi_open_doc(probs=(0.0, 0.01, 0.05, 0.91, 0.03), prevs=(0.01, 0.01, 0.04, 0.93, 0.04)):
    markets = []
    for key, prob, prev in zip(ORDER, probs, prevs):
        markets.append({"custom_strike": KALSHI_STRIKES[key], "yes_bid_dollars": f"{prob:.4f}",
                        "yes_ask_dollars": f"{prob:.4f}", "last_price_dollars": f"{prob:.4f}",
                        "previous_price_dollars": f"{prev:.4f}", "close_time": "2026-12-09T18:59:00Z", "result": ""})
    return json.dumps({"events": [{"event_ticker": "KXFEDDECISION-26DEC", "sub_title": "On Dec 9, 2026",
                                   "strike_date": "2026-12-09T19:00:00Z", "markets": markets}]}).encode()


def kalshi_settled_doc(actual="hold", expected_probs=None, with_markets=True):
    expected_probs = expected_probs or {"cut_50p": 0.0, "cut_25": 0.01, "hold": 0.97, "hike_25": 0.02, "hike_50p": 0.0}
    markets = []
    for key in ORDER:
        markets.append({"custom_strike": KALSHI_STRIKES[key], "result": "yes" if key == actual else "no",
                        "previous_price_dollars": f"{expected_probs.get(key, 0):.4f}",
                        "close_time": "2026-10-28T17:59:00Z"})
    event = {"event_ticker": "KXFEDDECISION-26OCT", "sub_title": "On Oct 28, 2026",
             "strike_date": "2026-10-28T18:00:00Z"}
    if with_markets:
        event["markets"] = markets
    return json.dumps({"events": [event]}).encode()


SEP_HTML = '''
<table>
<tr><th>Variable</th><th>Median</th><th>Central Tendency</th><th>Range</th></tr>
<tr><th>2026</th><th>2027</th><th>Longer run</th><th>2026</th><th>2027</th><th>Longer run</th></tr>
<tr><th>Federal funds rate</th><td>4.1</td><td>4.1</td><td>3.2</td></tr>
<tr><th>June projection</th><td>3.8</td><td>3.6</td><td>3.1</td></tr>
</table>
<table>
<tr><th>Midpoint of target range or target level (Percent)</th><th>2026</th><th>2027</th><th>Longer run</th></tr>
<tr><th>4.375</th><td>4</td><td>8</td><td>&nbsp;</td></tr>
<tr><th>4.125</th><td>12</td><td>6</td><td>&nbsp;</td></tr>
<tr><th>3.875</th><td>2</td><td>&nbsp;</td><td>2</td></tr>
<tr><th>3.625</th><td>&nbsp;</td><td>3</td><td>2</td></tr>
<tr><th>3.125</th><td>&nbsp;</td><td>1</td><td>1</td></tr>
<tr><th>3.000</th><td>&nbsp;</td><td>&nbsp;</td><td>6</td></tr>
</table>'''


def built(poly=None, kalshi=None, settled=None):
    return build_fed_rates(NYFED, FOMC_HTML, poly if poly is not None else poly_doc(),
                           kalshi if kalshi is not None else kalshi_open_doc(),
                           settled if settled is not None else kalshi_settled_doc(),
                           sep_html=SEP_HTML, sep_date="2026-09-16",
                           sep_url="https://www.federalreserve.gov/monetarypolicy/fomcprojtabl20260916.htm", now=NOW)


def test_parse_nyfed_effr():
    assert parse_nyfed_effr(NYFED) == {"low": 3.75, "high": 4.0, "effr": 3.88, "asof": "2026-11-24", "source": "nyfed"}
    assert parse_nyfed_effr(b"{}") is None


def test_parse_fomc_calendar_sep_cross_month_and_timezones():
    rows = parse_fomc_calendar(FOMC_HTML)
    dec = next(row for row in rows if row["date"] == "2026-12-09")
    assert dec["has_sep"] is True
    assert dec["release_at"] == "2026-12-09T19:00:00Z"  # 冬令时 14:00 ET
    assert dec["time_bj"] == "2026-12-10 03:00"
    june = next(row for row in rows if row["date"] == "2026-06-17")
    assert june["release_at"] == "2026-06-17T18:00:00Z"  # 夏令时 14:00 ET
    assert june["time_bj"] == "2026-06-18 02:00"
    cross = next(row for row in rows if row["id"] == "2024-05")
    assert cross["date"] == "2024-05-01" and cross["has_sep"] is True
    assert all("notation" not in row["date"] for row in rows)


def test_parse_polymarket_fed_filters_normalizes_and_matches():
    meetings = [m for m in parse_fomc_calendar(FOMC_HTML) if m["date"] == "2026-12-09"]
    rows = parse_polymarket_fed(poly_doc(), meetings)
    assert len(rows) == 1
    row = rows[0]
    assert row["date"] == "2026-12-09" and row["time_bj"] == "2026-12-10 03:00"
    assert row["prob"]["hike_25"] == 91.0
    assert sum(row["prob"].values()) == pytest.approx(100, abs=0.2)
    assert row["delta"]["hike_25"] == -2.0
    assert row["volume_usd"] == 60787385
    assert row["url"] == "https://polymarket.com/event/fed-decision-in-december"


def test_parse_kalshi_open_midpoint_and_delta():
    rows = parse_kalshi_open(kalshi_open_doc(), parse_fomc_calendar(FOMC_HTML))
    assert len(rows) == 1
    assert rows[0]["prob"]["hike_25"] == 91.0
    assert rows[0]["delta"]["hike_25"] == -2.0
    assert rows[0]["release_at"] == "2026-12-09T19:00:00Z"


@pytest.mark.parametrize(("actual", "probs", "surprise", "zh"), [
    ("hike_25", {"hold": 0.97, "hike_25": 0.02}, "hawkish", "高于预期（偏鹰）"),
    ("cut_25", {"hold": 0.97, "cut_25": 0.02}, "dovish", "低于预期（偏鸽）"),
    ("hold", {"hold": 0.97, "hike_25": 0.02}, "inline", "符合预期"),
])
def test_parse_kalshi_settled_surprise_types(actual, probs, surprise, zh):
    base = {key: 0.0 for key in ORDER} | probs
    out = parse_kalshi_settled(kalshi_settled_doc(actual, base))
    assert out["actual_key"] == actual
    assert out["surprise"] == surprise and out["surprise_zh"] == zh
    assert out["expected_key"] == "hold" and out["expected_prob"] == 97.0
    # 较老事件没有 markets 键时安全跳过；会前概率全为 0 时不伪造 surprise
    assert parse_kalshi_settled(kalshi_settled_doc(with_markets=False)) is None
    zero_prev = parse_kalshi_settled(kalshi_settled_doc("hold", {key: 0.0 for key in ORDER}))
    assert zero_prev["actual_key"] == "hold" and zero_prev["expected_key"] is None and zero_prev["surprise"] is None


def test_build_fed_rates_contract_scenarios_and_last_decision():
    out = built()
    assert out["source"] == "polymarket" and out["source_label"] == "Polymarket"
    assert out["current"]["low"] == 3.75
    nm = out["next_meeting"]
    assert [row["key"] for row in nm["outcomes"]] == ORDER
    assert nm["consensus"]["key"] == "hike_25"
    assert nm["consensus"]["target_low"] == 4.0 and nm["consensus"]["target_high"] == 4.25
    assert nm["scenarios"]["hawkish"] == {"prob": 3.0, "label": "加息 ≥50bp", "target_note": "升至 4.25% 以上"}
    assert nm["scenarios"]["dovish"]["prob"] == 6.0
    assert nm["scenarios"]["dovish"]["target_note"] == "维持 3.75%–4.00% 或更低"
    assert nm["kalshi_consensus"]["key"] == "hike_25"
    assert out["meetings"][0]["hike_prob"] == 94.0
    assert out["last_decision"]["surprise"] == "inline"
    dp = out["dot_plot"]
    assert dp["meeting_date"] == "2026-09-16" and dp["label"] == "2026年9月" and dp["prev_label"] == "6月"
    assert dp["participants"] == 18 and len(dp["columns"]) == 3
    assert dp["columns"][0]["median"] == 4.125 and dp["columns"][0]["prev_median"] == 3.8
    assert dp["columns"][1]["median"] == 4.125 and dp["columns"][1]["prev_median"] == 3.6
    assert dp["columns"][2]["key"] == "longer_run" and dp["columns"][2]["median"] == 3.0


def test_latest_sep_url_and_parse_dot_plot_empty():
    assert latest_sep_url(FOMC_HTML) == ("2026-09-16", "https://www.federalreserve.gov/monetarypolicy/fomcprojtabl20260916.htm")
    assert latest_sep_url("<html></html>") is None
    assert parse_dot_plot("<html></html>") is None


def test_cli_persists_all_registered_layers_including_fed_rates():
    from jworld import layers as layers_pkg
    src = (Path(__file__).resolve().parents[1] / "jworld" / "__main__.py").read_text(encoding="utf-8")
    assert any(spec.name == "fed_rates" for spec in layers_pkg.LAYERS)
    assert "layers.LAYERS" in src or '"fed_rates"' in src


def test_build_fed_rates_fallback_and_total_failure():
    out = build_fed_rates(NYFED, FOMC_HTML, None, kalshi_open_doc(), kalshi_settled_doc(), now=NOW)
    assert out["source"] == "kalshi"
    assert out["next_meeting"]["url"] is None and out["next_meeting"]["kalshi_consensus"] is None
    assert build_fed_rates(None, None, None, None, None, now=NOW) is None


def test_scenarios_extreme_consensus_edges():
    hawk_edge = built(poly_doc((0.0, 0.0, 0.01, 0.09, 0.90)))
    assert hawk_edge["next_meeting"]["consensus"]["key"] == "hike_50p"
    assert hawk_edge["next_meeting"]["scenarios"]["hawkish"] == {"prob": 0.0, "label": None, "target_note": None}
    assert hawk_edge["next_meeting"]["scenarios"]["dovish"]["label"] == "加息 25bp 或维持不变"
    dove_edge = built(poly_doc((0.90, 0.05, 0.03, 0.01, 0.01)))
    assert dove_edge["next_meeting"]["consensus"]["key"] == "cut_50p"
    assert dove_edge["next_meeting"]["scenarios"]["dovish"] == {"prob": 0.0, "label": None, "target_note": None}
    assert dove_edge["next_meeting"]["scenarios"]["hawkish"]["label"] == "降息 25bp 或不降息"


def test_facts_gate_data_notes_and_schema():
    out = built()
    facts = compute_derived_facts({"fed_rates": out})
    fed_fact = facts["fed_rates"]
    assert fed_fact["state"] == "ready"
    assert "现行联邦基金目标区间为 3.75%–4.00%" in fed_fact["text"]
    assert "市场预期加息 25bp 的概率为 91.0%" in fed_fact["text"]
    assert compute_derived_facts({})["fed_rates"] == {"state": "unknown", "text": ""}
    data = {"calendar": {}, "fed_rates": out, "derived_facts": facts}
    assert any("FOMC" in line for line in validate.fact_view(data)["lines"])
    note = build_data_notes(data, "pm", now=NOW)["calendar"]
    assert "美联储利率预期" in note and "加息 25bp" in note
    assert validate.find_violations(note, validate.fact_view(data)) == []
    doc = make_edition()
    doc["data"]["fed_rates"] = out
    assert validate.validate_edition(doc) == []
    bad = make_edition()
    bad["data"]["fed_rates"] = {"next_meeting": {"outcomes": []}, "meetings": {}}
    errors = validate.validate_edition(bad)
    assert any("fed_rates" in error for error in errors)


NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")
def test_fedwatch_node_rendering_and_live_overlay(tmp_path):
    payload = tmp_path / "fed.json"
    payload.write_text(json.dumps(built(), ensure_ascii=False), encoding="utf-8")
    script = r'''
import fs from "node:fs";
const { fedCard, fedRailBlock, liveFedOverlay } = await import(process.argv[1]);
const fed = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const ed = { data: { fed_rates: fed, calendar: { economic: [] } } };
const card = fedCard(ed, { latest: true, nowMs: Date.parse("2026-11-26T00:00:00Z") });
const archiveCard = fedCard(ed, { latest: false, nowMs: 0 });
const cal = { economic: [{ status: "released", title: "美联储12月利率决定", actual: "4.50%",
  release_at: "2026-12-09T19:01:00Z", time_bj: "2026-12-10 03:01" }] };
const overlay = liveFedOverlay(fed, cal, { latest: true });
const hawkCard = fedCard({ data: { fed_rates: fed, calendar: cal } }, { latest: true, nowMs: Date.parse("2026-12-09T19:02:00Z") });
console.log(JSON.stringify({
  hasCard: card.includes('id="baro-fed"'), hasLink: card.includes("Polymarket 利率看板"),
  hasScen: card.includes("若高于预期（偏鹰）") && card.includes("若低于预期（偏鸽）"),
  hasDotPlot: card.includes("美联储官方点阵图（SEP）") && card.includes("fd-svg") && card.includes("当前 3.88%") && card.includes("美联储 SEP 原文"),
  archiveClean: !archiveCard.includes("天后") && !archiveCard.includes("已公布"),
  hasRail: fedRailBlock(ed).includes('data-jump="baro-fed"') && fedRailBlock(ed).includes("下次 12/10"), empty: fedCard({ data: {} }) === "",
  overlay, banner: hawkCard.includes("刚公布决议结果") && hawkCard.includes("高于预期（偏鹰）"),
}));'''
    res = subprocess.run([NODE, "--input-type=module", "-e", script,
                          (Path(__file__).resolve().parents[2] / "web" / "js" / "fedwatch.js").as_uri(), str(payload)],
                         capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["hasCard"] and out["hasLink"] and out["hasScen"] and out["hasDotPlot"] and out["archiveClean"] and out["hasRail"] and out["empty"]
    assert out["overlay"]["surprise"] == "hawkish"
    assert out["overlay"]["actual"] == 4.5 and out["overlay"]["expected"] == 4.25
    assert out["banner"] is True


@pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")
def test_fedwatch_bars_sum_tail_and_dot_columns_short_count():
    """11-27 15:00 实例：<0.5% 的降息尾部并成一行（3.4+0.3 对上偏鸽 3.7%），远期年份 17 点要注明。"""
    fed = {
        "current": {"low": 3.75, "high": 4.0},
        "next_meeting": {"id": "2026-12", "time_bj": "2026-12-10 03:00", "release_at": "2026-12-09T19:00:00Z",
                         "outcomes": [{"key": "cut_50p", "bp": -50, "label": "降息 ≥50bp", "prob": 0.1},
                                      {"key": "cut_25", "bp": -25, "label": "降息 25bp", "prob": 0.2},
                                      {"key": "hold", "bp": 0, "label": "维持不变", "prob": 3.4},
                                      {"key": "hike_25", "bp": 25, "label": "加息 25bp", "prob": 94.2},
                                      {"key": "hike_50p", "bp": 50, "label": "加息 ≥50bp", "prob": 2.0}],
                         "consensus": {"key": "hike_25", "bp": 25, "label": "加息 25bp", "prob": 94.2,
                                       "target_low": 4.0, "target_high": 4.25}},
        "meetings": [{"id": "2026-12", "consensus_label": "加息 25bp", "consensus_prob": 94.2},
                     {"id": "2027-01", "time_bj": "2027-01-28 03:00", "consensus_label": "加息 25bp", "consensus_prob": 54.1}],
        "dot_plot": {"label": "2026年9月", "participants": 18, "columns": [
            {"key": "2026", "label": "2026", "median": 4.125, "dots": [[3.875, 2], [4.125, 12], [4.375, 4]]},
            {"key": "2028", "label": "2028", "median": 3.875, "dots": [[3.125, 4], [3.375, 1], [3.625, 3], [3.875, 5], [4.125, 4]]},
            {"key": "2029", "label": "2029", "median": 3.625, "dots": [[2.875, 1], [3.125, 4], [3.375, 2], [3.625, 7], [3.875, 3]]},
            {"key": "longer_run", "label": "长期", "median": 3.25, "dots": [[3.0, 18]]}]},
    }
    script = r'''
const { fedCard } = await import(process.argv[1]);
const html = fedCard({ data: { fed_rates: JSON.parse(process.argv[2]) } });
const bars = [...html.matchAll(/<span class="fb-p num">([\d.]+)%<\/span>/g)].map((m) => Number(m[1]));
console.log(JSON.stringify({ bars, tail: html.includes("降息（各档合计）"), path: html.includes("当次决议"),
  meta: (/<span class="fd-meta">([^<]*)<\/span>/.exec(html) || [])[1] || "" }));'''
    res = subprocess.run([NODE, "--input-type=module", "-e", script,
                          (Path(__file__).resolve().parents[2] / "web" / "js" / "fedwatch.js").as_uri(), json.dumps(fed)],
                         capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["bars"] == [94.2, 3.4, 2.0, 0.3] and out["tail"] and out["path"]
    assert out["meta"] == "2026年9月发布 · 18 位官员 · 2028 年、2029 年各 17 位给出预测"
