"""Issue #10：股指盘中/收盘口径、指数点位误带 % 的闸门、前端标签（node 跑纯函数）。"""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from jworld import layers, validate
from testdata import make_edition

WEB = Path(__file__).resolve().parents[2] / "web" / "js"


def utc(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- 交易时段判定
def test_session_ny_intraday():
    # 2026-11-24 周二 15:00 UTC = 纽约 10:00，盘中
    assert layers._exchange_session("America/New_York", utc("2026-11-24T15:00:00"), "2026-11-24") == ("intraday", "2026-11-24")
    # 行情缺日期也按当地今天
    assert layers._exchange_session("America/New_York", utc("2026-11-24T15:00:00"), None) == ("intraday", "2026-11-24")


def test_session_ny_after_close_and_premarket():
    # 纽约 17:00 收盘后
    assert layers._exchange_session("America/New_York", utc("2026-11-24T22:00:00"), "2026-11-24") == ("close", "2026-11-24")
    # 纽约 08:00 开盘前、缺日期 → 补成上一个交易日
    assert layers._exchange_session("America/New_York", utc("2026-11-24T13:00:00"), None) == ("close", "2026-11-23")


def test_session_weekend_and_older_trade_date():
    # 2026-11-28 周六：缺日期回退到周五
    assert layers._exchange_session("America/New_York", utc("2026-11-28T16:00:00"), None) == ("close", "2026-11-27")
    # 周一开盘时段内，但行情还是上周五的（数据源没更新）→ 不能叫盘中
    assert layers._exchange_session("America/New_York", utc("2026-11-30T15:00:00"), "2026-11-27") == ("close", "2026-11-27")


def test_session_asia_and_europe_hours():
    # 北京 2026-11-25 10:00（UTC 02:00）：上证盘中；伦敦凌晨 → 收盘、补昨天
    assert layers._exchange_session("Asia/Shanghai", utc("2026-11-25T02:00:00"), "2026-11-25")[0] == "intraday"
    assert layers._exchange_session("Europe/London", utc("2026-11-25T02:00:00"), None) == ("close", "2026-11-24")
    # 伦敦 10:00 盘中
    assert layers._exchange_session("Europe/London", utc("2026-11-25T10:00:00"), "2026-11-25")[0] == "intraday"
    # 未知时区不报错
    assert layers._exchange_session("Nowhere/Zone", utc("2026-11-25T10:00:00"), "2026-11-25") == ("close", "2026-11-25")


def test_fact_indices_carry_date_and_session():
    markets = {"indices": [
        {"id": "ndx", "name": "纳斯达克", "price": 23603.2, "change_pct": -2.02, "trade_date": "2026-11-24", "session": "intraday"},
        {"id": "sh", "name": "上证指数", "price": 3912.5, "change_pct": 0.31, "trade_date": "2026-11-25", "session": "close"},
        {"id": "old", "name": "旧数据", "price": 100.0, "change_pct": 0.1, "trade_date": "2026-11-25"},
        {"id": "none", "name": "没价格", "price": None},
    ]}
    rows = layers._fact_indices(markets)
    texts = {r["id"]: r["text"] for r in rows}
    assert "none" not in texts
    assert texts["ndx"].endswith("（当地 11月24日盘中）") and "23603.2" in texts["ndx"]
    assert texts["sh"].endswith("（当地 11月25日收盘）")
    assert texts["old"].endswith("（当地 11月25日）")          # 没有 session 不武断写收盘
    # fact_view 把这些口径带进事实清单（闸门与提示词共用）
    view = validate.fact_view({"derived_facts": {"index_facts": rows}})
    assert any("11月24日盘中" in line for line in view["lines"])


# ---------------------------------------------------------------- 点位误带 %
@pytest.mark.parametrize("src, want", [
    ("美元指数跌0.49%至103.82%。", "美元指数跌0.49%至103.82。"),
    ("标普500涨1.2%，收于7,174.5%。", "标普500涨1.2%，收于7,174.5。"),
    ("纳斯达克收报23603.2％", "纳斯达克收报23603.2"),
])
def test_fix_index_percent_strips_points(src, want):
    out, n = validate.fix_index_percent(src)
    assert out == want and n == 1


@pytest.mark.parametrize("src", [
    "美国10年期国债收益率升至4.92%。",
    "沪指涨幅扩大至1.5%。",
    "恒指报涨2.3%。",
    "日经225跌至49%",          # 数值太小，不像点位，不动
])
def test_fix_index_percent_leaves_real_percentages(src):
    assert validate.fix_index_percent(src) == (src, 0)


def test_gate_strips_index_percent_in_story():
    doc = make_edition()
    story = doc["stories"][0]
    story["brief"] = "美元指数跌0.49%至103.82%，非美货币普涨。"
    report = validate.apply_fact_gate(doc)
    assert story["brief"] == "美元指数跌0.49%至103.82，非美货币普涨。"
    assert report["found"] >= 1 and report["fixed"] >= 1


# ---------------------------------------------------------------- 前端：盘中/收盘标签、往期时段
JS_CASES = r"""
const b = await import(process.argv[1]);
const u = await import(process.argv[2]);
console.log(JSON.stringify({
  intraday: b.mkSub({ trade_date: "2026-11-24", session: "intraday" }, "2026-11-25"),
  close: b.mkSub({ trade_date: "2026-11-24", session: "close" }, "2026-11-25"),
  legacy_other_day: b.mkSub({ trade_date: "2026-11-24" }, "2026-11-25"),
  legacy_same_day: b.mkSub({ trade_date: "2026-11-25" }, "2026-11-25"),
  no_date: b.mkSub({ session: "close" }, "2026-11-25"),
  hist_09: u.editionLabel("2026-11-24-09", { clock: true }),
  hist_21: u.editionLabel("2026-11-24-21", { clock: true }),
  hist_legacy: u.editionLabel("2026-11-20-am", { clock: true }),
  compact: u.editionLabel("2026-11-24-09", { compact: true }),
}));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="需要 node 跑前端纯函数")
def test_frontend_session_and_history_labels():
    res = subprocess.run(["node", "--input-type=module", "-e", JS_CASES,
                          (WEB / "barometer.js").as_uri(), (WEB / "util.js").as_uri()],
                         capture_output=True, text=True, timeout=30, check=True)
    out = json.loads(res.stdout)
    assert out["intraday"] == "11/24 盘中"
    assert out["close"] == "11/24 收盘"
    assert out["legacy_other_day"] == "11/24"      # 旧数据没有 session：只写日期，不写收盘
    assert out["legacy_same_day"] == ""
    assert out["no_date"] == ""
    assert out["hist_09"] == "11/24 09:00" and out["hist_21"] == "11/24 21:00"
    assert out["hist_legacy"] == "11/20 早报"
    assert out["compact"] == "11/24 早报"            # 原有紧凑格式不变
