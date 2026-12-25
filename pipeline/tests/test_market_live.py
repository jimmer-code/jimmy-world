"""实时大盘采集器（market_live.py）与前端纯函数（marketlive.js 概要 / 出卡、util.js 早晚两期）。"""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from jworld import market_live as ml

WEB = Path(__file__).resolve().parents[2] / "web" / "js"


def utc(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


CN_LINE = ('v_sh000001="1~上证指数~000001~3548.37~3538.95~3567.84~493526296~0~0~0.00~0~0.00~0~0.00~0~0.00~0~0.00~0~0.00~0~0.00'
           '~0~0.00~0~0.00~0~0.00~0~~20261124161427~9.42~0.27~3585.22~3539.01~3548.37/493526296/771861010309~493526296";')
US_LINE = ('v_usIXIC="200~纳斯达克~.IXIC~23747.47~24089.56~23745.86~4919424834~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0'
           '~~2026-11-24 13:32:39~-342.09~-1.42~23884.74~23455.84~USD";')


def test_quote_rows_convert_to_beijing_time():
    q = ml.parse_quotes(CN_LINE + "\n" + US_LINE)
    cn = ml.quote_row("sse", "上证指数", q["sh000001"], "cn")
    assert cn["price"] == 3548.37 and cn["prev_close"] == 3538.95 and cn["change_pct"] == 0.27
    assert cn["time_bj"] == "2026-11-24 16:14"
    us = ml.quote_row("ndx", "纳斯达克", q["usIXIC"], "us")
    assert us["change_pct"] == -1.42 and us["high"] == 23884.74
    assert us["time_bj"] == "2026-11-25 02:32"            # 美东 13:32 = 北京次日 02:32
    assert ml.quote_row("x", "x", None, "cn") is None


@pytest.mark.parametrize("now, day, want", [
    ("2026-11-25T01:20:00", "2026-11-24", "pre"),      # 北京 09:20
    ("2026-11-25T02:00:00", "2026-11-25", "open"),     # 10:00
    ("2026-11-25T04:00:00", "2026-11-25", "lunch"),    # 12:00
    ("2026-11-25T07:10:00", "2026-11-25", "closed"),   # 15:10
    ("2026-11-25T02:00:00", "2026-11-24", "closed"),   # 10:00 行情还是昨天：休市
    ("2026-11-28T02:00:00", "2026-11-27", "closed"),   # 周六
])
def test_cn_session(now, day, want):
    assert ml.cn_session(utc(now), day) == want


@pytest.mark.parametrize("now, day, want", [
    ("2026-11-24T18:00:00", "2026-11-24", "open"),     # 美东 13:00
    ("2026-11-24T21:30:00", "2026-11-24", "closed"),   # 16:30
    ("2026-11-24T12:00:00", "2026-11-23", "pre"),      # 07:00
    ("2026-11-26T15:00:00", "2026-11-25", "closed"),   # 感恩节 10:00 行情还是前一天
])
def test_us_session(now, day, want):
    assert ml.us_session(utc(now), day) == want


def test_minutes_and_hours():
    assert ml.cn_minute_index("0930") == 0 and ml.cn_minute_index("1130") == 120
    assert ml.cn_minute_index("1300") == 120 and ml.cn_minute_index("1500") == 240
    assert ml.cn_minute_index("1200") is None
    doc = {"data": {"sh000001": {"data": {"data": [f"{h:02d}{m:02d} {3500 + i} 1 1" for i, (h, m) in
                                                   enumerate([(9, 30), (9, 31), (9, 35), (9, 37)])]}}}}
    assert ml.parse_minutes(doc, "sh000001", "cn") == [[0, 3500.0], [5, 3502.0], [7, 3503.0]]   # 5 分钟抽点 + 最后一点
    assert ml.hours_bj("us", "2026-11-24") == ["22:30", "05:00"] and ml.hours_bj("us", "2026-07-01") == ["21:30", "04:00"]
    assert ml.close_bj("us", "2026-11-24") == "2026-11-25 05:00" and ml.close_bj("cn", "2026-11-24") == "2026-11-24 15:00"


def test_build_with_fake_sources(tmp_path, monkeypatch):
    nt = {"date": "2026-11-24", "time": "16:15", "session": "closed", "level": "off", "title": "没看到", "p": 0.109,
          "mkt": 16550.9, "mkt_delta": 1022.1, "pool": 900, "series": [{"t": "09:35", "amt": 109.4, "br": 2.49, "rel": 2.5, "idx": 3578.7, "spike": False, "cum": 1}]}
    path = tmp_path / "live.json"
    path.write_text(json.dumps(nt), encoding="utf-8")
    monkeypatch.setattr(ml, "NT_FILE", str(path))

    def fetch(url, headers=None):
        if "qt.gtimg.cn" in url:
            return (CN_LINE + "\n" + US_LINE).encode("gbk")
        code = url.rsplit("=", 1)[1]
        rows = ["0930 1 1", "0935 2 1"]
        return json.dumps({"data": {code: {"data": {"data": rows}}}}).encode()

    doc, sleep = ml.build(utc("2026-11-24T18:40:00"), fetch=fetch)   # 北京 02:40：美股盘中，A 股收盘
    assert doc["cn"]["session"] == "closed" and doc["us"]["session"] == "open" and sleep == ml.FAST
    assert doc["cn"]["turnover_bn"] == 16550.9            # 国家队与 A 股同一交易日才带成交额
    assert doc["nt"]["series"] == [{"t": "09:35", "amt": 109.4, "br": 2.49, "rel": 2.5, "idx": 3578.7, "spike": False}]
    assert "pool" not in doc["nt"]
    assert doc["us"]["indices"][0]["spark"] == [[0, 1.0], [5, 2.0]]
    out = tmp_path / "market-live.json"
    ml.write_atomic(str(out), doc)
    assert json.loads(out.read_text(encoding="utf-8"))["asof"] == "2026-11-24T18:40:00Z"


JS = r"""
const mk = await import(process.argv[1]);
const d = await import(process.argv[2]);
const up = [[0, 100], [30, 99.6], [60, 100.5], [120, 101.2], [200, 101.9], [240, 102]];
const fade = [[0, 101], [20, 102], [60, 101.5], [120, 100.6], [200, 100.3], [240, 100.4]];
const doc = (cn, us, asof = "2026-11-25T00:00:00Z") => ({ asof,
  cn: { session: cn, trade_date: "2026-11-24", quote_time_bj: "2026-11-24 15:00", span: 240, indices: [{ id: "sse", name: "上证指数", price: 3548, prev_close: 3539, change_pct: 0.27, spark: up }] },
  us: { session: us, trade_date: "2026-11-24", quote_time_bj: "2026-11-25 05:00", span: 390, indices: [{ id: "spx", name: "标普500", price: 7200, prev_close: 7237, change_pct: -0.5, spark: fade }] } });
const now = Date.parse("2026-11-25T00:01:00Z");
const ed = { data: { ashare: { trade_date: "2026-11-24", session: "closed", indices: [{ id: "sse", name: "上证指数", price: 3500, change_pct: 0 }] }, markets: { indices: [{ id: "spx", name: "标普500", iso: "USA", price: 7100, change_pct: 0 }] } } };
console.log(JSON.stringify({
  isLiveOpen: mk.marketIsLive(doc("open", "closed"), now),
  isLiveClosed: mk.marketIsLive(doc("closed", "closed"), now),
  isLiveStale: mk.marketIsLive(doc("open", "closed"), now + 20 * 60e3),
  waitOpen: d.marketWait(doc("open", "closed"), now),
  waitClosed: d.marketWait(doc("closed", "closed"), now),
  waitStale: d.marketWait(doc("open", "closed"), now + 20 * 60e3),
  cnLiveHtml: mk.ashareHTML(ed, doc("open", "closed"), now),
  cnPastHtml: mk.ashareHTML(ed, null, now),
  usLiveHtml: mk.usHTML(ed, doc("closed", "open"), now),
  usPastHtml: mk.usHTML(ed, null, now),
  tickerLive: mk.tickerHTML(ed, doc("open", "open"), now),
}));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="需要 node 跑前端纯函数")
def test_frontend_market_card_and_two_editions():
    res = subprocess.run(["node", "--input-type=module", "-e", JS, (WEB / "markets.js").as_uri(), (WEB / "data.js").as_uri()],
                         capture_output=True, text=True, timeout=30, check=True)
    out = json.loads(res.stdout)
    assert out["isLiveOpen"] is True
    assert out["isLiveClosed"] is False
    assert out["isLiveStale"] is False
    assert out["waitOpen"] == 30_000
    assert out["waitClosed"] == 300_000
    assert out["waitStale"] == 300_000
    assert "3,548.00" in out["cnLiveHtml"] and "盘中" in out["cnLiveHtml"]
    assert "3,500.00" in out["cnPastHtml"] and "3,548.00" not in out["cnPastHtml"]
    assert "7,200.00" in out["usLiveHtml"] and "盘中" in out["usLiveHtml"]
    assert "7,100.00" in out["usPastHtml"] and "7,200.00" not in out["usPastHtml"]
    assert "3,548.00" in out["tickerLive"] and "7,200.00" in out["tickerLive"]
