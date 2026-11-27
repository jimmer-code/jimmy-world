#!/usr/bin/env python3
"""生成地球海洋深度分层用的等深面：web/data/bathy.json（一次性数据准备，结果入库，发布时由 build_web.py 指纹化）。

来源：Natural Earth 10m bathymetry（公共领域，免费免注册），取 200 m（大陆架外缘）/ 4000 m（深海平原）两层（再加海洋底色共三档色调；层数直接决定逐帧投影点数），
每层是「比该深度更深」的海域多边形。前端按层叠半透明色，浅海自然留出浅色大陆架。
处理：NE 原始数据按瓦片切块，逐块抽稀会在接缝处留下直边缝隙，所以用 mapshaper（npx，版本固定）先 dissolve 合并、
再做保拓扑抽稀并滤掉碎小岛与细条；之后把环方向翻成 d3 球面约定（外环顺时针），坐标保留 1 位小数（≈11 km）。
格式：{"src": ..., "layers": [{"d": 200, "c": MultiPolygon 坐标}, ...]}
用法：python3 deploy/build_bathy.py <放 ne_10m_bathymetry_*.geojson 的目录>
      （下载地址 https://github.com/nvkelso/natural-earth-vector/tree/master/geojson ；需要 node / npx）
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "web" / "data" / "bathy.json"
MAPSHAPER = ["npx", "--yes", "mapshaper@0.6.102"]
# (深度, 文件名, 保留点比例, 最小岛面积)
LAYERS = [
    (200, "ne_10m_bathymetry_K_200.geojson", "2%", "10000km2"),
    (4000, "ne_10m_bathymetry_G_4000.geojson", "0.65%", "40000km2"),
]


def area(r: list) -> float:
    return sum(r[i][0] * r[i + 1][1] - r[i + 1][0] * r[i][1] for i in range(len(r) - 1)) / 2


def polygons(gj: dict) -> list:
    geoms = gj["geometries"] if gj["type"] == "GeometryCollection" else [f["geometry"] for f in gj.get("features", [])] or [gj]
    out = []
    for g in geoms:
        if g and g["type"] in ("Polygon", "MultiPolygon"):
            out += g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
    return out


def to_d3(poly: list) -> list:
    """外环顺时针、洞逆时针（d3 球面约定，与 countries.json 一致）；坐标 1 位小数并去掉相邻重复点。"""
    rings = []
    for i, r in enumerate(poly):
        r = [[round(x, 1), round(y, 1)] for x, y in r]
        r = [p for j, p in enumerate(r) if j == 0 or p != r[j - 1]]
        if len(r) < 4:
            continue
        if (area(r) > 0) == (i == 0):  # 外环应为负（顺时针）、洞应为正
            r.reverse()
        rings.append(r)
    return rings if rings and area(rings[0]) < 0 else []


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src = Path(sys.argv[1])
    layers, total = [], 0
    with tempfile.TemporaryDirectory(prefix="jw-bathy-") as tmp:
        for depth, name, keep, min_island in LAYERS:
            out = Path(tmp) / f"{depth}.json"
            subprocess.run([*MAPSHAPER, str(src / name), "-dissolve2", "-simplify", keep, "weighting=0.7", "keep-shapes",
                            "-filter-islands", f"min-area={min_island}", "-filter-slivers",
                            "-o", str(out), "format=geojson", "precision=0.1"], check=True, capture_output=True, timeout=300)
            polys = [p for p in map(to_d3, polygons(json.loads(out.read_text(encoding="utf-8")))) if p]
            n = sum(len(r) for p in polys for r in p)
            total += n
            print(f"  {depth:>5} m: {len(polys)} polygons, {n} points")
            layers.append({"d": depth, "c": polys})
    OUT.write_text(json.dumps({"src": "Natural Earth 10m bathymetry (public domain), 200/4000 m, dissolved + simplified", "layers": layers},
                              separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({total} points, {OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
