"""美联储鹰鸽指数数据层（宏观边际 MacroMargin 公开 JSON）：解析、契约、失败回退与前端纯函数渲染。"""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from jworld import layers
from jworld.layers.fed_hawk_dove import fed_hawk_dove, parse_hawk_dove
from jworld.validation.schema import validate_edition

from testdata import make_edition

NOW = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
DOC = {
    "schema": "macromargin.fed-hawk-dove/v1",
    "asOf": "2026-11-23",
    "latest": {"date": "2026-11-23", "index": 3.19, "stance": "鹰", "dispersion": 1.65, "flow": 2.69,
               "lastMeeting": {"date": "2026-10-28", "decision": "hold", "index": 2.61},
               "changeSinceLastMeeting": 0.58, "nextMeeting": "2026-12-09"},
    "series": [
        {"date": "2007-10-15", "sepRiskBalance": -0.3},                       # 无 index 的行跳过
        {"date": "2025-06-01", "index": -1.5, "dispersion": 2.4, "basis": "speech"},  # 超过一年，不进 history
        {"date": "2025-12-10", "index": -0.74, "basis": "speech", "fomcMeeting": -0.5, "decision": "cut", "decisionBp": 25},
        {"date": "2026-09-16", "index": 2.18, "basis": "speech", "fomcMeeting": 2.37, "decision": "hike", "decisionBp": 25},
        {"date": "2026-10-28", "index": 2.68, "basis": "speech", "fomcMeeting": 2.62, "decision": "hold"},
        {"date": "2026-11-23", "index": 3.19, "dispersion": 1.65, "basis": "speech", "flow": 2.69},
        {"date": "bad", "index": 9},
    ],
}


def test_parse_keeps_latest_and_trims_history():
    hd = parse_hawk_dove(json.dumps(DOC, ensure_ascii=False).encode(), now=NOW)
    assert hd["date"] == "2026-11-23" and hd["index"] == 3.19 and hd["stance"] == "hawkish"
    assert hd["flow"] == 2.69 and hd["dispersion"] == 1.65
    assert hd["last_meeting"] == {"date": "2026-10-28", "decision": "hold", "index": 2.61}
    assert hd["change_since_meeting"] == 0.58 and hd["next_meeting"] == "2026-12-09"
    assert hd["history"] == [["2025-12-10", -0.74], ["2026-09-16", 2.18], ["2026-10-28", 2.68], ["2026-11-23", 3.19]]
    assert hd["decisions"] == [{"date": "2025-12-10", "decision": "cut", "bp": 25},
                               {"date": "2026-09-16", "decision": "hike", "bp": 25},
                               {"date": "2026-10-28", "decision": "hold", "bp": 0}]
    assert hd["asof"] == "2026-11-30T12:00:00Z" and hd["url"].startswith("https://ocmacro.com/")


def test_parse_falls_back_to_series_when_latest_is_stale_or_missing():
    doc = {**DOC, "latest": {"date": "2026-11-01", "index": 9.9}}
    hd = parse_hawk_dove(doc, now=NOW)
    # latest 与 series 末条日期对不上：用 series 末条，较上次会议变化按会议前最后一个读数确定性算
    assert hd["index"] == 3.19 and hd["dispersion"] == 1.65
    assert hd["last_meeting"] == {"date": "2026-10-28", "decision": "hold", "index": 2.18}
    assert hd["change_since_meeting"] == 1.01 and hd["next_meeting"] is None
    assert parse_hawk_dove(b"not json") is None
    assert parse_hawk_dove({"series": [{"date": "2026-11-01"}]}) is None


def test_fetch_failure_returns_none_and_runner_falls_back(monkeypatch):
    def boom(*_a, **_k):
        raise TimeoutError("down")
    monkeypatch.setattr(layers, "get", boom)
    assert fed_hawk_dove() is None
    prev = parse_hawk_dove(DOC, now=NOW)
    monkeypatch.setattr(layers, "LAYERS", [layers.LayerSpec("fed_hawk_dove", fed_hawk_dove, "dict")])
    out = layers.fetch_layers(log=False, prev_data={"fed_hawk_dove": prev}, cache_dir="off")
    assert out["fed_hawk_dove"] == prev


def test_schema_accepts_and_rejects():
    ed = make_edition()
    ed["data"]["fed_hawk_dove"] = parse_hawk_dove(DOC, now=NOW)
    assert not [e for e in validate_edition(ed) if "fed_hawk_dove" in e]
    ed["data"]["fed_hawk_dove"] = {"index": "高", "history": []}
    assert any("fed_hawk_dove" in e for e in validate_edition(ed))
    ed["data"]["fed_hawk_dove"] = []
    assert any("fed_hawk_dove" in e for e in validate_edition(ed))


NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")
def test_hawk_dove_rendered_inside_fed_card():
    fed = {"current": {"low": 3.75, "high": 4.0},
           "next_meeting": {"id": "2026-12", "time_bj": "2026-12-10 03:00", "release_at": "2026-12-09T19:00:00Z",
                            "outcomes": [{"key": "hike_25", "bp": 25, "label": "加息 25bp", "prob": 94.2}],
                            "consensus": {"key": "hike_25", "bp": 25, "label": "加息 25bp", "prob": 94.2}},
           "meetings": []}
    hd = parse_hawk_dove(DOC, now=NOW)
    dove = {**hd, "index": -2.4, "change_since_meeting": -0.3}
    script = r'''
const { fedCard } = await import(process.argv[1]);
const { hawkDoveHtml } = await import(process.argv[2]);
const [fed, hd, dove] = JSON.parse(process.argv[3]);
const card = fedCard({ data: { fed_rates: fed, fed_hawk_dove: hd } });
const plain = fedCard({ data: { fed_rates: fed } });
const d = hawkDoveHtml(dove);
console.log(JSON.stringify({
  inCard: card.includes("官员鹰鸽指数") && card.includes("+3.19") && card.includes("偏鹰") && card.includes("has-dots"),
  stats: card.includes("较 10月28日议息会议") && card.includes("+0.58") && card.includes("官员分歧"),
  chart: card.includes("hd-svg") && card.includes("hd-mk is-hike") && card.includes("hd-mk is-cut"),
  credit: card.includes("鹰鸽指数来源：宏观边际 MacroMargin") && card.includes("ocmacro.com"),
  plain: !plain.includes("官员鹰鸽指数") && !plain.includes("has-dots") && !plain.includes("fed-right"),
  dove: d.includes("−2.40") && d.includes("偏鸽") && d.includes("−0.30"),
  empty: hawkDoveHtml(null) === "" && hawkDoveHtml({ index: "x" }) === "",
}));'''
    web = Path(__file__).resolve().parents[2] / "web" / "js"
    res = subprocess.run([NODE, "--input-type=module", "-e", script, (web / "fedwatch.js").as_uri(), (web / "hawkdove.js").as_uri(),
                          json.dumps([fed, hd, dove], ensure_ascii=False)], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    assert all(json.loads(res.stdout).values()), res.stdout
