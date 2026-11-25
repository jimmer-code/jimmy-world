"""PortWatch 海上咽喉要道数据层。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .base import _pkg_attr, arcgis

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


def _asof(value) -> str:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, timezone.utc).date().isoformat()
    return str(value)[:10]


def chokepoints(now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    fetch_arcgis = _pkg_attr("arcgis", arcgis)
    ref = fetch_arcgis("PortWatch_chokepoints_database", where="1=1", outFields="portid,portname,lat,lon")
    if not ref:
        raise RuntimeError("PortWatch 咽喉要道参考表为空")
    since = (now - timedelta(days=42)).strftime("%Y-%m-%d")
    daily = fetch_arcgis(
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
