"""data_notes 确定性生成：七个数据卡导语全部由 data 与 data["derived_facts"] 用纯 Python 拼出，不经 LLM。

口径与前端表格同维度：汇率只用当日 fx.pairs / fx.cny（不读 fx.usd 的原始倒数、不混 ECB 一周涨跌）；
股指照带 derived_facts.index_facts 的北京时间盘中 / 收盘口径；滞后数据写明截至日期与滞后天数。
某一层缺失或为空时对应键输出空串。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from .layers.facts import _fact_move_text, compute_derived_facts

KEYS = ("markets", "ashare", "calendar", "fx", "yields", "chokepoints", "quakes")
_BJ = timezone(timedelta(hours=8))
_LAG_NOTE_DAYS = 2   # 滞后超过这个天数显式注明


def _num(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _pct(value) -> str:
    number = _num(value)
    return f"{number:+.2f}%" if number is not None else "—"


def _parse_dt(value) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _parse_day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _md(day: date) -> str:
    return f"{day.month}月{day.day}日"


def _bj_label(value) -> str:
    """「2026-11-24 23:00」（北京时间字符串）或 ISO → 「11月24日23:00」。"""
    text = str(value or "").strip()
    try:
        when = datetime.strptime(text[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        parsed = _parse_dt(text)
        if parsed is None:
            return ""
        when = parsed.astimezone(_BJ)
    return f"{when.month}月{when.day}日{when:%H:%M}"


def _asof_note(day: date | None, today: date) -> str:
    """截至日期 + 滞后天数（滞后 ≤2 天只写截至日期）。"""
    if day is None:
        return ""
    lag = (today - day).days
    if lag > _LAG_NOTE_DAYS:
        return f"截至{_md(day)}，滞后{lag}天"
    return f"截至{_md(day)}"


def _join(parts) -> str:
    text = "；".join(p for p in parts if p)
    return text + "。" if text else ""


# ---------------------------------------------------------------- markets
def _markets_note(data: dict, facts: dict) -> str:
    markets = data.get("markets")
    if not isinstance(markets, dict):
        return ""
    parts = [row["text"] for row in facts.get("index_facts") or [] if isinstance(row, dict) and row.get("text")][:6]
    parts += [row["text"] for row in facts.get("commodity_facts") or [] if isinstance(row, dict) and row.get("text")][:5]
    for row in markets.get("crypto") or []:
        if isinstance(row, dict) and _num(row.get("price")) is not None:
            parts.append(_fact_move_text(row.get("name") or row.get("id") or "", row.get("change_pct"),
                                         row.get("price"), row.get("unit")))
            break   # 只报比特币（第一项），不堆砌
    dxy = markets.get("dxy")
    if isinstance(dxy, dict) and _num(dxy.get("price")) is not None:
        parts.append(_fact_move_text(dxy.get("name") or "美元指数", dxy.get("change_pct"), dxy.get("price")))
    return _join(parts)


# ---------------------------------------------------------------- ashare
_SESSION_ZH = {"closed": "收盘", "intraday": "盘中", "prev_close": "上一交易日收盘"}
_TEAM_ZH = {"on": "确认进场", "likely": "疑似进场", "maybe": "或有轻微动作", "off": "未见明显进场"}


def _ashare_note(data: dict, facts: dict) -> str:
    ashare = data.get("ashare")
    if not isinstance(ashare, dict):
        return ""
    day = _parse_day(ashare.get("trade_date"))
    session_key = str(ashare.get("session") or "")
    session_zh = "收盘" if (day and session_key == "prev_close") else _SESSION_ZH.get(session_key, "")
    head = (_md(day) if day else "") + session_zh
    moves = [_fact_move_text(row.get("name") or row.get("id") or "", row.get("change_pct"), row.get("price"), "点")
             for row in ashare.get("indices") or [] if isinstance(row, dict) and _num(row.get("price")) is not None][:4]
    parts = [f"A股{head}：" + "，".join(moves) if moves else (f"A股{head}" if head else "")]
    vol = facts.get("ashare_volume_trend")
    if isinstance(vol, dict) and vol.get("state") not in (None, "unknown") and vol.get("text"):
        parts.append(vol["text"])
    breadth = ashare.get("breadth")
    if isinstance(breadth, dict) and ((_num(breadth.get("up")) or 0) > 0 or (_num(breadth.get("down")) or 0) > 0):
        counts = [f"{label}{int(breadth[key])}家" for key, label in (("up", "上涨"), ("down", "下跌"), ("flat", "平盘"))
                  if _num(breadth.get(key)) is not None]
        limits = [f"{label}{int(breadth[key])}家" for key, label in (("limit_up", "涨停"), ("limit_down", "跌停"))
                  if _num(breadth.get(key)) is not None]
        if counts or limits:
            parts.append("个股" + "、".join(counts) + ("，" if counts and limits else "") + "、".join(limits))

    def sectors(rows) -> str:
        return "、".join(f"{row.get('name')}（{_pct(row.get('change_pct'))}）"
                         for row in (rows or [])[:3] if isinstance(row, dict) and row.get("name"))

    leaders, laggards = sectors(ashare.get("leaders")), sectors(ashare.get("laggards"))
    if leaders:
        parts.append("领涨行业：" + leaders)
    if laggards:
        parts.append("领跌行业：" + laggards)
    team = facts.get("ashare_national_team")
    if isinstance(team, dict) and team.get("state") in _TEAM_ZH:
        prob = f"，概率{team['p']:.2f}" if _num(team.get("p")) is not None else ""
        parts.append(f"国家队今日{_TEAM_ZH[team['state']]}（盘面判断「{team.get('title') or '—'}」{prob}）")
    confirm = (ashare.get("national_team") or {}).get("confirm") if isinstance(ashare.get("national_team"), dict) else None
    if isinstance(confirm, dict) and _num(confirm.get("net")) is not None and _parse_day(confirm.get("d")):
        parts.append(f"最近份额确认日（{_md(_parse_day(confirm['d']))}）宽基ETF净申购{confirm['net']:g}亿元")
    return _join(parts)


# ---------------------------------------------------------------- calendar
def _calendar_note(data: dict, edition_type: str) -> str:
    cal = data.get("calendar")
    if not isinstance(cal, dict):
        return ""
    rows = [r for r in cal.get("economic") or [] if isinstance(r, dict) and r.get("title")]

    def name(row: dict) -> str:
        country, title = str(row.get("country_zh") or ""), str(row.get("title") or "")
        return title if not country or title.startswith(country) else country + title

    released = []
    for row in [r for r in rows if r.get("status") == "released" and str(r.get("actual") or "").strip()][:3]:
        detail = [f"预期{row['forecast']}"] if row.get("forecast") else []
        if row.get("surprise_zh"):
            detail.append(str(row["surprise_zh"]))
        released.append(f"{name(row)}{row['actual']}" + (f"（{'，'.join(detail)}）" if detail else ""))
    upcoming = []
    for row in [r for r in rows if r.get("status") in ("upcoming", "pending", None) and r.get("impact") == "high"][:3]:
        when = _bj_label(row.get("time_bj") or row.get("release_at"))
        upcoming.append(f"{when + ' ' if when else ''}{name(row)}" + (f"（预期{row['forecast']}）" if row.get("forecast") else ""))
    speakers = []
    for row in [r for r in cal.get("fed_speakers") or [] if isinstance(r, dict) and r.get("speaker")][:2]:
        when = _bj_label(row.get("time_bj"))
        speakers.append(f"{when + ' ' if when else ''}{row['speaker']}" + (f"谈{row['topic']}" if row.get("topic") else ""))
    earnings = []
    for row in sorted((r for r in cal.get("earnings") or [] if isinstance(r, dict) and (r.get("name") or r.get("symbol"))),
                      key=lambda r: str(r.get("time_bj") or "9999"))[:4]:
        tag = " ".join(x for x in (_bj_label(row.get("time_bj")),
                                   "已公布" if row.get("status") == "released" else row.get("session_zh")) if x)
        earnings.append(f"{row.get('name') or row.get('symbol')}" + (f"（{tag}）" if tag else ""))
    parts = []
    if released:
        parts.append("已公布：" + "，".join(released))
    if upcoming:
        parts.append(("今天待公布：" if edition_type == "am" else "今晚待公布：") + "，".join(upcoming))
    if speakers:
        parts.append("美联储讲话：" + "，".join(speakers))
    if earnings:
        parts.append("重点财报：" + "、".join(earnings))
    fed = data.get("fed_rates")
    meeting = (fed or {}).get("next_meeting") if isinstance(fed, dict) else None
    consensus = (meeting or {}).get("consensus") if isinstance(meeting, dict) else None
    if isinstance(consensus, dict) and consensus.get("label") and _num(consensus.get("prob")) is not None:
        current = fed.get("current") if isinstance(fed.get("current"), dict) else {}
        low, high = _num(current.get("low")), _num(current.get("high"))
        cur = f"现行 {low:.2f}%–{high:.2f}%，" if low is not None and high is not None else ""
        when = _bj_label(meeting.get("time_bj"))
        parts.append(f"美联储利率预期：{cur}{when + ' ' if when else ''}决议的市场主流预期为{consensus['label']}（概率 {consensus['prob']:.1f}%）")
    return ("日程（北京时间）：" + _join(parts)) if parts else ""


# ---------------------------------------------------------------- fx
def _fx_note(data: dict) -> str:
    fx = data.get("fx")
    if not isinstance(fx, dict):
        return ""
    pairs = [_fact_move_text(row.get("name") or row.get("pair") or "", row.get("change_pct"), row.get("rate"))
             for row in fx.get("pairs") or [] if isinstance(row, dict) and _num(row.get("rate")) is not None]
    cny = [f"{row.get('per') or 1}{row.get('name') or row.get('code')}合{row['rate']:g}元（{_pct(row.get('change_pct'))}）"
           for row in fx.get("cny") or [] if isinstance(row, dict) and _num(row.get("rate")) is not None]
    if not pairs and not cny:
        return ""
    when = _bj_label(fx.get("asof"))
    parts = list(pairs)
    if cny:
        parts.append("兑人民币：" + "，".join(cny))
    return (f"当日行情（北京时间{when}）：" if when else "当日行情：") + _join(parts)


# ---------------------------------------------------------------- yields
_COUNTRY_ZH = {"US": "美国", "CN": "中国", "DE": "德国", "JP": "日本", "GB": "英国", "FR": "法国", "IT": "意大利"}


def _yields_note(data: dict, facts: dict, today: date) -> str:
    yields = data.get("yields")
    if not isinstance(yields, dict) or not yields:
        return ""
    parts = []
    curve = facts.get("us_yield_curve")
    if isinstance(curve, dict) and curve.get("shape") != "unknown" and curve.get("text"):
        parts.append(curve["text"])
    order = [c for c in ("US", "CN", "DE", "JP") if c in yields] + sorted(c for c in yields if c not in ("US", "CN", "DE", "JP"))
    for code in order:
        row = yields.get(code)
        if not isinstance(row, dict):
            continue
        levels = {tenor: value for _, tenor, value in row.get("curve") or [] if _num(value) is not None}
        tenors = [f"{t}年{levels[t]:.2f}%" for t in (2, 10, 30) if t in levels]
        if not tenors:
            continue
        note = _asof_note(_parse_day(row.get("date")), today)
        parts.append(f"{_COUNTRY_ZH.get(code, code)}国债" + "、".join(tenors) + (f"（{note}）" if note else ""))
    if isinstance(curve, dict) and _num(curve.get("cn_us_10y_bp")) is not None:
        parts.append(f"中美10年期利差{int(curve['cn_us_10y_bp']):+d}bp")
    return _join(parts)


# ---------------------------------------------------------------- chokepoints
def _chokepoints_note(data: dict, today: date) -> str:
    rows = [r for r in data.get("chokepoints") or [] if isinstance(r, dict)
            and _num(r.get("week")) is not None and _num(r.get("base")) is not None]
    if not rows:
        return ""
    moved = sorted(rows, key=lambda r: -abs(r["week"] - r["base"]) / max(r["base"], 1))[:5]
    days = {r.get("asof") for r in moved}

    def lag_note(row: dict) -> str:
        day = _parse_day(row.get("asof"))
        if day is None:
            return ""
        lag = row.get("lag_days") if _num(row.get("lag_days")) is not None else (today - day).days
        return f"截至{_md(day)}，滞后{int(lag)}天"

    def line(row: dict) -> str:
        change = (row["week"] - row["base"]) / row["base"] * 100 if row["base"] else None
        delta = f"（{change:+.0f}%）" if change is not None else ""
        return f"{row.get('name_zh') or row.get('name')}近7天日均{row['week']:g}艘，前4周日均{row['base']:g}艘{delta}"

    if len(days) == 1:
        note = lag_note(moved[0])
        return (f"船舶通行数据{note}：" if note else "") + _join(line(r) for r in moved)
    return _join(line(r) + (f"（{lag_note(r)}）" if lag_note(r) else "") for r in moved)


# ---------------------------------------------------------------- quakes
def _quakes_note(data: dict) -> str:
    rows = [q for q in data.get("quakes") or [] if isinstance(q, dict) and _num(q.get("mag")) is not None]
    if not rows:
        return ""
    named = sorted((q for q in rows if str(q.get("place_zh") or "").strip()), key=lambda q: -q["mag"])[:5]
    strongest = max(q["mag"] for q in rows)
    head = f"本期收录全球4.5级以上地震{len(rows)}次，最强{strongest:g}级"
    if not named:
        return head + "。"

    def line(q: dict) -> str:
        when = _bj_label(q.get("time"))
        return f"{q['mag']:g}级 {q['place_zh']}" + (f"（北京时间{when}）" if when else "")

    return head + "：" + "，".join(line(q) for q in named) + "。"


# ---------------------------------------------------------------- 入口
def build_data_notes(data: dict | None, edition_type: str = "am", now: datetime | None = None) -> dict:
    """七个数据卡导语（简体中文），全部确定性生成；缺层为空串。"""
    data = data if isinstance(data, dict) else {}
    facts = data.get("derived_facts") if isinstance(data.get("derived_facts"), dict) else compute_derived_facts(data)
    today = (now or datetime.now(timezone.utc)).astimezone(_BJ).date()
    return {
        "markets": _markets_note(data, facts),
        "ashare": _ashare_note(data, facts),
        "calendar": _calendar_note(data, edition_type),
        "fx": _fx_note(data),
        "yields": _yields_note(data, facts, today),
        "chokepoints": _chokepoints_note(data, today),
        "quakes": _quakes_note(data),
    }
