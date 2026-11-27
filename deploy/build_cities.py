#!/usr/bin/env python3
"""生成地球夜面城市灯光用的点位：web/data/cities.json（一次性数据准备，结果入库，发布时由 build_web.py 指纹化）。

来源：Natural Earth 10m populated places simple（公共领域，免费免注册），只取 pop_max ≥ 15 万的城市。
格式：{"src": ..., "p": [lng, lat, w, lng, lat, w, ...]}，坐标保留 2 位小数，w 为亮度档 1–4（按人口）。
用法：python3 deploy/build_cities.py [本地 geojson 路径]   # 不给路径则直接下载
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_populated_places_simple.geojson"
OUT = Path(__file__).resolve().parent.parent / "web" / "data" / "cities.json"
MIN_POP = 150_000


def weight(pop: int) -> int:
    return 4 if pop >= 8_000_000 else 3 if pop >= 2_000_000 else 2 if pop >= 500_000 else 1


def main() -> None:
    if len(sys.argv) > 1:
        raw = Path(sys.argv[1]).read_text(encoding="utf-8")
    else:
        with urllib.request.urlopen(URL, timeout=60) as r:  # noqa: S310 固定的公开数据地址
            raw = r.read().decode("utf-8")
    pts = []
    for f in json.loads(raw)["features"]:
        p = f["properties"]
        pop = int(p.get("pop_max") or 0)
        if pop < MIN_POP:
            continue
        pts.append((pop, round(float(p["longitude"]), 2), round(float(p["latitude"]), 2)))
    pts.sort(reverse=True)  # 大城市在前：画的时候先亮的后叠
    flat: list[float] = []
    for pop, lng, lat in pts:
        flat += [lng, lat, weight(pop)]
    OUT.write_text(json.dumps({"src": "Natural Earth 10m populated places (public domain), pop_max>=150000", "p": flat},
                              ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({len(pts)} cities, {OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
