"""PR-2 美联储卡片去重、来源标注与页脚来源清单契约。"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from jworld.data_notes import build_data_notes

ROOT = Path(__file__).resolve().parents[2]
MACRO_JS = ROOT / "web" / "js" / "macro.js"
INDEX_HTML = ROOT / "web" / "index.html"
NODE = shutil.which("node")
NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)

FED = {
    "asof": "2026-12-01T10:02:00Z",
    "source": "polymarket",
    "source_label": "Polymarket",
    "current": {"low": 3.75, "high": 4.0},
    "next_meeting": {
        "id": "2026-12",
        "time_bj": "2026-12-10 03:00",
        "release_at": "2026-12-09T19:00:00Z",
        "outcomes": [
            {"key": "cut_25", "bp": -25, "label": "降息 25bp", "prob": 1.5},
            {"key": "hold", "bp": 0, "label": "维持不变", "prob": 2.8},
            {"key": "hike_25", "bp": 25, "label": "加息 25bp", "prob": 95.5},
            {"key": "hike_50p", "bp": 50, "label": "加息 ≥50bp", "prob": 0.2},
        ],
        "consensus": {"key": "hike_25", "bp": 25, "label": "加息 25bp", "prob": 95.5,
                      "target_low": 4.0, "target_high": 4.25},
        "scenarios": {},
        "kalshi_consensus": {"key": "hike_25", "label": "加息 25bp", "prob": 93.1},
    },
    "meetings": [{"id": "2026-12", "date": "2026-12-10", "time_bj": "2026-12-10 03:00", "consensus_label": "加息 25bp", "consensus_prob": 95.5}],
}


def _visible_text(html: str) -> str:
    return re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", html))


def _fed_html(fed_doc: dict | None = None) -> str:
    script = r'''
const { fedHTML } = await import(process.argv[1]);
const fed = JSON.parse(process.argv[2]);
console.log(fedHTML({ data: { fed_rates: fed } }));'''
    res = subprocess.run([NODE, "--input-type=module", "-e", script, MACRO_JS.as_uri(), json.dumps(fed_doc if fed_doc is not None else FED, ensure_ascii=False)],
                         capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return res.stdout


@pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")
def test_fed_card_consensus_once_and_alternatives_only():
    card = _fed_html()
    assert _visible_text(card).count("加息25bp95.5%") == 1
    assert '<div class="odd top">' in card
    assert "Polymarket" in card
    probs = [float(p) for p in re.findall(r'<span class="o-p num">([\d.]+)%</span>', card)]
    assert round(sum(probs), 1) == 100.0
    assert "维持不变" in card and "降息 25bp" in card


@pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")
def test_fed_card_kalshi_spread_note_only_with_comparison():
    with_decision = {**FED, "last_decision": {"date": "2026-10-28", "actual_label": "维持不变", "surprise_zh": "符合预期"}}
    card_with = _fed_html(with_decision)
    card_without = _fed_html(FED)
    assert "上次决议 10-28" in card_with and "维持不变" in card_with
    assert "上次决议" not in card_without


@pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")
def test_fed_rail_names_primary_source():
    card = _fed_html()
    assert "3.75–4.00%" in card
    assert "Polymarket" in card
    assert "12-10 03:00" in card


def test_data_notes_calendar_names_prediction_market_source():
    note = build_data_notes({"calendar": {}, "fed_rates": FED}, "pm", now=NOW)["calendar"]
    assert "（Polymarket 概率 95.5%）" in note


def test_footer_lists_actual_ingested_sources():
    html = INDEX_HTML.read_text(encoding="utf-8")
    foot = re.search(r'<footer class="foot">(?P<foot>[\s\S]*?)</footer>', html)
    assert foot, "index.html 缺少页脚"
    text = foot.group("foot")
    expected = "数据来源：公开新闻报道、圣路易斯联储 FRED、纽约联储（EFFR）、美国财政部、中债登、德国央行、日本财务省、欧洲央行、Polymarket、Kalshi、新浪行情、东方财富、CoinGecko、panel.kangupiao.cn、USGS、IMF PortWatch、宏观边际 MacroMargin（美联储鹰鸽指数）"
    assert expected in text
    for missing in ("CME FedWatch", "Wind", "GDACS"):
        assert missing not in text
