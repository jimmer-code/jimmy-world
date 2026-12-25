"""静态 SEO/GEO 预渲染页面、首页注入、发现文件与 Caddy 索引策略测试。"""

from __future__ import annotations

import ast
import json
import re
import stat
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from jworld import seo_pages

PIPELINE = Path(__file__).resolve().parents[1]
ROOT = PIPELINE.parent
WEB = ROOT / "web"
CADDY = ROOT / "deploy" / "world.caddy"


def _sample_edition(eid: str = "2026-12-02-12", generated: str = "2026-12-02T04:00:09Z") -> dict:
    return {
        "version": 1,
        "id": eid,
        "edition_type": "pm",
        "generated": generated,
        "headline": "国际大事测试总述；全球债市波动。",
        "headline_china": "A股盘中震荡回升，宽基ETF净申购稳定。",
        "top": [0, 1],
        "top_world": [0, 1],
        "stories": [
            {
                "id": 0, "title": "美阿签署协议 <测试>", "brief": "核心事实第一句。",
                "why": "地缘影响说明", "market_reaction": "油价上涨 1%", "cat": "politics",
                "place": "华盛顿，美国", "country": "美国", "event_key": "k0",
            },
            {
                "id": 1, "title": "10年期美债收益率升破5%", "brief": "强劲数据推升美债收益率。",
                "why": "全球资产重定价", "market_reaction": "纳指回落", "cat": "economy",
                "place": "纽约，美国", "country": "美国", "event_key": "k1",
            },
        ],
        "threads": [
            {
                "id": "ai-chips", "name": "人工智能芯片", "note": "海外算力出口规则更新。",
                "story_ids": [0], "history": [{"edition": "2026-12-01-21", "note": "前一版进展"}],
            },
        ],
        "data": {
            "chokepoints": [
                {"name_zh": "霍尔木兹海峡", "week": 1.7, "base": 3.3, "tanker": 1.0, "container": 0.2, "asof": "2026-11-29"},
                {"name_zh": "苏伊士运河", "week": 42.1, "base": 44.8, "tanker": 8.0, "container": 12.0, "asof": "2026-11-29"},
            ],
            "fed_rates": {
                "source": "polymarket",
                "current": {"low": 3.75, "high": 4.0, "effr": 3.89},
                "next_meeting": {
                    "time_bj": "2026-12-10 03:00",
                    "outcomes": [{"label": "加息 25bp", "prob": 93.2, "delta_1d": 1.5}],
                },
            },
            "fed_hawk_dove": {"date": "2026-11-23", "index": 3.19, "stance": "hawkish", "change_since_meeting": 0.58},
            "us_macro": {"items": [{"name": "CPI 同比", "value": 3.7, "prev": 3.4, "unit": "%", "period": "2026-09-01"}]},
            "yields": {
                "US": {"date": "2026-11-30", "curve": [["2Y", 2, 4.74], ["10Y", 10, 4.93], ["30Y", 30, 5.31]]},
                "CN": {"date": "2026-12-01", "curve": [["2Y", 2, 1.18], ["10Y", 10, 1.56], ["30Y", 30, 2.05]]},
            },
            "calendar": {
                "window_label": "今晚美股与未来 24 小时",
                "economic": [{"time_bj": "2026-12-02 21:15", "country_zh": "美国", "title": "11月ADP就业人数", "forecast": "8", "previous": "8.6", "actual": None}],
                "earnings": [{"time_bj": "2026-12-03 05:05", "name_zh": "赛富时", "symbol": "CRM", "when_zh": "盘后", "eps_est": "2.45", "eps_actual": None}],
            },
            "ashare": {
                "trade_date": "2026-12-02", "session": "intraday", "turnover_bn": 10991.3, "turnover_delta_bn": -8004.3,
                "indices": [{"name": "上证指数", "price": 3662.45, "change_pct": 0.25, "amount_bn": 4921.76}],
                "breadth": {"up": 3169, "down": 1864, "limit_up": 52, "limit_down": 1},
                "leaders": [{"name": "电子信息", "change_pct": 3.6}],
                "laggards": [{"name": "水泥行业", "change_pct": -0.95}],
                "national_team": {"title": "没看到", "p": 0.022, "confirm": {"d": "2026-12-01", "net": 9.0}},
            },
        },
        "data_notes": {
            "chokepoints": "霍尔木兹海峡近7天日均1.7艘（-48%）。",
            "yields": "中美10年期利差-337bp。",
            "calendar": "今晚21:15 美国11月ADP就业人数。",
            "ashare": "A股盘中上证涨0.25%，国家队概率0.02。",
        },
    }


def _extract_jsonld(html: str) -> list[dict]:
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, flags=re.S)
    assert blocks, "缺少 JSON-LD"
    return [json.loads(b) for b in blocks]


def test_seo_pages_module_stdlib_only_and_size_cap():
    path = PIPELINE / "jworld" / "seo_pages.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    stdlib = set(sys.stdlib_module_names)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "seo_pages.py 应保持零内部耦合（纯标准库）"
            roots = [(node.module or "").split(".")[0]]
        else:
            continue
        for root in roots:
            assert root == "__future__" or root in stdlib, f"非标准库依赖 {root}"
    assert len(path.read_text(encoding="utf-8").splitlines()) <= 560


def test_write_seo_site_generates_pages_discovery_files_and_backfills_daily(tmp_path: Path):
    # 放一份前一天两档历史版次，验证只按日合并为 1 个规范 URL 且不覆写已有历史页
    ed_dir = tmp_path / "editions"
    ed_dir.mkdir()
    old_09 = _sample_edition("2026-12-01-09", "2026-12-01T01:00:00Z")
    old_21 = _sample_edition("2026-12-01-21", "2026-12-01T13:00:00Z")
    old_21["headline"] = "昨日晚报定稿总述"
    (ed_dir / "2026-12-01-09.json").write_text(json.dumps(old_09, ensure_ascii=False), encoding="utf-8")
    (ed_dir / "2026-12-01-21.json").write_text(json.dumps(old_21, ensure_ascii=False), encoding="utf-8")

    cur = _sample_edition()
    info = seo_pages.write_seo_site(tmp_path, cur)
    seo_dir = tmp_path / "seo"
    assert info["sitemap_urls"] == 8  # /, 4 data, 1 topic, 2 daily editions

    for rel in (
        "robots.txt", "sitemap.xml", "llms.txt",
        "data/shipping/index.html", "data/fed/index.html",
        "data/calendar/index.html", "data/ashare/index.html",
        "topics/ai-chips/index.html",
        "editions/2026-12-02/index.html", "editions/2026-12-01/index.html",
    ):
        p = seo_dir / rel
        assert p.exists(), f"缺少产物 {rel}"
        assert stat.S_IMODE(p.stat().st_mode) == 0o644

    # 往日归档应取 21:00 档，且二次重跑不覆写已有往日文件
    past_html = seo_dir / "editions" / "2026-12-01" / "index.html"
    assert "昨日晚报定稿总述" in past_html.read_text(encoding="utf-8")
    past_html.write_text("KEEP_HISTORY", encoding="utf-8")
    seo_pages.write_seo_site(tmp_path, cur)
    assert past_html.read_text(encoding="utf-8") == "KEEP_HISTORY"

    # 校验 robots / sitemap / llms
    robots = (seo_dir / "robots.txt").read_text(encoding="utf-8")
    for bot in ("Baiduspider", "Bytespider", "Sogou web spider", "Sitemap: https://world.acity.me/sitemap.xml"):
        assert bot in robots

    tree = ET.fromstring((seo_dir / "sitemap.xml").read_text(encoding="utf-8"))
    locs = [el.text for el in tree.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
    assert len(locs) == len(set(locs)) == 8
    assert all("#" not in u for u in locs)
    assert "https://world.acity.me/data/shipping/" in locs
    assert "https://world.acity.me/topics/ai-chips/" in locs

    llms = (seo_dir / "llms.txt").read_text(encoding="utf-8")
    assert "https://world.acity.me/data/shipping/" in llms
    assert "https://world.acity.me/topics/ai-chips/" in llms

    # 校验全部 HTML 页 JSON-LD 合法且含 canonical
    for rel in (
        "data/shipping/index.html", "data/fed/index.html",
        "data/calendar/index.html", "data/ashare/index.html",
        "topics/ai-chips/index.html", "editions/2026-12-02/index.html",
    ):
        html = (seo_dir / rel).read_text(encoding="utf-8")
        lds = _extract_jsonld(html)
        assert all(x.get("@context") == "https://schema.org" and x.get("@type") for x in lds)
        assert 'rel="canonical"' in html and "#" not in re.search(r'rel="canonical" href="([^"]+)"', html).group(1)
    assert not list(seo_dir.rglob("*.tmp"))


def test_inject_homepage_is_idempotent_and_preserves_spa_anchors():
    tpl = (WEB / "index.html").read_text(encoding="utf-8")
    ed = _sample_edition()
    once = seo_pages.inject_homepage(tpl, ed)
    twice = seo_pages.inject_homepage(once, ed)
    assert once == twice, "首页注入必须严格幂等"
    assert "<title>今日世界</title>" in once
    assert 'id="ssrDigest"' in once
    assert "国际大事测试总述" in once
    assert "美阿签署协议 &lt;测试&gt;" in once
    assert 'data-auto-track="false"' in once
    assert 'id="threadModal"' in once
    lds = _extract_jsonld(once)
    assert [x["@type"] for x in lds] == ["WebSite", "NewsArticle"]


def test_caddy_production_allows_index_while_beta_keeps_noindex():
    text = CADDY.read_text(encoding="utf-8")
    prod, beta = text.split("world-beta.acity.me {", 1)
    assert "noindex" not in prod, "生产站 world.acity.me 应已解除 noindex"
    assert 'X-Robots-Tag "noindex, nofollow"' in beta, "灰度站 world-beta.acity.me 必须保留 noindex"
    for route in ("/robots.txt", "/sitemap.xml", "/llms.txt", "/data/shipping", "/topics/*", "/editions/*"):
        assert route in prod and route in beta


def test_lib_sh_seo_rsync_anchors_root_excludes():
    """sync_edition 过滤 seo/ 顶层临时文件时必须用前导 / 锚定，防止误排除子目录 index.html。"""
    lib = (ROOT / "deploy" / "lib.sh").read_text(encoding="utf-8")
    assert "--exclude='/index.html*'" in lib
    assert "--exclude='index.html*'" not in lib
