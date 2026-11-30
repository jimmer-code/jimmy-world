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


def test_bj_basis_is_beijing_time():
    # 美股盘中：抓取时刻换北京时间；美股收盘：美东 16:00 → 北京次日 05:00
    now = utc("2026-11-24T17:06:00")
    assert layers._bj_basis("America/New_York", "intraday", "2026-11-24", now) == "2026-11-25 01:06"
    assert layers._bj_basis("America/New_York", "close", "2026-11-23", now) == "2026-11-24 05:00"
    assert layers._bj_basis("Asia/Shanghai", "close", "2026-11-24", now) == "2026-11-24 15:00"
    assert layers._bj_basis("America/New_York", None, "2026-11-24", now) is None
    assert layers.basis_tag({"bj_time": "2026-11-25 01:06", "session": "intraday"}) == "北京时间11月25日01:06盘中"
    # 旧版次没有 session / bj_time：按版次生成时刻推算（美东 08:28 开盘前 → 11/23 收盘）
    rows = layers.index_rows_at({"indices": [{"id": "ndx", "name": "纳斯达克", "price": 24089.56, "change_pct": 6.51}]},
                                utc("2026-11-24T13:28:58"))
    assert layers.basis_tag(rows[0]) == "北京时间11月24日05:00收盘"


def test_fact_indices_carry_date_and_session():
    markets = {"indices": [
        {"id": "ndx", "name": "纳斯达克", "price": 23603.2, "change_pct": -2.02, "trade_date": "2026-11-24", "session": "intraday",
         "bj_time": "2026-11-25 01:06"},
        {"id": "sh", "name": "上证指数", "price": 3912.5, "change_pct": 0.31, "trade_date": "2026-11-25", "session": "close",
         "bj_time": "2026-11-25 15:00"},
        {"id": "old", "name": "旧数据", "price": 100.0, "change_pct": 0.1, "trade_date": "2026-11-25"},
        {"id": "none", "name": "没价格", "price": None},
    ]}
    rows = layers._fact_indices(markets)
    texts = {r["id"]: r["text"] for r in rows}
    assert "none" not in texts
    assert texts["ndx"].endswith("（北京时间11月25日01:06盘中）") and "23603.2" in texts["ndx"]
    assert texts["sh"].endswith("（北京时间11月25日15:00收盘）")
    assert texts["old"] == "旧数据上涨 0.1% 至 100 点"          # 没有口径就不写，不武断写收盘、不写当地日期
    # fact_view 把这些口径带进事实清单（闸门与提示词共用）
    view = validate.fact_view({"derived_facts": {"index_facts": rows}})
    assert any("北京时间11月25日01:06盘中" in line for line in view["lines"])
    assert view["indices"]["ndx"]["basis"] == "北京时间11月25日01:06盘中"


# ---------------------------------------------------------------- 时间口径闸门（检查 9–11）
NDX_FACTS = [{"id": "ndx", "name": "纳斯达克", "change_pct": -2.02, "basis": "北京时间11月25日01:06盘中"},
             {"id": "dji", "name": "道琼斯", "change_pct": 0.47, "basis": "北京时间11月25日01:06盘中"}]


def test_annotate_index_basis():
    text, n = validate.annotate_index_basis("美股道指涨0.47%与纳指跌2.02%背离。纳斯达克指数跌2.02%。", NDX_FACTS)
    assert n == 2
    assert text == "美股道指（北京时间11月25日01:06盘中）涨0.47%与纳指跌2.02%背离。纳斯达克指数（北京时间11月25日01:06盘中）跌2.02%。"
    # 已写时间、幅度对不上的不动
    for src in ("纳指11月23日收盘涨6.51%。", "纳指涨6.51%。", "纳指盘中跌2.02%。"):
        assert validate.annotate_index_basis(src, NDX_FACTS) == (src, 0)


@pytest.mark.parametrize("src, check", [
    ("黄仁勋复职效应延续，纳指涨6.51%；听证在即。", "index_basis"),
    ("纳指大涨，科技股领涨。", "index_basis"),
    ("复职消息令英伟达市值单日增加近1万亿美元。", "cap_basis"),
    ("芯片股先涨后崩、新兴市场八连跌入熊；美封堵芯片漏洞。", "streak_basis"),
    ("费半一度跌7%、新兴市场八连跌入熊。", "streak_basis"),     # 限定词在别的分句里不算
])
def test_basis_checks_flag(src, check):
    view = {"indices": validate.index_view(NDX_FACTS)}
    assert check in [c for c, _ in validate.find_violations(src, view)]


@pytest.mark.parametrize("src", [
    "纳指（北京时间11月24日05:00收盘）涨6.51%。",
    "纳指跌2.02%。",
    "英伟达市值盘中一度单日增加近1万亿美元。",
    "新兴市场早盘终结八连跌，尾盘再度转熊。",
    "韩股此前八连跌。",
])
def test_basis_checks_pass(src):
    view = {"indices": validate.index_view(NDX_FACTS)}
    assert not [c for c, _ in validate.find_violations(src, view) if c.endswith("_basis")]


def test_history_notes_get_their_own_edition_basis():
    from jworld import edition
    old = {"id": "2026-11-24-21", "generated": "2026-11-24T13:28:58Z", "threads": [],
           "data": {"markets": {"indices": [{"id": "ndx", "name": "纳斯达克", "price": 24089.56, "change_pct": 6.51}]}}}
    prev = {"id": "2026-11-25-00", "generated": "2026-11-24T17:06:00Z",
            "data": {"derived_facts": {"index_facts": NDX_FACTS}},
            "threads": [{"id": "ai", "note": "芯片股先涨后崩、新兴市场八连跌入熊。",
                         "history": [{"edition": "2026-11-24-21", "note": "复职效应延续，纳指涨6.51%。"}]}]}
    threads = [{"id": "ai", "note": "新一版"}]
    edition.apply_thread_history(threads, prev, "2026-11-25-06", "2026-11-24T22:05:00Z",
                                 load_edition=lambda eid: old if eid == old["id"] else None)
    # 上一版那句「八连跌入熊」过不了口径检查 → 不进往期；更早那条按它自己那一版补口径
    assert threads[0]["history"] == [{"edition": "2026-11-24-21", "note": "复职效应延续，纳指（北京时间11月24日05:00收盘）涨6.51%。"}]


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
  bj_intraday: b.mkSub({ trade_date: "2026-11-24", session: "intraday", bj_time: "2026-11-25 01:06" }, "2026-11-25"),
  bj_close: b.mkSub({ trade_date: "2026-11-24", session: "close", bj_time: "2026-11-25 05:00" }, "2026-11-25"),
  legacy_other_day: b.mkSub({ trade_date: "2026-11-24" }, "2026-11-25"),
  legacy_same_day: b.mkSub({ trade_date: "2026-11-25" }, "2026-11-25"),
  no_date: b.mkSub({ session: "close" }, "2026-11-25"),
  cp_mandeb: u.cpShort({ name: "Bab el-Mandeb Strait" }),
  cp_hormuz: u.cpShort({ name: "Strait of Hormuz" }),
  pulse: b.renderPulse({
    id: "2026-11-25-09", generated: "2026-11-25T01:19:00Z",
    data: {
      ashare: { trade_date: "2026-11-24", session: "prev_close", indices: [{ id: "sse", price: 3548.37, change_pct: 0.27 }] },
      markets: { asof: "2026-11-25T01:19:00Z",
        indices: [
          { id: "spx", name: "标普500", price: 6600, change_pct: -1, trade_date: "2026-11-24", session: "close", bj_time: "2026-11-25 05:00" },
          { id: "ndx", name: "纳斯达克", price: 23700, change_pct: -1.4, trade_date: "2026-11-24", session: "close", bj_time: "2026-11-25 05:00" },
        ],
        commodities: [
          { id: "brent", name: "布伦特原油", price: 86.5, change_pct: -0.2, trade_date: "2026-11-25" },
          { id: "gold", name: "黄金", price: 4100, change_pct: 0.4 },
          { id: "gold_cny", name: "上海黄金", price: 784.93, change_pct: 0.12, unit: "元/克", trade_date: "2026-11-25" },
        ] },
      fx: { asof: "2026-11-25T01:19:00Z", usd: [{ code: "CNY", name: "人民币", rate: 6.66, change_pct: 0.1, date: "2026-11-25" }] },
      yields: { US: { date: "2026-11-24", curve: [["10Y", 10, 4.92]] } },
    },
  }, null),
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
    assert out["bj_intraday"] == "11/25 01:06 盘中"   # 有 bj_time 一律按北京时间写
    assert out["bj_close"] == "11/25 05:00 收盘"
    assert out["legacy_other_day"] == "11/24"      # 旧数据没有 session：只写日期，不写收盘
    assert out["legacy_same_day"] == "11/25"   # 当天也标日期，历史版次不留空白
    assert out["no_date"] == ""
    assert out["cp_mandeb"] == "曼德海峡"       # 两字专名保留通名，不截成「曼德」
    assert out["cp_hormuz"] == "霍尔木兹"
    pulse = out["pulse"]
    assert "11/24 收盘" in pulse                 # 上证（prev_close）带明确交易日
    assert "11/25 05:00 收盘" in pulse           # 美股指数按北京时间口径
    assert "11/25" in pulse                      # 原油 / 上海黄金 trade_date
    assert "784.9 元/克" in pulse                # 脉搏条优先展示国内黄金价格
    assert "4,100 美元/盎司" not in pulse         # 有上海黄金时不再用美元金价代替
    assert "11/25 09:19" in pulse                # 美元人民币退回 asof 北京时间
    assert "11/24" in pulse                      # 美债 10 年期日期
    assert out["hist_09"] == "11/24 09:00" and out["hist_21"] == "11/24 21:00"
    assert out["hist_legacy"] == "11/20 早报"
    assert out["compact"] == "11/24 早报"            # 原有紧凑格式不变


@pytest.mark.parametrize("src", [
    "11月24日美股开盘，标普500指数低开0.90%，道指跌0.20%，纳指跌1.43%。",   # 日期在前一分句，整句有效
    "上周五该指数较6月高点回落逾20%，已进入熊市。",
    "纳指跌2%。",                                                          # 按文字小数位四舍五入算一致
])
def test_basis_checks_dated_or_rounded(src):
    view = {"indices": validate.index_view(NDX_FACTS)}
    assert not [c for c, _ in validate.find_violations(src, view) if c.endswith("_basis")]
