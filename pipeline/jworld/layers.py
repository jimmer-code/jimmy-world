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


def get(url: str, timeout: float = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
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
                "asof": _asof(rows[-1]["date"]),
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
    return {
        "from": days[0],
        "to": days[-1],
        "change": {k: round((first[k] / last[k] - 1) * 100, 2) for k in last if k in first},
        "rate": last,
    }


LAYERS = [
    ("quakes", quakes, "list"),
    ("disasters", disasters, "list"),
    ("chokepoints", chokepoints, "list"),
    ("yields", yields, "dict"),
    ("fx", fx, "dict"),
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
