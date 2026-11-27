"""磁盘缓存：cluster.py 的 embedding 向量缓存 + layers.py 的低频层 TTL 缓存。"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import fastembed
import pytest

from jworld import cluster, layers

UTC = timezone.utc


class FakeTextEmbedding:
    """记录每次 embed 收到的文本批，返回由文本决定的确定性向量。"""

    calls: list[list[str]] = []

    def __init__(self, model: str):
        self.model = model

    @staticmethod
    def vec(text: str) -> list[float]:
        total = sum(ord(c) for c in text)
        return [float(len(text)), float(total % 997), float(total % 89)]

    def embed(self, texts):
        FakeTextEmbedding.calls.append(list(texts))
        return [self.vec(t) for t in texts]


@pytest.fixture
def embed_cache(monkeypatch, tmp_path):
    FakeTextEmbedding.calls = []
    monkeypatch.setattr(cluster, "_EMBEDDER_CACHE", {})
    monkeypatch.setattr(fastembed, "TextEmbedding", FakeTextEmbedding)
    monkeypatch.setenv("JW_EMBED_CACHE", str(tmp_path))
    return tmp_path


def _cache_file(cache_dir: Path, text: str) -> Path:
    key = cluster._embed_key(text)
    return cache_dir / key[:2] / f"{key}.json"


def test_embed_first_miss_writes_cache_then_partial_hit(embed_cache, capsys):
    texts = ["央行宣布降准", "美联储维持利率不变"]
    out1 = cluster._embed(texts)
    assert FakeTextEmbedding.calls == [texts]
    assert out1 == [FakeTextEmbedding.vec(t) for t in texts]
    assert all(_cache_file(embed_cache, t).exists() for t in texts)

    # 第二轮：两个老标题命中缓存，只把新标题送入 embed，顺序与数值完全一致
    out2 = cluster._embed(["央行宣布降准", "日本央行加息", "美联储维持利率不变"])
    assert FakeTextEmbedding.calls == [texts, ["日本央行加息"]]
    assert out2 == [
        FakeTextEmbedding.vec("央行宣布降准"),
        FakeTextEmbedding.vec("日本央行加息"),
        FakeTextEmbedding.vec("美联储维持利率不变"),
    ]
    assert "缓存命中 2/3" in capsys.readouterr().err

    # 全部命中时不再调用 embedder
    out3 = cluster._embed(texts)
    assert FakeTextEmbedding.calls == [texts, ["日本央行加息"]]
    assert out3 == out1


def test_embed_cache_expired_recomputes(embed_cache):
    cluster._embed(["老标题"])
    path = _cache_file(embed_cache, "老标题")
    doc = json.loads(path.read_text())
    doc["saved_at"] = time.time() - (cluster.EMBED_CACHE_TTL_S + 3600)
    path.write_text(json.dumps(doc))
    FakeTextEmbedding.calls.clear()
    out = cluster._embed(["老标题"])
    assert FakeTextEmbedding.calls == [["老标题"]]
    assert out == [FakeTextEmbedding.vec("老标题")]


def test_embed_cache_corrupt_file_recomputes(embed_cache):
    cluster._embed(["坏标题"])
    _cache_file(embed_cache, "坏标题").write_text("{不是 json")
    FakeTextEmbedding.calls.clear()
    out = cluster._embed(["坏标题"])
    assert FakeTextEmbedding.calls == [["坏标题"]]
    assert out == [FakeTextEmbedding.vec("坏标题")]


def test_embed_cache_disabled_by_env(monkeypatch, tmp_path):
    FakeTextEmbedding.calls = []
    monkeypatch.setattr(cluster, "_EMBEDDER_CACHE", {})
    monkeypatch.setattr(fastembed, "TextEmbedding", FakeTextEmbedding)
    monkeypatch.setenv("JW_EMBED_CACHE", "off")
    cluster._embed(["标题A"])
    cluster._embed(["标题A"])
    assert FakeTextEmbedding.calls == [["标题A"], ["标题A"]]


def test_embed_cache_skipped_for_custom_embedder(monkeypatch, tmp_path):
    monkeypatch.setenv("JW_EMBED_CACHE", str(tmp_path))
    seen = []

    class E:
        def embed(self, texts):
            seen.append(list(texts))
            return [[1.0, 2.0] for _ in texts]

    out = cluster._embed(["标题X"], embedder=E())
    assert out == [[1.0, 2.0]]
    assert seen == [["标题X"]]
    assert not list(tmp_path.rglob("*.json"))


# ---------------------------------------------------------------- 数据层 TTL 缓存

def test_yields_and_chokepoints_ttl(monkeypatch, tmp_path, capsys):
    state = {"yields": 0, "chokepoints": 0, "markets": 0}

    def yields_fn():
        state["yields"] += 1
        return {"US": {"date": "2026-11-23", "curve": [["10Y", 10, 4.25]]}}

    def choke_fn():
        state["chokepoints"] += 1
        return [{"name": "Suez Canal", "name_zh": "苏伊士运河", "week": 50.0}]

    def markets_fn():
        state["markets"] += 1
        return {"asof": "x", "indices": []}

    monkeypatch.setattr(layers, "LAYERS", [
        ("yields", yields_fn, "dict"),
        ("chokepoints", choke_fn, "list"),
        ("markets", markets_fn, "dict"),
    ])
    t0 = datetime(2026, 11, 24, 0, 0, tzinfo=UTC)

    out = layers.fetch_layers(now=t0, cache_dir=tmp_path)
    assert state == {"yields": 1, "chokepoints": 1, "markets": 1}
    assert out["yields"]["US"]["curve"][0][2] == 4.25
    assert (tmp_path / "yields.json").exists()
    assert (tmp_path / "chokepoints.json").exists()
    assert not (tmp_path / "markets.json").exists()  # 实时层不写缓存

    # TTL 内命中：yields/chokepoints 不再抓，markets 实时层每轮都抓
    out = layers.fetch_layers(now=t0 + timedelta(hours=3), cache_dir=tmp_path)
    assert state["yields"] == 1 and state["chokepoints"] == 1
    assert state["markets"] == 2
    assert out["yields"]["US"]["curve"][0][2] == 4.25
    assert "yields 命中缓存（距上次 3.0h）" in capsys.readouterr().err

    # yields >4h 重抓，chokepoints 仍在 6h 内命中
    layers.fetch_layers(log=False, now=t0 + timedelta(hours=5), cache_dir=tmp_path)
    assert state["yields"] == 2 and state["chokepoints"] == 1

    # chokepoints >6h 重抓，yields 刚刷新过又命中
    layers.fetch_layers(log=False, now=t0 + timedelta(hours=7), cache_dir=tmp_path)
    assert state["chokepoints"] == 2 and state["yields"] == 2


def test_realtime_layers_bypass_disk_cache(monkeypatch, tmp_path):
    calls = []

    def markets_fn():
        calls.append(1)
        return {"live": len(calls)}

    monkeypatch.setattr(layers, "LAYERS", [("markets", markets_fn, "dict")])
    # 即便有现成的 markets 缓存文件也不许复用
    (tmp_path / "markets.json").write_text(
        json.dumps({"saved_at": datetime.now(UTC).isoformat(), "data": {"fake": True}})
    )
    out = layers.fetch_layers(log=False, now=datetime.now(UTC), cache_dir=tmp_path)
    assert out["markets"] == {"live": 1}
    out = layers.fetch_layers(log=False, now=datetime.now(UTC), cache_dir=tmp_path)
    assert out["markets"] == {"live": 2}


def test_ashare_reuses_only_settled_closed_snapshot(monkeypatch, tmp_path):
    """15:00 收盘初值（panel 成交额未定稿、家数未对账）不锁进缓存；定稿快照才在当日复用。"""
    calls = []
    close = datetime(2026, 11, 24, 7, 0, 38, tzinfo=UTC)  # 北京 15:00:38 收盘初值
    evening = datetime(2026, 11, 24, 10, 0, tzinfo=UTC)   # 北京 18:00，家数仍未对账
    night = datetime(2026, 11, 24, 13, 0, tzinfo=UTC)     # 北京 21:00，panel 对账家数已出
    late = datetime(2026, 11, 24, 15, 0, tzinfo=UTC)      # 北京 23:00
    next_day = datetime(2026, 11, 25, 2, 0, tzinfo=UTC)   # 北京次日 10:00
    stamps = iter([(close, "realtime"), (evening, "realtime"), (night, "panel"), (next_day, "realtime")])

    def ashare_fn():
        when, source = next(stamps)
        calls.append(when)
        return {"asof": when.isoformat().replace("+00:00", "Z"), "trade_date": "2026-11-24", "session": "closed",
                "indices": [{"id": "sse", "price": 3548.0}], "turnover_bn": 16550.0 + len(calls),
                "breadth": {"up": 1, "down": 1, "source": source}}

    monkeypatch.setattr(layers, "LAYERS", [("ashare", ashare_fn, "dict")])
    layers.fetch_layers(log=False, now=close, cache_dir=tmp_path)
    layers.fetch_layers(log=False, now=evening, cache_dir=tmp_path)
    assert len(calls) == 2  # 15:00 初值不复用：18:00 重抓拿定稿成交额
    out = layers.fetch_layers(log=False, now=night, cache_dir=tmp_path)
    assert len(calls) == 3 and out["ashare"]["breadth"]["source"] == "panel"
    out = layers.fetch_layers(log=False, now=late, cache_dir=tmp_path)
    assert len(calls) == 3  # 已定稿：当日后续轮次直接复用
    assert out["ashare"]["turnover_bn"] == 16553.0
    layers.fetch_layers(log=False, now=next_day, cache_dir=tmp_path)
    assert len(calls) == 4  # 跨日重抓


def test_ashare_intraday_and_prev_close_not_reused(monkeypatch, tmp_path):
    calls = []

    def ashare_fn():
        calls.append(1)
        session = "intraday" if len(calls) == 1 else "prev_close"
        return {"trade_date": "2026-11-24", "session": session,
                "indices": [{"id": "sse", "price": 3500.0}]}

    monkeypatch.setattr(layers, "LAYERS", [("ashare", ashare_fn, "dict")])
    morning = datetime(2026, 11, 24, 2, 0, tzinfo=UTC)   # 北京 10:00 盘中
    noon = datetime(2026, 11, 24, 4, 0, tzinfo=UTC)      # 北京 12:00
    layers.fetch_layers(log=False, now=morning, cache_dir=tmp_path)
    layers.fetch_layers(log=False, now=noon, cache_dir=tmp_path)
    assert len(calls) == 2  # 盘中快照不复用，每轮重抓

    # prev_close 快照同样不复用
    layers.fetch_layers(log=False, now=morning, cache_dir=tmp_path)
    assert len(calls) == 3


def test_corrupt_layer_cache_falls_back_to_live(monkeypatch, tmp_path):
    calls = []

    def yields_fn():
        calls.append(1)
        return {"US": {"date": "x", "curve": [["10Y", 10, 4.2]]}}

    monkeypatch.setattr(layers, "LAYERS", [("yields", yields_fn, "dict")])
    (tmp_path / "yields.json").write_text("{损坏的 json")
    out = layers.fetch_layers(log=False, now=datetime.now(UTC), cache_dir=tmp_path)
    assert calls == [1] and out["yields"]["US"]["date"] == "x"


def test_layer_cache_disabled_under_pytest_by_default(monkeypatch):
    calls = []

    def yields_fn():
        calls.append(1)
        return {"US": {"date": "x"}}

    monkeypatch.setattr(layers, "LAYERS", [("yields", yields_fn, "dict")])
    monkeypatch.delenv("JW_LAYER_CACHE", raising=False)
    layers.fetch_layers(log=False, now=datetime.now(UTC))
    layers.fetch_layers(log=False, now=datetime.now(UTC))
    assert len(calls) == 2  # PYTEST_CURRENT_TEST 下默认不开磁盘缓存


def test_layer_cache_env_opt_in_and_off(monkeypatch, tmp_path):
    calls = []

    def yields_fn():
        calls.append(1)
        return {"US": {"date": "x"}}

    monkeypatch.setattr(layers, "LAYERS", [("yields", yields_fn, "dict")])

    # pytest 下设 JW_LAYER_CACHE 即开启
    monkeypatch.setenv("JW_LAYER_CACHE", str(tmp_path))
    layers.fetch_layers(log=False, now=datetime.now(UTC))
    layers.fetch_layers(log=False, now=datetime.now(UTC))
    assert len(calls) == 1

    # 设 "off" 关闭
    monkeypatch.setenv("JW_LAYER_CACHE", "off")
    layers.fetch_layers(log=False, now=datetime.now(UTC))
    layers.fetch_layers(log=False, now=datetime.now(UTC))
    assert len(calls) == 3
