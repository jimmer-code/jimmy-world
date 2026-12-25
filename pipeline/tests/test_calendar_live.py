"""日程快轨：解析、回退、三态、surprise、财报季度校验、调度、原子写、macro_releases、前端合并与往期隔离。"""

import json
import shutil
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from jworld import calendar_live as cl
from jworld import layers, validate

UTC = timezone.utc
# 北京 2026-11-25 00:30：谘商会（11-24 23:00）已公布，PCE（11-25 21:30）未到
NOW = datetime(2026, 11, 24, 16, 30, tzinfo=UTC)
WEB_JS = Path(__file__).resolve().parents[2] / "web" / "js" / "livecal.js"


def ts(dt: datetime) -> int:
    return int(dt.timestamp())


def wscn_item(id_, when, title, importance=2, actual="", forecast="", previous="", country="US", ctype="FD", unit=""):
    return {"id": id_, "public_date": ts(when), "country_id": country, "title": title, "importance": importance,
            "calendar_type": ctype, "actual": actual, "forecast": forecast, "previous": previous, "revised": "", "unit": unit}


WSCN_DOC = {"code": 20000, "data": {"items": [
    wscn_item(15840, datetime(2026, 11, 24, 15, 0, tzinfo=UTC), "11月谘商会消费者信心指数", 3, "103.3", "92.1", "91.7"),
    wscn_item(15841, datetime(2026, 11, 24, 15, 0, tzinfo=UTC), "10月个人收入环比", 2, "0.4", "0.3", "0.2", unit="%"),   # 有高影响时不拿中影响凑数
    wscn_item(15901, datetime(2026, 11, 25, 13, 30, tzinfo=UTC), "10月核心PCE物价指数环比", 4, "", "0.3", "0.3", unit="%"),
    wscn_item(15902, datetime(2026, 11, 25, 13, 30, tzinfo=UTC), "11月21日当周首次申请失业救济人数(万人)", 3, "", "20", "20.3", unit="万人"),
    wscn_item(1, datetime(2026, 11, 24, 14, 0, tzinfo=UTC), "华为发布会", 4, ctype="FE", country="CN"),       # 事件不是数据
    wscn_item(2, datetime(2026, 11, 24, 14, 0, tzinfo=UTC), "德国Ifo", 3, "88", "87", "86", country="DE"),    # 国家不在范围
    wscn_item(3, datetime(2026, 11, 24, 14, 0, tzinfo=UTC), "美国低影响", 1, "1", "1", "1"),                 # importance < 2
    wscn_item(4, datetime(2026, 11, 23, 1, 0, tzinfo=UTC), "太早", 4, "1", "1", "1"),                       # 早于 now-12h
]}}


def fetcher(routes: dict):
    calls = []

    def fetch(url, headers=None):
        calls.append(url)
        for key, value in routes.items():
            if key in url:
                if isinstance(value, Exception):
                    raise value
                return value if isinstance(value, bytes) else json.dumps(value).encode()
        raise OSError(url)

    fetch.calls = calls
    return fetch


# ---------------------------------------------------------------- 数值、三态、surprise
@pytest.mark.parametrize("raw,expected", [
    ("0.3%", (0.3, 1)), ("220K", (220.0, 0)), ("$6.55", (6.55, 2)), ("($0.01)", (-0.01, 2)),
    ("-1,234.5", (-1234.5, 1)), ("", (None, 0)), (None, (None, 0)), ("n/a", (None, 0)), (1.45, (1.45, 2)),
])
def test_parse_num(raw, expected):
    assert cl.parse_num(raw) == expected


@pytest.mark.parametrize("actual,forecast,expected", [
    ("103.3", "92.1", "beat"), ("2.56%", "2.72%", "miss"), ("0.34%", "0.3%", "inline"),
    ("0.35%", "0.3%", "beat"),            # 四舍五入到预期的 1 位小数是 0.4
    ("220K", "220K", "inline"), ("$1.45", "$1.39", "beat"), ("($0.02)", "($0.01)", "miss"),
    ("3", "", None), ("", "1.0", None),
])
def test_surprise_is_numeric_direction(actual, forecast, expected):
    assert cl.surprise(actual, forecast) == expected


def test_status_three_states():
    t = NOW
    assert cl.status_of(t + timedelta(minutes=1), False, NOW) == "upcoming"
    assert cl.status_of(t - timedelta(minutes=1), False, NOW) == "pending"
    assert cl.status_of(t, False, NOW) == "pending"
    assert cl.status_of(t + timedelta(hours=1), True, NOW) == "released"


# ---------------------------------------------------------------- 宏观数据
def test_parse_wscn_filters_and_builds_rows():
    rows = cl.select_economic(cl.parse_wscn(WSCN_DOC, NOW), NOW)
    assert [r["id"] for r in rows] == ["wscn-15840", "wscn-15901", "wscn-15902"]
    cb, pce, claims = rows
    assert cb["status"] == "released" and cb["actual"] == "103.3"
    assert cb["surprise"] == "beat" and cb["surprise_zh"] == "高于预期"
    assert cb["time_bj"] == "2026-11-24 23:00" and cb["release_at"] == "2026-11-24T15:00:00Z"
    assert cb["impact"] == "high" and cb["country_zh"] == "美国" and cb["source"] == "wscn"
    assert pce["status"] == "upcoming" and pce["impact"] == "high"
    assert pce["forecast"] == "0.3%" and pce["actual"] is None and pce["surprise"] is None
    assert claims["forecast"] == "20"  # 单位已写在标题里，不重复加
    assert not any(k.startswith("_") for r in rows for k in r)


def test_select_economic_prefers_high_only_and_falls_back_when_no_high():
    base = datetime(2026, 11, 25, 13, 30, tzinfo=UTC)
    items = [wscn_item(100 + i, base, f"高{i}", 3, forecast="1") for i in range(3)]
    items += [wscn_item(200 + i, NOW + timedelta(hours=i + 1), f"中{i}", 2, forecast="1") for i in range(10)]
    rows = cl.select_economic(cl.parse_wscn({"data": {"items": items}}, NOW), NOW, limit=6)
    # 有高影响时不拿中影响硬凑条数
    assert [r["id"] for r in rows] == ["wscn-100", "wscn-101", "wscn-102"]
    # 完全没有高影响时，最多兜底 ECO_FALLBACK_MEDIUM 条离现在最近的中影响
    med_only = [wscn_item(200 + i, NOW + timedelta(hours=i + 1), f"中{i}", 2, forecast="1") for i in range(10)]
    fallback = cl.select_economic(cl.parse_wscn({"data": {"items": med_only}}, NOW), NOW, limit=6)
    assert [r["id"] for r in fallback] == ["wscn-200", "wscn-201"]


def test_fetch_economic_prefers_wscn():
    fetch = fetcher({"macrodatas": WSCN_DOC})
    rows, source = cl.fetch_economic(NOW, fetch)
    assert source == "wscn" and len(rows) == 3
    assert f"start={ts(NOW - timedelta(hours=12))}" in fetch.calls[0]
    assert f"end={ts(NOW + timedelta(hours=36))}" in fetch.calls[0]


@pytest.mark.parametrize("wscn", [OSError("502"), {"code": 20000, "data": {"items": []}}, b"not json"])
def test_fetch_economic_falls_back_to_forexfactory(wscn):
    ff = [
        {"title": "Core PCE Price Index m/m", "country": "USD", "date": "2026-11-25T08:30:00-05:00", "impact": "High", "forecast": "0.3%", "previous": "0.3%"},
        {"title": "Old Data", "country": "USD", "date": "2026-11-24T09:00:00-05:00", "impact": "High", "forecast": "1", "previous": "1"},
        {"title": "GBP thing", "country": "GBP", "date": "2026-11-25T08:30:00-05:00", "impact": "High"},
    ]
    rows, source = cl.fetch_economic(NOW, fetcher({"macrodatas": wscn, "faireconomy": ff}))
    assert source == "ff"
    # Old Data 已过发布窗口且 FF 没有实际值 → 丢掉，不留一个永远「待公布」的条目
    assert [r["title_en"] for r in rows] == ["Core PCE Price Index m/m"]
    row = rows[0]
    assert row["id"].startswith("ff-") and row["country"] == "US" and row["status"] == "upcoming"
    assert row["release_at"] == "2026-11-25T13:30:00Z"
    again, _ = cl.fetch_economic(NOW, fetcher({"macrodatas": wscn, "faireconomy": ff}))
    assert again[0]["id"] == row["id"]  # id 稳定，前端才能按 id 合并


def test_fetch_economic_both_fail():
    assert cl.fetch_economic(NOW, fetcher({})) == ([], None)


def test_wscn_country_codes_and_core_macro_promotion():
    t = datetime(2026, 11, 25, 14, 45, tzinfo=UTC)
    items = [
        wscn_item(1, t, "11月标普全球制造业PMI终值", 2, "53.8", "54.5", "54.5", country="US"),
        wscn_item(2, t, "10月JOLTS职位空缺(万人)", 2, "773.9", "743.2", "752.3", country="US"),
        wscn_item(3, t, "10月核心PCE物价指数同比", 2, "2.8", "2.8", "2.7", country="US", unit="%"),
        wscn_item(4, t, "11月ISM制造业就业指数", 2, "54.2", "52.2", "52.4", country="US"),
        wscn_item(5, t, "11月27日当周EIA原油库存变动(万桶)", 2, "110.9", "-50", "20", country="US"),
        wscn_item(6, t, "11月官方制造业PMI", 4, "49.8", "49.5", "49.5", country="CH"),
        wscn_item(7, t, "11月官方非制造业PMI", 2, "50.2", "50.0", "50.1", country="CH"),
        wscn_item(8, t, "11月核心调和CPI同比初值", 2, "2.4", "2.6", "2.6", country="TE", unit="%"),
        wscn_item(9, t, "11月CPI(除生鲜食品)同比", 2, "2.3", "2.2", "2.4", country="JN", unit="%"),
        wscn_item(10, t, "11月瑞士CPI同比", 3, "0.8", "0.9", "0.9", country="SZ", unit="%"),
    ]
    parsed = {r["id"]: r for r in cl.parse_wscn({"data": {"items": items}}, NOW)}
    assert "wscn-10" not in parsed
    assert parsed["wscn-6"]["country"] == "CN" and parsed["wscn-6"]["country_zh"] == "中国"
    assert parsed["wscn-8"]["country"] == "EA" and parsed["wscn-8"]["country_zh"] == "欧元区"
    assert parsed["wscn-9"]["country"] == "JP" and parsed["wscn-9"]["country_zh"] == "日本"
    for pid in ("wscn-1", "wscn-2", "wscn-3", "wscn-7", "wscn-8", "wscn-9"):
        assert parsed[pid]["impact"] == "high" and parsed[pid]["_imp"] == 2
    for noise_id in ("wscn-4", "wscn-5"):
        assert parsed[noise_id]["impact"] == "medium"
    crowded = [wscn_item(300 + i, t + timedelta(minutes=i), f"原生高{i}", 3, forecast="1") for i in range(5)]
    crowded += [
        wscn_item(401, t, "11月标普全球制造业PMI终值", 2, forecast="54.5"),
        wscn_item(402, t + timedelta(minutes=1), "10月JOLTS职位空缺(万人)", 2, forecast="743.2"),
    ]
    picked = cl.select_economic(cl.parse_wscn({"data": {"items": crowded}}, NOW), NOW, limit=6)
    picked_ids = {r["id"] for r in picked}
    assert {f"wscn-{300 + i}" for i in range(5)}.issubset(picked_ids) and "wscn-401" in picked_ids and "wscn-402" not in picked_ids


def test_parse_ff_promotes_core_medium_indicators():
    ff = [
        {"title": "S&P Global Manufacturing PMI", "country": "USD", "date": "2026-11-25T09:45:00-05:00", "impact": "Medium", "forecast": "54.5"},
        {"title": "JOLTS Job Openings", "country": "USD", "date": "2026-11-25T10:00:00-05:00", "impact": "Medium", "forecast": "7.43M"},
        {"title": "Crude Oil Inventories", "country": "USD", "date": "2026-11-25T10:30:00-05:00", "impact": "Medium", "forecast": "-1.2M"},
    ]
    by_title = {r["title"]: r["impact"] for r in cl.parse_ff(ff, NOW)}
    assert by_title == {"S&P Global Manufacturing PMI": "high", "JOLTS Job Openings": "high", "Crude Oil Inventories": "medium"}


# ---------------------------------------------------------------- 财报
def nasdaq_cal(*rows):
    return {"data": {"rows": list(rows)}}


MDT = {"symbol": "MDT", "name": "Medtronic plc", "marketCap": "$128,834,765,000", "time": "time-pre-market",
       "epsForecast": "$1.34", "fiscalQuarterEnding": "Oct/2026"}
DELL = {"symbol": "DELL", "name": "Dell Technologies Inc.", "marketCap": "$176,768,664,000", "time": "time-after-hours",
        "epsForecast": "$6.55", "fiscalQuarterEnding": "Oct/2026"}


def surprise_doc(*rows):
    return {"data": {"earningsSurpriseTable": {"rows": list(rows)}}}


def test_quarter_key():
    assert cl.quarter_key("Oct/2026") == cl.quarter_key("Oct 2026") == cl.quarter_key("10/2026") == "2026-10"
    assert cl.quarter_key("") is None and cl.quarter_key("FY2026") is None


def test_match_surprise_rejects_old_quarter_and_far_dates():
    old = {"fiscalQtrEnd": "Jul 2026", "dateReported": "9/1/2026", "eps": 1.45, "consensusForecast": "1.39", "percentageSurprise": "4.32"}
    report = date(2026, 11, 24)
    assert cl.match_surprise(surprise_doc(old), "Oct/2026", report) is None        # Nasdaq 还没更新本季
    wrong_date = {**old, "fiscalQtrEnd": "Oct 2026", "dateReported": "11/18/2025"}
    assert cl.match_surprise(surprise_doc(wrong_date), "Oct/2026", report) is None  # 季度名一样但公布日对不上
    good = {**old, "fiscalQtrEnd": "Oct 2026", "dateReported": "11/24/2026", "eps": 1.38, "percentageSurprise": "2.99"}
    assert cl.match_surprise(surprise_doc(old, good), "Oct/2026", report) == {"eps_actual": "$1.38", "surprise_pct": 2.99}


def test_match_quote_eps_needs_previous_quarter():
    doc = {"data": {"earningsPerShare": [
        {"type": "PreviousQuarter", "period": "Jul 2026", "consensus": 1.39, "earnings": 1.45},
        {"type": "UpcomingQuarter", "period": "Oct 2026", "consensus": 1.34, "earnings": 0.0},
    ]}}
    assert cl.match_quote_eps(doc, "Oct/2026") is None
    doc["data"]["earningsPerShare"][1]["type"] = "PreviousQuarter"
    doc["data"]["earningsPerShare"][1]["earnings"] = 1.36
    assert cl.match_quote_eps(doc, "Oct/2026") == {"eps_actual": "$1.36", "surprise_pct": None}


def tv_row(symbol, name, cap_b, *, prev_dt=None, next_dt=None, prev_time=0, next_time=0,
           eps_fq=None, fc_fq=None, fc_next=None, fp="2026-Q3", subtype="common"):
    return {"s": f"NYSE:{symbol}", "d": [
        symbol, name, cap_b * 1e9, subtype,
        int(prev_dt.timestamp()) if prev_dt else None,
        int(next_dt.timestamp()) if next_dt else None,
        None, eps_fq, fc_fq, fc_next, prev_time, next_time, fp,
    ]}


def tv_doc(*rows):
    return {"totalCount": len(rows), "data": list(rows)}


def tv_poster(routes: dict):
    calls = []

    def post(url, payload, headers=None, timeout=8.0):
        field = next((f["left"] for f in payload.get("filter") or [] if "date" in str(f.get("left"))), "")
        calls.append((url, field, timeout))
        val = routes.get(field)
        if isinstance(val, Exception):
            raise val
        if val is None:
            return json.dumps(tv_doc()).encode()
        return val if isinstance(val, bytes) else json.dumps(val).encode()

    post.calls = calls
    return post


def test_fetch_earnings_states_and_tradingview_parsing():
    # 北京 11-24 22:30：MDT 盘前（21:00）已过无实绩 -> pending，DELL 盘后（11-25 05:05）未到 -> upcoming
    now = datetime(2026, 11, 24, 14, 30, tzinfo=UTC)
    mdt = tv_row("MDT", "Medtronic plc", 128.83,
                 next_dt=datetime(2026, 11, 24, 12, 0, tzinfo=UTC), next_time=-1, fc_next=1.34)
    dell = tv_row("DELL", "Dell Technologies Inc.", 176.77,
                  next_dt=datetime(2026, 11, 24, 12, 0, tzinfo=UTC), next_time=1, fc_next=6.55)
    pref = tv_row("JPM/PC", "JPM Preferred", 820.0,
                  next_dt=datetime(2026, 11, 24, 12, 0, tzinfo=UTC), next_time=-1, fc_next=1.0, subtype="preferred")
    post = tv_poster({"earnings_release_next_date": tv_doc(mdt, dell, pref)})
    rows = cl.fetch_earnings(now, post=post)
    by = {r["symbol"]: r for r in rows}
    assert "JPM/PC" not in by
    assert by["MDT"]["status"] == "pending" and by["MDT"]["eps_actual"] is None
    assert by["MDT"]["release_at"] == "2026-11-24T13:00:00Z" and by["MDT"]["name"] == "美敦力"
    assert by["DELL"]["status"] == "upcoming" and by["DELL"]["time_bj"] == "2026-11-25 05:05"
    assert by["DELL"]["eps_forecast"] == "$6.55"
    assert all(timeout <= cl.EARNINGS_TIMEOUT_S for _, _, timeout in post.calls)


def test_fetch_earnings_released_and_cached():
    now = datetime(2026, 11, 24, 14, 30, tzinfo=UTC)
    mdt = tv_row("MDT", "Medtronic plc", 128.83,
                 prev_dt=datetime(2026, 11, 24, 12, 30, tzinfo=UTC), prev_time=-1,
                 eps_fq=1.38, fc_fq=1.34, fp="2026-Q3")
    post = tv_poster({"earnings_release_date": tv_doc(mdt)})
    state = cl.LiveState()
    row = cl.fetch_earnings(now, state=state, post=post)[0]
    assert row["status"] == "released" and row["eps_actual"] == "$1.38" and row["surprise_pct"] == 2.99
    assert row["surprise"] == "beat" and row["surprise_zh"] == "高于预期"
    n = len(post.calls)
    again = cl.fetch_earnings(now + timedelta(minutes=1), state=state, post=post)[0]
    assert again["status"] == "released" and len(post.calls) == n


def test_fetch_earnings_unknown_session_and_window():
    now = datetime(2026, 11, 24, 14, 30, tzinfo=UTC)
    tbd = tv_row("TBD1", "TBD Corp", 150.0,
                 next_dt=datetime(2026, 11, 24, 12, 0, tzinfo=UTC), next_time=0, fc_next=2.50)
    noise = tv_row("BHP", "BHP Group", 140.0,
                   next_dt=datetime(2026, 11, 24, 12, 0, tzinfo=UTC), next_time=0, fc_next=None)
    small = tv_row("TINY", "Tiny Corp", 12.0,
                   next_dt=datetime(2026, 11, 24, 12, 0, tzinfo=UTC), next_time=1, fc_next=0.5)
    post = tv_poster({"earnings_release_next_date": tv_doc(tbd, noise, small)})
    rows = cl.fetch_earnings(now, post=post)
    assert [r["symbol"] for r in rows] == ["TBD1"]
    assert rows[0]["time_bj"] is None and rows[0]["session_zh"] == "待定"
    assert rows[0]["release_at"] == "2026-11-24T21:05:00Z"
    fail_post = tv_poster({"earnings_release_next_date": TimeoutError("boom"),
                           "earnings_release_date": TimeoutError("boom")})
    assert cl.fetch_earnings(now, post=fail_post) is None


def test_fetch_earnings_filters_midcaps_and_keeps_megacaps_and_watchlist():
    now = datetime(2026, 11, 24, 14, 30, tzinfo=UTC)
    dell = tv_row("DELL", "Dell Technologies Inc.", 176.77,
                  next_dt=datetime(2026, 11, 24, 12, 0, tzinfo=UTC), next_time=1, fc_next=6.55)
    mid = tv_row("ADSK", "Autodesk", 53.0,
                 next_dt=datetime(2026, 11, 24, 12, 0, tzinfo=UTC), next_time=1, fc_next=2.0)
    watch = tv_row("LI", "Li Auto Inc.", 10.46,
                   next_dt=datetime(2026, 11, 24, 12, 0, tzinfo=UTC), next_time=1, fc_next=0.3)
    brkb = tv_row("BRK.B", "Berkshire Hathaway", 950.0,
                  next_dt=datetime(2026, 11, 24, 12, 0, tzinfo=UTC), next_time=-1, fc_next=5.1)
    post = tv_poster({"earnings_release_next_date": tv_doc(dell, mid, watch, brkb)})
    rows = cl.fetch_earnings(now, post=post)
    assert {r["symbol"] for r in rows} == {"DELL", "LI", "BRK-B"}


def test_fetch_earnings_respects_total_budget(monkeypatch):
    monkeypatch.setattr(cl, "EARNINGS_TOTAL_BUDGET_S", 1.5)
    now = datetime(2026, 11, 24, 14, 30, tzinfo=UTC)
    import time as _time
    calls = []

    def slow_fail(url, payload, headers=None, timeout=8.0):
        calls.append(timeout)
        _time.sleep(0.7)
        raise TimeoutError("simulated hang")

    t0 = _time.monotonic()
    assert cl.fetch_earnings(now, post=slow_fail) is None
    assert _time.monotonic() - t0 < 2.0
    assert len(calls) == 1  # 第一轮耗掉预算后不再挂起第二轮


def test_fed_filter_drops_supervision_noise_keeps_monetary_policy():
    assert not layers._is_relevant_fed_event(
        "Vice Chair for Supervision Bowman",
        "Speech - Vice Chair for Supervision Bowman",
        "Modernizing Bank Supervision: A Shared Agenda",
    )
    assert layers._is_relevant_fed_event("Governor Waller", "Speech - Governor Waller", "Economic Outlook")
    assert layers._is_relevant_fed_event("Chair Powell", "FOMC Press Conference", "Monetary Policy")


# ---------------------------------------------------------------- 调度
def eco(status, when, rid="e"):
    return {"id": rid, "status": status, "release_at": cl.iso(when)}


def test_schedule_idle_sleeps_until_next_release():
    rows = [eco("released", NOW - timedelta(hours=1)), eco("upcoming", NOW + timedelta(minutes=10))]
    sleep, mode, nxt = cl.schedule(rows, [], NOW)
    assert mode == "idle" and sleep == 605 and nxt == cl.iso(NOW + timedelta(minutes=10))
    sleep, mode, nxt = cl.schedule([eco("upcoming", NOW + timedelta(hours=5))], [], NOW)
    assert (sleep, mode) == (1800, "idle")
    assert cl.schedule([], [], NOW) == (1800, "idle", None)


def test_schedule_bursts_inside_release_windows():
    macro = [eco("pending", NOW - timedelta(minutes=5))]
    assert cl.schedule(macro, [], NOW)[:2] == (45, "burst")
    late_macro = [eco("pending", NOW - timedelta(minutes=16))]
    assert cl.schedule(late_macro, [], NOW)[1] == "idle"           # 宏观窗口 15 分钟
    earn = [eco("pending", NOW - timedelta(minutes=40))]
    assert cl.schedule([], earn, NOW)[1] == "burst"                 # 财报窗口 45 分钟
    assert cl.schedule([], [eco("pending", NOW - timedelta(minutes=46))], NOW)[1] == "idle"
    done = [eco("released", NOW - timedelta(minutes=2))]
    assert cl.schedule(done, [], NOW)[1] == "idle"                  # 窗口里都出了就退回空闲


def test_build_and_write_atomic(tmp_path):
    fetch = fetcher({"macrodatas": WSCN_DOC})
    post = tv_poster({})
    doc, sleep = cl.build(NOW, fetch, cl.LiveState(), post=post)
    assert doc["schema"] == 1 and doc["asof"] == "2026-11-24T16:30:00Z"
    assert doc["sources"] == {"economic": "wscn", "earnings": "tradingview"}
    assert doc["next_release_at"] == "2026-11-25T13:30:00Z" and doc["mode"] == "idle" and sleep == 1800
    assert "fed_speakers" not in doc
    out = tmp_path / "data" / "calendar-live.json"
    cl.write_atomic(str(out), doc)
    assert json.loads(out.read_text()) == doc
    assert [p.name for p in out.parent.iterdir()] == ["calendar-live.json"]  # 不留临时文件
    assert len(out.read_bytes()) < 10_000


# ---------------------------------------------------------------- 慢轨集成与事实层
def test_layers_calendar_uses_wscn_window(monkeypatch):
    def fake_get(url, *args, **kwargs):
        if "macrodatas" in url:
            return json.dumps(WSCN_DOC).encode()
        raise OSError(url)

    monkeypatch.setattr(layers, "get", fake_get)
    monkeypatch.setattr(cl, "default_post", tv_poster({}))
    out = layers.calendar(NOW)
    assert [r["id"] for r in out["economic"]] == ["wscn-15840", "wscn-15901", "wscn-15902"]
    assert out["economic"][0]["status"] == "released"


def test_macro_releases_fact_and_fact_view_line():
    cal = {"asof": "2026-11-25T14:00:00Z", "economic": [
        {"id": "a", "release_at": "2026-11-25T13:30:00Z", "country_zh": "美国", "title": "10月核心PCE物价指数环比", "impact": "high",
         "actual": "0.4%", "forecast": "0.3%", "previous": "0.3%", "status": "released", "surprise": "beat", "surprise_zh": "高于预期"},
        {"id": "b", "release_at": "2026-11-25T13:30:00Z", "country_zh": "美国", "title": "美国初请", "impact": "high",
         "actual": "20", "forecast": "20", "previous": "20.3", "status": "released", "surprise": "inline", "surprise_zh": "符合预期"},
        {"id": "c", "release_at": "2026-11-25T13:30:00Z", "country_zh": "美国", "title": "中影响", "impact": "medium",
         "actual": "1", "forecast": "1", "status": "released", "surprise": "inline", "surprise_zh": "符合预期"},
        {"id": "d", "release_at": "2026-11-25T15:00:00Z", "country_zh": "美国", "title": "未出", "impact": "high", "status": "upcoming"},
        {"id": "e", "release_at": "2026-11-24T01:00:00Z", "country_zh": "美国", "title": "太早", "impact": "high",
         "actual": "1", "status": "released"},
    ]}
    facts = layers.compute_derived_facts({"calendar": cal})
    texts = [x["text"] for x in facts["macro_releases"]]
    assert "美国10月核心PCE物价指数环比公布 0.4%，高于预期 0.3%（前值 0.3%）" in texts
    assert "美国初请公布 20，符合预期 20（前值 20.3）" in texts  # 标题已带国家名不重复
    assert len(texts) == 2
    assert layers.compute_derived_facts({})["macro_releases"] == []
    lines = validate.fact_view({"derived_facts": facts})["lines"]
    assert texts[0] in lines


# ---------------------------------------------------------------- 前端合并与往期隔离（node 跑 web/js/livecal.js）
JS_CASES = r"""
const m = await import(process.argv[1]);
const now = Date.parse("2026-11-25T13:32:00Z");
const cal = { economic: [
  { id: "wscn-1", title: "10月核心PCE物价指数环比", release_at: "2026-11-25T13:30:00Z", status: "upcoming", forecast: "0.3%" },
  { title: "旧版次没有 id", time_bj: "2026-11-25 23:30" },
], earnings: [
  { id: "earn-DELL-2026-11-24", name: "戴尔", symbol: "DELL", release_at: "2026-11-24T21:05:00Z", status: "pending" },
] };
const live = { schema: 1, asof: "2026-11-25T13:31:00Z", economic: [
  { id: "wscn-1", title: "Core PCE", release_at: "2026-11-25T13:30:00Z", status: "released", actual: "0.4%", surprise: "beat", surprise_zh: "高于预期" },
  { id: "wscn-9", title: "新进窗口", release_at: "2026-11-25T15:00:00Z", status: "upcoming" },
], earnings: [
  { id: "earn-DELL-2026-11-24", name: "DELL", symbol: "DELL", status: "released", eps_actual: "$6.90", surprise_zh: "高于预期" },
] };
const latest = m.mergeCalendar(cal, live, { latest: true, nowMs: now });
const past = m.mergeCalendar(cal, live, { latest: false, nowMs: now });
const stale = m.mergeCalendar(cal, { ...live, asof: "2026-11-25T10:00:00Z" }, { latest: true, nowMs: now });
const out = {
  latest_status: latest.economic.find((x) => x.id === "wscn-1").status,
  latest_actual: latest.economic.find((x) => x.id === "wscn-1").actual,
  latest_title: latest.economic.find((x) => x.id === "wscn-1").title,
  appended: latest.economic.map((x) => x.id ?? null),
  earn_name: latest.earnings[0].name, earn_eps: latest.earnings[0].eps_actual,
  past_same: past === cal, stale_same: stale === cal,
  past_view: m.viewStatus(cal.economic[0], { latest: false, nowMs: now }),
  past_released: m.viewStatus({ status: "released" }, { latest: false, nowMs: now }),
  local_pending: m.viewStatus(cal.economic[0], { latest: true, nowMs: now }),
  legacy: m.viewStatus(cal.economic[1], { latest: true, nowMs: now }),
  countdown: m.countdown({ release_at: "2026-11-25T13:55:00Z" }, now),
  countdown_far: m.countdown({ release_at: "2026-11-25T15:00:00Z" }, now),
  earn_label: m.pendingLabel(cal.earnings[0], "earnings", now),
  eco_label: m.pendingLabel(cal.economic[0], "economic", now),
  plan_pending: m.pollPlan(cal, { latest: true, nowMs: now }),
  plan_past: m.pollPlan(cal, { latest: false, nowMs: now }),
  plan_far: m.pollPlan({ economic: [{ status: "upcoming", release_at: "2026-11-25T20:00:00Z" }] }, { latest: true, nowMs: now }),
  plan_soon: m.pollPlan({ economic: [{ status: "upcoming", release_at: "2026-11-25T13:36:00Z" }] }, { latest: true, nowMs: now }),
  plan_hour: m.pollPlan({ economic: [{ status: "upcoming", release_at: "2026-11-25T14:20:00Z" }] }, { latest: true, nowMs: now }),
  plan_late_earn: m.pollPlan({ earnings: [cal.earnings[0]] }, { latest: true, nowMs: now }),
};
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="需要 node 跑前端纯函数")
def test_frontend_merge_and_past_edition_isolation():
    res = subprocess.run(["node", "--input-type=module", "-e", JS_CASES, WEB_JS.as_uri()],
                         capture_output=True, text=True, timeout=30, check=True)
    out = json.loads(res.stdout)
    assert out["latest_status"] == "released" and out["latest_actual"] == "0.4%"
    assert out["latest_title"] == "10月核心PCE物价指数环比"           # 版次中文标题不被英文覆盖
    assert out["appended"] == ["wscn-1", "wscn-9", None]              # 快轨新条目追加并按时间排
    assert out["earn_name"] == "戴尔" and out["earn_eps"] == "$6.90"
    assert out["past_same"] is True and out["stale_same"] is True      # 往期 / 失效快轨：原样返回
    assert out["past_view"] is None and out["past_released"] == "released"
    assert out["local_pending"] == "pending" and out["legacy"] is None
    assert out["countdown"] == "还有 23 分" and out["countdown_far"] == ""
    assert out["earn_label"] == "待同步" and out["eco_label"] == "待公布"
    assert out["plan_pending"] == {"fetch": True, "tick": True}
    assert out["plan_past"] == {"fetch": False, "tick": False}
    assert out["plan_far"] == {"fetch": False, "tick": False}
    assert out["plan_soon"] == {"fetch": True, "tick": True}
    assert out["plan_hour"] == {"fetch": False, "tick": True}
    assert out["plan_late_earn"] == {"fetch": False, "tick": True}
