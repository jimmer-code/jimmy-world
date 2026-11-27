"""国家边界：只读 countries.json，提供 iso3 ↔ 中文名 ↔ 地区、坐标校验、文字里找国家。"""

from __future__ import annotations

import json
import math
from pathlib import Path

from . import config

CHINA_ISO = {"CHN", "TWN", "HKG", "MAC"}
CHINA_WORDS = ("中国", "北京", "台湾", "香港")

# 新闻里常见的城市 / 说法 → 国家，补 countries.json 只有国名的不足。
ALIASES = {
    "华盛顿": "USA", "纽约": "USA", "洛杉矶": "USA", "旧金山": "USA", "圣克拉拉": "USA", "硅谷": "USA", "白宫": "USA",
    "五角大楼": "USA", "美联储": "USA",
    "伦敦": "GBR", "唐宁街": "GBR",
    "巴黎": "FRA", "柏林": "DEU", "慕尼黑": "DEU",
    "莫斯科": "RUS", "克里姆林宫": "RUS",
    "东京": "JPN", "首尔": "KOR", "平壤": "PRK",
    "北京": "CHN", "上海": "CHN", "深圳": "CHN", "广州": "CHN",
    "台北": "CHN", "台湾": "CHN", "中国台湾": "CHN", "香港": "CHN", "澳门": "CHN",
    "德黑兰": "IRN", "耶路撒冷": "ISR", "特拉维夫": "ISR", "加沙": "PSE",
    "基辅": "UKR", "布鲁塞尔": "BEL", "日内瓦": "CHE", "维也纳": "AUT",
    "罗马": "ITA", "马德里": "ESP", "渥太华": "CAN", "堪培拉": "AUS",
    "新德里": "IND", "伊斯兰堡": "PAK", "利雅得": "SAU", "迪拜": "ARE",
    "开罗": "EGY", "安卡拉": "TUR", "伊斯坦布尔": "TUR",
    "墨西哥城": "MEX", "巴西利亚": "BRA", "布宜诺斯艾利斯": "ARG", "安塔利亚": "TUR",
    "约翰内斯堡": "ZAF", "内罗毕": "KEN", "拉各斯": "NGA",
    "布鲁塞尔": "BEL", "海牙": "NLD", "斯德哥尔摩": "SWE", "奥斯陆": "NOR",
    "赫尔辛基": "FIN", "哥本哈根": "DNK", "华沙": "POL", "布拉格": "CZE",
    "布达佩斯": "HUN", "雅典": "GRC", "里斯本": "PRT", "都柏林": "IRL",
    "渥太华": "CAN", "多伦多": "CAN", "温哥华": "CAN",
    "悉尼": "AUS", "墨尔本": "AUS", "惠灵顿": "NZL",
    "雅加达": "IDN", "马尼拉": "PHL", "曼谷": "THA", "河内": "VNM",
    "吉隆坡": "MYS", "新加坡": "SGP", "达卡": "BGD", "科伦坡": "LKA",
    "喀布尔": "AFG", "巴格达": "IRQ", "大马士革": "SYR", "贝鲁特": "LBN",
    "的黎波里": "LBY", "突尼斯": "TUN", "阿尔及尔": "DZA", "拉巴特": "MAR",
    "亚的斯亚贝巴": "ETH", "比勒陀利亚": "ZAF", "金沙萨": "COD",
    "哈瓦那": "CUB", "加拉加斯": "VEN", "圣地亚哥": "CHL", "利马": "PER",
    "波哥大": "COL", "基多": "ECU", "蒙得维的亚": "URY", "亚松森": "PRY",
}

CITY_COORDS = {
    "北京": (39.9042, 116.4074), "上海": (31.2304, 121.4737), "深圳": (22.5431, 114.0579),
    "香港": (22.3193, 114.1694), "台北": (25.0330, 121.5654), "东京": (35.6762, 139.6503),
    "首尔": (37.5665, 126.9780), "新德里": (28.6139, 77.2090), "悉尼": (-33.8688, 151.2093),
    "华盛顿": (38.9072, -77.0369), "纽约": (40.7128, -74.0060), "旧金山": (37.7749, -122.4194),
    "圣克拉拉": (37.3541, -121.9552), "伦敦": (51.5074, -0.1278), "巴黎": (48.8566, 2.3522),
    "柏林": (52.5200, 13.4050), "布鲁塞尔": (50.8503, 4.3517), "海牙": (52.0705, 4.3007),
    "莫斯科": (55.7558, 37.6173), "基辅": (50.4501, 30.5234), "德黑兰": (35.6892, 51.3890),
    "耶路撒冷": (31.7683, 35.2137), "班加西": (32.1194, 20.0868), "安塔利亚": (36.8969, 30.7133),
    "利雅得": (24.7136, 46.6753), "迪拜": (25.2048, 55.2708),
}
STRAIT_COORDS = {
    "霍尔木兹海峡": (26.57, 56.25), "马六甲海峡": (2.5, 101.5), "台湾海峡": (24.0, 119.5),
    "曼德海峡": (12.6, 43.3), "苏伊士运河": (30.5, 32.3), "巴拿马运河": (9.1, -79.7),
    "博斯普鲁斯海峡": (41.1, 29.1), "多佛尔海峡": (51.0, 1.5), "直布罗陀海峡": (35.95, -5.6),
}


def _rings(geometry: dict) -> list[list[list[float]]]:
    """把 Polygon/MultiPolygon 统一成外环列表。"""
    if not geometry:
        return []
    typ = geometry.get("type")
    coords = geometry.get("coordinates") or []
    if typ == "Polygon":
        return [coords[0]] if coords else []
    if typ == "MultiPolygon":
        return [poly[0] for poly in coords if poly]
    return []


def _ring_area(ring: list[list[float]]) -> float:
    area = 0.0
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[(i + 1) % n][0], ring[(i + 1) % n][1]
        area += x1 * y2 - x2 * y1
    return area / 2.0


def _ring_centroid(ring: list[list[float]]) -> tuple[float, float]:
    area = _ring_area(ring)
    if abs(area) < 1e-9:
        lng = sum(p[0] for p in ring) / len(ring)
        lat = sum(p[1] for p in ring) / len(ring)
        return lat, lng
    cx = cy = 0.0
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[(i + 1) % n][0], ring[(i + 1) % n][1]
        cross = x1 * y2 - x2 * y1
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    cx /= 6.0 * area
    cy /= 6.0 * area
    return cy, cx


class Geo:
    """countries.json 的只读索引。"""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or config.COUNTRIES_PATH)
        doc = json.loads(self.path.read_text(encoding="utf-8"))
        self.countries: dict[str, dict] = {}
        for feature in doc.get("features", []):
            props = feature.get("properties") or {}
            iso = (props.get("iso") or "").upper()
            if not iso:
                continue
            rings = [r for r in _rings(feature.get("geometry") or {}) if r]
            if not rings:
                continue
            biggest = max(rings, key=lambda r: abs(_ring_area(r)))
            lat_c, lng_c = _ring_centroid(biggest)
            lngs = [p[0] for r in rings for p in r]
            lats = [p[1] for r in rings for p in r]
            self.countries[iso] = {
                "iso": iso,
                "zh": props.get("zh") or iso,
                "region": props.get("region") or "global",
                "centroid": (round(lat_c, 2), round(lng_c, 2)),
                "bbox": (min(lats), min(lngs), max(lats), max(lngs)),
                "dateline": (max(lngs) - min(lngs)) > 180,
            }
        # 长名字优先匹配，避免「中国」把「中国台湾」之类切错
        names = [(v["zh"], iso) for iso, v in self.countries.items()]
        names += [(k, v) for k, v in ALIASES.items() if v in self.countries]
        self._names = sorted(set(names), key=lambda x: -len(x[0]))

    # ---------- 查询 ----------
    def has(self, iso3: str | None) -> bool:
        return bool(iso3) and iso3.upper() in self.countries

    def name_for(self, iso3: str | None) -> str:
        c = self.countries.get((iso3 or "").upper())
        return c["zh"] if c else ""

    def region_for(self, iso3: str | None) -> str:
        c = self.countries.get((iso3 or "").upper())
        return c["region"] if c else "global"

    def centroid(self, iso3: str) -> tuple[float, float]:
        return self.countries[iso3.upper()]["centroid"]

    def iso_for_text(self, text: str | None) -> str | None:
        text = text or ""
        for name, iso in self._names:
            if name and name in text:
                return iso
        return None

    def region_for_text(self, text: str | None) -> str | None:
        iso = self.iso_for_text(text)
        return self.region_for(iso) if iso else None

    def known_point(self, text: str | None) -> tuple[float, float] | None:
        text = text or ""
        for city, point in sorted({**CITY_COORDS, **STRAIT_COORDS}.items(), key=lambda row: -len(row[0])):
            if city in text:
                return point
        return None

    # ---------- 坐标 ----------
    def _bbox_contains(self, iso3: str, lat: float, lng: float, margin: float) -> bool:
        c = self.countries[iso3.upper()]
        lat_min, lng_min, lat_max, lng_max = c["bbox"]
        if not (lat_min - margin <= lat <= lat_max + margin):
            return False
        if c["dateline"]:
            # 跨 180° 的国家：原经度或 ±360° 后的经度任一落进范围即可
            for shift in (-360, 0, 360):
                if lng_min - margin <= lng + shift <= lng_max + margin:
                    return True
            return False
        return lng_min - margin <= lng <= lng_max + margin

    def point_ok(self, iso3: str, lat: float | None, lng: float | None, margin: float = 3.0) -> bool:
        if not self.has(iso3) or not isinstance(lat, (int, float)) or not isinstance(lng, (int, float)):
            return False
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            return False
        return self._bbox_contains(iso3, float(lat), float(lng), margin)

    def fix_point(
        self, iso3: str, lat: float | None, lng: float | None, margin: float = 3.0
    ) -> tuple[float, float, bool]:
        """点不在该国包围盒（外扩 margin 度）里就换该国最大块质心。"""
        if self.point_ok(iso3, lat, lng, margin):
            return float(lat), float(lng), False
        if not self.has(iso3):
            return 0.0, 0.0, False
        clat, clng = self.centroid(iso3)
        return clat, clng, True

    def country_at(self, lat: float, lng: float) -> str | None:
        """点落在哪个国家的包围盒里；多个命中取 bbox 最小的。"""
        hits = []
        for iso, c in self.countries.items():
            lat_min, lng_min, lat_max, lng_max = c["bbox"]
            if c["dateline"]:
                inside = lat_min <= lat <= lat_max and any(
                    lng_min <= lng + shift <= lng_max for shift in (-360, 0, 360)
                )
            else:
                inside = lat_min <= lat <= lat_max and lng_min <= lng <= lng_max
            if inside:
                hits.append((abs(lat_max - lat_min) * abs(lng_max - lng_min), iso))
        return min(hits)[1] if hits else None


def is_china(iso3: str | None, *texts: str) -> bool:
    if (iso3 or "").upper() in CHINA_ISO:
        return True
    blob = " ".join(t for t in texts if t)
    return any(w in blob for w in CHINA_WORDS)


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """粗略球面距离，给测试和报告用。"""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
