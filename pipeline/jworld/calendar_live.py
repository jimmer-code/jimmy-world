"""今晚日程快轨：宏观数据与美股财报的「出没出、出了多少」。
只用标准库：pipeline（layers.calendar）import 它生成版次里的慢轨，
tencent 上把这一个文件单独拷到 /opt/world-calendar-live/ 常驻运行，
原子写 /var/www/world/data/calendar-live.json（契约见 docs/data-contract.md「日程快轨」）。
    python3 calendar_live.py            # 常驻：空闲 30 分钟一抓，发布窗口内 45 秒一抓
    python3 calendar_live.py --once     # 抓一次写文件就退出
    python3 calendar_live.py --print    # 抓一次打印到 stdout，不写文件（dry run）
"""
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
WINDOW_BACK, WINDOW_AHEAD = timedelta(hours=12), timedelta(hours=36)
MACRO_WINDOW, EARN_WINDOW = timedelta(minutes=15), timedelta(minutes=45)   # 发布窗口 [t, t+n]
IDLE_SECONDS, BURST_SECONDS = 1800, 45
ECO_MAX, ECO_FALLBACK_MEDIUM = 6, 2      # 只有窗口内完全没有高影响数据时，才用最多 2 条中影响兜底
EARN_MAX, ACTUAL_FETCH_MAX = 5, 8        # 每轮最多查几家已过时刻财报的实际 EPS
ACTUAL_RETRY_S, CAL_REFRESH_S, EARN_MIN_CAP_B = 1800, 1800, 100
WSCN_COUNTRIES = {"US": "美国", "CN": "中国", "EA": "欧元区", "JP": "日本"}
# 华尔街见闻实际 country_id：CH=中国（瑞士为 SZ）、TE=欧元区、JN=日本；保留标准码作兼容别名
WSCN_COUNTRY_MAP = {"US": "US", "CH": "CN", "CN": "CN", "TE": "EA", "EA": "EA", "JN": "JP", "JP": "JP"}
FF_COUNTRIES = {"USD": "US", "CNY": "CN", "EUR": "EA", "JPY": "JP"}
# 华尔街见闻/FF 常把部分核心主指标标为 imp=2（如标普全球 PMI、JOLTS、核心 PCE 同比、欧元区调和 CPI、日本全国 CPI）；
# 仅提权主指标（保留原 _imp=2 以便超限时仍弱于原生 imp≥3），不放行 ISM 细分项、EIA 库存等噪声。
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
# 高频大盘股/中概股中文名内置映射；未收录的由 pipeline 走 LLM 补译（快轨不调 LLM，退回 symbol）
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
    with urllib.request.urlopen(req, timeout=20) as resp:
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
    """→ (原样数值, 展示小数位, 量纲 10 的幂, 有效末位 10 的幂)。数值直接用真值，字符串支持科学计数法与 K/M/B。"""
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
    # 展示小数位（parse_num 兼容旧契约）；真实量纲末位幂 = power + exp_int - frac（220K → +3，0.3M → +5，3.2% → -1）
    unit_exp = power + exp_int - frac
    decimals = max(0, frac - exp_int - power)
    return (-abs(number) if negative else number), decimals, power, unit_exp
def parse_num(value) -> tuple[float | None, int]:
    """'0.3%' / '220K' / '$6.55' / '($0.01)' / '-1,234.5' → (数值, 小数位数)；解析不了 (None, 0)。
    K/M/B 量纲保留原始数字（兼容既有调用方），要按真实量级比较大小请用 _quantity。"""
    number, decimals, _power, _unit_exp = _quantity(value)
    return number, decimals
def surprise(actual, forecast) -> str | None:
    """只比数值大小：actual 按 forecast 的真实精度量子四舍五入后相等 → inline，否则 beat（高于）/ miss（低于）。"""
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
    """ForexFactory 周历（无实际值）：已过发布窗口还没 actual 的条目丢掉，免得永远「待公布」。"""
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
    """投资者精简口径：有高影响数据时只取高影响（不拿中影响硬凑条数），超限时优先中美与高重要度；
    只有窗口内完全没有高影响时，才补最多 ECO_FALLBACK_MEDIUM 条离现在最近的中影响。输出按时间排。"""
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
    """主源华尔街见闻，失败或为空回退 ForexFactory。返回 (条目, 来源)。"""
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
    """'Oct/2026' / 'Oct 2026' / '10/2026' → '2026-10'。"""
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
    """earnings-surprise 表里找本季：财季一致且公布日在财报日 ±3 天内；否则 None（绝不拿旧季度顶替）。"""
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
    """quote/eps 备源：本季已从 UpcomingQuarter 变成 PreviousQuarter 才算公布。"""
    want = quarter_key(fiscal_quarter)
    if not want: return None
    for row in ((doc or {}).get("data") or {}).get("earningsPerShare") or []:
        if not isinstance(row, dict) or row.get("type") != "PreviousQuarter" or quarter_key(row.get("period")) != want: continue
        eps, _ = parse_num(row.get("earnings"))
        if eps is not None: return _eps_hit(eps)
    return None
def earnings_release_at(day: str, session: str) -> datetime | None:
    """美东财报日 + 时段 → UTC 发布时刻；时段待定按盘后 16:05 估算（只用于状态与调度）。"""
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
        if not sess and not eps:      # 时段待定且无预期：多为 ADR 误入的噪音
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
    """常驻进程的内存缓存：已公布的实际 EPS 不再重查；Nasdaq 日历和 pending 财报按节奏重查。"""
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
def fetch_earnings(now: datetime, fetch=default_fetch, state: LiveState | None = None) -> list[dict] | None:
    """Nasdaq 日历（窗口覆盖的美东日期）+ 已过时刻条目补实际 EPS。全部日期都抓失败返回 None。"""
    state, clock = state or LiveState(), time.time()
    first, last = (now - WINDOW_BACK).astimezone(ET).date(), (now + WINDOW_AHEAD).astimezone(ET).date()
    days = [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]
    rows, ok = [], False
    for day in days:
        cached = state.calendars.get(day)
        if cached and clock - cached[0] < CAL_REFRESH_S:
            raw, ok = cached[1], True
        else:
            try:
                raw = json.loads(fetch(NASDAQ_CAL_URL.format(date=day), NASDAQ_HEADERS).decode("utf-8-sig"))
                state.calendars[day], ok = (clock, raw), True
            except Exception as exc:  # noqa: BLE001
                _log(f"  calendar_live: Nasdaq 财报日历 {day} 失败 {type(exc).__name__}")
                if not cached: continue
                raw, ok = cached[1], True
        rows.extend(parse_nasdaq_earnings(day, raw, now))
    if not ok: return None
    seen, uniq = set(), []
    for row in rows:
        if row["id"] not in seen:
            seen.add(row["id"])
            uniq.append(row)
    # 名单内优先，其次市值大的；再按时刻排
    uniq.sort(key=lambda r: (r["symbol"] not in EARN_ALLOW, -(r.get("market_cap_b") or 0), r["id"]))
    picked = sorted(uniq[:EARN_MAX], key=lambda r: (r["release_at"], -(r.get("market_cap_b") or 0), r["id"]))
    # 已过时刻：先用缓存；窗口内每轮查、窗口外 30 分钟查一次；每轮最多 ACTUAL_FETCH_MAX 家
    budget = ACTUAL_FETCH_MAX
    for row in sorted(picked, key=lambda r: -(r.get("market_cap_b") or 0)):
        when = parse_iso(row["release_at"])
        if when > now or row["id"] in state.actuals or budget <= 0: continue
        last_try = state.tried.get(row["id"])
        if not (when <= now <= when + EARN_WINDOW) and last_try is not None and clock - last_try < ACTUAL_RETRY_S: continue
        budget -= 1
        state.tried[row["id"]] = clock
        hit = _earnings_actual(row, fetch)
        if hit:
            state.actuals[row["id"]] = hit
    for row in picked:
        hit = state.actuals.get(row["id"]) or {}
        row["eps_actual"], row["surprise_pct"] = hit.get("eps_actual"), hit.get("surprise_pct")
        row["status"] = status_of(parse_iso(row["release_at"]), row["eps_actual"] is not None, now)
        row["surprise"] = surprise(row["eps_actual"], row["eps_forecast"]) if row["status"] == "released" else None
        if row["status"] == "released" and row["surprise_pct"] is None:
            a, _ = parse_num(row["eps_actual"])
            f, _ = parse_num(row["eps_forecast"])
            if a is not None and f:
                row["surprise_pct"] = round((a - f) / abs(f) * 100, 2)
        row["surprise_zh"] = SURPRISE_ZH.get(row["surprise"])
    return picked

def schedule(economic: list[dict], earnings: list[dict], now: datetime) -> tuple[int, str, str | None]:
    """→ (下次抓取前睡几秒, 'idle'|'burst', 下一条未公布条目的 release_at)。"""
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
def build(now: datetime | None = None, fetch=default_fetch, state: LiveState | None = None) -> tuple[dict, int]:
    now = now or datetime.now(UTC)
    economic, eco_src = fetch_economic(now, fetch)
    earnings = fetch_earnings(now, fetch, state)
    sleep, mode, next_at = schedule(economic, earnings or [], now)
    doc = {"schema": SCHEMA, "asof": iso(now), "mode": mode, "next_release_at": next_at,
           "window": {"from": iso(now - WINDOW_BACK), "to": iso(now + WINDOW_AHEAD)},
           "sources": {"economic": eco_src, "earnings": "nasdaq" if earnings is not None else None},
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
