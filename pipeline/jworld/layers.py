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


def _market_get(url: str, headers: dict) -> bytes:
    try:
        return get(url, headers=headers)
    except TypeError:
        # 兼容旧测试或调用方注入的 get(url) 函数
        return get(url)


def _eastmoney_rows(raw: bytes | str) -> list[dict]:
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    doc = json.loads(text)
    diff = ((doc.get("data") or {}).get("diff") or [])
    return list(diff.values()) if isinstance(diff, dict) else diff


def markets(now: datetime | None = None) -> dict | None:
    """抓取免费的全球市场晴雨表，单个来源或单个标的失败不影响其它标的。"""
    now = now or datetime.now(timezone.utc)
    commodities, indices = [], []
    sina_url = "https://hq.sinajs.cn/list=hf_OIL,hf_CL,hf_GC,hf_SI,hf_NG,hf_CAD,gb_inx,gb_ixic,gb_dji,sh000001,rt_hkHSI,b_NKY,b_DAX,DINIW"
    try:
        sina = _sina_fields(_market_get(sina_url, {"Referer": "https://finance.sina.com.cn/"}))
    except Exception as exc:
        _log(f"  markets: 新浪失败 {type(exc).__name__}")
        sina = {}
    commodity_specs = {
        "brent": ("hf_OIL", "布伦特原油", "美元/桶"),
        "wti": ("hf_CL", "WTI原油", "美元/桶"),
        "gold": ("hf_GC", "黄金", "美元/盎司"),
        "silver": ("hf_SI", "白银", "美元/盎司"),
        "natgas": ("hf_NG", "天然气", "美元/百万英热"),
        "copper": ("hf_CAD", "伦铜", "美元/吨"),
    }
    for ident, (symbol, name, unit) in commodity_specs.items():
        fields = sina.get(symbol) or []
        price = _number(fields[0] if len(fields) > 0 else None)
        previous = _number(fields[7] if len(fields) > 7 else None)
        if price is not None:
            commodities.append({"id": ident, "name": name, "price": price, "change_pct": _pct(price, previous), "unit": unit})
    # 新浪股指（覆盖主要市场，东财成功时再补全/刷新）：
    # gb_*:[1]=现价,[2]=涨跌幅；sh000001:[3]=现价,[2]=昨收；rt_hkHSI:[6]=现价,[8]=涨跌幅；b_*:[1]=现价,[3]=涨跌幅
    sina_index_specs = (
        ("spx", "gb_inx", "标普500", "americas", 1, 2, None),
        ("ndx", "gb_ixic", "纳斯达克", "americas", 1, 2, None),
        ("dji", "gb_dji", "道琼斯", "americas", 1, 2, None),
        ("sse", "sh000001", "上证指数", "asia", 3, None, 2),
        ("hsi", "rt_hkHSI", "恒生指数", "asia", 6, 8, None),
        ("n225", "b_NKY", "日经225", "asia", 1, 3, None),
        ("dax", "b_DAX", "德国DAX", "europe", 1, 3, None),
    )
    for ident, symbol, name, region, p_idx, pct_idx, prev_idx in sina_index_specs:
        fields = sina.get(symbol) or []
        price = _number(fields[p_idx] if len(fields) > p_idx else None)
        if price is None or price <= 0:
            continue
        if pct_idx is not None:
            change = _number(fields[pct_idx] if len(fields) > pct_idx else None)
        else:
            prev = _number(fields[prev_idx] if prev_idx is not None and len(fields) > prev_idx else None)
            change = _pct(price, prev)
        indices.append({"id": ident, "name": name, "price": round(price, 2), "change_pct": round(change, 2) if change is not None else None, "region": region})
    dxy_fields = sina.get("DINIW") or []
    dxy_price = _number(dxy_fields[1] if len(dxy_fields) > 1 else None)
    dxy_prev = _number(dxy_fields[3] if len(dxy_fields) > 3 else None)
    dxy = {"name": "美元指数", "price": round(dxy_price, 2), "change_pct": _pct(dxy_price, dxy_prev)} if dxy_price is not None else None
    try:
        east_url = "https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2&fields=f12,f14,f2,f3,f4&secids=100.SPX,100.IXIC,100.DJIA,100.N225,100.HSI,1.000001,100.GDAXI,101.GC00Y,102.CL00Y"
        east = {str(row.get("f12")): row for row in _eastmoney_rows(_market_get(east_url, {"Referer": "https://quote.eastmoney.com/"}))}
    except Exception as exc:
        _log(f"  markets: 东方财富失败 {type(exc).__name__}")
        east = {}
    east_specs = {
        "SPX": ("spx", "标普500", "americas"), "IXIC": ("ndx", "纳斯达克", "americas"),
        "DJIA": ("dji", "道琼斯", "americas"),
        "N225": ("n225", "日经225", "asia"), "HSI": ("hsi", "恒生指数", "asia"),
        "000001": ("sse", "上证指数", "asia"), "GDAXI": ("dax", "德国DAX", "europe"),
    }
    for code, (ident, name, region) in east_specs.items():
        row = east.get(code)
        price = _number(row.get("f2")) if row else None
        change = _number(row.get("f3")) if row else None
        if price is not None:
            indices = [x for x in indices if x["id"] != ident]
            indices.append({"id": ident, "name": name, "price": round(price, 2), "change_pct": round(change, 2) if change is not None else None, "region": region})
    # 东财黄金/WTI 只在对应大宗商品缺失时兜底，不覆盖新浪实时报价
    have_commodities = {x["id"] for x in commodities}
    for code, (ident, name, unit) in (("GC00Y", ("gold", "黄金", "美元/盎司")), ("CL00Y", ("wti", "WTI原油", "美元/桶"))):
        if ident in have_commodities:
            continue
        row = east.get(code)
        price = _number(row.get("f2")) if row else None
        change = _number(row.get("f3")) if row else None
        if price is not None:
            commodities.append({"id": ident, "name": name, "price": round(price, 2), "change_pct": round(change, 2) if change is not None else None, "unit": unit})
    world = _world_indices(now, indices)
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


# 地图「股市」专题：每个国家一只代表性股指（东方财富 secid → 国家 ISO3、中文名）
WORLD_INDEX_SPECS = (
    ("1.000001", "CHN", "上证指数"), ("100.HSI", "HKG", "恒生指数"), ("100.SPX", "USA", "标普500"),
    ("100.N225", "JPN", "日经225"), ("100.KS11", "KOR", "韩国KOSPI"), ("100.TWII", "TWN", "台湾加权"),
    ("100.SENSEX", "IND", "印度SENSEX"), ("100.AS51", "AUS", "澳洲标普200"), ("100.NZ50", "NZL", "新西兰50"),
    ("100.STI", "SGP", "新加坡海峡时报"), ("100.JKSE", "IDN", "印尼综合"), ("100.SET", "THA", "泰国SET"),
    ("100.KLSE", "MYS", "马来西亚KLCI"), ("100.PSI", "PHL", "菲律宾综合"), ("100.VNINDEX", "VNM", "越南胡志明"),
    ("100.KSE100", "PAK", "巴基斯坦KSE100"), ("100.FTSE", "GBR", "英国富时100"), ("100.GDAXI", "DEU", "德国DAX"),
    ("100.FCHI", "FRA", "法国CAC40"), ("100.MIB", "ITA", "意大利MIB"), ("100.IBEX", "ESP", "西班牙IBEX35"),
    ("100.AEX", "NLD", "荷兰AEX"), ("100.SSMI", "CHE", "瑞士SMI"), ("100.BFX", "BEL", "比利时BFX"),
    ("100.ATX", "AUT", "奥地利ATX"), ("100.OMXSPI", "SWE", "瑞典OMX"), ("100.OSEBX", "NOR", "挪威OSEBX"),
    ("100.WIG", "POL", "波兰WIG"), ("100.RTS", "RUS", "俄罗斯RTS"), ("100.ISEQ", "IRL", "爱尔兰ISEQ"),
    ("100.PSI20", "PRT", "葡萄牙PSI20"), ("100.ASE", "GRC", "希腊雅典综合"), ("100.OMXC20", "DNK", "丹麦OMXC20"),
    ("100.HEX", "FIN", "芬兰赫尔辛基"), ("100.PX", "CZE", "捷克PX"), ("100.TSX", "CAN", "加拿大标普TSX"),
    ("100.GSPTSE", "CAN", "加拿大标普TSX"), ("100.BVSP", "BRA", "巴西BOVESPA"), ("100.MXX", "MEX", "墨西哥BOLSA"),
    ("100.MERV", "ARG", "阿根廷MERV"), ("100.IPSA", "CHL", "智利IPSA"), ("100.XU100", "TUR", "土耳其BIST100"),
    ("100.TA35", "ISR", "以色列TA35"), ("100.EGX30", "EGY", "埃及EGX30"), ("100.TASI", "SAU", "沙特TASI"),
)


# 东财拿不到时的新浪兜底：b_* 字段 [1]=现价 [3]=涨跌幅，日期总在最后一列（6 或 7 列不固定）；没有日期的条目常是几个月前的旧值，一律不用
SINA_WORLD_SPECS = (
    ("b_HSI", "HKG", "恒生指数"), ("b_SPX", "USA", "标普500"), ("b_NKY", "JPN", "日经225"),
    ("b_KOSPI", "KOR", "韩国KOSPI"), ("b_SENSEX", "IND", "印度SENSEX"), ("b_AS51", "AUS", "澳洲标普200"),
    ("b_JCI", "IDN", "印尼综合"), ("b_KSE100", "PAK", "巴基斯坦KSE100"), ("b_UKX", "GBR", "英国富时100"),
    ("b_DAX", "DEU", "德国DAX"), ("b_CAC", "FRA", "法国CAC40"), ("b_FTSEMIB", "ITA", "意大利MIB"),
    ("b_IBEX", "ESP", "西班牙IBEX35"), ("b_AEX", "NLD", "荷兰AEX"), ("b_BEL20", "BEL", "比利时BEL20"),
    ("b_IBOV", "BRA", "巴西BOVESPA"), ("b_XU100", "TUR", "土耳其BIST100"), ("b_TA-35", "ISR", "以色列TA35"),
    ("b_IPSA", "CHL", "智利IPSA"),
)


# 美国主指数之外的核心指数：不单独占国家位，挂到 USA 记录的 extra 数组上（东财 secid / 新浪 b_* 兜底）
USA_EXTRA_SPECS = (
    ("ndx", "纳斯达克", "100.IXIC", "b_CCMP"),
    ("dji", "道琼斯", "100.DJIA", "b_INDU"),
)


def _world_indices(now: datetime | None = None, extra: list[dict] | None = None) -> list[dict]:
    """全球主要股指，每个国家一只。东财不认识的代码直接缺席；东财整体失败或缺的国家用新浪兜底。"""
    now = now or datetime.now(timezone.utc)
    out, seen = [], set()
    usa_extra: dict = {}

    def push(iso, name, price, change, when):
        if iso in seen or price is None or price <= 0 or change is None:
            return
        seen.add(iso)
        out.append({"iso": iso, "name": name, "price": round(price, 2), "change_pct": round(change, 2), "time": when})

    def east_stamp(row: dict):
        stamp = _number(row.get("f124"))
        return datetime.fromtimestamp(stamp, timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z") if stamp else None

    secids = ",".join([spec[0] for spec in WORLD_INDEX_SPECS] + [spec[2] for spec in USA_EXTRA_SPECS])
    try:
        rows = _eastmoney_rows(_market_get(
            f"https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2&fields=f12,f14,f2,f3,f124&secids={secids}",
            {"Referer": "https://quote.eastmoney.com/"},
        ))
    except Exception as exc:
        _log(f"  markets: 东方财富全球股指失败 {type(exc).__name__}")
        rows = []
    by_code = {str(row.get("f12")): row for row in rows}
    for secid, iso, name in WORLD_INDEX_SPECS:
        row = by_code.get(secid.split(".", 1)[1])
        if not row:
            continue
        push(iso, name, _number(row.get("f2")), _number(row.get("f3")), east_stamp(row))
    for ident, name, secid, _ in USA_EXTRA_SPECS:
        row = by_code.get(secid.split(".", 1)[1])
        if not row:
            continue
        price, change = _number(row.get("f2")), _number(row.get("f3"))
        if price is not None and price > 0 and change is not None:
            usa_extra[ident] = {"name": name, "price": round(price, 2), "change_pct": round(change, 2), "time": east_stamp(row)}

    missing = [spec for spec in SINA_WORLD_SPECS if spec[1] not in seen]
    extra_missing = [spec for spec in USA_EXTRA_SPECS if spec[0] not in usa_extra]
    if missing or extra_missing:
        try:
            sina = _sina_fields(_market_get(
                "https://hq.sinajs.cn/list=" + ",".join([spec[0] for spec in missing] + [spec[3] for spec in extra_missing]),
                {"Referer": "https://finance.sina.com.cn/"}))
        except Exception as exc:
            _log(f"  markets: 新浪全球股指失败 {type(exc).__name__}")
            sina = {}

        def sina_day(fields: list[str]) -> tuple[str, bool]:
            day = next((x.strip() for x in reversed(fields) if re.match(r"^\d{4}-\d{2}-\d{2}$", str(x).strip())), "")
            try:
                return day, now.date() - datetime.strptime(day, "%Y-%m-%d").date() <= timedelta(days=4)
            except ValueError:
                return day, False

        for symbol, iso, name in missing:
            fields = sina.get(symbol.replace("-", "_")) or sina.get(symbol) or []
            day, fresh = sina_day(fields)
            if fresh and len(fields) > 3:
                push(iso, name, _number(fields[1]), _number(fields[3]), day)
        for ident, name, _, symbol in extra_missing:
            fields = sina.get(symbol) or []
            day, fresh = sina_day(fields)
            price = _number(fields[1]) if len(fields) > 1 else None
            change = _number(fields[3]) if len(fields) > 3 else None
            if fresh and price is not None and price > 0 and change is not None:
                usa_extra[ident] = {"name": name, "price": round(price, 2), "change_pct": round(change, 2), "time": day}
    # 新浪/东财行情表里已有的上证、恒指等再补一次
    for ident, iso in (("sse", "CHN"), ("hsi", "HKG"), ("spx", "USA"), ("n225", "JPN"), ("dax", "DEU")):
        x = next((i for i in (extra or []) if i.get("id") == ident), None)
        if x:
            push(iso, x.get("name") or ident, _number(x.get("price")), _number(x.get("change_pct")), None)
    # markets() 已抓到的纳指/道指最优先，东财与新浪全球股指只在其缺席时兜底
    for ident, name, _, _ in USA_EXTRA_SPECS:
        x = next((i for i in (extra or []) if i.get("id") == ident), None)
        price = _number(x.get("price")) if x else None
        change = _number(x.get("change_pct")) if x else None
        if price is not None and price > 0 and change is not None:
            usa_extra[ident] = {"name": x.get("name") or name, "price": round(price, 2), "change_pct": round(change, 2), "time": None}
    usa = next((x for x in out if x.get("iso") == "USA"), None)
    if usa is not None:
        extras = [usa_extra[ident] for ident, _, _, _ in USA_EXTRA_SPECS if ident in usa_extra]
        if extras:
            usa["extra"] = extras
    return out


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
        "flat": int(last.get("flat_count") or 0),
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

    turnover = sum((x.get("amount_bn") or 0) for x in indices[:2]) or None
    leaders, laggards, breadth = [], [], None
    # 行业板块：首选新浪单次全行业接口，失败再退回东方财富
    sectors: list[dict] = []
    try:
        sina_hy_url = "https://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php"
        sectors = _sina_sector_rows(_market_get(sina_hy_url, {"Referer": "https://finance.sina.com.cn/"}))
    except Exception as exc:
        _log(f"  ashare: 新浪行业板块失败 {type(exc).__name__}")
    if not sectors:
        try:
            sector_url = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=100&po=1&np=1&fltt=2"
                          "&invt=2&fid=f3&fs=m:90+t:2&fields=f3,f12,f14,f128,f136&ut=b2884a393a59ad64002292a3e90d46a5")
            sectors = _eastmoney_sector_rows(_market_get(sector_url, {"Referer": "https://quote.eastmoney.com/"}))
        except Exception as exc:
            _log(f"  ashare: 东财行业板块失败 {type(exc).__name__}")
    if sectors:
        sectors.sort(key=lambda row: row.get("change_pct") if row.get("change_pct") is not None else -999, reverse=True)
        leaders = sectors[:5]
        laggards = sorted(sectors, key=lambda row: row.get("change_pct") if row.get("change_pct") is not None else 999)[:5]

    # 全市场涨跌家数与涨跌停：首选选股宝单次接口，失败再退回东财
    try:
        xgb_url = "https://flash-api.xuangubao.cn/api/market_indicator/line?fields=rise_count,fall_count,limit_up_count,limit_down_count"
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

    previous_turnover = (prev_ashare or {}).get("turnover_bn")
    delta = None
    if prev_ashare and prev_ashare.get("trade_date") != trade_date and turnover is not None and _number(previous_turnover) is not None:
        delta = round(turnover - float(previous_turnover), 2)
    return {"asof": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "trade_date": trade_date, "session": session, "indices": indices,
            "turnover_bn": round(turnover, 2) if turnover is not None else None,
            "turnover_delta_bn": delta, "breadth": breadth, "leaders": leaders,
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
                earnings.append({
                    "date": date,
                    "session": sess,
                    "session_zh": {"bmo": "盘前", "amc": "盘后"}.get(sess, "待定" if not sess else "盘中"),
                    "symbol": symbol,
                    "name": row.get("name") or row.get("companyName") or symbol,
                    "market_cap_b": round(cap_b, 2) if cap_b is not None else None,
                    "eps_forecast": str(row.get("epsForecast") or row.get("eps_forecast") or "").strip(),
                })
        earnings.sort(key=lambda x: (x["date"], -(x.get("market_cap_b") or 0)))
        earnings = earnings[:12]
    except Exception as exc:
        _log(f"  calendar: 财报失败 {type(exc).__name__}")
    if not economic and not fed_speakers and not earnings:
        return None
    return {"asof": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "window_label": "今晚美股与未来 24 小时", "economic": economic,
            "fed_speakers": fed_speakers, "earnings": earnings}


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
    return out
