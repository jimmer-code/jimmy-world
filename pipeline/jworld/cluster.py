"""本地多语种新闻向量聚类：fastembed ONNX + numpy 质心聚类，离线降级到 TF-IDF。"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from . import config

_CJK = re.compile(r"[\u4e00-\u9fff]")
_WORD = re.compile(r"[\w\u4e00-\u9fff]+", re.UNICODE)
_ENTITY_STOP = {
    "美国", "中国", "全球", "世界", "表示", "进行", "消息", "最新", "报道", "今天", "宣布",
    "the", "and", "for", "with", "that", "from", "this", "have", "will", "says", "said", "after", "over", "into",
}
_EMBEDDER_CACHE: dict[str, object] = {}
EMBED_CACHE_TTL_S = 7 * 86400  # 向量磁盘缓存保留 7 天


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _text(item: dict) -> str:
    value = f"{item.get('title', '')} {str(item.get('summary') or '')[:160]}"
    return value.strip()


def _hours(item: dict) -> float:
    value = item.get("hours_ago")
    if isinstance(value, (int, float)):
        return max(0.0, float(value))
    stamp = item.get("time")
    if stamp:
        try:
            when = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
            return max(0.0, (datetime.now(timezone.utc) - when).total_seconds() / 3600)
        except ValueError:
            pass
    return 0.0


def _features(text: str) -> Counter[str]:
    tokens = [x.lower() for x in _WORD.findall(text) if len(x) > 1]
    chars = _CJK.findall(text)
    grams = ["#" + "".join(chars[i : i + 2]) for i in range(max(0, len(chars) - 1))]
    return Counter(tokens + grams)


def _fallback_vectors(texts: Sequence[str]) -> list[dict[str, float]]:
    rows = [_features(t) for t in texts]
    df = Counter(k for row in rows for k in row)
    out = []
    for row in rows:
        vec = {k: value * (1.0 + math.log((1 + len(rows)) / (1 + df[k]))) for k, value in row.items()}
        norm = math.sqrt(sum(value * value for value in vec.values())) or 1.0
        out.append({k: value / norm for k, value in vec.items()})
    return out


def _sparse_cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(value * b.get(key, 0.0) for key, value in a.items())


def _embed_cache_dir() -> Path | None:
    """JW_EMBED_CACHE 未设时用默认目录；设 ""/0/off 关闭。"""
    raw = os.environ.get("JW_EMBED_CACHE", str(config.PIPELINE_DIR / ".cache" / "embed"))
    if raw.strip().lower() in ("", "0", "off"):
        return None
    return Path(raw)


def _embed_key(text: str) -> str:
    return hashlib.sha256(f"{config.EMBED_MODEL}\0{text}".encode("utf-8")).hexdigest()


def _embed_cache_read(cache_dir: Path, key: str) -> list[float] | None:
    try:
        doc = json.loads((cache_dir / key[:2] / f"{key}.json").read_text())
        if time.time() - float(doc.get("saved_at") or 0) > EMBED_CACHE_TTL_S:
            return None
        vec = doc.get("vec")
        if isinstance(vec, list) and vec:
            return [float(x) for x in vec]
    except Exception:
        pass
    return None


def _embed_cache_write(cache_dir: Path, key: str, vec) -> None:
    try:
        sub = cache_dir / key[:2]
        sub.mkdir(parents=True, exist_ok=True)
        path = sub / f"{key}.json"
        tmp = sub / f"{key}.tmp"
        tmp.write_text(
            json.dumps({"saved_at": time.time(), "vec": [float(x) for x in vec]}, separators=(",", ":"))
        )
        os.replace(tmp, path)
    except Exception:
        pass


def _embed_cache_sweep(cache_dir: Path) -> None:
    try:
        cutoff = time.time() - EMBED_CACHE_TTL_S
        for sub in cache_dir.iterdir():
            if not sub.is_dir():
                continue
            for f in sub.iterdir():
                try:
                    if f.stat().st_mtime < cutoff:
                        f.unlink(missing_ok=True)
                except OSError:
                    pass
    except Exception:
        pass


def _embed(texts: Sequence[str], embedder=None):
    if embedder is not None:
        try:
            return [list(map(float, row)) for row in embedder.embed(texts)]
        except Exception:
            pass
    # 磁盘缓存只在默认 fastembed 路径启用；自定义 embedder（如单测 mock）完全绕过
    cache_dir = _embed_cache_dir() if embedder is None else None
    vectors: list = [None] * len(texts)
    keys: list[str] | None = None
    todo_texts = list(texts)
    todo_keys: list[str] | None = None
    if cache_dir is not None:
        keys = [_embed_key(t) for t in texts]
        pending: dict[str, int] = {}
        for i, key in enumerate(keys):
            vec = _embed_cache_read(cache_dir, key)
            if vec is None:
                pending.setdefault(key, i)
            else:
                vectors[i] = vec
        hits = len(texts) - sum(1 for key in keys if key in pending)
        if hits:
            _log(f"  cluster: embedding 缓存命中 {hits}/{len(texts)}")
        if not pending:
            return vectors
        todo_keys = list(pending.keys())
        todo_texts = [texts[i] for i in pending.values()]
    try:
        from fastembed import TextEmbedding

        model = _EMBEDDER_CACHE.get(config.EMBED_MODEL)
        if model is None:
            model = TextEmbedding(config.EMBED_MODEL)
            _EMBEDDER_CACHE[config.EMBED_MODEL] = model
        prefix = "passage: " if "e5" in config.EMBED_MODEL.lower() else ""
        new_vecs = [list(map(float, row)) for row in model.embed([prefix + t for t in todo_texts])]
        if len(new_vecs) != len(todo_texts):
            raise RuntimeError("embedding 数量不匹配")
    except Exception as exc:
        _log(f"  cluster: fastembed 不可用，降级到 TF-IDF（{type(exc).__name__}）")
        return _fallback_vectors(texts)
    if todo_keys is None:
        return new_vecs
    by_key = dict(zip(todo_keys, new_vecs))
    for i, key in enumerate(keys):
        if vectors[i] is None:
            vectors[i] = by_key[key]
    for key, vec in by_key.items():
        _embed_cache_write(cache_dir, key, vec)
    _embed_cache_sweep(cache_dir)
    return vectors


def _entity_tokens(item: dict) -> set[str]:
    text = f"{item.get('title', '')} {str(item.get('summary') or '')[:160]}"
    words = {w.lower() for w in _WORD.findall(text) if len(w) >= 2}
    return {w for w in words if w not in _ENTITY_STOP}


def _region(items: Sequence[dict], ids: list[int]) -> str:
    counts = Counter(str(items[i].get("region") or "global") for i in ids if str(items[i].get("region") or "global") != "global")
    if counts:
        return counts.most_common(1)[0][0]
    all_counts = Counter(str(items[i].get("region") or "global") for i in ids)
    return all_counts.most_common(1)[0][0] if all_counts else "global"


def _is_china_item(item: dict) -> bool:
    if item.get("topic") == "ashare":
        return True
    txt = _text(item)
    return any(w in txt for w in ("中国", "A股", "沪深", "上证", "创业板", "人民币", "央行", "香港", "台湾", "China", "Chinese", "Beijing"))


def cluster_items(items: Sequence[dict], embedder=None, threshold: float = 0.74) -> dict:
    """时间衰减 + 质心紧密度聚类，返回 clusters 与灰区候选 gray_pairs。"""
    if not items:
        return {"clusters": [], "gray_pairs": [], "vectors": []}

    texts = [_text(item) for item in items]
    vectors = _embed(texts, embedder)
    hours = [_hours(item) for item in items]
    ent_sets = [_entity_tokens(item) for item in items]
    has_cjk = [bool(_CJK.search(t)) for t in texts]
    is_dense = bool(vectors and not isinstance(vectors[0], dict))

    # 优先用 numpy 加速密集向量质心聚类，防 O(N^2) 慢循环和链式黑洞
    np = None
    mat = None
    if is_dense:
        try:
            import numpy as _np

            np = _np
            raw = np.asarray(vectors, dtype=np.float32)
            norms = np.linalg.norm(raw, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            mat = raw / norms
        except Exception:
            np = None

    groups: list[list[int]] = []
    group_hours: list[float] = []
    group_entities: list[set[str]] = []
    group_cjk: list[bool] = []
    # dense 用质心向量，sparse 用字典累加向量
    centroids: list = []

    def sim_to_centroid(idx: int, pos: int) -> float:
        if np is not None and mat is not None:
            return float(np.dot(mat[idx], centroids[pos]))
        if is_dense:
            a, b = vectors[idx], centroids[pos]
            den = math.sqrt(sum(x * x for x in a) * sum(x * x for x in b)) or 1.0
            return sum(x * y for x, y in zip(a, b)) / den
        return _sparse_cosine(vectors[idx], centroids[pos])

    def update_centroid(pos: int, idx: int) -> None:
        n = len(groups[pos])
        if np is not None and mat is not None:
            c = centroids[pos] * (n - 1) + mat[idx]
            norm = float(np.linalg.norm(c)) or 1.0
            centroids[pos] = c / norm
        elif is_dense:
            prev = centroids[pos]
            cur = vectors[idx]
            c = [(p * (n - 1) + x) for p, x in zip(prev, cur)]
            norm = math.sqrt(sum(x * x for x in c)) or 1.0
            centroids[pos] = [x / norm for x in c]
        else:
            merged: dict[str, float] = dict(centroids[pos])
            for k, v in vectors[idx].items():
                merged[k] = merged.get(k, 0.0) + v
            norm = math.sqrt(sum(v * v for v in merged.values())) or 1.0
            centroids[pos] = {k: v / norm for k, v in merged.items()}

    for idx in range(len(items)):
        best, best_score = None, -1.0
        h = hours[idx]
        ents = ent_sets[idx]
        cjk = has_cjk[idx]
        if np is not None and mat is not None and centroids:
            c_mat = np.asarray(centroids, dtype=np.float32)
            sims = c_mat @ mat[idx]
            for pos in range(len(groups)):
                sim = float(sims[pos])
                if sim < threshold - 0.05:
                    continue
                delta = abs(h - group_hours[pos])
                if delta > 18:
                    sim -= min(0.22, (delta - 18) / 48 * 0.22)
                if cjk == group_cjk[pos] and ents and group_entities[pos] and not (ents & group_entities[pos]) and sim < 0.88:
                    sim -= 0.08
                if len(groups[pos]) >= 18:
                    sim -= 0.06
                if sim > best_score:
                    best, best_score = pos, sim
        else:
            for pos in range(len(groups)):
                sim = sim_to_centroid(idx, pos)
                delta = abs(h - group_hours[pos])
                if delta > 18:
                    sim -= min(0.22, (delta - 18) / 48 * 0.22)
                if cjk == group_cjk[pos] and ents and group_entities[pos] and not (ents & group_entities[pos]) and sim < 0.88:
                    sim -= 0.08
                if len(groups[pos]) >= 18:
                    sim -= 0.06
                if sim > best_score:
                    best, best_score = pos, sim

        if best is not None and best_score >= threshold:
            groups[best].append(idx)
            n = len(groups[best])
            group_hours[best] = (group_hours[best] * (n - 1) + h) / n
            group_entities[best] |= ents
            update_centroid(best, idx)
        else:
            groups.append([idx])
            group_hours.append(h)
            group_entities.append(set(ents))
            group_cjk.append(cjk)
            centroids.append(mat[idx].copy() if (np is not None and mat is not None) else vectors[idx])

    # 灰区簇对：只比较质心，用矩阵乘法极速定位 [0.58, max(threshold, 0.84)) 交由 Jev 仲裁
    gray_hi = max(threshold, 0.84)
    gray_pairs: list[dict] = []
    if np is not None and mat is not None and len(centroids) > 1:
        c_mat = np.asarray(centroids, dtype=np.float32)
        pair_mat = c_mat @ c_mat.T
        for a in range(len(groups)):
            for b in range(a + 1, len(groups)):
                sim = float(pair_mat[a, b])
                if sim < 0.58:
                    continue
                delta = abs(group_hours[a] - group_hours[b])
                if delta > 18:
                    sim -= min(0.22, (delta - 18) / 48 * 0.22)
                if 0.58 <= sim < gray_hi:
                    gray_pairs.append({"a": a, "b": b, "similarity": round(sim, 4)})
    else:
        for a in range(len(groups)):
            for b in range(a + 1, len(groups)):
                if is_dense:
                    va, vb = centroids[a], centroids[b]
                    den = math.sqrt(sum(x * x for x in va) * sum(x * x for x in vb)) or 1.0
                    sim = sum(x * y for x, y in zip(va, vb)) / den
                else:
                    sim = _sparse_cosine(centroids[a], centroids[b])
                delta = abs(group_hours[a] - group_hours[b])
                if delta > 18:
                    sim -= min(0.22, (delta - 18) / 48 * 0.22)
                if 0.58 <= sim < gray_hi:
                    gray_pairs.append({"a": a, "b": b, "similarity": round(sim, 4)})

    gray_pairs.sort(key=lambda row: (-row["similarity"], -(len(groups[row["a"]]) + len(groups[row["b"]]))))

    result = []
    for pos, ids in enumerate(groups):
        rep = max(ids, key=lambda i: (1 if items[i].get("zh") else 0, len(ent_sets[i]), -hours[i]))
        if np is not None and mat is not None:
            sims = [float(np.dot(mat[i], centroids[pos])) for i in ids]
            centroid_out = [round(float(x), 5) for x in centroids[pos][:16]]
        elif is_dense:
            sims = [sim_to_centroid(i, pos) for i in ids]
            centroid_out = [round(float(x), 5) for x in centroids[pos][:16]]
        else:
            sims = [_sparse_cosine(vectors[i], centroids[pos]) for i in ids]
            centroid_out = []
        result.append({
            "ids": ids,
            "rep_idx": rep,
            "centroid": centroid_out,
            "n": len(ids),
            "sources_n": len({items[i].get("source") for i in ids if items[i].get("source")}),
            "min_hours_ago": round(min(hours[i] for i in ids), 1),
            "region_hint": _region(items, ids),
            "is_china_hint": any(_is_china_item(items[i]) for i in ids),
            "has_zh": any(items[i].get("zh") for i in ids),
            "tightness": round(sum(sims) / len(sims), 4),
        })
    return {"clusters": result, "gray_pairs": gray_pairs[:100], "vectors": vectors}
