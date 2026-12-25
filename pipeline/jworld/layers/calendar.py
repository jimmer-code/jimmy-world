"""美股日程与宏观日历数据层。"""
from __future__ import annotations
import json
import os
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from .. import calendar_live
from .base import _bj_string, _log, _market_get, _parse_when, _pkg_attr, get
def _parse_fed_when(row: dict) -> datetime | None:
    """解析美联储 calendar.json 的 {month:'2026-11', days:'24', time:'9:25 a.m.'} 或标准时间字段。"""
    direct = _parse_when(row.get("date") or row.get("start"))
    if direct: return direct
    m_month = re.match(r"^(\d{4})-(\d{2})$", str(row.get("month") or "").strip())
    m_day = re.match(r"^(\d{1,2})", str(row.get("days") or "").strip())
    if not (m_month and m_day): return None
    hour, minute = 12, 0
    m_time = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?", str(row.get("time") or "").strip().lower())
    if m_time:
        hour, minute = int(m_time.group(1)), int(m_time.group(2) or 0)
        ampm = (m_time.group(3) or "").replace(".", "")
        hour += 12 if ampm == "pm" and hour < 12 else 0
        hour = 0 if ampm == "am" and hour == 12 else hour
    try:
        return datetime(int(m_month.group(1)), int(m_month.group(2)), int(m_day.group(1)),
                        min(hour, 23), min(minute, 59), tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)
    except ValueError:
        return None
EARNINGS_NAME_ZH = calendar_live.EARNINGS_NAME_ZH
def _translate_earnings_names(names: list[str]) -> dict:
    """未知公司英文名批量翻成中文；无 LLM key 或任何失败返回 {}。测试中 mock 掉。"""
    names = sorted({str(n).strip() for n in names if str(n or "").strip()})
    if not names: return {}
    if not (os.environ.get("OPENCODE_API_KEY", "").strip() or os.environ.get("MAGPIE_API_KEY", "").strip()): return {}
    try:
        from ..llm import LLMClient
        client = LLMClient()
        response = client.chat_json(
            "把美股公司英文名翻成简体中文公司名（简短通用译法，如 Dell Technologies Inc. → 戴尔）。"
            "没有通行中文名的公司保留品牌原文（如 Workday → Workday），绝不按字面意思直译成普通词语。"
            "只输出 JSON：{\"translations\":{\"英文名\":\"中文名\"}}",
            json.dumps(names, ensure_ascii=False),
            "earnings-zh",
        )
        mapping = response.get("translations") if isinstance(response, dict) else {}
        if not isinstance(mapping, dict): return {}
        return {str(k): str(v).strip() for k, v in mapping.items() if str(v or "").strip()}
    except Exception as exc:
        _log(f"  calendar: 财报公司名补译失败 {type(exc).__name__}")
        return {}
def _calendar_fetch(url: str, headers: dict | None = None) -> bytes:
    """calendar_live 的 GET 抓取函数（宏观数据）。"""
    get_fn = _pkg_attr("get", get)
    return get_fn(url, headers=headers) if headers else get_fn(url)
def _calendar_post(url: str, payload: dict, headers: dict | None = None,
                   timeout: float = calendar_live.EARNINGS_TIMEOUT_S) -> bytes:
    """calendar_live 的 POST 抓取函数（TradingView 财报日历，严控 8s 超时）。"""
    return calendar_live.default_post(url, payload, headers, timeout=timeout)
_FED_NOISE_RE = re.compile(
    r"supervision|banking regulation|regulatory|community|payment|welcoming remarks|opening remarks|"
    r"fair lending|cra\b|basel|capital requirement|award|ceremony|financial literacy|"
    r"银行业监管|金融监管|社区|支付系统|开幕致辞|欢迎致辞|颁奖",
    re.I,
)
_FED_CORE_RE = re.compile(
    r"fomc|powell|monetary policy|economic outlook|inflation|interest rate|press conference|minutes|"
    r"鲍威尔|货币政策|利率|通胀|经济前景",
    re.I,
)
def _is_relevant_fed_event(speaker: str, title: str, topic: str) -> bool:
    """保留 FOMC / 货币政策 / 经济展望相关讲话，过滤纯银行业监管、社区发展与礼仪致辞。"""
    core_text = f"{title} {topic}"
    if _FED_CORE_RE.search(core_text): return True
    return not _FED_NOISE_RE.search(f"{speaker} {core_text}")
def calendar(now: datetime | None = None) -> dict | None:
    """慢轨日程：宏观数据与财报由 calendar_live 抓（窗口 [now-12h, now+36h]，带三态与 surprise），美联储讲话在这里抓。"""
    now = now or datetime.now(timezone.utc)
    fed_end = now + timedelta(hours=72)
    economic, fed_speakers, earnings = [], [], []
    try:
        calendar_fetch = _pkg_attr("_calendar_fetch", _calendar_fetch)
        economic, _source = calendar_live.fetch_economic(now, calendar_fetch)
    except Exception as exc:
        _log(f"  calendar: 经济数据失败 {type(exc).__name__}")
    try:
        raw = _pkg_attr("get", get)("https://www.federalreserve.gov/json/calendar.json").decode("utf-8-sig")
        doc = json.loads(raw)
        rows = doc if isinstance(doc, list) else doc.get("events") or doc.get("data") or []
        fed_rows = []
        for row in rows if isinstance(rows, list) else []:
            when = _parse_fed_when(row)
            if not (when and now - timedelta(hours=2) <= when <= fed_end): continue
            title = str(row.get("title") or row.get("event") or "").strip()
            etype = str(row.get("type") or "").lower()
            if not (any(k in etype for k in ("speech", "fomc", "testimony"))
                    or any(k in title.lower() for k in ("speech", "fomc", "testimony", "remarks", "discussion", "chair", "governor"))):
                continue
            speaker = str(row.get("speaker") or row.get("name") or "").strip()
            if not speaker and " - " in title:
                speaker = title.split(" - ", 1)[1].strip()
            topic = str(row.get("topic") or row.get("description") or title).strip()
            if not _is_relevant_fed_event(speaker, title, topic): continue
            url = str(row.get("url") or row.get("live") or row.get("href") or "").strip()
            if url.startswith("/"):
                url = "https://www.federalreserve.gov" + url
            fed_rows.append((when, {"time_bj": _bj_string(when.isoformat()), "speaker": speaker or "美联储",
                "topic": topic, "title_en": title or topic, "url": url}))
        fed_speakers = [x[1] for x in sorted(fed_rows, key=lambda x: x[0])[:3]]
    except Exception as exc:
        _log(f"  calendar: 美联储失败 {type(exc).__name__}")
    try:
        calendar_post = _pkg_attr("_calendar_post", _calendar_post)
        earnings = calendar_live.fetch_earnings(now, post=calendar_post) or []
        # 公司名一律简体中文：内置映射 + LLM 批量补译一次，失败退回 symbol
        pending = [x["name_en"] for x in earnings if x["symbol"] not in EARNINGS_NAME_ZH]
        translated = _pkg_attr("_translate_earnings_names", _translate_earnings_names)(pending) if pending else {}
        for row in earnings:
            row["name"] = (EARNINGS_NAME_ZH.get(row["symbol"])
                           or translated.get(row["name_en"]) or row["symbol"])
    except Exception as exc:
        _log(f"  calendar: 财报失败 {type(exc).__name__}")
    if not economic and not fed_speakers and not earnings: return None
    return {"asof": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "window_label": "今晚美股与未来 24 小时", "economic": economic,
            "fed_speakers": fed_speakers, "earnings": earnings}
