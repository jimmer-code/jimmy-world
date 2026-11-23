"""测试用的最小合法版次。"""

from __future__ import annotations

from jworld.geo import Geo

GEO = Geo()

COUNTRIES = [
    ("CHN", "asia", 39.9, 116.4, "北京加强空气治理"),
    ("USA", "americas", 38.9, -77.0, "美国公布新的经济数据"),
    ("IRN", "mideast", 35.7, 51.4, "伊朗表示愿意继续谈判"),
    ("FRA", "europe", 48.85, 2.35, "法国通过新的能源法案"),
    ("BRA", "americas", -15.8, -47.9, "巴西雨林砍伐下降"),
]


def make_story(sid: int) -> dict:
    iso3, region, lat, lng, title = COUNTRIES[sid]
    return {
        "id": sid,
        "title": title,
        "brief": "这是一句测试用的简介，说明发生了什么以及为什么重要。",
        "why": "这是一句测试用的解读，写对普通人的影响。",
        "cat": "politics",
        "imp": 9 - sid,
        "place": f"{GEO.name_for(iso3)}某城，{GEO.name_for(iso3)}",
        "country": GEO.name_for(iso3),
        "iso3": iso3,
        "lat": lat,
        "lng": lng,
        "region": region,
        "thread": "test-thread",
        "is_china": iso3 == "CHN",
        "n": 3,
        "sources": [
            {"name": "Test Wire", "title": "Test headline", "url": "https://example.com/a", "zh": False}
        ],
        "first_seen": "2026-11-23T23:00:00Z",
    }


def make_edition() -> dict:
    stories = [make_story(i) for i in range(5)]
    return {
        "version": 1,
        "id": "2026-11-24-am",
        "generated": "2026-11-23T23:12:05Z",
        "stats": {"headlines": 100, "feeds": 80, "stories": 5, "links": 1},
        "model": "opencode-go/deepseek-v4.1-flash",
        "headline": ("今天世界各地有几件大事值得关注。" * 3)[:55],
        "top": [0, 1, 2, 3, 4],
        "stories": stories,
        "links": [{"a": 0, "b": 1, "reason": "测试关联", "kind": "cause"}],
        "threads": [
            {
                "id": "test-thread",
                "name": "测试主线",
                "note": "这是一句测试用的主线说明。",
                "story_ids": [0, 1, 2],
                "history": [],
            }
        ],
        "data": {
            "quakes": [],
            "disasters": [],
            "chokepoints": [],
            "yields": None,
            "fx": None,
        },
        "data_notes": {"chokepoints": "今天比较平稳", "yields": "", "fx": "", "quakes": ""},
    }
