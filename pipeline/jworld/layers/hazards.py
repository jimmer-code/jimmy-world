"""地震与自然灾害数据层。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from .base import _pkg_attr, get

def quakes(now: datetime | None = None) -> list[dict]:
    doc = json.loads(_pkg_attr("get", get)("https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson"))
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
    doc = json.loads(_pkg_attr("get", get)("https://www.gdacs.org/gdacsapi/api/events/geteventlist/EVENTS4APP"))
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
