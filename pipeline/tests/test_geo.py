from __future__ import annotations

from jworld.geo import Geo, distance_km, is_china
from jworld.layers import CHOKEPOINT_NAMES

GEO = Geo()


def test_name_and_region():
    assert GEO.has("CHN")
    assert GEO.name_for("CHN") == GEO.countries["CHN"]["zh"]
    assert GEO.region_for("CHN") == "asia"
    assert GEO.region_for("IRN") == "mideast"
    assert GEO.region_for("BRA") == "americas"
    assert GEO.region_for("XXX") == "global"
    assert GEO.name_for(None) == ""


def test_region_for_text():
    assert GEO.region_for_text("德黑兰，伊朗") == "mideast"
    assert GEO.iso_for_text("法国巴黎") == "FRA"
    assert GEO.iso_for_text("今天天气不错") is None


def test_point_ok_and_fix():
    assert GEO.point_ok("CHN", 39.9, 116.4)
    assert not GEO.point_ok("CHN", 48.85, 2.35)
    lat, lng, changed = GEO.fix_point("CHN", 0, 0)
    assert changed is True
    assert GEO.point_ok("CHN", lat, lng)
    lat, lng, changed = GEO.fix_point("FRA", 48.85, 2.35)
    assert changed is False and (lat, lng) == (48.85, 2.35)


def test_bad_coordinates_become_centroid():
    lat, lng, changed = GEO.fix_point("JPN", None, None)  # type: ignore[arg-type]
    assert changed is True
    assert distance_km(lat, lng, *GEO.centroid("JPN")) < 1


def test_country_at():
    assert GEO.country_at(35.0, 138.0) == "JPN"


def test_dateline_country_bbox():
    # 俄罗斯横跨 180°，西伯利亚内陆点不应被当成越界
    assert GEO.point_ok("RUS", 61.69, 99.22)
    assert GEO.point_ok("RUS", 55.75, 37.62)
    assert GEO.point_ok("FJI", -17.7, 178.1)


def test_is_china():
    assert is_china("CHN", "")
    assert is_china("TWN", "")
    assert is_china("USA", "美中贸易谈判在北京举行")
    assert not is_china("USA", "美国公布就业数据")


def test_taiwan_merged_into_china_geo():
    assert not GEO.has("TWN")
    assert GEO.point_ok("CHN", 25.033, 121.5654)
    assert GEO.iso_for_text("台北") == "CHN"
    assert GEO.iso_for_text("中国台湾") == "CHN"


def test_chokepoint_names_complete():
    assert len(CHOKEPOINT_NAMES) == 28
    assert len({en for en, _ in CHOKEPOINT_NAMES}) == 28
    names = [zh for _, zh in CHOKEPOINT_NAMES]
    assert len(set(names)) == 28
    assert dict(CHOKEPOINT_NAMES)["Suez Canal"] == "苏伊士运河"
    assert dict(CHOKEPOINT_NAMES)["Kerch Strait"] == "刻赤海峡"
