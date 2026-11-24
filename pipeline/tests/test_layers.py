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
