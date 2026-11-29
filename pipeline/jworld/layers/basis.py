"""交易时段与北京时间口径：纯确定性逻辑，无网络依赖。"""
from __future__ import annotations
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
# 各交易所当地常规交易时段（开盘, 收盘），不在表里的按 09:30–16:00；午休不单列，算盘中。节假日不建表：
# 行情的 trade_date 早于当地今天就当作上一交易日收盘。
_EXCHANGE_HOURS = {
    "America/New_York": ((9, 30), (16, 0)), "America/Toronto": ((9, 30), (16, 0)),
    "America/Sao_Paulo": ((10, 0), (17, 0)), "America/Mexico_City": ((8, 30), (15, 0)),
    "America/Santiago": ((9, 30), (16, 0)),
    "Asia/Shanghai": ((9, 30), (15, 0)), "Asia/Hong_Kong": ((9, 30), (16, 0)), "Asia/Tokyo": ((9, 0), (15, 30)),
    "Asia/Seoul": ((9, 0), (15, 30)), "Asia/Taipei": ((9, 0), (13, 30)), "Asia/Singapore": ((9, 0), (17, 0)),
    "Asia/Kolkata": ((9, 15), (15, 30)), "Australia/Sydney": ((10, 0), (16, 0)), "Pacific/Auckland": ((10, 0), (16, 45)),
    "Europe/London": ((8, 0), (16, 30)), "Europe/Moscow": ((9, 50), (18, 50)),
}
_EU_HOURS = ((9, 0), (17, 30))
_BJ = ZoneInfo("Asia/Shanghai")
_SESSION_ZH = {"intraday": "盘中", "close": "收盘"}
def _hours(tz: str) -> tuple:
    return _EXCHANGE_HOURS.get(tz, _EU_HOURS if tz.startswith("Europe/") else ((9, 30), (16, 0)))
def _exchange_session(tz: str, now: datetime, trade_date: str | None) -> tuple[str, str | None]:
    """确定性判定 (session, trade_date)：session 为 intraday（当地交易时段内且行情是当地今天的）或 close。
    行情缺 trade_date 时补成当地最近一个已开盘的交易日（周一到周五）。"""
    try:
        local = now.astimezone(ZoneInfo(tz))
    except (ValueError, KeyError):
        return "close", trade_date
    (oh, om), (ch, cm) = _hours(tz)
    today = local.date()
    hm = (local.hour, local.minute)
    weekday = local.weekday() < 5
    if trade_date and trade_date < today.isoformat(): return "close", trade_date
    if weekday and (oh, om) <= hm < (ch, cm): return "intraday", today.isoformat()
    # 当天已收盘时 today 才是有效收盘日；盘前（hm < open）或周末数据源提前翻到今天日期（如新浪 09:00 盘前）
    # 绝不能算今天收盘，否则 _bj_basis 会拼出未来 15:00 收盘时间
    if trade_date and trade_date == today.isoformat() and weekday and hm >= (ch, cm): return "close", trade_date
    day = today if weekday and hm >= (ch, cm) else today - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return "close", day.isoformat()
def _bj_basis(tz: str, session: str | None, trade_date: str | None, now: datetime) -> str | None:
    """行情口径换成北京时间「YYYY-MM-DD HH:MM」：盘中＝抓取时刻；收盘＝该交易日当地收盘时刻。
    全站时间以北京时间为准（美股 11/24 收盘＝北京时间 11/25 05:00）。"""
    if session == "intraday": return now.astimezone(_BJ).strftime("%Y-%m-%d %H:%M")
    if session != "close" or not re.match(r"^\d{4}-\d{2}-\d{2}$", str(trade_date or "")): return None
    try:
        zone = ZoneInfo(tz)
        y, m, d = (int(x) for x in trade_date.split("-"))
    except (ValueError, KeyError):
        return None
    _, (ch, cm) = _hours(tz)
    return datetime(y, m, d, ch, cm, tzinfo=zone).astimezone(_BJ).strftime("%Y-%m-%d %H:%M")
def basis_tag(row: dict | None) -> str:
    """「北京时间11月25日05:00收盘」；缺 bj_time 或 session 时返回空串。"""
    if not isinstance(row, dict): return ""
    m = re.match(r"^\d{4}-(\d{2})-(\d{2}) (\d{2}:\d{2})$", str(row.get("bj_time") or ""))
    session = row.get("session")
    if not m or session not in _SESSION_ZH: return ""
    return f"北京时间{int(m.group(1))}月{int(m.group(2))}日{m.group(3)}{_SESSION_ZH[session]}"
def index_rows_at(markets: dict | None, at: datetime | None) -> list[dict]:
    """给旧版次补口径：indices 缺 session / bj_time 时按版次生成时刻推算（往期回顾标注用）。
    已有口径也要复核：收盘时间晚于版次生成时刻说明 trade_date 是脏的未来日期，按 at 重算。"""
    from .markets import INDEX_SPECS
    tz_of = {spec[0]: spec[7] for spec in INDEX_SPECS}
    at_bj = at.astimezone(_BJ).strftime("%Y-%m-%d %H:%M") if at is not None else None
    out = []
    for row in ((markets or {}).get("indices") or []):
        if not isinstance(row, dict) or row.get("id") not in tz_of: continue
        row = dict(row)
        if at_bj is not None:
            tz, day = tz_of[row["id"]], row.get("trade_date")
            session = row.get("session") if row.get("session") in _SESSION_ZH else None
            if session is None or not re.match(r"^\d{4}-\d{2}-\d{2}$", str(day or "")):
                session, day = _exchange_session(tz, at, day)
                bj = _bj_basis(tz, session, day, at)
            else:
                bj = row.get("bj_time") or _bj_basis(tz, session, day, at)
            if session == "close" and (bj is None or bj > at_bj):
                session, day = _exchange_session(tz, at, day)
                bj = _bj_basis(tz, session, day, at)
            row["session"], row["trade_date"], row["bj_time"] = session, day, bj
        out.append(row)
    return out
