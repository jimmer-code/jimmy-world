"""原型第二步：抓地图数据层（都不用注册）。

地震 USGS、灾害 GDACS、航运咽喉 IMF PortWatch、国债收益率曲线（美/德/日）、汇率一周变化。
用法: python fetch_layers.py <out.json>
"""
import json, sys, csv, io, re, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131 Safari/537.36"
NOW = datetime.now(timezone.utc)


def get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    return urllib.request.urlopen(req, timeout=timeout).read()


def quakes():
    d = json.loads(get("https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson"))
    out = []
    for f in d["features"]:
        p, (lng, lat, depth) = f["properties"], f["geometry"]["coordinates"]
        out.append({"lat": lat, "lng": lng, "mag": p["mag"], "place": p["place"],
                    "time": datetime.fromtimestamp(p["time"] / 1000, timezone.utc).isoformat(),
                    "depth": depth, "tsunami": p.get("tsunami", 0)})
    return out


def disasters():
    d = json.loads(get("https://www.gdacs.org/gdacsapi/api/events/geteventlist/EVENTS4APP"))
    out = []
    for f in d["features"]:
        p = f["properties"]
        if p.get("eventtype") == "EQ":  # 地震用 USGS
            continue
        to = p.get("todate") or p.get("fromdate")
        try:
            if datetime.fromisoformat(to).replace(tzinfo=timezone.utc) < NOW - timedelta(days=7):
                continue
        except Exception:
            pass
        lng, lat = f["geometry"]["coordinates"][:2]
        out.append({"lat": lat, "lng": lng, "type": p["eventtype"], "name": p.get("name") or p.get("eventname"),
                    "level": p.get("alertlevel"), "country": p.get("country"),
                    "from": p.get("fromdate"), "to": p.get("todate"),
                    "desc": p.get("htmldescription") or p.get("description")})
    return out


ARC = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services"


def arcgis(path, **params):
    params.setdefault("f", "json")
    rows, offset = [], 0
    while True:
        q = urllib.parse.urlencode({**params, "resultOffset": offset, "resultRecordCount": 2000})
        body = json.loads(get(f"{ARC}/{path}/FeatureServer/0/query?{q}", timeout=90))
        feats = body.get("features", [])
        rows += [f["attributes"] for f in feats]
        if not body.get("exceededTransferLimit") or not feats:
            return rows
        offset += len(feats)


def asof(v):
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v / 1000, timezone.utc).date().isoformat()
    return str(v)[:10]


def chokepoints():
    ref = arcgis("PortWatch_chokepoints_database", where="1=1", outFields="portid,portname,lat,lon")
    since = (NOW - timedelta(days=42)).strftime("%Y-%m-%d")
    daily = arcgis("Daily_Chokepoints_Data", where=f"date >= timestamp '{since} 00:00:00'",
                   outFields="portid,portname,date,n_total,n_tanker,n_container")
    by = {}
    for r in daily:
        by.setdefault(r["portid"], []).append(r)
    out = []
    for c in ref:
        rows = sorted(by.get(c["portid"], []), key=lambda r: r["date"])
        if len(rows) < 14:
            continue
        last7, prev = rows[-7:], rows[-35:-7]
        avg = lambda rs, k: sum(r[k] or 0 for r in rs) / max(len(rs), 1)
        out.append({"id": c["portid"], "name": c["portname"], "lat": c["lat"], "lng": c["lon"],
                    "week": round(avg(last7, "n_total"), 1), "base": round(avg(prev, "n_total"), 1),
                    "tanker": round(avg(last7, "n_tanker"), 1), "container": round(avg(last7, "n_container"), 1),
                    "asof": asof(rows[-1]["date"]),
                    "spark": [r["n_total"] for r in rows[-42:]]})
    return out


def yields():
    out = {}
    # 美国
    ns = {"d": "http://schemas.microsoft.com/ado/2007/08/dataservices",
          "m": "http://schemas.microsoft.com/ado/2007/08/dataservices/metadata"}
    month = NOW.strftime("%Y%m")
    root = ET.fromstring(get("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                             f"pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value_month={month}"))
    props = root.findall(".//m:properties", ns)
    last = props[-1]
    tenors = [("3M", "BC_3MONTH", .25), ("1Y", "BC_1YEAR", 1), ("2Y", "BC_2YEAR", 2), ("5Y", "BC_5YEAR", 5),
              ("10Y", "BC_10YEAR", 10), ("20Y", "BC_20YEAR", 20), ("30Y", "BC_30YEAR", 30)]
    out["US"] = {"date": last.find("d:NEW_DATE", ns).text[:10],
                 "curve": [[t, y, float(last.find(f"d:{k}", ns).text)] for t, k, y in tenors]}
    # 德国（联邦银行）
    rows = list(csv.reader(io.StringIO(get("https://api.statistiken.bundesbank.de/rest/data/BBSIS/"
                                           "D.I.ZAR.ZI.EUR.S1311.B.A604..R.A.A._Z._Z.A?format=csv&lastNObservations=1")
                                       .decode("utf-8-sig", "replace")), delimiter=";"))
    head, data = rows[0], rows[-1]
    curve = []
    for i, h in enumerate(head):
        m = re.search(r"\.R(\d\d)XX\.", h)
        if m and "FLAGS" not in h and data[i]:
            y = int(m.group(1))
            if y in (1, 2, 3, 5, 7, 10, 15, 20, 30):
                curve.append([f"{y}Y", y, float(data[i].replace(",", "."))])
    out["DE"] = {"date": data[0], "curve": curve}
    # 日本（财务省）
    rows = list(csv.reader(io.StringIO(get("https://www.mof.go.jp/english/policy/jgbs/reference/"
                                           "interest_rate/jgbcme.csv").decode("utf-8", "replace"))))
    head = rows[1]
    data = [r for r in rows[2:] if r and re.match(r"\d{4}/", r[0])][-1]
    curve = [[h, int(h[:-1]), float(v)] for h, v in zip(head[1:], data[1:])
             if h in ("1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y") and v not in ("", "-")]
    out["JP"] = {"date": data[0].replace("/", "-"), "curve": curve}
    return out


def fx():
    start = (NOW - timedelta(days=9)).strftime("%Y-%m-%d")
    d = json.loads(get(f"https://api.frankfurter.dev/v1/{start}..?from=USD"))
    days = sorted(d["rates"])
    a, b = d["rates"][days[0]], d["rates"][days[-1]]
    # 每 1 美元能换多少本币；本币兑美元变化 = a/b - 1（正=本币升值）
    return {"from": days[0], "to": days[-1],
            "change": {k: round((a[k] / b[k] - 1) * 100, 2) for k in b if k in a}, "rate": b}


def main():
    out = {"generated": NOW.isoformat()}
    for name, fn in [("quakes", quakes), ("disasters", disasters), ("chokepoints", chokepoints),
                     ("yields", yields), ("fx", fx)]:
        try:
            out[name] = fn()
            n = len(out[name]) if not isinstance(out[name], dict) else len(out[name].get("change", out[name]))
            print(f"{name}: {n}")
        except Exception as e:
            print(f"{name}: FAILED {type(e).__name__}: {e}")
            out[name] = None
    json.dump(out, open(sys.argv[1], "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
