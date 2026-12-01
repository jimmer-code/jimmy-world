"""PR-5 回归：相对时间闸门、新浪非行业分类过滤、国家队概率文案。"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from jworld.layers.ashare import _sina_sector_rows
from jworld.validation.rules import _check_relative_time, find_violations

ROOT = Path(__file__).resolve().parents[2]
# 2026-12-01 18:00 线上版次的全部故事文字字段与 data_notes 原文（只摘文字，不含数据层）
EDITION_TEXT = Path(__file__).parent / "fixtures" / "edition-2026-12-01-18-text.json"
MARKETLIVE_JS = ROOT / "web" / "js" / "marketlive.js"
NODE = shutil.which("node")
STORY_FIELDS = ("title", "brief", "why", "market_reaction", "watch_next")


@pytest.mark.parametrize("text, word", [
    ("会谈定在约两周后举行。", "约两周"),
    ("此访距峰会不到两周。", "不到两周"),
    ("就在黄仁勋出席作证的前一天发布。", "前一天"),
    ("美联储明天公布利率决议。", "明天"),
    ("双方计划下周重启谈判。", "下周"),
])
def test_relative_time_flags_unanchored_words(text, word):
    hits = _check_relative_time(text, {})
    assert [check for check, _ in hits] == ["relative_time"]
    assert f"「{word}」" in hits[0][1]


@pytest.mark.parametrize("text", [
    "美联储将于12月2日（明天）公布利率决议。",
    "市场定价加息25bp概率95.5%、较昨日+0.1个百分点。",
    "新规自2027年1月1日起施行。",
    "白令海峡近7天日均0.4艘，前4周日均1.7艘（-76%）。",
    "经济进入下周期的判断仍有分歧。",
])
def test_relative_time_exempts_anchored_or_comparative_text(text):
    assert _check_relative_time(text, {}) == []


def test_real_edition_flags_only_stories_27_and_28():
    doc = json.loads(EDITION_TEXT.read_text(encoding="utf-8"))
    assert len(doc["stories"]) == 29 and len(doc["data_notes"]) == 7
    hits = {}
    for index, story in enumerate(doc["stories"]):
        for field in STORY_FIELDS:
            words = [detail for check, detail in find_violations(story[field], {}) if check == "relative_time"]
            if words:
                hits[(index, field)] = words
    for key, value in doc["data_notes"].items():
        assert not [hit for hit in find_violations(value, {}) if hit[0] == "relative_time"], key

    assert set(hits) == {(27, "why"), (28, "brief"), (28, "why")}
    assert "「不到两周」" in hits[(27, "why")][0]
    assert "「约两周」" in hits[(28, "brief")][0]
    assert "「前一天」" in hits[(28, "why")][0]


def _sina_payload(*rows: str) -> bytes:
    body = ",".join(f'"{row.split(",")[0]}":"{row}"' for row in rows)
    return f"var S_Finance_bankuai_sinaindustry = {{{body}}}".encode("gbk")


def test_sina_sector_rows_drop_stock_classification_buckets():
    raw = _sina_payload(
        "new_cmyl,传媒娱乐,40,7.64,-0.26,-3.3426,1611713891,12813275263,sz000504,9.986,7.710,0.700,南华生物",
        "new_stock,次新股,155,69.70,-1.58,-2.2175,1123279546,63823082205,sh688827,12.158,116.880,12.670,钶锐锶",
        "new_ysjs,有色金属,72,16.12,0.20,1.2640,3065393872,52023522814,sh600111,10.009,35.830,3.260,北方稀土",
        "new_st,ST板块,120,3.10,-0.02,-0.9,1,1,sz000001,1.0,1.0,0.1,某ST",
    )
    rows = _sina_sector_rows(raw)
    assert [row["name"] for row in rows] == ["传媒娱乐", "有色金属"]
    assert rows[0] == {"name": "传媒娱乐", "change_pct": -3.34, "lead_stock": "南华生物", "lead_pct": 9.99}


NT_JS = r"""
const { marketLiveCard } = await import(process.argv[1]);
const cn = { session: "closed", trade_date: "2026-12-01", close_bj: "2026-12-01 15:00", span: 240,
  indices: [{ id: "sse", name: "上证指数", price: 3548, prev_close: 3539, change_pct: 0.27, spark: [[0, 3539], [240, 3548]] }] };
const card = (session) => marketLiveCard({ asof: "2026-12-01T08:00:00Z", asof_bj: "2026-12-01 16:00", cn,
  nt: { date: "2026-12-01", session, time: "10:30", level: "off", p: 0.06 } }, Date.parse("2026-12-01T08:01:00Z"));
console.log(JSON.stringify({ closed: card("closed"), lunch: card("lunch"), open: card("open") }));
"""


def _nt_text(html: str) -> str:
    block = html[html.index('<section class="ml-mk ml-nt">'):]
    return re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", block[:block.index('<ol class="nt-gauge">')]))


@pytest.mark.skipif(NODE is None, reason="需要 node 跑前端纯函数")
def test_national_team_probability_reads_as_one_sentence():
    res = subprocess.run([NODE, "--input-type=module", "-e", NT_JS, MARKETLIVE_JS.as_uri()],
                         capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    cards = json.loads(res.stdout)
    assert _nt_text(cards["closed"]) == "国家队盘面判断：没看到收盘6%今日进场概率（收盘定稿）"
    assert _nt_text(cards["lunch"]) == "国家队盘面判断：没看到午间休市6%今日进场概率（午间休市）"
    assert _nt_text(cards["open"]) == "国家队盘面判断：没看到截至10:306%截至目前进场概率"
    assert all("可能性" not in _nt_text(html) for html in cards.values())
