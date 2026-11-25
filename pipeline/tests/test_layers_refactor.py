"""layers 包拆分后的结构与兼容门面约束。"""

from __future__ import annotations

import ast
from pathlib import Path

from jworld import layers

LAYERS_DIR = Path(__file__).parent.parent / "jworld" / "layers"


def test_layers_package_files_stay_under_450_lines():
    files = sorted(LAYERS_DIR.glob("*.py"))
    assert files
    counts = {path.name: len(path.read_text().splitlines()) for path in files}
    assert max(counts.values()) <= 450
    assert all(count <= 450 for count in counts.values())


def test_facts_and_basis_have_no_network_or_llm_imports():
    for name in ("facts.py", "basis.py"):
        tree = ast.parse((LAYERS_DIR / name).read_text())
        imported = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.append(node.module)
        assert not any(module == "urllib" or module.startswith("urllib.") for module in imported)
        assert not any(module == "jworld.llm" or module.endswith(".llm") for module in imported)


def test_layerspec_unpacks_as_legacy_three_tuple():
    def fetch():
        return {"ok": True}

    spec = layers.LayerSpec("markets", fetch, "dict")
    name, func, kind = spec
    assert (name, func, kind) == ("markets", fetch, "dict")
    assert all(isinstance(item, layers.LayerSpec) for item in layers.LAYERS)


def test_facade_exports_legacy_private_helpers():
    for name in (
        "_bj_basis", "_breadth", "_exchange_session", "_fact_indices", "_fx_cny",
        "_fx_pairs", "_is_relevant_fed_event", "_market_get", "_panel_national_team",
        "CHOKEPOINT_NAMES", "_fact_move_text", "compute_derived_facts", "basis_tag",
        "index_rows_at",
    ):
        assert hasattr(layers, name), name


def test_patch_get_penetrates_panel_json(monkeypatch):
    calls = []

    def fake_get(url, timeout=60, headers=None):
        calls.append((url, timeout))
        return b"{}"

    monkeypatch.setattr(layers, "get", fake_get)
    assert layers._panel_json("panel.json") == {}
    assert calls and calls[0][0].endswith("/panel.json")


def test_patch_market_get_penetrates_sina_market_fields(monkeypatch):
    calls = []

    def fake_market_get(url, headers):
        calls.append((url, headers))
        return b""

    monkeypatch.setattr(layers, "_market_get", fake_market_get)
    assert layers._sina_market_fields() == {}
    assert calls and "hq.sinajs.cn" in calls[0][0]


def test_patch_panel_json_penetrates_panel_previous_turnover(monkeypatch):
    monkeypatch.setattr(
        layers,
        "_panel_json",
        lambda path: {"days": [{"d": "2026-11-23", "mkt": 15527.0}]} if path == "nt/history.json" else None,
    )
    assert layers._panel_prev_mkt({"date": "2026-11-24"}) == 15527.0


def test_patch_layers_accepts_plain_three_tuple_and_calls_fake_without_kwargs(monkeypatch):
    calls = []

    def fake_markets():
        calls.append("markets")
        return {"indices": []}

    monkeypatch.setattr(layers, "LAYERS", [("markets", fake_markets, "dict")])
    out = layers.fetch_layers(log=False)
    assert calls == ["markets"]
    assert out["markets"] == {"indices": []}


def test_post_fetch_hooks_sync_sse_before_derived_facts(monkeypatch):
    assert layers.POST_FETCH_HOOKS == (layers._sync_sse_single_source,)
    ashare = {
        "trade_date": "2026-11-24",
        "session": "prev_close",
        "indices": [{"id": "sse", "price": 3548.37, "change_pct": 0.27}],
    }
    markets = {
        "indices": [{"id": "sse", "price": 3548.10, "change_pct": -0.01,
                     "trade_date": "2026-11-24", "session": "close"}],
        "world": [],
    }
    monkeypatch.setattr(layers, "LAYERS", [("ashare", lambda: ashare, "dict"), ("markets", lambda: markets, "dict")])
    seen = []

    def fake_compute(data):
        seen.append(data["markets"]["indices"][0]["price"])
        return {"checked": True}

    monkeypatch.setattr(layers, "compute_derived_facts", fake_compute)
    out = layers.fetch_layers(log=False)
    assert seen == [3548.37]
    assert out["derived_facts"] == {"checked": True}
