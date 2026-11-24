from __future__ import annotations

import copy
from pathlib import Path

from jworld import validate
from jworld.geo import Geo

from testdata import make_edition


def test_good_sample_passes():
    errors = validate.validate_edition(make_edition(), geo=Geo())
    assert errors == []


def test_real_sample_fixture_passes():
    path = Path(__file__).parent / "fixtures" / "sample-edition.json"
    if not path.exists():
        return  # 真实跑完一轮后才有这份 fixture
    errors, _ = validate.validate_file(path)
    assert errors == []


def test_bad_iso3_and_region():
    doc = make_edition()
    doc["stories"][0]["iso3"] = "ZZZ"
    errors = validate.validate_edition(doc)
    assert any("iso3" in e for e in errors)

    doc = make_edition()
    doc["stories"][0]["region"] = "europe"  # 中国在亚洲
    errors = validate.validate_edition(doc)
    assert any("不一致" in e for e in errors)

    doc = make_edition()
    doc["stories"][0]["country"] = "美国"
    errors = validate.validate_edition(doc)
    assert any("country" in e for e in errors)


def test_bad_links():
    doc = make_edition()
    doc["links"] = [
        {"a": 0, "b": 0, "reason": "自己连自己", "kind": "cause"},
        {"a": 0, "b": 99, "reason": "不存在的事件", "kind": "cause"},
        {"a": 1, "b": 0, "reason": "重复关系", "kind": "cause"},
        {"a": 0, "b": 1, "reason": "重复关系", "kind": "cause"},
    ]
    errors = validate.validate_edition(doc)
    assert any("相同" in e for e in errors)
    assert any("不存在的事件" in e for e in errors)
    assert any("重复" in e for e in errors)


def test_duplicate_story_id_and_bad_top():
    doc = make_edition()
    doc["stories"][1]["id"] = 0
    doc["top"] = [0, 0, 1, 2, 3]
    errors = validate.validate_edition(doc)
    assert any("重复" in e for e in errors)
    assert any("top" in e for e in errors)


def test_missing_data_layer_and_bad_thread():
    doc = make_edition()
    del doc["data"]["chokepoints"]
    doc["threads"][0]["id"] = "主线一"  # 必须是 ASCII slug
    errors = validate.validate_edition(doc)
    assert any("chokepoints" in e for e in errors)
    assert any("slug" in e for e in errors)


def test_links_and_counts_are_warnings_not_errors():
    doc = make_edition()
    doc["links"] = []
    doc["threads"] = []
    for story in doc["stories"]:
        story["thread"] = None
    warnings: list[str] = []
    errors = validate.validate_edition(doc, warnings=warnings)
    assert errors == []
    assert any("links" in w for w in warnings)
    assert any("threads" in w for w in warnings)


def test_not_an_object():
    assert validate.validate_edition([]) == ["根节点不是对象"]
    assert validate.validate_edition(copy.deepcopy({})) != []


def test_hh_edition_id_format_and_edition_type():
    """-HH 新版次与 -am/-pm 旧版次都合法；edition_type 与档位一致性双向校验。"""
    doc = make_edition()
    doc["id"] = "2026-11-24-09"
    doc["edition_type"] = "am"
    assert validate.validate_edition(doc) == []

    doc = make_edition()
    doc["id"] = "2026-11-24-21"
    doc["edition_type"] = "pm"
    assert validate.validate_edition(doc) == []

    doc = make_edition()
    doc["id"] = "2026-11-24-00"
    assert validate.validate_edition(doc) == []  # 不设 edition_type 也合法

    doc = make_edition()
    doc["id"] = "2026-11-24-am"
    doc["edition_type"] = "am"
    assert validate.validate_edition(doc) == []

    doc = make_edition()
    doc["id"] = "2026-11-24-09"
    doc["edition_type"] = "pm"  # 09 档对应 am
    assert any("edition_type" in e for e in validate.validate_edition(doc))

    doc = make_edition()
    doc["id"] = "2026-11-24-pm"
    doc["edition_type"] = "am"
    assert any("edition_type" in e for e in validate.validate_edition(doc))


def test_bad_edition_id_formats():
    doc = make_edition()
    doc["id"] = "2026-11-24-25"  # 小时超界
    assert any("小时" in e or "00-23" in e for e in validate.validate_edition(doc))

    doc = make_edition()
    doc["id"] = "2026-11-24-5"  # 单位数
    assert validate.validate_edition(doc)

    doc = make_edition()
    doc["id"] = "2026-11-24-noon"  # 非数字后缀
    assert validate.validate_edition(doc)

    doc = make_edition()
    doc["id"] = "2026-11-24"  # 没有后缀
    assert validate.validate_edition(doc)
