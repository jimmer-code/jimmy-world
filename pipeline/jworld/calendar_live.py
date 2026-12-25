from __future__ import annotations
import argparse
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo
SCHEMA = 1
UTC = timezone.utc
BJ = timezone(timedelta(hours=8))
ET = ZoneInfo("America/New_York")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131 Safari/537.36"
WSCN_URL = "https://api-one-wscn.awtmt.com/apiv1/finance/macrodatas"
FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
NASDAQ_CAL_URL = "https://api.nasdaq.com/api/calendar/earnings?date={date}"
NASDAQ_SURPRISE_URL = "https://api.nasdaq.com/api/company/{symbol}/earnings-surprise"
NASDAQ_EPS_URL = "https://api.nasdaq.com/api/quote/{symbol}/eps"
NASDAQ_HEADERS = {"Accept": "application/json, text/plain, */*", "User-Agent": UA,
                  "Origin": "https://www.nasdaq.com", "Referer": "https://www.nasdaq.com/"}
TRADINGVIEW_SCAN_URL = "https://scanner.tradingview.com/america/scan"
TRADINGVIEW_HEADERS = {"Accept": "application/json", "Content-Type": "application/json", "User-Agent": UA}
TRADINGVIEW_COLUMNS = (
    "name",
    "description",
    "market_cap_basic",
    "subtype",
    "earnings_release_date",
    "earnings_release_next_date",
    "earnings_release_trading_date_fq",
    "earnings_per_share_fq",
    "earnings_per_share_forecast_fq",
    "earnings_per_share_forecast_next_fq",
    "earnings_release_time",
    "earnings_release_next_time",
    "fiscal_period_current",
)
EARNINGS_TIMEOUT_S = 8.0
EARNINGS_TOTAL_BUDGET_S = 9.5
EARN_MIN_SCAN_CAP = 10_000_000_000
WINDOW_BACK, WINDOW_AHEAD = timedelta(hours=12), timedelta(hours=36)
MACRO_WINDOW, EARN_WINDOW = timedelta(minutes=15), timedelta(minutes=45)
IDLE_SECONDS, BURST_SECONDS = 1800, 45
ECO_MAX, ECO_FALLBACK_MEDIUM = 6, 2
EARN_MAX, ACTUAL_FETCH_MAX = 5, 8
ACTUAL_RETRY_S, CAL_REFRESH_S, EARN_MIN_CAP_B = 1800, 1800, 100
WSCN_COUNTRIES = {"US": "美国", "CN": "中国", "EA": "欧元区", "JP": "日本"}
WSCN_COUNTRY_MAP = {"US": "US", "CH": "CN", "CN": "CN", "TE": "EA", "EA": "EA", "JN": "JP", "JP": "JP"}
FF_COUNTRIES = {"USD": "US", "CNY": "CN", "EUR": "EA", "JPY": "JP"}
_CORE_MACRO_RE = {
    "US": re.compile(
        r"^(?:\d+月)?(?:核心)?PCE物价指数同比$|标普全球(?:制造业|服务业)PMI(?:初值|终值)?$|JOLTS职位空缺"
        r"|^(?:\d+月)?(?:核心)?CPI环比$|^(?:\d+月)?(?:核心)?PPI同比$|平均每小时工资同比$"
        r"|密歇根大学消费者信心指数(?:初值|终值)?$|谘商会消费者信心指数$|^(?:\d+月)?耐用品订单环比初值$|芝加哥PMI$"
        r"|S&P Global (?:Manufacturing|Services) PMI|JOLTS Job Openings|Core PCE Price Index|CB Consumer Confidence|Prelim UoM Consumer Sentiment",
        re.I,
    ),
    "CN": re.compile(r"官方非制造业PMI|城镇固定资产投资同比|城镇调查失业率|出口同比|进口同比|GDP同比"),
    "EA": re.compile(r"(?:核心)?调和CPI同比|GDP(?:同比|季环比)"),
    "JP": re.compile(r"^(?:\d+月)?CPI(?:\(除生鲜食品\))?同比$|实际GDP年化季环比初值|日本央行.*利率|政策利率"),
}
SURPRISE_ZH = {"beat": "高于预期", "miss": "低于预期", "inline": "符合预期"}
EARN_ALLOW = {"NVDA", "AAPL", "MSFT", "GOOGL", "GOOG", "AMZN", "META", "TSLA", "AMD", "AVGO", "TSM", "ASML",
              "MU", "ARM", "INTC", "NFLX", "ORCL", "CRM", "PLTR", "COIN", "JPM", "GS", "BRK-B", "BABA", "PDD",
              "JD", "BIDU", "NTES", "TCOM", "BILI", "NIO", "XPEV", "LI"}
_EARN_ET_TIME = {"bmo": (8, 0), "amc": (16, 5)}
_SESSION_ZH = {"bmo": "盘前", "amc": "盘后"}
_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
EARNINGS_NAME_ZH = {
    "NVDA": "英伟达", "AAPL": "苹果", "MSFT": "微软", "GOOGL": "谷歌", "GOOG": "谷歌", "AMZN": "亚马逊", "META": "Meta", "TSLA": "特斯拉",
    "AMD": "超威半导体", "AVGO": "博通", "TSM": "台积电", "NFLX": "奈飞", "JPM": "摩根大通", "GS": "高盛", "MS": "摩根士丹利", "BAC": "美国银行",
    "WFC": "富国银行", "C": "花旗", "V": "维萨", "MA": "万事达", "AXP": "美国运通", "BRK-B": "伯克希尔", "UNH": "联合健康", "LLY": "礼来",
    "PFE": "辉瑞", "MRNA": "莫德纳", "JNJ": "强生", "ABBV": "艾伯维", "WMT": "沃尔玛", "COST": "好市多", "HD": "家得宝", "TGT": "塔吉特",
    "LOW": "劳氏", "MCD": "麦当劳", "SBUX": "星巴克", "NKE": "耐克", "KO": "可口可乐", "PEP": "百事", "PG": "宝洁", "DIS": "迪士尼",
    "ORCL": "甲骨文", "CRM": "赛富时", "ADBE": "奥多比", "INTC": "英特尔", "QCOM": "高通", "TXN": "德州仪器", "IBM": "IBM", "CSCO": "思科",
    "AMAT": "应用材料", "MU": "美光科技", "NOW": "ServiceNow", "SNOW": "Snowflake", "PLTR": "Palantir", "ARM": "Arm", "SMCI": "超微电脑", "DELL": "戴尔",
    "WDAY": "Workday", "CRWD": "CrowdStrike", "ZS": "Zscaler", "MDB": "MongoDB", "HPQ": "惠普", "UBER": "优步", "ABNB": "爱彼迎", "COIN": "Coinbase",
    "DASH": "DoorDash", "PANW": "派拓网络", "SHOP": "Shopify", "MELI": "美客多", "SE": "Sea", "GRAB": "Grab", "CPNG": "Coupang", "XOM": "埃克森美孚",
    "CVX": "雪佛龙", "SLB": "斯伦贝谢", "CAT": "卡特彼勒", "DE": "迪尔", "BA": "波音", "LMT": "洛克希德马丁", "RTX": "雷神", "GE": "通用电气",
    "F": "福特", "GM": "通用汽车", "RIVN": "Rivian", "BABA": "阿里巴巴", "PDD": "拼多多", "JD": "京东", "BIDU": "百度", "NTES": "网易",
    "TCOM": "携程", "BILI": "哔哩哔哩", "NIO": "蔚来", "XPEV": "小鹏汽车", "LI": "理想汽车", "FUTU": "富途", "TIGR": "老虎证券", "ZTO": "中通快递",
    "BEKE": "贝壳", "TME": "腾讯音乐", "YUMC": "百胜中国", "LKNCY": "瑞幸咖啡", "HTHT": "华住", "EDU": "新东方", "TAL": "好未来", "GOTU": "高途",
    "IQ": "爱奇艺", "WB": "微博", "GDS": "万国数据", "VNET": "世纪互联", "KC": "金山云", "BZ": "BOSS直聘", "ZH": "知乎", "VIPS": "唯品会",
    "DIDIY": "滴滴", "JKS": "晶科能源", "CSIQ": "阿特斯", "DQ": "大全新能源", "UMC": "联电", "ASML": "阿斯麦", "SAP": "SAP", "BHP": "必和必拓",
    "RIO": "力拓", "VALE": "淡水河谷", "SHEL": "壳牌", "TTE": "道达尔", "BP": "BP", "TM": "丰田", "HMC": "本田", "SONY": "索尼",
    "RY": "加拿大皇家银行", "TD": "道明银行", "HSBC": "汇丰", "BCS": "巴克莱", "UL": "联合利华", "DEO": "帝亚吉欧", "NVO": "诺和诺德", "AZN": "阿斯利康",
    "GSK": "葛兰素史克", "SAN": "桑坦德银行", "UBS": "瑞银", "BUD": "百威英博", "PM": "菲利普莫里斯", "BTI": "英美烟草", "INFY": "印孚瑟斯", "HDB": "HDFC银行",
    "IBN": "ICICI银行", "TTM": "塔塔汽车", "FCX": "自由港", "NEM": "纽蒙特", "GOLD": "巴里克黄金", "SCCO": "南方铜业", "MDT": "美敦力", "BBY": "百思买",
    "ADI": "亚德诺", "ADSK": "欧特克", "DLTR": "美元树",
}
def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)
def default_fetch(url: str, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.read()
def default_post(url: str, payload: dict, headers: dict | None = None,
                 timeout: float = EARNINGS_TIMEOUT_S) -> bytes:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"User-Agent": UA, "Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=max(0.5, float(timeout))) as resp:
        return resp.read()
def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
def parse_iso(value) -> datetime | None:
    if not value: return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
def bj(dt: datetime) -> str:
    return dt.astimezone(BJ).strftime("%Y-%m-%d %H:%M")

_NUM = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
_NUM_POWER = {"k": 3, "m": 6, "b": 9}
def _quantity(value) -> tuple[float | None, int, int, int]:
    if isinstance(value, bool) or value is None: return None, 0, 0, 0
    if isinstance(value, (int, float)):
        number = float(value)
        if not math.isfinite(number): return None, 0, 0, 0
        exp = int(Decimal(repr(number)).as_tuple().exponent)
        return number, max(0, -exp), 0, exp
    text = str(value).strip()
    if not text: return None, 0, 0, 0
    negative = text.startswith("(") and text.endswith(")")
    cleaned = text.replace(",", "")
    match = _NUM.search(cleaned)
    if not match: return None, 0, 0, 0
    raw = match.group(0)
    try:
        number = float(raw)
    except ValueError:
        return None, 0, 0, 0
    if not math.isfinite(number): return None, 0, 0, 0
    mantissa, _, exponent = raw.lower().partition("e")
    frac = len(mantissa.split(".", 1)[1]) if "." in mantissa else 0
    power = _NUM_POWER.get(cleaned[match.end():match.end() + 1].lower(), 0)
    exp_int = int(exponent or 0)
    unit_exp = power + exp_int - frac
    decimals = max(0, frac - exp_int - power)
    return (-abs(number) if negative else number), decimals, power, unit_exp
def parse_num(value) -> tuple[float | None, int]:
    number, decimals, _power, _unit_exp = _quantity(value)
    return number, decimals
def surprise(actual, forecast) -> str | None:
    a, _, a_power, _ = _quantity(actual)
    f, _, f_power, f_unit_exp = _quantity(forecast)
    if a is None or f is None: return None
    a_value, f_value = a * 10.0 ** a_power, f * 10.0 ** f_power
    if not (math.isfinite(a_value) and math.isfinite(f_value)): return None
    quant = Decimal(1).scaleb(f_unit_exp)
    a_round = Decimal(str(a_value)).quantize(quant, rounding=ROUND_HALF_UP)
    f_round = Decimal(str(f_value)).quantize(quant, rounding=ROUND_HALF_UP)
    if a_round == f_round: return "inline"
    return "beat" if a_value > f_value else "miss"
def status_of(release_at: datetime, has_actual: bool, now: datetime) -> str:
    return "released" if has_actual else ("upcoming" if release_at > now else "pending")
def _text(value) -> str | None:
    text = str(value if value is not None else "").strip()
    return text or None
def _with_unit(value, unit: str, title: str) -> str | None:
    text = _text(value)
    if text is None: return None
    if unit and unit not in title and not text.endswith(unit):
        text += unit
    return text

def _econ_row(when: datetime, country: str, title: str, impact: str, *, forecast, previous, actual,
              revised, source: str, title_en, imp: int, raw_id: str) -> dict:
    return {"id": raw_id, "release_at": iso(when), "time_bj": bj(when), "country": country,
            "country_zh": WSCN_COUNTRIES[country], "title": title, "title_en": title_en, "impact": impact,
            "forecast": forecast, "previous": previous, "actual": actual, "revised": revised,
            "source": source, "_imp": imp}
def _is_core_macro(country: str, title: str) -> bool:
    pat = _CORE_MACRO_RE.get(country)
    return bool(pat and pat.search(title))
def parse_wscn(doc: dict, now: datetime) -> list[dict]:
    items = ((doc or {}).get("data") or {}).get("items") or []
    lo, hi, rows = now - WINDOW_BACK, now + WINDOW_AHEAD, []
    for item in items:
        if not isinstance(item, dict): continue
        country = WSCN_COUNTRY_MAP.get(str(item.get("country_id") or "").upper())
        importance = int(item.get("importance") or 0)
        if item.get("calendar_type") != "FD" or not country or importance < 2: continue
        try:
            when = datetime.fromtimestamp(int(item["public_date"]), UTC)
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        title = str(item.get("title") or "").strip()
        if not title or not (lo <= when <= hi): continue
        unit = str(item.get("unit") or "").strip()
        impact = "high" if importance >= 3 or _is_core_macro(country, title) else "medium"
        rows.append(_econ_row(
            when, country, title, impact,
            forecast=_with_unit(item.get("forecast"), unit, title),
            previous=_with_unit(item.get("previous"), unit, title),
            actual=_with_unit(item.get("actual"), unit, title),
            revised=_with_unit(item.get("revised"), unit, title),
            source="wscn", title_en=None, imp=importance, raw_id=f"wscn-{item.get('id')}"))
    return rows
def parse_ff(doc, now: datetime) -> list[dict]:
    lo, hi, rows = now - WINDOW_BACK, now + WINDOW_AHEAD, []
    for row in doc if isinstance(doc, list) else []:
        if not isinstance(row, dict): continue
        when = parse_iso(row.get("date") or row.get("timestamp"))
        country = FF_COUNTRIES.get(str(row.get("country") or "").upper())
        impact, title = str(row.get("impact") or "").lower(), str(row.get("title") or row.get("event") or "").strip()
        if not (when and country and impact in {"high", "medium"} and title and lo <= when <= hi): continue
        when, actual = when.astimezone(UTC), _text(row.get("actual"))
        if actual is None and when + MACRO_WINDOW < now: continue
        key = hashlib.sha1(f"{iso(when)}|{country}|{title}".encode()).hexdigest()[:10]
        eff_impact = "high" if impact == "high" or _is_core_macro(country, title) else "medium"
        rows.append(_econ_row(when, country, title, eff_impact, forecast=_text(row.get("forecast")),
                              previous=_text(row.get("previous")), actual=actual, revised=None,
                              source="ff", title_en=title, imp=3 if impact == "high" else 2,
                              raw_id=f"ff-{key}"))
    return rows
_ECO_COUNTRY_PRIO = {"US": 0, "CN": 1, "EA": 2, "JP": 3}
def select_economic(rows: list[dict], now: datetime, limit: int = ECO_MAX) -> list[dict]:
    def when(row):
        return parse_iso(row["release_at"])
    highs = [r for r in rows if r["impact"] == "high"]
    if highs:
        highs.sort(key=lambda r: (_ECO_COUNTRY_PRIO.get(r.get("country"), 9), -r["_imp"], when(r), r["id"]))
        selected = highs[:limit]
    else:
        mediums = sorted(rows, key=lambda r: (_ECO_COUNTRY_PRIO.get(r.get("country"), 9),
                                              abs((when(r) - now).total_seconds()), -r["_imp"], r["id"]))
        selected = mediums[: min(limit, ECO_FALLBACK_MEDIUM)]
    out = []
    for row in sorted(selected, key=lambda r: (when(r), -r["_imp"], r["id"])):
        row = {k: v for k, v in row.items() if not k.startswith("_")}
        row["status"] = status_of(when(row), row.get("actual") is not None, now)
        row["surprise"] = surprise(row.get("actual"), row.get("forecast")) if row["status"] == "released" else None
        row["surprise_zh"] = SURPRISE_ZH.get(row["surprise"])
        out.append(row)
    return out
def fetch_economic(now: datetime, fetch=default_fetch) -> tuple[list[dict], str | None]:
    start, end = int((now - WINDOW_BACK).timestamp()), int((now + WINDOW_AHEAD).timestamp())
    try:
        rows = parse_wscn(json.loads(fetch(f"{WSCN_URL}?start={start}&end={end}", None).decode("utf-8-sig")), now)
        if rows: return select_economic(rows, now), "wscn"
        _log("  calendar_live: 华尔街见闻窗口内无数据，回退 ForexFactory")
    except Exception as exc:  # noqa: BLE001
        _log(f"  calendar_live: 华尔街见闻失败 {type(exc).__name__}，回退 ForexFactory")
    try:
        rows = parse_ff(json.loads(fetch(FF_URL, None).decode("utf-8-sig")), now)
        return (select_economic(rows, now), "ff") if rows else ([], None)
    except Exception as exc:  # noqa: BLE001
        _log(f"  calendar_live: ForexFactory 失败 {type(exc).__name__}")
    return [], None

def quarter_key(value) -> str | None:
    text = str(value or "").strip().lower()
    m = re.match(r"^([a-z]{3})[a-z]*[\s/.-]+(\d{4})$", text)
    if m and m.group(1) in _MONTHS: return f"{m.group(2)}-{_MONTHS[m.group(1)]:02d}"
    m = re.match(r"^(\d{1,2})[\s/.-]+(\d{4})$", text)
    return f"{m.group(2)}-{int(m.group(1)):02d}" if m and 1 <= int(m.group(1)) <= 12 else None
def _parse_mdy(value) -> date | None:
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{2,4})$", str(value or "").strip())
    if not m: return None
    year = int(m.group(3))
    try:
        return date(year + (2000 if year < 100 else 0), int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None
def _fmt_eps(value: float) -> str:
    return f"-${abs(value):.2f}" if value < 0 else f"${value:.2f}"
def _eps_hit(eps: float, surprise_pct=None) -> dict:
    return {"eps_actual": _fmt_eps(eps), "surprise_pct": round(surprise_pct, 2) if surprise_pct is not None else None}
def match_surprise(doc: dict, fiscal_quarter: str, report_date: date) -> dict | None:
    want = quarter_key(fiscal_quarter)
    if not want: return None
    table = (((doc or {}).get("data") or {}).get("earningsSurpriseTable") or {}).get("rows") or []
    for row in table:
        if not isinstance(row, dict) or quarter_key(row.get("fiscalQtrEnd")) != want: continue
        reported = _parse_mdy(row.get("dateReported"))
        if reported is None or abs((reported - report_date).days) > 3: continue
        eps, _ = parse_num(row.get("eps"))
        if eps is None: continue
        pct, _ = parse_num(row.get("percentageSurprise"))
        return _eps_hit(eps, pct)
    return None
def match_quote_eps(doc: dict, fiscal_quarter: str) -> dict | None:
    want = quarter_key(fiscal_quarter)
    if not want: return None
    for row in ((doc or {}).get("data") or {}).get("earningsPerShare") or []:
        if not isinstance(row, dict) or row.get("type") != "PreviousQuarter" or quarter_key(row.get("period")) != want: continue
        eps, _ = parse_num(row.get("earnings"))
        if eps is not None: return _eps_hit(eps)
    return None
def earnings_release_at(day: str, session: str) -> datetime | None:
    hm = _EARN_ET_TIME.get(session, _EARN_ET_TIME["amc"])
    try:
        d = datetime.strptime(str(day)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None
    return datetime(d.year, d.month, d.day, hm[0], hm[1], tzinfo=ET).astimezone(UTC)
def _session(raw) -> str:
    text = str(raw or "").lower()
    if "pre" in text or "before" in text or text == "bmo": return "bmo"
    if "after" in text or "post" in text or text == "amc": return "amc"
    return "" if "not-supplied" in text or not text else text
def parse_nasdaq_earnings(day: str, doc: dict, now: datetime) -> list[dict]:
    lo, hi, out = now - WINDOW_BACK, now + WINDOW_AHEAD, []
    for row in ((doc or {}).get("data") or {}).get("rows") or []:
        if not isinstance(row, dict): continue
        symbol = str(row.get("symbol") or "").upper().strip()
        if not symbol: continue
        cap, _ = parse_num(row.get("marketCap"))
        cap_b = cap / 1e9 if cap and cap > 10000 else cap
        if symbol not in EARN_ALLOW and (cap_b is None or cap_b < EARN_MIN_CAP_B): continue
        sess, eps = _session(row.get("time")), str(row.get("epsForecast") or "").strip()
        if not sess and not eps:
            continue
        when = earnings_release_at(day, sess)
        if when is None or not (lo <= when <= hi): continue
        out.append({"id": f"earn-{symbol}-{day}", "date": day, "release_at": iso(when),
                    "time_bj": bj(when) if sess in _EARN_ET_TIME else None,
                    "session": sess, "session_zh": _SESSION_ZH.get(sess, "待定" if not sess else "盘中"),
                    "symbol": symbol, "name": EARNINGS_NAME_ZH.get(symbol) or symbol,
                    "name_en": str(row.get("name") or symbol).strip(),
                    "market_cap_b": round(cap_b, 2) if cap_b is not None else None,
                    "fiscal_quarter": _text(row.get("fiscalQuarterEnding")), "eps_forecast": eps})
    return out
class LiveState:
    def __init__(self) -> None:
        self.actuals: dict[str, dict] = {}
        self.tried: dict[str, float] = {}
        self.calendars: dict[str, tuple[float, list]] = {}
def _earnings_actual(row: dict, fetch) -> dict | None:
    report_day = datetime.strptime(row["date"], "%Y-%m-%d").date()
    symbol = row["symbol"].lower()
    try:
        doc = json.loads(fetch(NASDAQ_SURPRISE_URL.format(symbol=symbol), NASDAQ_HEADERS).decode("utf-8-sig"))
        hit = match_surprise(doc, row.get("fiscal_quarter") or "", report_day)
        if hit: return hit
    except Exception as exc:  # noqa: BLE001
        _log(f"  calendar_live: {row['symbol']} earnings-surprise 失败 {type(exc).__name__}")
    try:
        doc = json.loads(fetch(NASDAQ_EPS_URL.format(symbol=symbol), NASDAQ_HEADERS).decode("utf-8-sig"))
        return match_quote_eps(doc, row.get("fiscal_quarter") or "")
    except Exception as exc:  # noqa: BLE001
        _log(f"  calendar_live: {row['symbol']} quote eps 失败 {type(exc).__name__}")
    return None
def _tv_session(raw) -> str:
    if raw == -1 or str(raw).strip() == "-1": return "bmo"
    if raw == 1 or str(raw).strip() == "1": return "amc"
    return ""
def _tv_epoch(value) -> datetime | None:
    if isinstance(value, bool) or value is None: return None
    try:
        ts = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(ts) or ts <= 0: return None
    try:
        return datetime.fromtimestamp(ts, UTC)
    except (OSError, OverflowError, ValueError):
        return None
def _tv_float(value) -> float | None:
    if isinstance(value, bool) or value is None: return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None
def _tv_payload(date_field: str, lo_ts: int, hi_ts: int, limit: int = 100) -> dict:
    return {
        "filter": [
            {"left": "type", "operation": "in_range", "right": ["stock", "dr"]},
            {"left": "market_cap_basic", "operation": "egreater", "right": EARN_MIN_SCAN_CAP},
            {"left": date_field, "operation": "in_range", "right": [lo_ts, hi_ts]},
        ],
        "options": {"lang": "en"},
        "symbols": {"query": {"types": []}, "tickers": []},
        "columns": list(TRADINGVIEW_COLUMNS),
        "sort": {"sortBy": "market_cap_basic", "sortOrder": "desc"},
        "range": [0, limit],
    }
def parse_tradingview_earnings(doc: dict, now: datetime) -> list[dict]:
    lo, hi, out = now - WINDOW_BACK, now + WINDOW_AHEAD, []
    for item in (doc or {}).get("data") or []:
        if not isinstance(item, dict): continue
        values = item.get("d")
        if not isinstance(values, list) or len(values) < len(TRADINGVIEW_COLUMNS): continue
        d = dict(zip(TRADINGVIEW_COLUMNS, values))
        raw_name = str(d.get("name") or "").strip().upper()
        if not raw_name or "/" in raw_name or str(d.get("subtype") or "").lower() == "preferred":
            continue
        symbol = raw_name.replace(".", "-")
        cap = _tv_float(d.get("market_cap_basic"))
        cap_b = cap / 1e9 if cap and cap > 0 else None
        if symbol not in EARN_ALLOW and (cap_b is None or cap_b < EARN_MIN_CAP_B):
            continue
        name_en = str(d.get("description") or symbol).strip()
        name_zh = EARNINGS_NAME_ZH.get(symbol) or symbol
        prev_dt = _tv_epoch(d.get("earnings_release_date"))
        next_dt = _tv_epoch(d.get("earnings_release_next_date"))
        if prev_dt is not None and lo <= prev_dt <= hi:
            sess = _tv_session(d.get("earnings_release_time"))
            day = prev_dt.astimezone(ET).date().isoformat()
            eps_val = _tv_float(d.get("earnings_per_share_fq"))
            fc_val = _tv_float(d.get("earnings_per_share_forecast_fq"))
            eps_actual = _fmt_eps(eps_val) if eps_val is not None else None
            eps_forecast = _fmt_eps(fc_val) if fc_val is not None else ""
            pct = round((eps_val - fc_val) / abs(fc_val) * 100, 2) if (eps_val is not None and fc_val) else None
            status = status_of(prev_dt, eps_actual is not None, now)
            surp = surprise(eps_actual, eps_forecast) if status == "released" else None
            out.append({"id": f"earn-{symbol}-{day}", "date": day, "release_at": iso(prev_dt),
                        "time_bj": bj(prev_dt), "session": sess,
                        "session_zh": _SESSION_ZH.get(sess, "待定" if not sess else "盘中"),
                        "symbol": symbol, "name": name_zh, "name_en": name_en,
                        "market_cap_b": round(cap_b, 2) if cap_b is not None else None,
                        "fiscal_quarter": _text(d.get("fiscal_period_current")),
                        "eps_forecast": eps_forecast, "eps_actual": eps_actual,
                        "surprise_pct": pct, "status": status, "surprise": surp,
                        "surprise_zh": SURPRISE_ZH.get(surp)})
            continue
        if next_dt is not None:
            sess = _tv_session(d.get("earnings_release_next_time"))
            day = next_dt.astimezone(ET).date().isoformat()
            when = earnings_release_at(day, sess)
            fc_val = _tv_float(d.get("earnings_per_share_forecast_next_fq"))
            if when is None or not (lo <= when <= hi) or (not sess and fc_val is None):
                continue
            status = status_of(when, False, now)
            out.append({"id": f"earn-{symbol}-{day}", "date": day, "release_at": iso(when),
                        "time_bj": bj(when) if sess in _EARN_ET_TIME else None, "session": sess,
                        "session_zh": _SESSION_ZH.get(sess, "待定" if not sess else "盘中"),
                        "symbol": symbol, "name": name_zh, "name_en": name_en,
                        "market_cap_b": round(cap_b, 2) if cap_b is not None else None,
                        "fiscal_quarter": None,
                        "eps_forecast": _fmt_eps(fc_val) if fc_val is not None else "",
                        "eps_actual": None, "surprise_pct": None, "status": status,
                        "surprise": None, "surprise_zh": None})
    return out
def fetch_earnings(now: datetime, fetch=None, state: LiveState | None = None, *, post=None) -> list[dict] | None:
    """用 TradingView Scanner 抓取财报日历（纯标准库 POST，单次 ≤8s、总耗时 ≤9.5s）。"""
    state, clock = state or LiveState(), time.time()
    cached = state.calendars.get("tv")
    if cached and clock - cached[0] < CAL_REFRESH_S:
        rows = cached[1]
    else:
        post_fn = post or default_post
        lo_ts = int((now - WINDOW_BACK).timestamp())
        hi_ts = int((now + WINDOW_AHEAD).timestamp())
        deadline = time.monotonic() + EARNINGS_TOTAL_BUDGET_S
        rows, ok = [], False
        queries = (
            ("earnings_release_next_date", lo_ts - 86400, hi_ts + 86400, 100),
            ("earnings_release_date", lo_ts, hi_ts, 50),
        )
        for field, q_lo, q_hi, limit in queries:
            remaining = deadline - time.monotonic()
            if remaining < 1.0:
                _log(f"  calendar_live: TradingView 财报查询超出预算，跳过 {field}")
                break
            try:
                raw = post_fn(
                    TRADINGVIEW_SCAN_URL,
                    _tv_payload(field, q_lo, q_hi, limit),
                    TRADINGVIEW_HEADERS,
                    timeout=min(EARNINGS_TIMEOUT_S, remaining),
                )
                doc = json.loads(raw.decode("utf-8-sig"))
                rows.extend(parse_tradingview_earnings(doc, now))
                ok = True
            except Exception as exc:  # noqa: BLE001
                _log(f"  calendar_live: TradingView 财报 ({field}) 失败 {type(exc).__name__}")
        if not ok:
            if not cached:
                return None
            rows = cached[1]
        else:
            state.calendars["tv"] = (clock, rows)
    by_id: dict[str, dict] = {}
    for row in rows:
        prev_row = by_id.get(row["id"])
        if prev_row is None or (prev_row.get("eps_actual") is None and row.get("eps_actual") is not None):
            by_id[row["id"]] = dict(row)
    uniq = list(by_id.values())
    uniq.sort(key=lambda r: (r["symbol"] not in EARN_ALLOW, -(r.get("market_cap_b") or 0), r["id"]))
    picked = sorted(uniq[:EARN_MAX], key=lambda r: (r["release_at"], -(r.get("market_cap_b") or 0), r["id"]))
    for row in picked:
        when = parse_iso(row["release_at"])
        if when is not None:
            row["status"] = status_of(when, row.get("eps_actual") is not None, now)
            row["surprise"] = surprise(row.get("eps_actual"), row.get("eps_forecast")) if row["status"] == "released" else None
            row["surprise_zh"] = SURPRISE_ZH.get(row["surprise"])
    return picked

def schedule(economic: list[dict], earnings: list[dict], now: datetime) -> tuple[int, str, str | None]:
    burst, upcoming = False, []
    for rows, window in ((economic, MACRO_WINDOW), (earnings, EARN_WINDOW)):
        for row in rows or []:
            when = parse_iso(row.get("release_at"))
            if row.get("status") == "released" or when is None: continue
            if when <= now <= when + window:
                burst = True
            elif when > now:
                upcoming.append(when)
    next_at = min(upcoming) if upcoming else None
    if burst: return BURST_SECONDS, "burst", iso(next_at) if next_at else None
    sleep = min(IDLE_SECONDS, int((next_at - now).total_seconds()) + 5) if next_at else IDLE_SECONDS
    return max(5, sleep), "idle", iso(next_at) if next_at else None
def build(now: datetime | None = None, fetch=default_fetch, state: LiveState | None = None,
          *, post=None) -> tuple[dict, int]:
    now = now or datetime.now(UTC)
    economic, eco_src = fetch_economic(now, fetch)
    earnings = fetch_earnings(now, state=state, post=post)
    sleep, mode, next_at = schedule(economic, earnings or [], now)
    doc = {"schema": SCHEMA, "asof": iso(now), "mode": mode, "next_release_at": next_at,
           "window": {"from": iso(now - WINDOW_BACK), "to": iso(now + WINDOW_AHEAD)},
           "sources": {"economic": eco_src, "earnings": "tradingview" if earnings is not None else None},
           "economic": economic, "earnings": earnings or []}
    return doc, sleep
def write_atomic(path: str, doc: dict) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".calendar-live.", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="今晚日程快轨采集器")
    parser.add_argument("--out", default=os.environ.get("CAL_LIVE_OUT", "/var/www/world/data/calendar-live.json"))
    parser.add_argument("--once", action="store_true", help="抓一次写文件就退出")
    parser.add_argument("--print", dest="dry", action="store_true", help="抓一次打印到 stdout，不写文件")
    args, state = parser.parse_args(argv), LiveState()
    while True:
        try:
            doc, sleep = build(state=state)
        except Exception as exc:  # noqa: BLE001
            _log(f"calendar_live: 本轮失败 {type(exc).__name__}: {exc}")
            if args.once or args.dry: return 1
            time.sleep(120)
            continue
        if args.dry:
            print(json.dumps(doc, ensure_ascii=False, indent=2))
            return 0
        write_atomic(args.out, doc)
        counts = {k: sum(1 for r in doc[k] if r.get("status") == "released") for k in ("economic", "earnings")}
        _log(f"calendar_live: {doc['asof']} {doc['mode']} 宏观 {len(doc['economic'])}（已公布 {counts['economic']}）"
             f" 财报 {len(doc['earnings'])}（已公布 {counts['earnings']}）来源 {doc['sources']} 下次 {sleep}s")
        if args.once: return 0
        time.sleep(sleep)

if __name__ == "__main__":
    sys.exit(main())
