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
FEDWATCH_JS = ROOT / "web" / "js" / "fedwatch.js"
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
    "meetings": [{"id": "2026-12", "time_bj": "2026-12-10 03:00", "consensus_label": "加息 25bp", "consensus_prob": 95.5}],
}


def _visible_text(html: str) -> str:
    return re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", html))


def _fedwatch_html() -> dict:
    script = r'''
const { fedCard, fedRailBlock } = await import(process.argv[1]);
const fed = JSON.parse(process.argv[2]);
const ed = { data: { fed_rates: fed } };
const noKalshi = JSON.parse(JSON.stringify(fed));
delete noKalshi.next_meeting.kalshi_consensus;
console.log(JSON.stringify({
  card: fedCard(ed),
  rail: fedRailBlock(ed),
  noKalshi: fedCard({ data: { fed_rates: noKalshi } }),
}));'''
    res = subprocess.run([NODE, "--input-type=module", "-e", script, FEDWATCH_JS.as_uri(), json.dumps(FED, ensure_ascii=False)],
                         capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


@pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")
def test_fed_card_consensus_once_and_alternatives_only():
    card = _fedwatch_html()["card"]
    assert _visible_text(card).count("加息25bp95.5%") == 1
    hero_start = card.index('class="fed-hero"')
    bars_start = card.index('class="fed-bars"')
    assert "Polymarket · 北京时间 18:02" in card[hero_start:bars_start]
    assert "其余情景分布（与主流预期合计 100%）" in card
    bars = re.search(r'<ul class="fed-bars">(?P<bars>[\s\S]*?)</ul>', card)
    assert bars, "缺少其余情景概率条"
    assert "加息 25bp" not in bars.group("bars")
    assert "维持不变" in bars.group("bars") and "降息 25bp" in bars.group("bars")


@pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")
def test_fed_card_kalshi_spread_note_only_with_comparison():
    out = _fedwatch_html()
    note = "两家预测市场独立撮合，常见 1–3pp 价差"
    assert note in out["card"]
    assert note not in out["noKalshi"]


@pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")
def test_fed_rail_names_primary_source():
    rail = _fedwatch_html()["rail"]
    sub = re.search(r'<span class="fr-sub">(?P<sub>[\s\S]*?)</span>', rail)
    assert sub and "现行 3.75%–4.00% · Polymarket" in sub.group("sub")


def test_data_notes_calendar_names_prediction_market_source():
    note = build_data_notes({"calendar": {}, "fed_rates": FED}, "pm", now=NOW)["calendar"]
    assert "（Polymarket 概率 95.5%）" in note


def test_footer_lists_actual_ingested_sources():
    html = INDEX_HTML.read_text(encoding="utf-8")
    foot = re.search(r'<footer class="foot">(?P<foot>[\s\S]*?)</footer>', html)
    assert foot, "index.html 缺少页脚"
    text = foot.group("foot")
    expected = "数据来源：公开新闻报道、圣路易斯联储 FRED、纽约联储（EFFR）、美国财政部、中债登、德国央行、日本财务省、欧洲央行、Polymarket、Kalshi、新浪行情、东方财富、CoinGecko、panel.kangupiao.cn、USGS、GDACS、IMF PortWatch、宏观边际 MacroMargin（美联储鹰鸽指数）"
    assert expected in text
    for missing in ("CME FedWatch", "Wind"):
        assert missing not in text
    assert "<!-- dev-modulepreload:start -->" in html and "<!-- dev-modulepreload:end -->" in html
