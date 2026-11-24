"""地图数据层：地震、灾害、海上咽喉、国债收益率、汇率。任何一项失败就是 null。"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131 Safari/537.36"
ARC = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services"

# 顺序与 PortWatch 的 source 表一致
CHOKEPOINT_NAMES = [
    ("Suez Canal", "苏伊士运河"),
    ("Panama Canal", "巴拿马运河"),
    ("Bosporus Strait", "博斯普鲁斯海峡"),
    ("Bab el-Mandeb Strait", "曼德海峡"),
    ("Malacca Strait", "马六甲海峡"),
    ("Strait of Hormuz", "霍尔木兹海峡"),
    ("Cape of Good Hope", "好望角"),
    ("Gibraltar Strait", "直布罗陀海峡"),
    ("Dover Strait", "多佛尔海峡"),
    ("Oresund Strait", "厄勒海峡"),
    ("Taiwan Strait", "台湾海峡"),
    ("Korea Strait", "朝鲜海峡"),
    ("Tsugaru Strait", "津轻海峡"),
    ("Luzon Strait", "吕宋海峡"),
    ("Lombok Strait", "龙目海峡"),
    ("Ombai Strait", "翁拜海峡"),
    ("Bohai Strait", "渤海海峡"),
    ("Torres Strait", "托雷斯海峡"),
    ("Sunda Strait", "巽他海峡"),
    ("Makassar Strait", "望加锡海峡"),
    ("Magellan Strait", "麦哲伦海峡"),
    ("Yucatan Channel", "尤卡坦海峡"),
    ("Windward Passage", "向风海峡"),
    ("Mona Passage", "莫纳海峡"),
    ("Balabac Strait", "巴拉巴克海峡"),
    ("Bering Strait", "白令海峡"),
    ("Mindoro Strait", "民都洛海峡"),
    ("Kerch Strait", "刻赤海峡"),
]
CHOKEPOINT_ZH = dict(CHOKEPOINT_NAMES)


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def get(url: str, timeout: float = 60, headers: dict | None = None) -> bytes:
    req_headers = {"User-Agent": UA}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    return urllib.request.urlopen(req, timeout=timeout).read()


def quakes(now: datetime | None = None) -> list[dict]:
    doc = json.loads(get("https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson"))
    out = []
    for feature in doc.get("features", []):
        props = feature.get("properties") or {}
        lng, lat, depth = feature["geometry"]["coordinates"][:3]
        out.append(
            {
                "lat": round(lat, 4),
                "lng": round(lng, 4),
                "mag": props.get("mag"),
                "place": props.get("place") or "",
                "place_zh": None,
                "time": datetime.fromtimestamp(props.get("time", 0) / 1000, timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
                "depth": round(depth, 1) if isinstance(depth, (int, float)) else None,
            }
        )
    return sorted(out, key=lambda q: -(q["mag"] or 0))


def disasters(now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    doc = json.loads(get("https://www.gdacs.org/gdacsapi/api/events/geteventlist/EVENTS4APP"))
    out = []
    for feature in doc.get("features", []):
        props = feature.get("properties") or {}
        etype = props.get("eventtype")
        level = props.get("alertlevel")
        if etype == "EQ":  # 地震用 USGS
            continue
        if etype == "WF" and level == "Green":  # 山火只留非 Green
            continue
        end = props.get("todate") or props.get("fromdate")
        try:
            ended = datetime.fromisoformat(end).replace(tzinfo=timezone.utc)
            if ended < now - timedelta(days=7):
                continue
        except (TypeError, ValueError):
            pass
        lng, lat = (feature.get("geometry") or {}).get("coordinates", [None, None])[:2]
        out.append(
            {
                "lat": lat,
                "lng": lng,
                "type": etype,
                "name": props.get("name") or props.get("eventname") or "",
                "level": level,
                "country": props.get("country") or "",
            }
        )
    return out


def arcgis(path: str, timeout: float = 90, **params) -> list[dict]:
    params.setdefault("f", "json")
    rows, offset = [], 0
    while True:
        query = urllib.parse.urlencode(
            {**params, "resultOffset": offset, "resultRecordCount": 2000}
        )
        body = json.loads(get(f"{ARC}/{path}/FeatureServer/0/query?{query}", timeout=timeout))
        if body.get("error"):
            message = (body["error"] or {}).get("message") or body["error"]
            raise RuntimeError(f"ArcGIS {path}: {message}")
        features = body.get("features", [])
        rows += [feature["attributes"] for feature in features]
        if not body.get("exceededTransferLimit") or not features:
            return rows
        offset += len(features)


def _asof(value) -> str:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, timezone.utc).date().isoformat()
    return str(value)[:10]


def chokepoints(now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    ref = arcgis("PortWatch_chokepoints_database", where="1=1", outFields="portid,portname,lat,lon")
    if not ref:
        raise RuntimeError("PortWatch 咽喉要道参考表为空")
    since = (now - timedelta(days=42)).strftime("%Y-%m-%d")
    daily = arcgis(
        "Daily_Chokepoints_Data",
        where=f"date >= DATE '{since}'",  # date 字段已改为 DateOnly，timestamp 写法会被拒
        outFields="portid,portname,date,n_total,n_tanker,n_container",
    )
    if not daily:
        raise RuntimeError("PortWatch 日数据为空")
    by_port: dict = {}
    for row in daily:
        by_port.setdefault(row["portid"], []).append(row)
    out = []
    for port in ref:
        rows = sorted(by_port.get(port["portid"], []), key=lambda r: r["date"])
        if len(rows) < 14:
            continue
        last7, prev = rows[-7:], rows[-35:-7]

        def avg(rows_: list[dict], key: str) -> float:
            return sum((row.get(key) or 0) for row in rows_) / max(len(rows_), 1)

        name = port["portname"]
        asof = _asof(rows[-1]["date"])
        try:
            lag_days = max(0, (now.date() - datetime.fromisoformat(asof).date()).days)
        except ValueError:
            lag_days = 0
        out.append(
            {
                "name": name,
                "name_zh": CHOKEPOINT_ZH.get(name, name),
                "lat": port["lat"],
                "lng": port["lon"],
                "week": round(avg(last7, "n_total"), 1),
                "base": round(avg(prev, "n_total"), 1),
                "tanker": round(avg(last7, "n_tanker"), 1),
                "container": round(avg(last7, "n_container"), 1),
                "asof": asof,
                "lag_days": lag_days,
                "spark": [row["n_total"] for row in rows[-42:]],
            }
        )
    return out


def yields(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    out: dict = {}
    ns = {
        "d": "http://schemas.microsoft.com/ado/2007/08/dataservices",
        "m": "http://schemas.microsoft.com/ado/2007/08/dataservices/metadata",
    }
    month = now.strftime("%Y%m")
    root = ET.fromstring(
        get(
            "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
            f"pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value_month={month}"
        )
    )
    props = root.findall(".//m:properties", ns)
    last = props[-1]
    tenors = [
        ("3M", "BC_3MONTH", 0.25),
        ("1Y", "BC_1YEAR", 1),
        ("2Y", "BC_2YEAR", 2),
        ("5Y", "BC_5YEAR", 5),
        ("10Y", "BC_10YEAR", 10),
        ("20Y", "BC_20YEAR", 20),
        ("30Y", "BC_30YEAR", 30),
    ]
    out["US"] = {
        "date": last.find("d:NEW_DATE", ns).text[:10],
        "curve": [[label, years, float(last.find(f"d:{key}", ns).text)] for label, key, years in tenors],
    }

    rows = list(
        csv.reader(
            io.StringIO(
                get(
                    "https://api.statistiken.bundesbank.de/rest/data/BBSIS/"
                    "D.I.ZAR.ZI.EUR.S1311.B.A604..R.A.A._Z._Z.A?format=csv&lastNObservations=1"
                ).decode("utf-8-sig", "replace")
            ),
            delimiter=";",
        )
    )
    head, data = rows[0], rows[-1]
    curve = []
    for index, column in enumerate(head):
        match = re.search(r"\.R(\d\d)XX\.", column)
        if match and "FLAGS" not in column and data[index]:
            years = int(match.group(1))
            if years in (1, 2, 3, 5, 7, 10, 15, 20, 30):
                curve.append([f"{years}Y", years, float(data[index].replace(",", "."))])
    out["DE"] = {"date": data[0], "curve": curve}

    rows = list(
        csv.reader(
            io.StringIO(
                get(
                    "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv"
                ).decode("utf-8", "replace")
            )
        )
    )
    head = rows[1]
    data = [row for row in rows[2:] if row and re.match(r"\d{4}/", row[0])][-1]
    curve = [
        [label, int(label[:-1]), float(value)]
        for label, value in zip(head[1:], data[1:])
        if label in ("1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y") and value not in ("", "-")
    ]
    out["JP"] = {"date": data[0].replace("/", "-"), "curve": curve}
    try:
        cn = _china_yields()
        if cn:
            out["CN"] = cn
    except Exception as exc:
        _log(f"  yields: 中国国债失败 {type(exc).__name__}")
    return out


# 东方财富「中美国债收益率」：中国 2/5/10/30 年
CN_YIELD_COLS = (("2Y", 2, "EMM00588704"), ("5Y", 5, "EMM00166462"), ("10Y", 10, "EMM00166466"), ("30Y", 30, "EMM00166469"))


# 中债国债收益率曲线（到期）：完整期限，3 个月到 30 年；当天还没出就往前找
CB_TENORS = (("3M", 0.25), ("1Y", 1), ("2Y", 2), ("3Y", 3), ("5Y", 5), ("7Y", 7), ("10Y", 10), ("20Y", 20), ("30Y", 30))


def _chinabond_yields(now: datetime | None = None) -> dict | None:
    day = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("Asia/Shanghai")).date()
    for back in range(7):
        date = (day - timedelta(days=back)).isoformat()
        req = urllib.request.Request(
            "https://yield.chinabond.com.cn/cbweb-mn/yc/searchYc?xyzSelect=txy&workTimes="
            f"{date}&dxbj=0&qxll=0,&yqqxN=N&yqqxK=K&ycDefIds=2c9081e50a2f9606010a3068cae70001&wrjxCBFlag=0&locale=zh_CN",
            data=b"", headers={"User-Agent": UA},
        )
        doc = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8") or "[]")
        series = {round(float(x), 4): float(y) for x, y in ((doc[0] if doc else {}).get("seriesData") or [])}
        curve = [[label, years, round(series[years], 4)] for label, years in CB_TENORS if years in series]
        if len(curve) >= 5:
            return {"date": (doc[0].get("worktime") or date)[:10], "curve": curve}
    return None


def _china_yields() -> dict | None:
    try:
        cb = _chinabond_yields()
        if cb:
            return cb
    except Exception as exc:
        _log(f"  yields: 中债曲线失败，改用东方财富 {type(exc).__name__}")
    doc = json.loads(get(
        "https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPTA_WEB_TREASURYYIELD"
        "&columns=ALL&sortColumns=SOLAR_DATE&sortTypes=-1&pageNumber=1&pageSize=5"
    ).decode("utf-8"))
    for row in ((doc.get("result") or {}).get("data") or []):
        curve = [[label, years, round(float(row[key]), 4)] for label, years, key in CN_YIELD_COLS if _number(row.get(key)) is not None]
        if len(curve) >= 2:
            return {"date": str(row.get("SOLAR_DATE", ""))[:10], "curve": curve}
    return None


# 美元为基准的主流汇率（新浪实时）：1 美元 = rate 个该货币；invert 表示新浪报价是「该货币兑美元」
USD_FX_SPECS = (
    ("CNY", "fx_susdcny", "在岸人民币", "元", False),
    ("CNH", "fx_susdcnh", "离岸人民币", "元", False),
    ("JPY", "fx_susdjpy", "日元", "日元", False),
    ("EUR", "fx_seurusd", "欧元", "欧元", True),
    ("GBP", "fx_sgbpusd", "英镑", "英镑", True),
    ("HKD", "fx_susdhkd", "港币", "港元", False),
    ("KRW", "fx_susdkrw", "韩元", "韩元", False),
)


def _usd_quotes() -> list[dict]:
    """新浪外汇：[3]=昨收，[8]=最新价，最后一个字段=日期。change_pct 为美元相对该货币当日涨跌（正 = 美元走强）。"""
    url = "https://hq.sinajs.cn/list=" + ",".join(spec[1] for spec in USD_FX_SPECS)
    sina = _sina_fields(_market_get(url, {"Referer": "https://finance.sina.com.cn/"}))
    out = []
    for code, symbol, name, unit, invert in USD_FX_SPECS:
        fields = sina.get(symbol) or []
        price = _number(fields[8] if len(fields) > 8 else None) or _number(fields[1] if len(fields) > 1 else None)
        prev = _number(fields[3] if len(fields) > 3 else None)
        if not price or price <= 0:
            continue
        if invert:
            price, prev = 1 / price, (1 / prev if prev else None)
        out.append({"code": code, "name": name, "unit": unit, "rate": round(price, 4 if price < 100 else 2),
                    "change_pct": _pct(price, prev), "date": fields[-1] if fields and re.match(r"\d{4}-\d\d-\d\d$", fields[-1]) else None})
    return out


# 人民币视角：per 个外币 = rate 元（JPY/KRW 按 100 计）；全部由 usd 报价确定性换算
FX_CNY_SPECS = (
    ("USD", "美元", 1), ("EUR", "欧元", 1), ("JPY", "日元", 100),
    ("GBP", "英镑", 1), ("HKD", "港币", 1), ("KRW", "韩元", 100),
)


def _fx_cny(usd: list[dict]) -> list[dict]:
    """X/CNY = USDCNY / USDX；涨跌 = (1+USDCNY%)/(1+USDX%) − 1（正 = 外币升值）。"""
    base = {row["code"]: row for row in usd}
    cny_row = base.get("CNY") or {}
    usdcny = _number(cny_row.get("rate"))
    cny_chg = _number(cny_row.get("change_pct"))
    if not usdcny:
        return []
    out = []
    for code, name, per in FX_CNY_SPECS:
        row = base.get(code) or {}
        rate = _number(row.get("rate"))
        if code == "USD":
            cny_rate, chg = usdcny, cny_chg
        elif not rate or rate <= 0:
            continue
        else:
            cny_rate = usdcny / rate * per
            chg = None
            x_chg = _number(row.get("change_pct"))
            if cny_chg is not None and x_chg is not None:
                chg = ((1 + cny_chg / 100) / (1 + x_chg / 100) - 1) * 100
        out.append({"code": code, "name": name, "per": per,
                    "rate": round(cny_rate, 4 if per == 1 else 2),
                    "change_pct": round(chg, 2) if chg is not None else None})
    return out


# 国际惯例报价：EUR/USD、GBP/USD 为 1 欧/镑换多少美元；USD/JPY、USD/CNY 为 1 美元换多少
FX_PAIR_SPECS = (
    ("EUR/USD", "欧元兑美元", "EUR", True), ("GBP/USD", "英镑兑美元", "GBP", True),
    ("USD/JPY", "美元兑日元", "JPY", False), ("USD/CNY", "美元兑人民币", "CNY", False),
)


def _fx_pairs(usd: list[dict]) -> list[dict]:
    base = {row["code"]: row for row in usd}
    out = []
    for pair, name, code, invert in FX_PAIR_SPECS:
        row = base.get(code) or {}
        rate = _number(row.get("rate"))
        if not rate or rate <= 0:
            continue
        chg = _number(row.get("change_pct"))
        if invert:
            pair_rate = 1 / rate
            pair_chg = (1 / (1 + chg / 100) - 1) * 100 if chg is not None else None
        else:
            pair_rate, pair_chg = rate, chg
        out.append({"pair": pair, "name": name,
                    "rate": round(pair_rate, 4 if pair_rate < 100 else 2),
                    "change_pct": round(pair_chg, 2) if pair_chg is not None else None})
    return out


def fx(now: datetime | None = None) -> dict | None:
    now = now or datetime.now(timezone.utc)
    out: dict = {}
    try:
        start = (now - timedelta(days=9)).strftime("%Y-%m-%d")
        doc = json.loads(get(f"https://api.frankfurter.dev/v1/{start}..?from=USD"))
        days = sorted(doc["rates"])
        first, last = doc["rates"][days[0]], doc["rates"][days[-1]]
        # 每 1 美元能换多少本币；本币兑美元变化 = first/last - 1（正 = 本币升值）
        cny_rates = {}
        if "CNY" in last:
            cny_rates["USD"] = round(last["CNY"], 4)
            for currency in ("EUR", "HKD", "GBP"):
                if currency in last and last[currency]:
                    cny_rates[currency] = round(last["CNY"] / last[currency], 4)
            if "JPY" in last and last["JPY"]:
                cny_rates["JPY100"] = round(last["CNY"] / last["JPY"] * 100, 4)
        out.update({
            "from": days[0],
            "to": days[-1],
            "change": {k: round((first[k] / last[k] - 1) * 100, 2) for k in last if k in first},
            "rate": last,
            "cny_rates": cny_rates,
        })
    except Exception as exc:
        _log(f"  fx: frankfurter失败 {type(exc).__name__}")
    try:
        usd = _usd_quotes()
        if usd:
            out["usd"] = usd
            out["cny"] = _fx_cny(usd)
            out["pairs"] = _fx_pairs(usd)
            out["asof"] = now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    except Exception as exc:
        _log(f"  fx: 新浪外汇失败 {type(exc).__name__}")
    return out or None


def _number(value):
    try:
        cleaned = str(value).replace(",", "").replace("$", "").replace("%", "").strip()
        number = float(cleaned)
        return number if number == number else None
    except (TypeError, ValueError):
        return None


def _pct(price, previous):
    if price is None or previous in (None, 0):
        return None
    return round((price - previous) / previous * 100, 2)


def _normal_pct(value):
    """Eastmoney's fltt=2 is already percentage points, with old API
    variants occasionally returning basis-like values."""
    value = _number(value)
    if value is None:
        return None
    if abs(value) > 100 and abs(value) <= 10000:
        value /= 100
    return round(value, 2)


def _sina_fields(raw: bytes | str) -> dict[str, list[str]]:
    text = raw.decode("gbk", "replace") if isinstance(raw, bytes) else str(raw)
    out = {}
    for symbol, fields in re.findall(r'var hq_str_([A-Za-z0-9_-]+)="([^"]*)"', text):
        out[symbol] = fields.split(",")
    return out


def _market_get_once(url: str, headers: dict) -> bytes:
    try:
        return get(url, headers=headers)
    except TypeError:
        # 兼容旧测试或调用方注入的 get(url) 函数
        return get(url)


# 东财 push2 主域名对海外机器常回 502，编号镜像可用（2026-11-25 在 instabox 实测）
_PUSH2_MIRRORS = ("82.push2.eastmoney.com", "33.push2.eastmoney.com", "1.push2.eastmoney.com")


def _market_get(url: str, headers: dict) -> bytes:
    try:
        return _market_get_once(url, headers)
    except Exception:
        if "//push2.eastmoney.com/" not in url:
            raise
        last = None
        for host in _PUSH2_MIRRORS:
            try:
                return _market_get_once(url.replace("//push2.eastmoney.com/", f"//{host}/"), headers)
            except Exception as exc:  # noqa: BLE001
                last = exc
        raise last


def _eastmoney_rows(raw: bytes | str) -> list[dict]:
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    doc = json.loads(text)
    diff = ((doc.get("data") or {}).get("diff") or [])
    return list(diff.values()) if isinstance(diff, dict) else diff


# 全球股指统一规格：markets.indices 与 markets.world 共用同一次抓取与解析结果，
# 同一指数在两处 price / change_pct 完全一致（不再出现 DAX 两个数）。
# (ident, 中文名, region, iso3, 地图短名, 东财 secid 候选, 新浪 symbol, 当地时区, 新浪版式, 主指数, world 主指数)
INDEX_SPECS = (
    ("sse", "上证指数", "asia", "CHN", "中", ("1.000001",), "sh000001", "Asia/Shanghai", "sh", True, True),
    ("hsi", "恒生指数", "asia", "HKG", "港", ("100.HSI",), "rt_hkHSI", "Asia/Hong_Kong", "hk", True, True),
    ("spx", "标普500", "americas", "USA", "美", ("100.SPX",), "gb_inx", "America/New_York", "gb", True, True),
    ("n225", "日经225", "asia", "JPN", "日", ("100.N225",), "b_NKY", "Asia/Tokyo", "b", True, True),
    ("kospi", "韩国KOSPI", "asia", "KOR", "韩", ("100.KS11",), "b_KOSPI", "Asia/Seoul", "b", False, True),
    ("twii", "台湾加权", "asia", "TWN", "台", ("100.TWII",), None, "Asia/Taipei", "b", False, True),
    ("sensex", "印度SENSEX", "asia", "IND", "印", ("100.SENSEX",), "b_SENSEX", "Asia/Kolkata", "b", False, True),
    ("asx200", "澳洲标普200", "oceania", "AUS", "澳", ("100.AS51",), "b_AS51", "Australia/Sydney", "b", False, True),
    ("nz50", "新西兰50", "oceania", "NZL", "新西", ("100.NZ50",), None, "Pacific/Auckland", "b", False, True),
    ("sti", "新加坡海峡时报", "asia", "SGP", "新", ("100.STI",), "b_STI", "Asia/Singapore", "b", False, True),
    ("jkse", "印尼综合", "asia", "IDN", "印尼", ("100.JKSE",), "b_JCI", "Asia/Jakarta", "b", False, True),
    ("set", "泰国SET", "asia", "THA", "泰", ("100.SET",), None, "Asia/Bangkok", "b", False, True),
    ("klse", "马来西亚KLCI", "asia", "MYS", "马", ("100.KLSE",), None, "Asia/Kuala_Lumpur", "b", False, True),
    ("psi", "菲律宾综合", "asia", "PHL", "菲", ("100.PSI",), None, "Asia/Manila", "b", False, True),
    ("vnindex", "越南胡志明", "asia", "VNM", "越", ("100.VNINDEX",), None, "Asia/Ho_Chi_Minh", "b", False, True),
    ("kse100", "巴基斯坦KSE100", "asia", "PAK", "巴基", ("100.KSE100",), "b_KSE100", "Asia/Karachi", "b", False, True),
    ("ftse", "英国富时100", "europe", "GBR", "英", ("100.FTSE",), "b_UKX", "Europe/London", "b", False, True),
    ("dax", "德国DAX", "europe", "DEU", "德", ("100.GDAXI",), "b_DAX", "Europe/Berlin", "b", True, True),
    ("cac", "法国CAC40", "europe", "FRA", "法", ("100.FCHI",), "b_CAC", "Europe/Paris", "b", False, True),
    ("mib", "意大利MIB", "europe", "ITA", "意", ("100.MIB",), "b_FTSEMIB", "Europe/Rome", "b", False, True),
    ("ibex", "西班牙IBEX35", "europe", "ESP", "西", ("100.IBEX",), "b_IBEX", "Europe/Madrid", "b", False, True),
    ("aex", "荷兰AEX", "europe", "NLD", "荷", ("100.AEX",), "b_AEX", "Europe/Amsterdam", "b", False, True),
    ("ssmi", "瑞士SMI", "europe", "CHE", "瑞士", ("100.SSMI",), None, "Europe/Zurich", "b", False, True),
    ("bfx", "比利时BFX", "europe", "BEL", "比", ("100.BFX",), "b_BEL20", "Europe/Brussels", "b", False, True),
    ("atx", "奥地利ATX", "europe", "AUT", "奥", ("100.ATX",), None, "Europe/Vienna", "b", False, True),
    ("omxspi", "瑞典OMX", "europe", "SWE", "瑞典", ("100.OMXSPI",), None, "Europe/Stockholm", "b", False, True),
    ("osebx", "挪威OSEBX", "europe", "NOR", "挪", ("100.OSEBX",), None, "Europe/Oslo", "b", False, True),
    ("wig", "波兰WIG", "europe", "POL", "波", ("100.WIG",), None, "Europe/Warsaw", "b", False, True),
    ("rts", "俄罗斯RTS", "europe", "RUS", "俄", ("100.RTS",), None, "Europe/Moscow", "b", False, True),
    ("iseq", "爱尔兰ISEQ", "europe", "IRL", "爱", ("100.ISEQ",), None, "Europe/Dublin", "b", False, True),
    ("psi20", "葡萄牙PSI20", "europe", "PRT", "葡", ("100.PSI20",), None, "Europe/Lisbon", "b", False, True),
    ("ase", "希腊雅典综合", "europe", "GRC", "希", ("100.ASE",), None, "Europe/Athens", "b", False, True),
    ("omxc20", "丹麦OMXC20", "europe", "DNK", "丹", ("100.OMXC20",), None, "Europe/Copenhagen", "b", False, True),
    ("hex", "芬兰赫尔辛基", "europe", "FIN", "芬", ("100.HEX",), None, "Europe/Helsinki", "b", False, True),
    ("px", "捷克PX", "europe", "CZE", "捷", ("100.PX",), None, "Europe/Prague", "b", False, True),
    ("tsx", "加拿大标普TSX", "americas", "CAN", "加", ("100.TSX", "100.GSPTSE"), "b_GSPTSE", "America/Toronto", "b", False, True),
    ("bvsp", "巴西BOVESPA", "americas", "BRA", "巴西", ("100.BVSP",), "b_IBOV", "America/Sao_Paulo", "b", False, True),
    ("mxx", "墨西哥BOLSA", "americas", "MEX", "墨", ("100.MXX",), None, "America/Mexico_City", "b", False, True),
    ("merv", "阿根廷MERV", "americas", "ARG", "阿根", ("100.MERV",), None, "America/Argentina/Buenos_Aires", "b", False, True),
    ("ipsa", "智利IPSA", "americas", "CHL", "智", ("100.IPSA",), "b_IPSA", "America/Santiago", "b", False, True),
    ("xu100", "土耳其BIST100", "asia", "TUR", "土", ("100.XU100",), "b_XU100", "Europe/Istanbul", "b", False, True),
    ("ta35", "以色列TA35", "asia", "ISR", "以", ("100.TA35",), "b_TA-35", "Asia/Jerusalem", "b", False, True),
    ("egx30", "埃及EGX30", "africa", "EGY", "埃", ("100.EGX30",), None, "Africa/Cairo", "b", False, True),
    ("tasi", "沙特TASI", "asia", "SAU", "沙特", ("100.TASI",), None, "Asia/Riyadh", "b", False, True),
    # 美国次指数：不占世界地图国家位，挂到 USA 的 extra 数组
    ("ndx", "纳斯达克", "americas", "USA", "美", ("100.IXIC",), "gb_ixic", "America/New_York", "gb", True, False),
    ("dji", "道琼斯", "americas", "USA", "美", ("100.DJIA",), "gb_dji", "America/New_York", "gb", True, False),
)

# markets.indices 的输出顺序（world 顺序与 INDEX_SPECS 表一致）
INDEX_IDS = ("spx", "ndx", "dji", "sse", "hsi", "n225", "dax")

# 大宗商品：新浪 hf_* 版式 [0]=现价 [7]=昨结/昨收，日期字段在中后段
COMMODITY_SPECS = (
    ("brent", "hf_OIL", "布伦特原油", "美元/桶"),
    ("wti", "hf_CL", "WTI原油", "美元/桶"),
    ("gold", "hf_GC", "黄金", "美元/盎司"),
    ("silver", "hf_SI", "白银", "美元/盎司"),
    ("natgas", "hf_NG", "美国天然气 (Henry Hub)", "美元/百万英热"),
    ("copper", "hf_CAD", "伦铜", "美元/吨"),
)

# 东财大宗商品兜底（只在新浪缺失时）：secid → (ident, name, unit, tz)
EAST_COMMODITY_FALLBACK = (
    ("GC00Y", "gold", "黄金", "美元/盎司", "America/New_York"),
    ("CL00Y", "wti", "WTI原油", "美元/桶", "America/New_York"),
)

SINA_MARKET_SYMBOLS = tuple(
    dict.fromkeys(
        [symbol for _, symbol, _, _ in COMMODITY_SPECS]
        + [spec[6] for spec in INDEX_SPECS if spec[6]]
        + ["DINIW"]
    )
)
EAST_MARKET_SECIDS = tuple(
    dict.fromkeys(
        [secid for spec in INDEX_SPECS for secid in spec[5]]
        + [secid for secid, *_ in EAST_COMMODITY_FALLBACK]
    )
)

_USA_EXTRA_IDS = ("ndx", "dji")


def _sina_market_fields() -> dict:
    """一次抓取新浪侧全部行情符号（大宗商品、股指、美元指数）。"""
    url = "https://hq.sinajs.cn/list=" + ",".join(SINA_MARKET_SYMBOLS)
    try:
        return _sina_fields(_market_get(url, {"Referer": "https://finance.sina.com.cn/"}))
    except Exception as exc:
        _log(f"  markets: 新浪失败 {type(exc).__name__}")
        return {}


def _east_index_rows() -> dict:
    """一次抓取东财全部指数 secid（主指数 + 全球股指 + 大宗商品兜底）。"""
    secids = ",".join(EAST_MARKET_SECIDS)
    try:
        rows = _eastmoney_rows(_market_get(
            f"https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2&fields=f12,f14,f2,f3,f124&secids={secids}",
            {"Referer": "https://quote.eastmoney.com/"}))
        return {str(row.get("f12")): row for row in rows}
    except Exception as exc:
        _log(f"  markets: 东方财富失败 {type(exc).__name__}")
        return {}


def _sina_stamp(fields: list[str]) -> tuple[str | None, datetime | None]:
    """在新浪字段里找 ISO 日期；同行或下一列带 HH:MM[:SS] 时拼成北京时间。"""
    for index, raw in enumerate(fields):
        match = re.search(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}:\d{2}(?::\d{2})?))?", str(raw))
        if not match:
            continue
        day = match.group(1)
        hm = match.group(2)
        if not hm and index + 1 < len(fields):
            nxt = re.match(r"^(\d{1,2}:\d{2}(?::\d{2})?)$", str(fields[index + 1]).strip())
            hm = nxt.group(1) if nxt else None
        if hm:
            try:
                parts = [int(x) for x in hm.split(":")] + [0, 0]
                return day, datetime.fromisoformat(f"{day}T{parts[0]:02d}:{parts[1]:02d}:{parts[2]:02d}").replace(tzinfo=config.BEIJING)
            except ValueError:
                return day, None
        return day, None
    return None, None


def _local_date(stamp: datetime | None, day: str | None, tz: str) -> str | None:
    """北京时间的行情时刻换算成当地交易日；无时间时直接用原始日期。"""
    if stamp is not None:
        try:
            return stamp.astimezone(ZoneInfo(tz)).date().isoformat()
        except (ValueError, KeyError):
            pass
    return day


def _fresh_day(day: str | None, now: datetime) -> bool:
    """新浪兜底指数常带陈旧日期：超过 4 天的一律不用。"""
    if not day:
        return False
    try:
        return now.date() - datetime.strptime(day, "%Y-%m-%d").date() <= timedelta(days=4)
    except ValueError:
        return False


def _sina_quote(spec: tuple, sina: dict, now: datetime) -> dict | None:
    """解析单只指数的新浪行情。非主指数的 b_* 兜底行必须有新鲜日期。"""
    ident, name, region, iso, label, east_ids, symbol, tz, kind, main, primary = spec
    fields = sina.get(symbol.replace("-", "_")) or sina.get(symbol) or [] if symbol else []
    price = change = None
    if kind == "gb":  # gb_*: [1]=现价 [2]=涨跌幅
        price = _number(fields[1] if len(fields) > 1 else None)
        change = _number(fields[2] if len(fields) > 2 else None)
    elif kind == "b":  # b_*: [1]=现价 [3]=涨跌幅
        price = _number(fields[1] if len(fields) > 1 else None)
        change = _number(fields[3] if len(fields) > 3 else None)
    elif kind == "sh":  # sh 全字段: [3]=现价 [2]=昨收
        price = _number(fields[3] if len(fields) > 3 else None)
        change = _pct(price, _number(fields[2] if len(fields) > 2 else None))
    elif kind == "hk":  # rt_hk*: [6]=现价 [8]=涨跌幅
        price = _number(fields[6] if len(fields) > 6 else None)
        change = _number(fields[8] if len(fields) > 8 else None)
    day, stamp = _sina_stamp(fields)
    if price is None or price <= 0:
        return None
    # b_* 全球股指常返回陈旧快照（曾见过两个月前的 DAX）：超过 4 天一律不用，
    # 宁可缺失也不把过期价格当今日行情（东财侧有新鲜 f124 会覆盖补齐）
    if kind == "b" and not _fresh_day(day, now):
        return None
    return {
        "price": round(price, 2),
        "change_pct": round(change, 2) if change is not None else None,
        "time": stamp.replace(microsecond=0).isoformat().replace("+00:00", "Z") if stamp else day,
        "trade_date": _local_date(stamp, day, tz),
    }


def _east_quote(spec: tuple, east: dict) -> dict | None:
    """解析单只指数的东财行情；spec 给多个候选 secid 时取第一个有行情的。"""
    ident, name, region, iso, label, east_ids, symbol, tz, kind, main, primary = spec
    for secid in east_ids:
        row = east.get(secid.split(".", 1)[1])
        if not row:
            continue
        price, change = _number(row.get("f2")), _number(row.get("f3"))
        if price is None or price <= 0:
            continue
        stamp = _number(row.get("f124"))
        dt = datetime.fromtimestamp(stamp, timezone.utc) if stamp else None
        return {
            "price": round(price, 2),
            "change_pct": round(change, 2) if change is not None else None,
            "time": dt.replace(microsecond=0).isoformat().replace("+00:00", "Z") if dt else None,
            "trade_date": dt.astimezone(ZoneInfo(tz)).date().isoformat() if dt else None,
        }
    return None


def _index_quotes(sina: dict, east: dict, now: datetime) -> dict:
    """新浪先铺底、东财覆盖，得到 ident → 同一份行情（indices 与 world 共用）。"""
    quotes: dict = {}
    for spec in INDEX_SPECS:
        quote = _sina_quote(spec, sina, now)
        if quote:
            quotes[spec[0]] = quote
    for spec in INDEX_SPECS:
        quote = _east_quote(spec, east)
        if quote:
            quotes[spec[0]] = quote
    return quotes


def _world_from_quotes(quotes: dict) -> list[dict]:
    """每个国家一只代表股指；美国把纳指/道指挂到 extra。"""
    out, seen = [], set()
    for spec in INDEX_SPECS:
        ident, name, region, iso, label = spec[0], spec[1], spec[2], spec[3], spec[4]
        if not spec[10] or iso in seen:
            continue
        quote = quotes.get(ident)
        if not quote or quote.get("change_pct") is None:
            continue
        seen.add(iso)
        out.append({"iso": iso, "label": label, "name": name, "price": quote["price"],
                    "change_pct": quote["change_pct"], "time": quote.get("time"),
                    "trade_date": quote.get("trade_date")})
    usa = next((x for x in out if x["iso"] == "USA"), None)
    if usa is not None:
        extras = []
        for spec in INDEX_SPECS:
            if spec[0] not in _USA_EXTRA_IDS:
                continue
            quote = quotes.get(spec[0])
            if quote and quote.get("change_pct") is not None:
                extras.append({"name": spec[1], "price": quote["price"],
                               "change_pct": quote["change_pct"], "time": quote.get("time")})
        if extras:
            usa["extra"] = extras
    return out


def markets(now: datetime | None = None) -> dict | None:
    """抓取免费的全球市场晴雨表，单个来源或单个标的失败不影响其它标的。"""
    now = now or datetime.now(timezone.utc)
    sina = _sina_market_fields()
    east = _east_index_rows()
    quotes = _index_quotes(sina, east, now)

    commodities = []
    for ident, symbol, name, unit in COMMODITY_SPECS:
        fields = sina.get(symbol) or []
        price = _number(fields[0] if len(fields) > 0 else None)
        previous = _number(fields[7] if len(fields) > 7 else None)
        if price is None:
            continue
        day, stamp = _sina_stamp(fields)
        commodities.append({"id": ident, "name": name, "price": price,
                            "change_pct": _pct(price, previous), "unit": unit,
                            "trade_date": _local_date(stamp, day, "Asia/Shanghai")})
    # 东财黄金/WTI 只在对应大宗商品缺失时兜底，不覆盖新浪实时报价
    have_commodities = {x["id"] for x in commodities}
    for secid, ident, name, unit, tz in EAST_COMMODITY_FALLBACK:
        if ident in have_commodities:
            continue
        row = east.get(secid)
        price = _number(row.get("f2")) if row else None
        change = _number(row.get("f3")) if row else None
        if price is None:
            continue
        stamp = _number(row.get("f124"))
        dt = datetime.fromtimestamp(stamp, timezone.utc) if stamp else None
        commodities.append({"id": ident, "name": name, "price": round(price, 2),
                            "change_pct": round(change, 2) if change is not None else None,
                            "unit": unit,
                            "trade_date": dt.astimezone(ZoneInfo(tz)).date().isoformat() if dt else None})

    by_id = {spec[0]: spec for spec in INDEX_SPECS}
    indices = []
    for ident in INDEX_IDS:
        spec, quote = by_id[ident], quotes.get(ident)
        if not quote:
            continue
        indices.append({"id": ident, "name": spec[1], "price": quote["price"],
                        "change_pct": quote["change_pct"], "region": spec[2], "iso": spec[3],
                        "trade_date": quote.get("trade_date")})
    world = _world_from_quotes(quotes)

    dxy_fields = sina.get("DINIW") or []
    dxy_price = _number(dxy_fields[1] if len(dxy_fields) > 1 else None)
    dxy_prev = _number(dxy_fields[3] if len(dxy_fields) > 3 else None)
    dxy = {"name": "美元指数", "price": round(dxy_price, 2), "change_pct": _pct(dxy_price, dxy_prev)} if dxy_price is not None else None
    try:
        btc = json.loads(get("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd&include_24hr_change=true").decode("utf-8"))
        row = btc.get("bitcoin") or {}
        btc_price = _number(row.get("usd"))
        btc_chg = _number(row.get("usd_24h_change"))
        crypto = [{"id": "btc", "name": "比特币", "price": round(btc_price, 2), "change_pct": round(btc_chg, 2) if btc_chg is not None else None, "unit": "美元"}] if btc_price is not None else []
    except Exception as exc:
        _log(f"  markets: CoinGecko失败 {type(exc).__name__}")
        crypto = []
    if not commodities and not indices and not crypto and dxy is None and not world:
        return None
    return {"asof": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"), "commodities": commodities, "indices": indices, "crypto": crypto, "dxy": dxy, "world": world}


def _sina_index(fields: list[str], name: str, ident: str, region: str) -> dict | None:
    """Parse the compact s_* index format used by hq.sinajs.cn."""
    if len(fields) < 2:
        return None
    price = _number(fields[1])
    if price is None or price <= 0:
        return None
    change = _normal_pct(fields[3] if len(fields) > 3 else None)
    if change is None and len(fields) > 2:
        change = _normal_pct(fields[2])
    # Sina's s_* feeds expose amount as the sixth field in 万元.
    amount = _number(fields[5] if len(fields) > 5 else None)
    if amount is not None:
        amount = round(amount / 10000, 2)
    return {"id": ident, "name": name, "price": round(price, 2),
            "change_pct": change, "amount_bn": amount, "region": region}


def _sina_sector_rows(raw: bytes | str) -> list[dict]:
    """解析新浪行业板块：var S_Finance_bankuai_sinaindustry = {...}。"""
    text = raw.decode("gbk", "replace") if isinstance(raw, bytes) else str(raw)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return []
    doc = json.loads(text[start : end + 1])
    out = []
    for val in doc.values():
        parts = str(val).split(",")
        if len(parts) < 6:
            continue
        name = parts[1].strip()
        pct = _number(parts[5])
        if not name or pct is None:
            continue
        lead_pct = _number(parts[9]) if len(parts) > 9 else None
        lead_stock = parts[12].strip() if len(parts) > 12 else ""
        out.append({
            "name": name,
            "change_pct": round(pct, 2),
            "lead_stock": lead_stock,
            "lead_pct": round(lead_pct, 2) if lead_pct is not None else None,
        })
    return out


def _xuangubao_breadth(raw: bytes | str) -> dict | None:
    """解析选股宝单次分时涨跌家数接口，取最新快照。"""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    doc = json.loads(text)
    rows = doc.get("data") if isinstance(doc, dict) else None
    if not isinstance(rows, list) or not rows:
        return None
    last = rows[-1]
    if not isinstance(last, dict):
        return None
    up = int(last.get("rise_count") or 0)
    down = int(last.get("fall_count") or 0)
    if up == 0 and down == 0:
        return None
    return {
        "up": up,
        "down": down,
        "flat": int(last["flat_count"]) if last.get("flat_count") is not None else None,
        "limit_up": int(last.get("limit_up_count") or 0),
        "limit_down": int(last.get("limit_down_count") or 0),
    }


def _eastmoney_sector_rows(raw: bytes | str) -> list[dict]:
    rows = _eastmoney_rows(raw)
    out = []
    for row in rows:
        name = row.get("f14") or row.get("name")
        if not name:
            continue
        out.append({
            "name": str(name),
            "change_pct": _normal_pct(row.get("f3") if "f3" in row else row.get("change_pct")),
            "lead_stock": row.get("f128") or row.get("lead_stock") or row.get("f20") or "",
            "lead_pct": _normal_pct(row.get("f136") if "f136" in row else (row.get("f129") if "f129" in row else row.get("lead_pct"))),
            "code": row.get("f12") or "",
        })
    return out


def _breadth(raw: bytes | str) -> dict | None:
    rows = _eastmoney_rows(raw)
    if not rows:
        return None
    up = down = flat = limit_up = limit_down = 0
    for row in rows:
        pct = _number(row.get("f3"))
        if pct is None:
            continue
        if pct > 0:
            up += 1
        elif pct < 0:
            down += 1
        else:
            flat += 1
        if pct >= 9.5:
            limit_up += 1
        elif pct <= -9.5:
            limit_down += 1
    return {"up": up, "down": down, "flat": flat, "limit_up": limit_up, "limit_down": limit_down}


# ------------------------------------------------------------------
# panel.kangupiao.cn：成交额、国家队（ETF 护盘）与收盘后 panel 全市场复核数据
def _panel_json(path: str) -> dict | None:
    """拉 panel.kangupiao.cn 的 JSON；超时或失败一律返回 None 优雅回退。"""
    try:
        raw = get(f"{config.PANEL_BASE_URL}/{path}", timeout=config.PANEL_TIMEOUT)
        doc = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else str(raw))
        return doc if isinstance(doc, dict) else None
    except Exception as exc:
        _log(f"  ashare: panel {path} 失败 {type(exc).__name__}")
        return None


def _panel_national_team(live: dict | None) -> dict | None:
    """nt/live.json → ashare.national_team；live 整体不可用为 null。"""
    if not isinstance(live, dict) or not live.get("date"):
        return None
    confirm = live.get("confirm")
    if isinstance(confirm, dict):
        net_n = _number(confirm.get("netN"))
        confirm = {"d": confirm.get("d"), "net": _number(confirm.get("net")),
                   "netN": int(net_n) if net_n is not None else None}
    else:
        confirm = None
    return {"date": str(live.get("date")), "session": live.get("session"),
            "p": _number(live.get("p")), "level": live.get("level"),
            "title": live.get("title"), "confirm": confirm,
            "source": "panel.kangupiao.cn"}


def _panel_prev_mkt(live: dict) -> float | None:
    """上一交易日两市成交额：优先 live.prev_mkt；缺了从 nt/history.json 的
    days[] 里取 d < live.date 的最后一天的 mkt，确定性算出。"""
    prev = _number(live.get("prev_mkt"))
    if prev is not None:
        return prev
    date = str(live.get("date") or "")
    history = _panel_json("nt/history.json")
    days = (history or {}).get("days")
    if not isinstance(days, list):
        return None
    earlier = [row for row in days if isinstance(row, dict) and str(row.get("d") or "") < date]
    earlier.sort(key=lambda row: str(row.get("d") or ""))
    return _number(earlier[-1].get("mkt")) if earlier else None


def _panel_breadth(panel: dict) -> dict | None:
    """panel.json breadth 数组最后一个元素 → 经聚宽对账验证的全市场家数。"""
    breadth = panel.get("breadth")
    if not isinstance(breadth, dict):
        return None

    def last(key):
        arr = breadth.get(key)
        value = _number(arr[-1]) if isinstance(arr, list) and arr else None
        return int(value) if value is not None else None

    up, down = last("up"), last("dn")
    if up is None and down is None:
        return None
    return {"up": up, "down": down, "flat": last("flat"),
            "limit_up": last("lu"), "limit_down": last("ld"), "source": "panel"}


def _panel_industry(panel: dict) -> tuple[list[dict], list[dict]] | None:
    """panel.json 申万二级行业 → (leaders, laggards)；无个股字段，lead 一律 null。"""
    industry = panel.get("industry")
    rows = (industry or {}).get("rows")
    if not isinstance(rows, list):
        return None
    parsed = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        r1 = _number(row.get("r1"))
        if not name or r1 is None:
            continue
        parsed.append({"name": name, "change_pct": round(r1 * 100, 2),
                       "lead_stock": None, "lead_pct": None})
    if not parsed:
        return None
    leaders = sorted(parsed, key=lambda row: -row["change_pct"])[:5]
    laggards = sorted(parsed, key=lambda row: row["change_pct"])[:5]
    return leaders, laggards


def _east_laggard_fill(laggards: list[dict]) -> None:
    """东财板块路径补真实领跌股：fs=b:{板块} 升序第一只跌股，跌不动才填。"""
    for row in laggards:
        code = str(row.get("code") or "").strip()
        if not code:
            continue
        try:
            url = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=0&np=1&fltt=2"
                   f"&invt=2&fid=f3&fs=b:{code}&fields=f3,f12,f14&ut=b2884a393a59ad64002292a3e90d46a5")
            for stock in _eastmoney_rows(_market_get(url, {"Referer": "https://quote.eastmoney.com/"})):
                name = str(stock.get("f14") or "").strip()
                pct = _normal_pct(stock.get("f3"))
                if name and pct is not None and pct <= 0:
                    row["lead_stock"], row["lead_pct"] = name, pct
                    break
        except Exception as exc:
            _log(f"  ashare: 东财领跌股 {code} 失败 {type(exc).__name__}")


def ashare(now: datetime | None = None, prev_ashare: dict | None = None) -> dict | None:
    now = now or datetime.now(timezone.utc)
    bj = now.astimezone(timezone(timedelta(hours=8)))
    trade_date = bj.date().isoformat()
    session = "prev_close" if (bj.hour, bj.minute) < (9, 30) else "intraday" if (bj.hour, bj.minute) < (15, 0) else "closed"
    url = "https://hq.sinajs.cn/list=sh000001,s_sh000001,s_sz399001,s_sz399006,s_sh000688,s_sh000300"
    try:
        raw = _market_get(url, {"Referer": "https://finance.sina.com.cn/"})
        fields = _sina_fields(raw)
        sh_full = fields.get("sh000001") or []
        if len(sh_full) > 30 and re.match(r"^\d{4}-\d{2}-\d{2}$", sh_full[30].strip()):
            trade_date = sh_full[30].strip()
            if trade_date < bj.date().isoformat():
                session = "prev_close"
            elif len(sh_full) > 31 and sh_full[31].strip() >= "15:00:00":
                session = "closed"
        specs = [("s_sh000001", "sse", "上证指数"), ("s_sz399001", "szse", "深证成指"),
                 ("s_sz399006", "chinext", "创业板指"), ("s_sh000688", "star50", "科创50"),
                 ("s_sh000300", "csi300", "沪深300")]
        indices = []
        for symbol, ident, name in specs:
            parsed = _sina_index(fields.get(symbol, []), name, ident, "asia")
            if parsed:
                parsed.pop("region", None)
                indices.append(parsed)
        if not indices:
            raise RuntimeError("新浪指数为空")
    except Exception as exc:
        _log(f"  ashare: 新浪失败 {type(exc).__name__}")
        return None

    # —— panel.kangupiao.cn：两市成交额与国家队判断 ——
    turnover = sum((x.get("amount_bn") or 0) for x in indices[:2]) or None
    turnover_source = "realtime"
    prev_turnover = None
    live = _panel_json("nt/live.json")
    national_team = _panel_national_team(live)
    if isinstance(live, dict) and str(live.get("date") or "") == trade_date:
        mkt = _number(live.get("mkt"))
        if mkt is not None:
            turnover, turnover_source = mkt, "panel"
        prev_turnover = _panel_prev_mkt(live)
    if prev_turnover is None and prev_ashare and str(prev_ashare.get("trade_date") or "") != trade_date:
        prev_turnover = _number(prev_ashare.get("turnover_bn"))
    delta = round(turnover - prev_turnover, 2) if turnover is not None and prev_turnover is not None else None

    leaders, laggards, breadth = [], [], None
    # 行业板块：首选新浪单次全行业接口，失败再退回东方财富
    sectors: list[dict] = []
    sector_source = ""
    try:
        sina_hy_url = "https://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php"
        sectors = _sina_sector_rows(_market_get(sina_hy_url, {"Referer": "https://finance.sina.com.cn/"}))
        sector_source = "sina" if sectors else ""
    except Exception as exc:
        _log(f"  ashare: 新浪行业板块失败 {type(exc).__name__}")
    if not sectors:
        try:
            sector_url = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=100&po=1&np=1&fltt=2"
                          "&invt=2&fid=f3&fs=m:90+t:2&fields=f3,f12,f14,f128,f136&ut=b2884a393a59ad64002292a3e90d46a5")
            sectors = _eastmoney_sector_rows(_market_get(sector_url, {"Referer": "https://quote.eastmoney.com/"}))
            sector_source = "east" if sectors else ""
        except Exception as exc:
            _log(f"  ashare: 东财行业板块失败 {type(exc).__name__}")
    if sectors:
        sectors.sort(key=lambda row: row.get("change_pct") if row.get("change_pct") is not None else -999, reverse=True)
        leaders = [{k: v for k, v in row.items() if k != "code"} for row in sectors[:5]]
        laggards = sorted(sectors, key=lambda row: row.get("change_pct") if row.get("change_pct") is not None else 999)[:5]
        # 领跌行业不得标上涨股：板块接口只给领涨股，不是真实领跌股，先一律置空
        for row in laggards:
            row["lead_stock"], row["lead_pct"] = None, None
        if sector_source == "east":
            _east_laggard_fill(laggards)
        for row in laggards:
            row.pop("code", None)

    # 全市场涨跌家数与涨跌停：首选选股宝单次接口，失败再退回东财
    try:
        xgb_url = "https://flash-api.xuangubao.cn/api/market_indicator/line?fields=rise_count,fall_count,flat_count,limit_up_count,limit_down_count"
        breadth = _xuangubao_breadth(_market_get(xgb_url, {"Referer": "https://xuangubao.cn/"}))
    except Exception as exc:
        _log(f"  ashare: 选股宝涨跌家数失败 {type(exc).__name__}")
    if breadth is None:
        try:
            breadth_url = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=5000&po=1&np=1&fltt=2"
                           "&invt=2&fid=f3&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23&fields=f3&ut=b2884a393a59ad64002292a3e90d46a5")
            breadth = _breadth(_market_get(breadth_url, {"Referer": "https://quote.eastmoney.com/"}))
        except Exception as exc:
            _log(f"  ashare: 东财涨跌家数失败 {type(exc).__name__}")
    if breadth is not None:
        breadth["source"] = "realtime"

    # —— panel.json：数据与今日一致时接管经聚宽对账验证的 breadth 与申万二级行业 ——
    panel = _panel_json("panel.json")
    if isinstance(panel, dict) and str(panel.get("asof") or "") == trade_date:
        panel_breadth = _panel_breadth(panel)
        if panel_breadth is not None:
            breadth = panel_breadth
        panel_industry = _panel_industry(panel)
        if panel_industry is not None:
            leaders, laggards = panel_industry

    return {"asof": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "trade_date": trade_date, "session": session, "indices": indices,
            "turnover_bn": round(turnover, 2) if turnover is not None else None,
            "prev_turnover_bn": prev_turnover, "turnover_delta_bn": delta,
            "turnover_source": turnover_source, "breadth": breadth,
            "national_team": national_team, "leaders": leaders,
            "laggards": laggards, "policy_highlights": []}


def _parse_when(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / (1000 if value > 10_000_000_000 else 1), timezone.utc)
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        try:
            return parsedate_to_datetime(str(value)).astimezone(timezone.utc)
        except Exception:
            return None


def _parse_fed_when(row: dict) -> datetime | None:
    """解析美联储 calendar.json 的 {month:'2026-11', days:'24', time:'9:25 a.m.'} 或标准时间字段。"""
    direct = _parse_when(row.get("date") or row.get("start"))
    if direct:
        return direct
    month = str(row.get("month") or "").strip()
    days = str(row.get("days") or "").strip()
    m_month = re.match(r"^(\d{4})-(\d{2})$", month)
    m_day = re.match(r"^(\d{1,2})", days)
    if not (m_month and m_day):
        return None
    year, mon, day = int(m_month.group(1)), int(m_month.group(2)), int(m_day.group(1))
    hour, minute = 12, 0
    t_str = str(row.get("time") or "").strip().lower()
    m_time = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?", t_str)
    if m_time:
        hour = int(m_time.group(1))
        minute = int(m_time.group(2) or 0)
        ampm = (m_time.group(3) or "").replace(".", "")
        if ampm == "pm" and hour < 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
    try:
        dt_et = datetime(year, mon, day, min(hour, 23), min(minute, 59), tzinfo=ZoneInfo("America/New_York"))
        return dt_et.astimezone(timezone.utc)
    except ValueError:
        return None


# 高频大盘股/中概股中文名内置映射；未收录的走 _translate_earnings_names 补译
EARNINGS_NAME_ZH = {
    "NVDA": "英伟达", "AAPL": "苹果", "MSFT": "微软", "GOOGL": "谷歌", "GOOG": "谷歌",
    "AMZN": "亚马逊", "META": "Meta", "TSLA": "特斯拉", "AMD": "超威半导体", "AVGO": "博通",
    "TSM": "台积电", "NFLX": "奈飞", "JPM": "摩根大通", "GS": "高盛", "MS": "摩根士丹利",
    "BAC": "美国银行", "WFC": "富国银行", "C": "花旗", "V": "维萨", "MA": "万事达",
    "AXP": "美国运通", "BRK-B": "伯克希尔", "UNH": "联合健康", "LLY": "礼来", "PFE": "辉瑞",
    "MRNA": "莫德纳", "JNJ": "强生", "ABBV": "艾伯维", "WMT": "沃尔玛", "COST": "好市多",
    "HD": "家得宝", "TGT": "塔吉特", "LOW": "劳氏", "MCD": "麦当劳", "SBUX": "星巴克",
    "NKE": "耐克", "KO": "可口可乐", "PEP": "百事", "PG": "宝洁", "DIS": "迪士尼",
    "ORCL": "甲骨文", "CRM": "赛富时", "ADBE": "奥多比", "INTC": "英特尔", "QCOM": "高通",
    "TXN": "德州仪器", "IBM": "IBM", "CSCO": "思科", "AMAT": "应用材料", "MU": "美光科技",
    "NOW": "ServiceNow", "SNOW": "Snowflake", "PLTR": "Palantir", "ARM": "Arm",
    "SMCI": "超微电脑", "DELL": "戴尔", "WDAY": "Workday", "SNOW": "Snowflake", "CRWD": "CrowdStrike", "ZS": "Zscaler", "MDB": "MongoDB", "HPQ": "惠普", "UBER": "优步", "ABNB": "爱彼迎",
    "COIN": "Coinbase", "DASH": "DoorDash", "CRWD": "CrowdStrike", "PANW": "派拓网络",
    "SHOP": "Shopify", "MELI": "美客多", "SE": "Sea", "GRAB": "Grab", "CPNG": "Coupang",
    "XOM": "埃克森美孚", "CVX": "雪佛龙", "SLB": "斯伦贝谢", "CAT": "卡特彼勒",
    "DE": "迪尔", "BA": "波音", "LMT": "洛克希德马丁", "RTX": "雷神", "GE": "通用电气",
    "F": "福特", "GM": "通用汽车", "RIVN": "Rivian", "BABA": "阿里巴巴", "PDD": "拼多多",
    "JD": "京东", "BIDU": "百度", "NTES": "网易", "TCOM": "携程", "BILI": "哔哩哔哩",
    "NIO": "蔚来", "XPEV": "小鹏汽车", "LI": "理想汽车", "FUTU": "富途", "TIGR": "老虎证券",
    "ZTO": "中通快递", "BEKE": "贝壳", "TME": "腾讯音乐", "YUMC": "百胜中国",
    "LKNCY": "瑞幸咖啡", "HTHT": "华住", "EDU": "新东方", "TAL": "好未来", "GOTU": "高途",
    "IQ": "爱奇艺", "WB": "微博", "GDS": "万国数据", "VNET": "世纪互联", "KC": "金山云",
    "BZ": "BOSS直聘", "ZH": "知乎", "VIPS": "唯品会", "DIDIY": "滴滴", "JKS": "晶科能源",
    "CSIQ": "阿特斯", "DQ": "大全新能源", "UMC": "联电", "ASML": "阿斯麦", "SAP": "SAP",
    "BHP": "必和必拓", "RIO": "力拓", "VALE": "淡水河谷", "SHEL": "壳牌", "TTE": "道达尔",
    "BP": "BP", "TM": "丰田", "HMC": "本田", "SONY": "索尼", "RY": "加拿大皇家银行",
    "TD": "道明银行", "HSBC": "汇丰", "BCS": "巴克莱", "UL": "联合利华", "DEO": "帝亚吉欧",
    "NVO": "诺和诺德", "AZN": "阿斯利康", "GSK": "葛兰素史克", "SAN": "桑坦德银行",
    "UBS": "瑞银", "BUD": "百威英博", "PM": "菲利普莫里斯", "BTI": "英美烟草",
    "INFY": "印孚瑟斯", "HDB": "HDFC银行", "IBN": "ICICI银行", "TTM": "塔塔汽车",
    "FCX": "自由港", "NEM": "纽蒙特", "GOLD": "巴里克黄金", "SCCO": "南方铜业",
}

# 盘前 bmo = 美东 08:00、盘后 amc = 美东 16:05，按当日夏令时换算北京时间
_EARNINGS_ET = ZoneInfo("America/New_York")
_EARNINGS_ET_TIME = {"bmo": (8, 0), "amc": (16, 5)}


def _earnings_time_bj(date: str, session: str) -> tuple[datetime | None, str | None]:
    """美东财报日 + 时段 → (北京时刻, 'YYYY-MM-DD HH:MM')；时段不定给 (None, None)。"""
    hm = _EARNINGS_ET_TIME.get(session)
    if not hm:
        return None, None
    try:
        day = datetime.strptime(str(date)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None, None
    et_dt = datetime(day.year, day.month, day.day, hm[0], hm[1], tzinfo=_EARNINGS_ET)
    bj_dt = et_dt.astimezone(timezone(timedelta(hours=8)))
    return bj_dt, bj_dt.strftime("%Y-%m-%d %H:%M")


def _translate_earnings_names(names: list[str]) -> dict:
    """未知公司英文名批量翻成中文；无 LLM key 或任何失败返回 {}。测试中 mock 掉。"""
    names = sorted({str(n).strip() for n in names if str(n or "").strip()})
    if not names:
        return {}
    if not (os.environ.get("OPENCODE_API_KEY", "").strip() or os.environ.get("MAGPIE_API_KEY", "").strip()):
        return {}
    try:
        from .llm import LLMClient
        client = LLMClient()
        response = client.chat_json(
            "把美股公司英文名翻成简体中文公司名（简短通用译法，如 Dell Technologies Inc. → 戴尔）。"
            "没有通行中文名的公司保留品牌原文（如 Workday → Workday），绝不按字面意思直译成普通词语。"
            "只输出 JSON：{\"translations\":{\"英文名\":\"中文名\"}}",
            json.dumps(names, ensure_ascii=False),
            "earnings-zh",
        )
        mapping = response.get("translations") if isinstance(response, dict) else {}
        if not isinstance(mapping, dict):
            return {}
        return {str(k): str(v).strip() for k, v in mapping.items() if str(v or "").strip()}
    except Exception as exc:
        _log(f"  calendar: 财报公司名补译失败 {type(exc).__name__}")
        return {}


def _bj_string(value):
    dt = _parse_when(value)
    return dt.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M") if dt else None


def calendar(now: datetime | None = None) -> dict | None:
    now = now or datetime.now(timezone.utc)
    end = now + timedelta(hours=48)
    fed_end = now + timedelta(hours=72)
    economic, fed_speakers, earnings = [], [], []
    try:
        doc = json.loads(get("https://nfs.faireconomy.media/ff_calendar_thisweek.json").decode("utf-8-sig"))
        rows = []
        for row in doc if isinstance(doc, list) else []:
            when = _parse_when(row.get("date") or row.get("timestamp") or row.get("time"))
            country = str(row.get("country") or "").upper()
            impact = str(row.get("impact") or row.get("importance") or "").lower()
            if when and now <= when <= end and country in {"USD", "CNY", "EUR", "JPY"} and impact in {"high", "medium"}:
                rows.append((when, impact, row))
        highs = sorted([x for x in rows if x[1] == "high"], key=lambda x: x[0])
        selected = list(highs[:8])
        if len(selected) < 6:
            seen_keys = {(x[0], x[2].get("title")) for x in selected}
            for item in sorted(rows, key=lambda x: x[0]):
                key = (item[0], item[2].get("title"))
                if key not in seen_keys:
                    selected.append(item)
                    seen_keys.add(key)
                if len(selected) >= 6:
                    break
        selected.sort(key=lambda x: x[0])
        country_zh = {"USD": "美国", "CNY": "中国", "EUR": "欧元区", "JPY": "日本"}
        for when, impact, row in selected:
            country = str(row.get("country") or "").upper()
            economic.append({"time_bj": _bj_string(when.isoformat()), "country": country,
                "country_zh": country_zh.get(country, country), "title": row.get("title") or row.get("event") or "",
                "title_en": row.get("title") or row.get("event") or "", "impact": impact,
                "forecast": row.get("forecast") or "", "previous": row.get("previous") or ""})
    except Exception as exc:
        _log(f"  calendar: 经济数据失败 {type(exc).__name__}")
    try:
        raw = get("https://www.federalreserve.gov/json/calendar.json").decode("utf-8-sig")
        doc = json.loads(raw)
        rows = doc if isinstance(doc, list) else doc.get("events") or doc.get("data") or []
        fed_rows = []
        for row in rows if isinstance(rows, list) else []:
            when = _parse_fed_when(row)
            if not (when and now - timedelta(hours=2) <= when <= fed_end):
                continue
            title = str(row.get("title") or row.get("event") or "").strip()
            etype = str(row.get("type") or "").lower()
            if not (any(k in etype for k in ("speech", "fomc", "testimony"))
                    or any(k in title.lower() for k in ("speech", "fomc", "testimony", "remarks", "discussion", "chair", "governor"))):
                continue
            speaker = str(row.get("speaker") or row.get("name") or "").strip()
            if not speaker and " - " in title:
                speaker = title.split(" - ", 1)[1].strip()
            topic = str(row.get("topic") or row.get("description") or title).strip()
            url = str(row.get("url") or row.get("live") or row.get("href") or "").strip()
            if url.startswith("/"):
                url = "https://www.federalreserve.gov" + url
            fed_rows.append((when, {"time_bj": _bj_string(when.isoformat()), "speaker": speaker or "美联储",
                "topic": topic, "title_en": title or topic, "url": url}))
        fed_speakers = [x[1] for x in sorted(fed_rows, key=lambda x: x[0])[:8]]
    except Exception as exc:
        _log(f"  calendar: 美联储失败 {type(exc).__name__}")
    try:
        et_now = now.astimezone(ZoneInfo("America/New_York"))
        dates = sorted({et_now.date().isoformat(), (et_now + timedelta(days=1)).date().isoformat()})
        allow = {"NVDA", "AAPL", "MSFT", "GOOGL", "AMZN", "META", "TSLA", "AMD", "AVGO", "TSM",
                 "NFLX", "JPM", "GS", "BABA", "PDD", "JD", "BIDU", "NIO", "XPEV", "LI", "BILI", "TCOM"}
        headers = {
            "Accept": "application/json, text/plain, */*",
            "User-Agent": UA,
            "Origin": "https://www.nasdaq.com",
            "Referer": "https://www.nasdaq.com/",
        }
        seen_sym: set[tuple[str, str]] = set()
        for date in dates:
            url = f"https://api.nasdaq.com/api/calendar/earnings?date={date}"
            doc = json.loads(_market_get(url, headers).decode("utf-8-sig"))
            rows = ((doc.get("data") or {}).get("rows") or [])
            for row in rows:
                symbol = str(row.get("symbol") or row.get("ticker") or "").upper().strip()
                if not symbol or (date, symbol) in seen_sym:
                    continue
                cap = _number(row.get("marketCap") or row.get("marketCapFloat") or row.get("market_cap_b"))
                cap_b = cap / 1e9 if cap and cap > 10000 else cap
                if symbol not in allow and (cap_b is None or cap_b < 20):
                    continue
                seen_sym.add((date, symbol))
                sess_raw = str(row.get("time") or row.get("session") or "").lower()
                if "pre" in sess_raw or "before" in sess_raw or sess_raw == "bmo":
                    sess = "bmo"
                elif "after" in sess_raw or "post" in sess_raw or sess_raw == "amc":
                    sess = "amc"
                elif "not-supplied" in sess_raw or not sess_raw:
                    sess = ""
                else:
                    sess = sess_raw
                eps = str(row.get("epsForecast") or row.get("eps_forecast") or "").strip()
                # 剔除 session 待定且无 eps 预期的噪音（如 BHP ADR 误入）
                if not sess and not eps:
                    continue
                bj_dt, time_bj = _earnings_time_bj(date, sess)
                # 剔除发布时刻已经过去的盘前财报
                if sess == "bmo" and bj_dt is not None and bj_dt <= now:
                    continue
                name_en = str(row.get("name") or row.get("companyName") or symbol).strip()
                earnings.append({
                    "date": date,
                    "time_bj": time_bj,
                    "session": sess,
                    "session_zh": {"bmo": "盘前", "amc": "盘后"}.get(sess, "待定" if not sess else "盘中"),
                    "symbol": symbol,
                    "name_en": name_en,
                    "_bj_dt": bj_dt,
                    "market_cap_b": round(cap_b, 2) if cap_b is not None else None,
                    "eps_forecast": eps,
                })
        earnings.sort(key=lambda x: (x["time_bj"] is None, x["time_bj"] or "", -(x.get("market_cap_b") or 0)))
        earnings = earnings[:12]
        # 公司名一律简体中文：内置映射 + LLM 批量补译一次，失败退回 symbol
        pending = [x["name_en"] for x in earnings if x["symbol"] not in EARNINGS_NAME_ZH]
        translated = _translate_earnings_names(pending)
        for row in earnings:
            row["name"] = (EARNINGS_NAME_ZH.get(row["symbol"])
                           or translated.get(row["name_en"]) or row["symbol"])
            row.pop("_bj_dt", None)
    except Exception as exc:
        _log(f"  calendar: 财报失败 {type(exc).__name__}")
    if not economic and not fed_speakers and not earnings:
        return None
    return {"asof": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "window_label": "今晚美股与未来 24 小时", "economic": economic,
            "fed_speakers": fed_speakers, "earnings": earnings}


# ------------------------------------------------------------------
# 确定性事实层：全部纯 Python 从已抓好的数据算出，LLM 只能引用、不许自己推。
def _fmt_yi(value: float) -> str:
    """成交额中文写法：≥1 万亿用万亿元，否则亿元。"""
    if abs(value) >= 10000:
        return f"{value / 10000:.2f} 万亿元"
    return f"{value:.0f} 亿元"


def _fmt_num(value) -> str:
    number = _number(value)
    return f"{number:.4f}".rstrip("0").rstrip(".") if number is not None else "—"


def _fact_move_text(name: str, change_pct, price, unit: str | None = None) -> str:
    """统一「X 上涨/下跌/持平 Y% 至 Z 单位」句式，缺失涨跌幅时只报价格。"""
    chg = _number(change_pct)
    suffix = f" {unit}" if unit else ""
    if chg is None:
        return f"{name}报 {_fmt_num(price)}{suffix}"
    if chg > 0:
        return f"{name}上涨 {chg:g}% 至 {_fmt_num(price)}{suffix}"
    if chg < 0:
        return f"{name}下跌 {abs(chg):g}% 至 {_fmt_num(price)}{suffix}"
    return f"{name}持平，报 {_fmt_num(price)}{suffix}"


def _fact_volume_trend(ashare: dict | None) -> dict:
    row = ashare or {}
    turnover = _number(row.get("turnover_bn"))
    prev = _number(row.get("prev_turnover_bn"))
    delta = _number(row.get("turnover_delta_bn"))
    if delta is None and turnover is not None and prev is not None:
        delta = round(turnover - prev, 2)
    base = {"turnover_bn": turnover, "prev_turnover_bn": prev, "delta_bn": delta}
    if turnover is None or prev is None or delta is None:
        return {"state": "unknown", **base,
                "text": "成交额数据缺失：禁止判断放缩量"}
    if row.get("session") not in ("closed", "prev_close"):   # prev_close = 上一交易日已收盘数据，可比
        return {"state": "unknown", **base,
                "text": f"当前非收盘状态（session={row.get('session')}）：盘中成交额与上一交易日全天不可比，禁止判断放缩量"}
    if prev > 0 and abs(delta / prev) < 0.01:
        return {"state": "flat", **base,
                "text": f"两市成交 {_fmt_yi(turnover)}，与上一交易日基本持平"}
    if delta > 0:
        return {"state": "up", **base,
                "text": f"两市成交 {_fmt_yi(turnover)}，较上一交易日放量 {abs(delta):.0f} 亿元"}
    return {"state": "down", **base,
            "text": f"两市成交 {_fmt_yi(turnover)}，较上一交易日缩量 {abs(delta):.0f} 亿元"}


def _fact_national_team(ashare: dict | None) -> dict:
    nt = (ashare or {}).get("national_team")
    if not isinstance(nt, dict):
        return {"state": "unknown", "date": None, "p": None, "title": None,
                "text": "国家队数据缺失：禁止判断今日是否进场"}
    level, title = nt.get("level"), nt.get("title")
    p = _number(nt.get("p"))
    prob = f"{p:.2f}" if p is not None else "未知"
    base = {"date": nt.get("date"), "p": p, "title": title}
    if nt.get("date") and (ashare or {}).get("trade_date") and nt.get("date") != ashare.get("trade_date"):
        return {"state": "unknown", **base,
                "text": f"国家队数据日期为 {nt.get('date')}，非今日：禁止判断今日是否进场"}
    texts = {
        "on": f"今日国家队确认进场（panel 判断：{title}，概率 {prob}）",
        "likely": f"今日疑似国家队进场（panel 判断：{title}，概率 {prob}）",
        "maybe": f"今日国家队或有轻微进场迹象（panel 判断：{title}，概率 {prob}）",
        "off": f"今日未见国家队明显进场（panel 判断：{title}，概率 {prob}）",
    }
    if level not in texts:
        return {"state": "unknown", **base,
                "text": "国家队判断数据不完整：禁止断言今日是否进场"}
    return {"state": level, **base, "text": texts[level]}


_TENOR_LABELS = {0.25: "3个月", 1: "1年", 2: "2年", 3: "3年", 5: "5年", 7: "7年",
                 10: "10年", 20: "20年", 30: "30年"}


def _curve_map(country: dict | None) -> dict:
    return {years: value for _, years, value in ((country or {}).get("curve") or [])
            if _number(value) is not None}


def _fact_yield_curve(yields: dict | None) -> dict:
    us = _curve_map((yields or {}).get("US"))

    def y(tenor):
        return us.get(tenor)

    short = min((t for t in us if t <= 1), default=None)  # 最短的 ≤1Y 期限（通常 3M）
    near_3m2y = short is not None and y(2) is not None and y(short) > y(2)
    near_2y10y = y(2) is not None and y(10) is not None and y(2) > y(10)
    near_inverted = near_3m2y or near_2y10y
    far_20y30y = y(20) is not None and y(30) is not None and y(20) > y(30)
    far_10y30y = y(10) is not None and y(30) is not None and y(10) > y(30)
    far_inverted = far_20y30y or far_10y30y
    spread_2s10s = round((y(10) - y(2)) * 100) if y(2) is not None and y(10) is not None else None
    short_val = y(0.25) if y(0.25) is not None else (y(short) if short is not None else None)
    spread_3m10y = round((y(10) - short_val) * 100) if y(10) is not None and short_val is not None else None
    cn = _curve_map((yields or {}).get("CN"))
    cn_us = round((cn.get(10) - y(10)) * 100) if cn.get(10) is not None and y(10) is not None else None
    base = {"near_inverted": near_inverted, "far_inverted": far_inverted,
            "spread_2s10s_bp": spread_2s10s, "spread_3m10y_bp": spread_3m10y,
            "cn_us_10y_bp": cn_us}
    if y(10) is None:
        return {"shape": "unknown", **base,
                "text": "美债收益率数据不足：禁止判断曲线形态"}
    if near_inverted:
        parts = []
        if near_3m2y:
            parts.append(f"{_TENOR_LABELS.get(short, '短端')}高于2年")
        if near_2y10y:
            parts.append("2年高于10年")
        return {"shape": "near_inverted", **base,
                "text": f"美债曲线近端倒挂（{'，'.join(parts)}）"}
    near_note = f"美债曲线近端未倒挂（2年–10年 {spread_2s10s:+d}bp）" if spread_2s10s is not None else "美债曲线近端未倒挂"
    if far_inverted:
        detail = "20年高于30年" if far_20y30y else "10年高于30年"
        return {"shape": "far_inverted", **base,
                "text": f"{near_note}，超长端{detail}"}
    return {"shape": "normal", **base, "text": f"{near_note}，曲线形态正常"}


def _fact_fx(fx: dict | None) -> list[dict]:
    out = []
    for pair in ((fx or {}).get("pairs") or []):
        if not isinstance(pair, dict):
            continue
        out.append({"pair": pair.get("pair"), "rate": pair.get("rate"),
                    "change_pct": pair.get("change_pct"),
                    "text": _fact_move_text(pair.get("name") or pair.get("pair") or "",
                                            pair.get("change_pct"), pair.get("rate"))})
    return out


def _fact_commodities(markets: dict | None) -> list[dict]:
    out = []
    for row in ((markets or {}).get("commodities") or []):
        if not isinstance(row, dict):
            continue
        # Henry Hub 是美国天然气，文案里必须写死，禁止被称作欧洲天然气
        display = "美国 Henry Hub 天然气" if row.get("id") == "natgas" else (row.get("name") or row.get("id") or "")
        out.append({"id": row.get("id"), "name": row.get("name"), "price": row.get("price"),
                    "change_pct": row.get("change_pct"),
                    "text": _fact_move_text(display, row.get("change_pct"), row.get("price"), row.get("unit"))})
    return out


def compute_derived_facts(data: dict | None) -> dict:
    """从一整份数据层 dict 算出 derived_facts（data 即 fetch_layers 的返回）。"""
    data = data or {}
    return {
        "ashare_volume_trend": _fact_volume_trend(data.get("ashare")),
        "ashare_national_team": _fact_national_team(data.get("ashare")),
        "us_yield_curve": _fact_yield_curve(data.get("yields")),
        "fx_facts": _fact_fx(data.get("fx")),
        "commodity_facts": _fact_commodities(data.get("markets")),
    }


LAYERS = [
    ("quakes", quakes, "list"),
    ("disasters", disasters, "list"),
    ("chokepoints", chokepoints, "list"),
    ("yields", yields, "dict"),
    ("fx", fx, "dict"),
    ("markets", markets, "dict"),
    ("ashare", ashare, "dict"),
    ("calendar", calendar, "dict"),
]

# 低频数据层磁盘 TTL 缓存：yields/chokepoints 按秒过期；ashare 只复用当日收盘快照。
# markets/fx/quakes/disasters/calendar 每轮实时抓，不进缓存。
LAYER_CACHE_TTL_S = {"yields": 4 * 3600, "chokepoints": 6 * 3600}
_LAYER_CACHEABLE = frozenset(LAYER_CACHE_TTL_S) | {"ashare"}


def _layer_cache_dir(cache_dir=None) -> Path | None:
    """显式传目录优先；否则读 JW_LAYER_CACHE（""/0/off 关闭）；
    pytest 下未显式开启时默认禁用，避免污染 mock 单测。"""
    if cache_dir is not None:
        raw = str(cache_dir).strip()
        return Path(raw) if raw and raw.lower() not in ("0", "off") else None
    env = os.environ.get("JW_LAYER_CACHE")
    if env is not None:
        raw = env.strip()
        return Path(raw) if raw and raw.lower() not in ("0", "off") else None
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    return config.PIPELINE_DIR / ".cache" / "layers"


def _ashare_cache_fresh(data, now: datetime) -> bool:
    """只复用「今天（北京时间）已收盘」的快照；盘中/开盘前/跨日都重抓。"""
    if not isinstance(data, dict) or not data.get("indices"):
        return False
    today_bj = now.astimezone(config.BEIJING).date().isoformat()
    return data.get("session") == "closed" and data.get("trade_date") == today_bj


def _layer_cache_read(cache_dir: Path, name: str, now: datetime):
    """返回 (data, age_hours) 或 None；任何异常都静默回退实时抓取。"""
    if name not in _LAYER_CACHEABLE:
        return None
    try:
        doc = json.loads((Path(cache_dir) / f"{name}.json").read_text())
        data = doc.get("data")
        saved = _parse_when(doc.get("saved_at"))
        if not data or saved is None:
            return None
        age = max(0.0, (now - saved).total_seconds())
        if name == "ashare":
            if not _ashare_cache_fresh(data, now):
                return None
        elif age > LAYER_CACHE_TTL_S[name]:
            return None
        return data, age / 3600
    except Exception:
        return None


def _layer_cache_write(cache_dir: Path | None, name: str, data, now: datetime) -> None:
    if cache_dir is None or name not in _LAYER_CACHEABLE or not data:
        return
    try:
        d = Path(cache_dir)
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{name}.json"
        tmp = d / f"{name}.tmp"
        stamp = now.replace(microsecond=0).isoformat()
        tmp.write_text(json.dumps({"saved_at": stamp, "data": data}, ensure_ascii=False))
        os.replace(tmp, path)
    except Exception:
        pass


def _valid_previous(name: str, value) -> bool:
    if not value:
        return False
    if name not in {"quakes", "disasters", "calendar"}:
        return True
    stamp = value.get("asof") if isinstance(value, dict) else None
    if not stamp and isinstance(value, list) and value:
        stamp = value[0].get("time") if isinstance(value[0], dict) else None
    dt = _parse_when(stamp)
    return bool(dt and datetime.now(timezone.utc) - dt <= timedelta(hours=24))


def _normalize_previous(name: str, value):
    """回退旧版数据时补齐新契约必填字段（如旧版 chokepoints 缺 name_zh）。"""
    if name == "chokepoints" and isinstance(value, list):
        out = []
        for item in value:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            row = dict(item)
            row["name_zh"] = row.get("name_zh") or CHOKEPOINT_ZH.get(row["name"], row["name"])
            out.append(row)
        return out or None
    return value


def fetch_layers(log: bool = True, prev_data: dict | None = None,
                 now: datetime | None = None, cache_dir=None) -> dict:
    """逐项抓；失败或返回空时按策略回退上一版有效缓存，否则置 None。

    低频层（yields/chokepoints/ashare）先查磁盘 TTL 缓存，命中就直接复用，
    避免每 3 小时一轮的高频抓取撞限流。
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    cache_root = _layer_cache_dir(cache_dir)
    out: dict = {}
    for name, func, kind in LAYERS:
        started = time.time()
        previous = _normalize_previous(name, (prev_data or {}).get(name))
        if cache_root is not None:
            hit = _layer_cache_read(cache_root, name, now)
            if hit is not None:
                data, age_h = hit
                out[name] = data
                if log:
                    note = "，今日收盘快照" if name == "ashare" else ""
                    _log(f"  layers: {name} 命中缓存（距上次 {age_h:.1f}h{note}）")
                continue
        try:
            value = func(prev_ashare=previous) if name == "ashare" and func is ashare else func()
            if value is None and _valid_previous(name, previous):
                out[name] = previous
                if log:
                    _log(f"  layers: {name} 返回空，已回退上一版（{time.time() - started:.1f}s）")
                continue
            out[name] = value
            _layer_cache_write(cache_root, name, value, now)
            size = len(value) if isinstance(value, (list, dict)) else 0
            if log:
                _log(f"  layers: {name} ok {size} 项（{time.time() - started:.1f}s）")
        except Exception as exc:
            out[name] = previous if _valid_previous(name, previous) else None
            if log:
                suffix = "，已回退上一版" if out[name] is not None else ""
                _log(f"  layers: {name} 失败 {type(exc).__name__}: {exc}{suffix}（{time.time() - started:.1f}s）")
    # 确定性事实层：对最终落地的数据（含回退/缓存值）统一算一次，下游直接用
    out["derived_facts"] = compute_derived_facts(out)
    return out
