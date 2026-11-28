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


# 未知时间的素材按「中性偏旧」处理：不给新鲜度加分，也不让它白拿时间差豁免
_UNKNOWN_HOURS = 30.0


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
    return _UNKNOWN_HOURS


# 行情方向词表：同一主题方向相反的旧闻/新闻在跨越转折点时不得合簇
# 英文词按词边界匹配（防止 gains 误中 against），中文词按子串匹配
_DIR_UP_RE = re.compile(
    r"大涨|上涨|飙升|暴涨|反弹|回升|走高|收涨|创新高|升破|逼近纪录"
    r"|\b(rally|rallies|rallied|surge|surges|surged|soar|soars|jump|jumps|jumped|rebound|"
    r"rebounds|rebounded|recover|recovers|recovered|record high|all-time high|climb|climbs|"
    r"climbed|gain|gains|gained|rise|rises|rose|spike|spikes|spiked)\b",
    re.I,
)
_DIR_DOWN_RE = re.compile(
    r"大跌|下跌|暴跌|重挫|抛售|崩盘|创新低|收跌|走低|滑坡|跌破"
    r"|\b(plunge|plunges|plunged|crash|crashes|crashed|slump|slumps|slumped|tumble|tumbles|"
    r"tumbled|selloff|sell-off|rout|drop|drops|dropped|fall|falls|fell|sink|sinks|sank|"
    r"slide|slides|slid|decline|declines|declined|record low|dive|dives|dived|retreat|"
    r"retreats|retreated|sell off)\b",
    re.I,
)


def _direction(item: dict) -> int:
    """素材的多空方向：+1 上行 / -1 下行 / 0 无方向。看多词多于看空词才算有方向。"""
    text = _text(item)
    up = len(_DIR_UP_RE.findall(text))
    down = len(_DIR_DOWN_RE.findall(text))
    if up > down:
        return 1
    if down > up:
        return -1
    return 0


# 方向相反且时间差超过这个小时数 → 认定跨过转折点，硬拆两簇
_DIR_TURN_GAP_H = 12.0
# 方向冲突簇对的相似度达到这个值才认定「同一主题被反转」，较旧簇打 superseded
_REVERSAL_SIM = 0.62


def _bigram_jaccard(a: str, b: str) -> float:
    """字符二元组 Jaccard（用于同题近重复判定）。"""
    def grams(text: str) -> set[str]:
        t = re.sub(r"[\s\W_]+", "", (text or "").lower())
        if len(t) < 2:
            return {t} if t else set()
        return {t[i : i + 2] for i in range(len(t) - 1)}

    ga, gb = grams(a), grams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / len(ga | gb)


_WIRE_PREFIX_RE = re.compile(
    r"^(?:(?:update|wrapup|refile)\s*\d*|analysis|opinion|commentary|explainer|exclusive|"
    r"factbox|breaking|corrected|insight|focus|view|special\s+report)\s*[:\-–—|]\s*",
    re.I,
)
_WIRE_SUFFIX_RE = re.compile(
    r"\s+[-–—|]\s+(?:reuters|ap(?:\s+news)?|associated\s+press|afp|bloomberg|bbc(?:\s+news)?|"
    r"cnbc|cnn|cna|the\s+japan\s+times|japan\s+times|yahoo(?:\s+news|\s+finance)?|msn|"
    r"straits\s+times|france\s*24|pbs(?:\s+newshour)?|guardian|the\s+guardian|financial\s+times|"
    r"wall\s+street\s+journal|new\s+york\s+times|nikkei(?:\s+asia)?|al\s+jazeera|dw)\s*$",
    re.I,
)


def _media_key(name: str) -> str:
    name = re.sub(r"\s*[（(](?:中文|英文|EN|CN)[）)]\s*$", "", str(name or ""), flags=re.I).strip()
    name = re.split(r"\s*[·・]\s*", name, maxsplit=1)[0]  # 同一媒体的不同频道（华尔街见闻·A股快讯 / ·全球快讯）算一家
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", name).lower() or name.lower()


def _wire_title_norm(title: str, source_name: str = "") -> str:
    """规范化报道原标题用于识别通讯社通稿转载；太短的占位/泛化标题返回空串（不参与通稿折叠）。"""
    text = re.sub(r"\s+", " ", str(title or "")).strip()
    if not text:
        return ""
    # 剥离尾部的「- 媒体名」「| 媒体名」与通讯社前缀
    if source_name:
        clean_src = re.sub(r"\s*[（(](?:中文|英文|EN|CN)[）)]\s*$", "", str(source_name), flags=re.I).strip()
        if clean_src:
            text = re.sub(rf"\s+[-–—|]\s+{re.escape(clean_src)}\s*$", "", text, flags=re.I)
    text = _WIRE_SUFFIX_RE.sub("", text).strip()
    for _ in range(2):
        stripped = _WIRE_PREFIX_RE.sub("", text).strip()
        if stripped == text:
            break
        text = stripped
    cjk_chars = "".join(_CJK.findall(text))
    latin_words = re.findall(r"[a-z0-9]{2,}", text.lower())
    compact = re.sub(r"[^\w\u4e00-\u9fff]+", "", text.lower())
    # 仅对有实质信息量的长标题做通稿指纹，避免泛化短标题（如 "Oil rises"）被误折叠
    if len(cjk_chars) >= 12 or (len(latin_words) >= 5 and len(compact) >= 24):
        return compact
    return ""


def count_independent_sources(entries: Sequence[dict]) -> int:
    """计算独立媒体数：不同媒体逐字/近逐字转载同一通讯社通稿只计 1 个独立信源。

    同时兼容原始素材（`source` / `title_en` / `title`）与 story.sources（`name` / `title`）。
    """
    media_articles: dict[str, list[str]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        raw_name = entry.get("source") if entry.get("source") is not None else entry.get("name")
        media = _media_key(raw_name)
        if not media:
            continue
        raw_title = entry.get("title_en") or entry.get("title") or ""
        media_articles.setdefault(media, []).append(_wire_title_norm(raw_title, str(raw_name or "")))
    if len(media_articles) <= 1:
        return len(media_articles)

    # 将实质长标题按逐字相同或二元组 Jaccard >= 0.88 归入同一通稿等价类
    groups: list[str] = []
    group_media: list[set[str]] = []
    media_classes: dict[str, set[int | tuple[str, int]]] = {}
    for media, titles in media_articles.items():
        classes: set[int | tuple[str, int]] = set()
        for idx, norm in enumerate(titles):
            if not norm:
                classes.add((media, idx))
                continue
            matched = None
            for gid, rep in enumerate(groups):
                if norm == rep or _bigram_jaccard(norm, rep) >= 0.88:
                    matched = gid
                    break
            if matched is None:
                matched = len(groups)
                groups.append(norm)
                group_media.append(set())
            group_media[matched].add(media)
            classes.add(matched)
        media_classes[media] = classes

    # 共享通稿组（出现在 >=2 家媒体）的等价类编号集合
    shared = {gid for gid, ms in enumerate(group_media) if len(ms) >= 2}
    # 拥有非共享原创报道的媒体各自算 1 个独立信源；
    # 仅靠共享通稿出现的媒体按「未被已有独立信源覆盖的通稿组数」补计
    original_media = {m for m, cls in media_classes.items() if any(c not in shared for c in cls)}
    uncovered_shared = sum(1 for gid in shared if not (group_media[gid] & original_media))
    return len(original_media) + uncovered_shared


def _title_tokens(title: str) -> set[str]:
    """标题内容词：拉丁词 + 中文二元组（避免「法国/德国」这类单字误判为同题）。"""
    text = re.sub(r"https?://\S+|[^\w\u4e00-\u9fff]+", " ", (title or "").lower())
    latin = {w for w in text.split() if len(w) >= 2 and not _CJK.search(w) and w not in _ENTITY_STOP}
    chars = "".join(_CJK.findall(text))
    bigrams = {"#" + "".join(chars[i : i + 2]) for i in range(max(0, len(chars) - 1))}
    return latin | bigrams


# 常见国家/地区名：标题双方地名互不重叠时不算同一故事（「法国选举」≠「德国选举」）
_PLACE_WORDS = (
    "中国 美国 日本 韩国 朝鲜 俄罗斯 乌克兰 以色列 伊朗 伊拉克 叙利亚 沙特 土耳其 印度 巴基斯坦 "
    "法国 德国 英国 意大利 西班牙 波兰 荷兰 比利时 瑞士 瑞典 挪威 芬兰 希腊 巴西 阿根廷 墨西哥 "
    "加拿大 澳大利亚 新西兰 埃及 南非 尼日利亚 肯尼亚 埃塞俄比亚 越南 泰国 印尼 印度尼西亚 马来西亚 "
    "菲律宾 新加坡 缅甸 柬埔寨 老挝 亚美尼亚 阿塞拜疆 格鲁吉亚 委内瑞拉 哥伦比亚 智利 秘鲁 古巴 海地 "
    "丹麦 奥地利 爱尔兰 葡萄牙 捷克 斯洛伐克 匈牙利 罗马尼亚 保加利亚 塞尔维亚 克罗地亚 卡塔尔 阿联酋 "
    "科威特 约旦 黎巴嫩 也门 阿曼 阿富汗 哈萨克斯坦 乌兹别克斯坦 蒙古 孟加拉 斯里兰卡 尼泊尔 台湾 香港 "
    "china america japan korea russia ukraine israel iran iraq syria turkey india pakistan france germany "
    "britain italy spain poland netherlands belgium switzerland sweden norway finland greece brazil argentina "
    "mexico canada australia egypt nigeria kenya ethiopia vietnam thailand indonesia malaysia philippines "
    "singapore myanmar cambodia armenia azerbaijan georgia venezuela colombia chile peru cuba taiwan "
    "qatar kuwait jordan lebanon yemen oman afghanistan kazakhstan mongolia bangladesh"
).split()


def _title_places(title: str) -> set[str]:
    text = (title or "").lower()
    found = set()
    for p in _PLACE_WORDS:
        if p.isascii():
            if re.search(rf"\b{re.escape(p)}\b", text):
                found.add(p)
        elif p in text:
            found.add(p)
    return found


def _same_story_dup(items: Sequence[dict], idx_a: int, idx_b: int) -> bool:
    """两条素材是否为「同一故事的重复报道」：标题近重复（字符二元组 ≥0.6，
    或较小标题的实体词 ≥60% 被对方覆盖），且地名不互斥。"""
    title_a = items[idx_a].get("title") or ""
    title_b = items[idx_b].get("title") or ""
    if not title_a or not title_b:
        return False
    places_a, places_b = _title_places(title_a), _title_places(title_b)
    if places_a and places_b and not (places_a & places_b):
        return False
    if _bigram_jaccard(title_a, title_b) >= 0.6:
        return True
    ta, tb = _title_tokens(title_a), _title_tokens(title_b)
    if not ta or not tb:
        return False
    small, large = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return len(small & large) / len(small) >= 0.6


def _dir_conflict(dir_a: int, dir_b: int, gap_hours: float) -> bool:
    return bool(dir_a and dir_b and dir_a != dir_b and gap_hours > _DIR_TURN_GAP_H)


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
    if item.get("is_china") is True or item.get("topic") == "ashare":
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
    directions = [_direction(item) for item in items]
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
    group_min_h: list[float] = []
    group_max_h: list[float] = []
    group_entities: list[set[str]] = []
    group_cjk: list[bool] = []
    group_dirs: list[Counter] = []
    group_sources: list[set] = []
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

    def _group_dir(pos: int) -> int:
        counts = group_dirs[pos]
        return 1 if counts.get(1, 0) > counts.get(-1, 0) else (-1 if counts.get(-1, 0) > counts.get(1, 0) else 0)

    exclude_roundups = any(item.get("is_roundup") is not True for item in items)

    for idx in range(len(items)):
        if exclude_roundups and items[idx].get("is_roundup") is True:
            continue
        best, best_score = None, -1.0
        h = hours[idx]
        ents = ent_sets[idx]
        cjk = has_cjk[idx]
        d_item = directions[idx]
        source = items[idx].get("source")

        def adjusted(sim: float, pos: int) -> float:
            # 时间线约束：方向相反且跨转折点（>12h）的报道不合簇
            gap = max(h, group_max_h[pos]) - min(h, group_min_h[pos])
            if _dir_conflict(d_item, _group_dir(pos), gap):
                return -1.0
            delta = abs(h - group_hours[pos])
            if delta > 18:
                # 同媒体或近重复文本的同题续报不受时间衰减（跨日去重合并）
                dup = (source and source in group_sources[pos]) or sim >= 0.88
                if not dup:
                    sim -= min(0.22, (delta - 18) / 48 * 0.22)
            if cjk == group_cjk[pos] and ents and group_entities[pos] and not (ents & group_entities[pos]) and sim < 0.88:
                sim -= 0.08
            if len(groups[pos]) >= 18:
                sim -= 0.06
            return sim

        if np is not None and mat is not None and centroids:
            c_mat = np.asarray(centroids, dtype=np.float32)
            sims = c_mat @ mat[idx]
            for pos in range(len(groups)):
                sim = float(sims[pos])
                if sim < threshold - 0.05:
                    continue
                sim = adjusted(sim, pos)
                if sim > best_score:
                    best, best_score = pos, sim
        else:
            for pos in range(len(groups)):
                sim = adjusted(sim_to_centroid(idx, pos), pos)
                if sim > best_score:
                    best, best_score = pos, sim

        if best is not None and best_score >= threshold:
            groups[best].append(idx)
            n = len(groups[best])
            group_hours[best] = (group_hours[best] * (n - 1) + h) / n
            group_min_h[best] = min(group_min_h[best], h)
            group_max_h[best] = max(group_max_h[best], h)
            group_entities[best] |= ents
            group_dirs[best][d_item] += 1
            if source:
                group_sources[best].add(source)
            update_centroid(best, idx)
        else:
            groups.append([idx])
            group_hours.append(h)
            group_min_h.append(h)
            group_max_h.append(h)
            group_entities.append(set(ents))
            group_cjk.append(cjk)
            group_dirs.append(Counter({d_item: 1}))
            group_sources.append({source} if source else set())
            centroids.append(mat[idx].copy() if (np is not None and mat is not None) else vectors[idx])

    def _pair_conflict(a: int, b: int) -> bool:
        gap = abs(group_hours[a] - group_hours[b])
        return _dir_conflict(_group_dir(a), _group_dir(b), gap)

    def rep_of(pos: int) -> int:
        return max(groups[pos], key=lambda i: (1 if items[i].get("zh") else 0, len(ent_sets[i]), -hours[i]))

    # 簇级近重复合并：同一故事的重复报道（标题近重复/实体高覆盖）跨日也并为一簇
    alive = [True] * len(groups)
    for a in range(len(groups)):
        if not alive[a]:
            continue
        for b in range(a + 1, len(groups)):
            if not alive[b] or _pair_conflict(a, b):
                continue
            if _same_story_dup(items, rep_of(a), rep_of(b)):
                groups[a].extend(groups[b])
                n = len(groups[a])
                group_hours[a] = sum(hours[i] for i in groups[a]) / n
                group_min_h[a] = min(group_min_h[a], group_min_h[b])
                group_max_h[a] = max(group_max_h[a], group_max_h[b])
                group_entities[a] |= group_entities[b]
                group_dirs[a] += group_dirs[b]
                group_sources[a] |= group_sources[b]
                group_cjk[a] = group_cjk[a] and group_cjk[b]
                if np is not None and mat is not None:
                    merged = np.asarray([mat[i] for i in groups[a]], dtype=np.float32).mean(axis=0)
                    centroids[a] = merged / (np.linalg.norm(merged) or 1.0)
                elif is_dense:
                    merged = [sum(vectors[i][k] for i in groups[a]) / n for k in range(len(vectors[0]))]
                    norm = math.sqrt(sum(x * x for x in merged)) or 1.0
                    centroids[a] = [x / norm for x in merged]
                else:
                    merged = {}
                    for i in groups[a]:
                        for k, v in vectors[i].items():
                            merged[k] = merged.get(k, 0.0) + v
                    norm = math.sqrt(sum(v * v for v in merged.values())) or 1.0
                    centroids[a] = {k: v / norm for k, v in merged.items()}
                alive[b] = False

    keep = [i for i, ok in enumerate(alive) if ok]
    groups = [groups[i] for i in keep]
    group_hours = [group_hours[i] for i in keep]
    group_dirs = [group_dirs[i] for i in keep]
    group_entities = [group_entities[i] for i in keep]
    centroids = [centroids[i] for i in keep]
    superseded: set[int] = set()

    def note_reversal(a: int, b: int, sim: float) -> None:
        """同主题方向相反、跨转折点的簇对：保留较新簇，较旧簇标记为「已被反转」。"""
        if sim < _REVERSAL_SIM:
            return
        ents_a, ents_b = group_entities[a], group_entities[b]
        if ents_a and ents_b and not (ents_a & ents_b):
            return   # 实体互不重叠，不是同一主题
        superseded.add(a if group_hours[a] > group_hours[b] else b)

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
                raw_sim = sim   # 反转判定用未经时间衰减的相似度：跨转折点本来就隔着时间
                delta = abs(group_hours[a] - group_hours[b])
                if delta > 18:
                    sim -= min(0.22, (delta - 18) / 48 * 0.22)
                if _pair_conflict(a, b):
                    note_reversal(a, b, raw_sim)
                if 0.58 <= sim < gray_hi:
                    pair = {"a": a, "b": b, "similarity": round(sim, 4)}
                    if _pair_conflict(a, b):
                        pair["direction_conflict"] = True
                    gray_pairs.append(pair)
    else:
        for a in range(len(groups)):
            for b in range(a + 1, len(groups)):
                if is_dense:
                    va, vb = centroids[a], centroids[b]
                    den = math.sqrt(sum(x * x for x in va) * sum(x * x for x in vb)) or 1.0
                    sim = sum(x * y for x, y in zip(va, vb)) / den
                else:
                    sim = _sparse_cosine(centroids[a], centroids[b])
                raw_sim = sim
                delta = abs(group_hours[a] - group_hours[b])
                if delta > 18:
                    sim -= min(0.22, (delta - 18) / 48 * 0.22)
                if _pair_conflict(a, b):
                    note_reversal(a, b, raw_sim)
                if 0.58 <= sim < gray_hi:
                    pair = {"a": a, "b": b, "similarity": round(sim, 4)}
                    if _pair_conflict(a, b):
                        pair["direction_conflict"] = True
                    gray_pairs.append(pair)

    gray_pairs.sort(key=lambda row: (-row["similarity"], -(len(groups[row["a"]]) + len(groups[row["b"]]))))

    result = []
    for pos, ids in enumerate(groups):
        rep = rep_of(pos)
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
            "sources_n": count_independent_sources([items[i] for i in ids]),
            "min_hours_ago": round(min(hours[i] for i in ids), 1),
            "region_hint": _region(items, ids),
            "is_china_hint": any(_is_china_item(items[i]) for i in ids),
            "has_zh": any(items[i].get("zh") for i in ids),
            "tightness": round(sum(sims) / len(sims), 4),
            "superseded": pos in superseded,
        })
    return {"clusters": result, "gray_pairs": gray_pairs[:100], "vectors": vectors}
