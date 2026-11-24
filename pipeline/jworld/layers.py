"""地图数据层：地震、灾害、海上咽喉、国债收益率、汇率。任何一项失败就是 null。"""

from __future__ import annotations

import csv
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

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
    return out


def fx(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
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
    return {
        "from": days[0],
        "to": days[-1],
        "change": {k: round((first[k] / last[k] - 1) * 100, 2) for k in last if k in first},
        "rate": last,
        "cny_rates": cny_rates,
    }


def _number(value):
    try:
        number = float(str(value).replace(",", "").strip())
        return number if number == number else None
    except (TypeError, ValueError):
        return None


def _pct(price, previous):
    if price is None or previous in (None, 0):
        return None
    return round((price - previous) / previous * 100, 2)


def _sina_fields(raw: bytes | str) -> dict[str, list[str]]:
    text = raw.decode("gbk", "replace") if isinstance(raw, bytes) else str(raw)
    out = {}
    for symbol, fields in re.findall(r'var hq_str_([A-Za-z0-9_]+)="([^"]*)"', text):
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
    sina_url = "https://hq.sinajs.cn/list=hf_OIL,hf_CL,hf_GC,hf_SI,hf_NG,hf_CAD,gb_inx,gb_ixic,sh000001,rt_hkHSI,b_NKY,b_DAX,DINIW"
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
    # 新浪股指（覆盖 6 大市场，东财成功时再补全/刷新）：
    # gb_*:[1]=现价,[2]=涨跌幅；sh000001:[3]=现价,[2]=昨收；rt_hkHSI:[6]=现价,[8]=涨跌幅；b_*:[1]=现价,[3]=涨跌幅
    sina_index_specs = (
        ("spx", "gb_inx", "标普500", "americas", 1, 2, None),
        ("ndx", "gb_ixic", "纳斯达克", "americas", 1, 2, None),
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
        east_url = "https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2&fields=f12,f14,f2,f3,f4&secids=100.SPX,100.NDX,100.N225,100.HSI,1.000001,100.GDAXI,101.GC00Y,102.CL00Y"
        east = {str(row.get("f12")): row for row in _eastmoney_rows(_market_get(east_url, {"Referer": "https://quote.eastmoney.com/"}))}
    except Exception as exc:
        _log(f"  markets: 东方财富失败 {type(exc).__name__}")
        east = {}
    east_specs = {
        "SPX": ("spx", "标普500", "americas"), "NDX": ("ndx", "纳斯达克", "americas"),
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
    try:
        btc = json.loads(get("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd&include_24hr_change=true").decode("utf-8"))
        row = btc.get("bitcoin") or {}
        btc_price = _number(row.get("usd"))
        btc_chg = _number(row.get("usd_24h_change"))
        crypto = [{"id": "btc", "name": "比特币", "price": round(btc_price, 2), "change_pct": round(btc_chg, 2) if btc_chg is not None else None, "unit": "美元"}] if btc_price is not None else []
    except Exception as exc:
        _log(f"  markets: CoinGecko失败 {type(exc).__name__}")
        crypto = []
    if not commodities and not indices and not crypto and dxy is None:
        return None
    return {"asof": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"), "commodities": commodities, "indices": indices, "crypto": crypto, "dxy": dxy}


LAYERS = [
    ("quakes", quakes, "list"),
    ("disasters", disasters, "list"),
    ("chokepoints", chokepoints, "list"),
    ("yields", yields, "dict"),
    ("fx", fx, "dict"),
    ("markets", markets, "dict"),
]


def fetch_layers(log: bool = True) -> dict:
    """逐项抓；失败置 None 并记日志。返回 {name: value|None, ...}。"""
    out: dict = {}
    for name, func, kind in LAYERS:
        started = time.time()
        try:
            value = func()
            out[name] = value
            size = len(value) if isinstance(value, (list, dict)) else 0
            if log:
                _log(f"  layers: {name} ok {size} 项（{time.time() - started:.1f}s）")
        except Exception as exc:
            out[name] = None
            if log:
                _log(f"  layers: {name} 失败 {type(exc).__name__}: {exc}（{time.time() - started:.1f}s）")
    return out
