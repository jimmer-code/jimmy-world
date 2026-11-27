"""美国经济基本面数据层（FRED CSV）：解析、确定性换算与失败回退。"""

from __future__ import annotations

from datetime import datetime, timezone

from jworld import layers
from jworld.layers.us_macro import SERIES, build_item, parse_fred_csv, transform
from jworld.validation.schema import validate_edition

NOW = datetime(2026, 11, 27, 10, tzinfo=timezone.utc)


def monthly_csv(sid: str, values: list[float], start_year: int = 2024) -> str:
    rows = [f"observation_date,{sid}"]
    for i, v in enumerate(values):
        y, m = start_year + i // 12, i % 12 + 1
        rows.append(f"{y}-{m:02d}-01,{v}")
    return "\n".join(rows) + "\n"


def spec(key):
    return next(s for s in SERIES if s[0] == key)


def test_parse_fred_csv_skips_missing_and_bad_rows():
    raw = b"\xef\xbb\xbfobservation_date,UNRATE\n2026-08-01,4.1\n2026-09-01,.\nbad\n2026-10-01,4.2\n"
    assert parse_fred_csv(raw) == [("2026-08-01", 4.1), ("2026-10-01", 4.2)]


def test_yoy_mom_diff_and_scaling():
    cpi = parse_fred_csv(monthly_csv("CPIAUCSL", [100 + i for i in range(25)]))
    item = build_item(spec("cpi"), cpi)
    # 2026-01：124 / 112 - 1 = 10.7%；前值 2025-12：123 / 111 - 1 = 10.8%
    assert item["period"] == "2026-01-01"
    assert item["value"] == 10.7 and item["prev"] == 10.8 and item["change"] == -0.1
    assert item["unit"] == "%" and item["url"].endswith("/CPIAUCSL")
    assert len(item["spark"]) == 13  # 只有 13 个月能算同比

    payrolls = build_item(spec("payrolls"), [("2026-09-01", 159128.0), ("2026-10-01", 159293.0), ("2026-11-01", 159300.0)])
    assert payrolls["value"] == 0.7 and payrolls["prev"] == 16.5 and payrolls["unit"] == "万人"  # 千人 → 万人

    claims = build_item(spec("jobless_claims"), [("2026-11-14", 202000.0), ("2026-11-21", 189000.0)])
    assert (claims["value"], claims["prev"], claims["change"]) == (18.9, 20.2, -1.3)

    assert transform([("a", 100.0), ("b", 101.0)], "mom") == [("b", 1.0000000000000009)]
    assert build_item(spec("unemployment"), [("2026-10-01", 4.1)]) is None  # 不足两期不出


def test_us_macro_partial_failure_and_total_failure(monkeypatch):
    def fake_get(url, timeout=60, headers=None):
        if "CPIAUCSL" in url:
            return monthly_csv("CPIAUCSL", [100 + i for i in range(25)]).encode()
        raise TimeoutError("down")

    monkeypatch.setattr(layers, "get", fake_get)
    out = layers.us_macro(now=NOW)
    assert out["source"] == "fred" and [x["id"] for x in out["items"]] == ["cpi"]
    assert out["items"][0]["value"] == 10.7  # 其余 9 项失败照样出单项

    calls = []

    def dead(url, timeout=60, headers=None):
        calls.append(url)
        raise TimeoutError("down")

    monkeypatch.setattr(layers, "get", dead)
    assert layers.us_macro(now=NOW) is None
    assert len(calls) == 3  # 连续 3 项失败且一无所获就停，不挨个等超时


def test_registered_and_schema_accepts_or_rejects():
    assert any(s.name == "us_macro" for s in layers.LAYERS)
    assert "us_macro" in layers.LAYER_CACHE_TTL_S
    base = {"id": "2026-11-27-18", "generated": "2026-11-27T10:00:00Z", "summary": "", "stories": [], "links": [], "threads": []}
    good = validate_edition({**base, "data": {"us_macro": {"items": [{"id": "cpi", "value": 2.9}]}}})
    bad = validate_edition({**base, "data": {"us_macro": {"items": [{"id": "cpi"}]}}})
    assert not any("us_macro" in e for e in good)
    assert any("us_macro" in e for e in bad)
