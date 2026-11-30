"""美联储鹰鸽指数数据层：宏观边际 MacroMargin 公开 JSON（免注册、免 key，注明出处即可免费引用）。

指数按美联储官员公开讲话逐句打分，读数 −10 ~ +10，正值偏鹰、负值偏鸽，与加息降息基点无关。
只做字段裁剪与确定性换算（较上次会议变化、近一年走势），不做判断；抓不到返回 None（runner 回退上一版）。
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from .base import _log, _number, _pkg_attr, get

HAWK_DOVE_URL = "https://ocmacro.com/data/fed-hawk-dove.json"
HAWK_DOVE_PAGE = "https://ocmacro.com/dashboard/fed?filter=%E9%B9%B0%E9%B8%BD%E6%8C%87%E6%95%B0"
SOURCE_LABEL = "宏观边际 MacroMargin"
HISTORY_DAYS = 365
DECISIONS = ("hike", "cut", "hold")


def _day(value) -> str | None:
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def _rd(value, digits: int = 2):
    n = _number(value)
    return round(n, digits) if n is not None else None


def parse_hawk_dove(raw, now: datetime | None = None) -> dict | None:
    """MacroMargin fed-hawk-dove.json（schema macromargin.fed-hawk-dove/v1）→ 版次用的精简对象。"""
    now = now or datetime.now(timezone.utc)
    try:
        doc = json.loads(raw.decode("utf-8-sig", "replace") if isinstance(raw, bytes) else raw) if not isinstance(raw, dict) else raw
    except (TypeError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    rows = sorted(
        ((d, r) for r in doc.get("series") or [] if isinstance(r, dict) and (d := _day(r.get("date")))),
        key=lambda x: x[0],
    )
    readings = [(d, round(v, 2)) for d, r in rows if (v := _number(r.get("index"))) is not None]
    if not readings:
        return None
    latest = doc.get("latest") if isinstance(doc.get("latest"), dict) else {}
    day, index = readings[-1]
    last_row = next((r for d, r in reversed(rows) if d == day and _number(r.get("index")) is not None), {})
    # latest 与 series 末条读数同日时以 latest 为准（官方汇总口径），否则只用 series，避免两处日期错位
    head = latest if _day(latest.get("date")) == day else {}
    pick = lambda key: _rd(head.get(key)) if _number(head.get(key)) is not None else _rd(last_row.get(key))  # noqa: E731
    index, flow, dispersion = pick("index"), pick("flow"), pick("dispersion")

    meetings = [(d, r) for d, r in rows if r.get("decision") in DECISIONS]
    last_meeting = None
    lm = latest.get("lastMeeting") if isinstance(latest.get("lastMeeting"), dict) else None
    if lm and _day(lm.get("date")) and _number(lm.get("index")) is not None:
        last_meeting = {"date": _day(lm["date"]), "decision": lm.get("decision") if lm.get("decision") in DECISIONS else None,
                        "index": _rd(lm["index"])}
    elif meetings:
        d, r = meetings[-1]
        prior = [v for rd, v in readings if rd < d]
        if prior:
            last_meeting = {"date": d, "decision": r["decision"], "index": prior[-1]}
    change = round(index - last_meeting["index"], 2) if last_meeting else None

    cutoff = (date.fromisoformat(day) - timedelta(days=HISTORY_DAYS)).isoformat()
    history = [[d, v] for d, v in readings if d >= cutoff]
    decisions = [{"date": d, "decision": r["decision"], "bp": int(_number(r.get("decisionBp")) or 0) if r["decision"] != "hold" else 0}
                 for d, r in meetings if d >= cutoff]
    return {
        "asof": now.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "date": day,                                   # 最新读数日期（美东）
        "index": index,
        "stance": "hawkish" if index > 0 else "dovish" if index < 0 else "neutral",
        "flow": flow,
        "dispersion": dispersion,
        "last_meeting": last_meeting,
        "change_since_meeting": change,
        "next_meeting": _day(latest.get("nextMeeting")),
        "history": history,
        "decisions": decisions,
        "source": "macromargin",
        "source_label": SOURCE_LABEL,
        "url": HAWK_DOVE_PAGE,
    }


def fed_hawk_dove(now: datetime | None = None) -> dict | None:
    try:
        raw = _pkg_attr("get", get)(HAWK_DOVE_URL, timeout=30)
    except Exception as exc:
        _log(f"  fed_hawk_dove: 抓取失败 {type(exc).__name__}")
        return None
    return parse_hawk_dove(raw, now=now)
