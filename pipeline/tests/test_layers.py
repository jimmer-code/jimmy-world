from __future__ import annotations

import pytest

from jworld import layers


def test_arcgis_error_raises(monkeypatch):
    monkeypatch.setattr(
        layers, "get", lambda *args, **kwargs: b'{"error":{"message":"Token Required"}}'
    )
    with pytest.raises(RuntimeError, match="Token Required"):
        layers.arcgis("Daily_Chokepoints_Data")


def test_chokepoints_empty_reference_raises(monkeypatch):
    monkeypatch.setattr(layers, "arcgis", lambda *args, **kwargs: [])
    with pytest.raises(RuntimeError):
        layers.chokepoints()


def test_fetch_layers_failure_becomes_none(monkeypatch):
    def boom():
        raise RuntimeError("端口没开")

    monkeypatch.setattr(layers, "LAYERS", [("quakes", boom, "list")])
    out = layers.fetch_layers(log=False)
    assert out["quakes"] is None
    assert isinstance(out["derived_facts"], dict)


def test_disasters_gdacs_removed_and_optional_in_schema():
    from jworld import validate
    from jworld.layers import hazards, runner
    from tests.testdata import make_edition

    assert not hasattr(hazards, "disasters")
    assert all(spec.name != "disasters" for spec in runner.LAYERS)
    assert all(name != "GDACS" for name, _ in runner.LAYER_SOURCES)

    doc = make_edition()
    assert "disasters" not in doc["data"]
    assert validate.validate_edition(doc) == []

    doc["stats"]["delta"] = {"new": 3, "updated": 2}
    assert validate.validate_edition(doc) == []
