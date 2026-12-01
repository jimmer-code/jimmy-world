"""国债收益率数据层。"""
from __future__ import annotations
import csv
import io
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from .base import UA, _log, _number, _pkg_attr, get
def yields(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    out: dict = {}
    ns = {
        "d": "http://schemas.microsoft.com/ado/2007/08/dataservices",
        "m": "http://schemas.microsoft.com/ado/2007/08/dataservices/metadata",
    }
    getter = _pkg_attr("get", get)
    prev_month = (now.replace(day=1) - timedelta(days=1)).strftime("%Y%m")
    props = []
    for month in (now.strftime("%Y%m"), prev_month):
        root = ET.fromstring(
            getter(
                "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                f"pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value_month={month}"
            )
        )
        props = root.findall(".//m:properties", ns)
        if props:
            break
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
        "source_label": "美国财政部收盘曲线",
    }
    rows = list(
        csv.reader(
            io.StringIO(
                _pkg_attr("get", get)(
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
    out["DE"] = {"date": data[0], "curve": curve, "source_label": "德国央行"}
    rows = list(
        csv.reader(
            io.StringIO(
                _pkg_attr("get", get)(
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
    out["JP"] = {"date": data[0].replace("/", "-"), "curve": curve, "source_label": "日本财务省"}
    try:
        cn = _pkg_attr("_china_yields", _china_yields)()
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
        if len(curve) >= 5: return {"date": (doc[0].get("worktime") or date)[:10], "curve": curve, "source_label": "中债登"}
    return None
def _china_yields() -> dict | None:
    try:
        cb = _pkg_attr("_chinabond_yields", _chinabond_yields)()
        if cb: return cb
    except Exception as exc:
        _log(f"  yields: 中债曲线失败，改用东方财富 {type(exc).__name__}")
    doc = json.loads(_pkg_attr("get", get)(
        "https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPTA_WEB_TREASURYYIELD"
        "&columns=ALL&sortColumns=SOLAR_DATE&sortTypes=-1&pageNumber=1&pageSize=5"
    ).decode("utf-8"))
    for row in ((doc.get("result") or {}).get("data") or []):
        curve = [[label, years, round(float(row[key]), 4)] for label, years, key in CN_YIELD_COLS if _number(row.get(key)) is not None]
        if len(curve) >= 2: return {"date": str(row.get("SOLAR_DATE", ""))[:10], "curve": curve, "source_label": "东方财富"}
    return None
