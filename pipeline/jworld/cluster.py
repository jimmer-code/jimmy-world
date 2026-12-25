"""本地多语种新闻向量聚类：fastembed ONNX + numpy 质心聚类，离线降级到 TF-IDF。"""
from __future__ import annotations

import functools
import hashlib
import json
import math
import os
import re
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from . import config
from .kit import bigrams, is_num, jaccard, log

_CJK = re.compile(r"[\u4e00-\u9fff]")
_WORD = re.compile(r"[\w\u4e00-\u9fff]+", re.UNICODE)
_ENTITY_STOP = {
    "美国", "中国", "全球", "世界", "表示", "进行", "消息", "最新", "报道", "今天", "宣布",
    "the", "and", "for", "with", "that", "from", "this", "have", "will", "says", "said", "after", "over", "into",
}
_EMBEDDER_CACHE: dict[str, object] = {}
EMBED_CACHE_TTL_S = 7 * 86400  # 向量磁盘缓存保留 7 天
# 方向相反且时间差超过这个小时数 → 认定跨过转折点，硬拆两簇
_DIR_TURN_GAP_H = 12.0
# 方向冲突簇对的相似度达到这个值才认定「同一主题被反转」，较旧簇打 superseded
_REVERSAL_SIM = 0.62
# 灰区簇对质心余弦下界（过滤掉大量明显无关的 0.58-0.62 簇对，减少 Jev same_event 浪费）
_GRAY_LO = 0.62


def _text(item: dict) -> str:
    return f"{item.get('title', '')} {str(item.get('summary') or '')[:160]}".strip()


# 未知时间的素材按「中性偏旧」处理：不给新鲜度加分，也不让它白拿时间差豁免
_UNKNOWN_HOURS = 30.0


def _hours(item: dict) -> float:
    value = item.get("hours_ago")
    if is_num(value):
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
    return 1 if up > down else (-1 if down > up else 0)


def _bigram_jaccard(a: str, b: str) -> float:
    """字符二元组 Jaccard（用于同题近重复判定）。"""
    return jaccard(a, b)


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
_MEDIA_CHANNEL_RE = re.compile(r"\s*[（(](?:中文|英文|EN|CN)[）)]\s*$", re.I)
_MEDIA_SPLIT_RE = re.compile(r"\s*[·・]\s*")
_LATIN_WORD_RE = re.compile(r"[a-z0-9]{2,}")

# 规范化媒体键 → 母集团键：同一母集团的不同频道/平台只算 1 家独立媒体
MEDIA_GROUP_ALIASES = {
    "央视新闻": "cmg",
    "央视": "cmg",
    "cctv": "cmg",
    "cgtn": "cmg",
    "央广网": "cmg",
    "中央广电总台": "cmg",
    "中央广播电视总台": "cmg",
    "新华社": "xinhua",
    "新华网": "xinhua",
    "新华通讯社": "xinhua",
    "xinhua": "xinhua",
    "人民日报": "peoplesdaily",
    "人民网": "peoplesdaily",
    "环球时报": "peoplesdaily",
    "peoplesdaily": "peoplesdaily",
    "globaltimes": "peoplesdaily",
}
_MEDIA_GROUP_ALIAS_KEYS = sorted(MEDIA_GROUP_ALIASES, key=len, reverse=True)

# 中国官方通讯/广播体系在阵营层面视为一个 bloc；不在表内的商业/国际媒体按自身媒体键独立计
SOURCE_BLOCS = {
    "cmg": "cn_state",
    "xinhua": "cn_state",
    "peoplesdaily": "cn_state",
    "中国新闻网": "cn_state",
    "中新网": "cn_state",
    "chinanews": "cn_state",
}


def _media_group_key(key: str) -> str:
    if key in MEDIA_GROUP_ALIASES:
        return MEDIA_GROUP_ALIASES[key]
    for alias in _MEDIA_GROUP_ALIAS_KEYS:
        if key.startswith(alias):
            return MEDIA_GROUP_ALIASES[alias]
    return key


@functools.lru_cache(maxsize=8192)
def _media_key_cached(name: str) -> str:
    clean = _MEDIA_CHANNEL_RE.sub("", name).strip()
    clean = _MEDIA_SPLIT_RE.split(clean, maxsplit=1)[0]  # 同一媒体的不同频道算一家
    key = re.sub(r"[^\w\u4e00-\u9fff]+", "", clean).lower() or clean.lower()
    return _media_group_key(key)


def _media_key(name) -> str:
    return _media_key_cached(str(name or ""))


@functools.lru_cache(maxsize=4096)
def _wire_title_norm_cached(title: str, source_name: str) -> str:
    """规范化报道原标题用于识别通讯社通稿转载；太短的占位/泛化标题返回空串（不参与通稿折叠）。"""
    text = re.sub(r"\s+", " ", title).strip()
    if not text:
        return ""
    # 剥离尾部的「- 媒体名」「| 媒体名」与通讯社前缀
    clean_src = _MEDIA_CHANNEL_RE.sub("", source_name).strip()
    if clean_src:
        text = re.sub(rf"\s+[-–—|]\s+{re.escape(clean_src)}\s*$", "", text, flags=re.I)
    text = _WIRE_SUFFIX_RE.sub("", text).strip()
    for _ in range(2):
        stripped = _WIRE_PREFIX_RE.sub("", text).strip()
        if stripped == text:
            break
        text = stripped
    lower = text.lower()
    cjk = sum(1 for char in text if "\u4e00" <= char <= "\u9fff")
    compact = re.sub(r"[^\w\u4e00-\u9fff]+", "", lower)
    # 仅对有实质信息量的长标题做通稿指纹，避免泛化短标题（如 "Oil rises"）被误折叠
    return compact if cjk >= 12 or (len(_LATIN_WORD_RE.findall(lower)) >= 5 and len(compact) >= 24) else ""


def _wire_title_norm(title, source_name="") -> str:
    return _wire_title_norm_cached(str(title or ""), str(source_name or ""))


@functools.lru_cache(maxsize=4096)
def _norm_grams(norm: str) -> frozenset[str]:
    return bigrams(norm)


def _entry_media_key(entry: dict) -> tuple[str, str]:
    if not isinstance(entry, dict):
        return "", ""
    raw_name = entry.get("source") if entry.get("source") is not None else entry.get("name")
    return _media_key(raw_name), str(raw_name or "")


def count_independent_sources(entries: Sequence[dict]) -> int:
    """计算独立媒体数：同母集团只计 1 家；不同媒体逐字/近逐字转载同一通讯社通稿只计 1 个独立信源。

    同时兼容原始素材（`source` / `title_en` / `title`）与 story.sources（`name` / `title`）。
    """
    media_articles: dict[str, list[str]] = {}
    for entry in entries:
        media, raw_name = _entry_media_key(entry)
        if not media:
            continue
        media_articles.setdefault(media, []).append(_wire_title_norm(entry.get("title_en") or entry.get("title") or "", raw_name))
    if len(media_articles) <= 1:
        return len(media_articles)
    # 将实质长标题按逐字相同或二元组 Jaccard >= 0.88 归入同一通稿等价类
    groups: list[str] = []
    group_grams: list[frozenset[str]] = []
    group_media: list[set[str]] = []
    media_classes: dict[str, set[int | tuple[str, int]]] = {}
    for media, titles in media_articles.items():
        classes: set[int | tuple[str, int]] = set()
        for idx, norm in enumerate(titles):
            if not norm:
                classes.add((media, idx))
                continue
            grams = _norm_grams(norm)
            matched = None
            for gid, rep in enumerate(groups):
                share = len(grams & group_grams[gid]) if grams else 0
                if norm == rep or (share / len(grams | group_grams[gid]) >= 0.88 if share else False):
                    matched = gid
                    break
            if matched is None:
                matched = len(groups)
                groups.append(norm)
                group_grams.append(grams)
                group_media.append(set())
            group_media[matched].add(media)
            classes.add(matched)
        media_classes[media] = classes
    # 共享通稿组（>=2 家媒体）；仅靠通稿出现的媒体按未被原创媒体覆盖的通稿组数补计
    shared = {gid for gid, media in enumerate(group_media) if len(media) >= 2}
    original_media = {m for m, cls in media_classes.items() if any(c not in shared for c in cls)}
    return len(original_media) + sum(1 for gid in shared if not (group_media[gid] & original_media))


def _source_bloc_keys(entries: Sequence[dict]) -> set[str]:
    keys = set()
    for entry in entries:
        media, _ = _entry_media_key(entry)
        if media:
            keys.add(SOURCE_BLOCS.get(media, f"independent:{media}"))
    return keys


def count_source_blocs(entries: Sequence[dict]) -> int:
    """统计来源阵营数：中国官方通讯/广播体系合并为一个 bloc，其他媒体按自身集团键计。"""
    return len(_source_bloc_keys(entries))


def is_single_state_bloc(entries: Sequence[dict]) -> bool:
    """全部可见来源都只属于中国官方通讯/广播体系时为真；空来源列表为假。"""
    return _source_bloc_keys(entries) == {"cn_state"}


def _title_tokens(title: str) -> frozenset[str]:
    """标题内容词：拉丁词 + 中文二元组（避免「法国/德国」这类单字误判为同题）。"""
    text = re.sub(r"https?://\S+|[^\w\u4e00-\u9fff]+", " ", (title or "").lower())
    latin = {w for w in text.split() if len(w) >= 2 and not _CJK.search(w) and w not in _ENTITY_STOP}
    chars = "".join(_CJK.findall(text))
    return frozenset(latin | {"#" + chars[i : i + 2] for i in range(max(0, len(chars) - 1))})


def _entity_tokens(item: dict) -> frozenset[str]:
    words = {w.lower() for w in _WORD.findall(_text(item)) if len(w) >= 2}
    return frozenset(w for w in words if w not in _ENTITY_STOP)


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
# 单遍扫描：中文地名按子串、英文地名按词边界；重叠前缀（印度 / 印度尼西亚）在下面补回
_PLACE_RE = re.compile("|".join([
    *(re.escape(w) for w in sorted((w for w in _PLACE_WORDS if not w.isascii()), key=len, reverse=True)),
    r"\b(?:" + "|".join(sorted((w for w in _PLACE_WORDS if w.isascii()), key=len, reverse=True)) + r")\b",
]))
_PLACE_PREFIX = {
    short: frozenset(long for long in _PLACE_WORDS if long.startswith(short) and long != short)
    for short in _PLACE_WORDS
}
_PLACE_PREFIX = {k: v for k, v in _PLACE_PREFIX.items() if v and not k.isascii()}


@functools.lru_cache(maxsize=4096)
def _title_places(title: str) -> frozenset[str]:
    text = (title or "").lower()
    found = set(_PLACE_RE.findall(text))
    for short, longs in _PLACE_PREFIX.items():
        if not found.isdisjoint(longs):
            found.add(short)  # 与逐词扫描口径一致：印度尼西亚 同时命中 印度
    return frozenset(found)


@dataclass(frozen=True, slots=True)
class _ItemMeta:
    """单条素材的全部文本指纹：O(G²) 合并循环里不再重复解析。"""

    title: str
    bigrams: frozenset[str]
    tokens: frozenset[str]
    entities: frozenset[str]
    places: frozenset[str]
    wire_norm: str


def _item_meta(item: dict) -> _ItemMeta:
    title = str(item.get("title") or "")
    source = item.get("source") if item.get("source") is not None else item.get("name")
    return _ItemMeta(
        title=title, bigrams=bigrams(title), tokens=_title_tokens(title),
        entities=_entity_tokens(item), places=_title_places(title),
        wire_norm=_wire_title_norm(title, source),
    )


def _same_story(a: _ItemMeta, b: _ItemMeta) -> bool:
    """两条素材是否为「同一故事的重复报道」：标题近重复（字符二元组 ≥0.6，
    或较小标题的实体词 ≥60% 被对方覆盖），且地名不互斥。"""
    if not a.title or not b.title:
        return False
    if a.places and b.places and a.places.isdisjoint(b.places):
        return False
    if a.wire_norm and a.wire_norm == b.wire_norm:
        return True
    if jaccard(a.bigrams, b.bigrams) >= 0.6:
        return True
    small, large = (a.tokens, b.tokens) if len(a.tokens) <= len(b.tokens) else (b.tokens, a.tokens)
    return bool(small) and len(small & large) / len(small) >= 0.6


def _same_story_dup(items: Sequence[dict], idx_a: int, idx_b: int, meta=None) -> bool:
    metas = meta or (_item_meta(items[idx_a]), _item_meta(items[idx_b]))
    return _same_story(metas[0], metas[1])


def _dir_conflict(dir_a: int, dir_b: int, gap_hours: float) -> bool:
    return bool(dir_a and dir_b and dir_a != dir_b and gap_hours > _DIR_TURN_GAP_H)


def _features(text: str) -> Counter[str]:
    tokens = [x.lower() for x in _WORD.findall(text) if len(x) > 1]
    chars = _CJK.findall(text)
    return Counter(tokens + ["#" + "".join(chars[i : i + 2]) for i in range(max(0, len(chars) - 1))])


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
    return None if raw.strip().lower() in ("", "0", "off") else Path(raw)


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
        tmp = sub / f"{key}.tmp"
        tmp.write_text(json.dumps({"saved_at": time.time(), "vec": [float(x) for x in vec]}, separators=(",", ":")))
        os.replace(tmp, sub / f"{key}.json")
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
            log(f"  cluster: embedding 缓存命中 {hits}/{len(texts)}")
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
        log(f"  cluster: fastembed 不可用，降级到 TF-IDF（{type(exc).__name__}）")
        return _fallback_vectors(texts)
    if keys is None:
        return new_vecs
    by_key = dict(zip(todo_keys, new_vecs))
    for i, key in enumerate(keys):
        if vectors[i] is None:
            vectors[i] = by_key[key]
    for key, vec in by_key.items():
        _embed_cache_write(cache_dir, key, vec)
    _embed_cache_sweep(cache_dir)
    return vectors


def _region(items: Sequence[dict], ids: list[int]) -> str:
    counts = Counter(str(items[i].get("region") or "global") for i in ids
                     if str(items[i].get("region") or "global") != "global")
    if counts:
        return counts.most_common(1)[0][0]
    all_counts = Counter(str(items[i].get("region") or "global") for i in ids)
    return all_counts.most_common(1)[0][0] if all_counts else "global"


def _is_china_item(item: dict) -> bool:
    if item.get("is_china") is True or item.get("topic") == "ashare":
        return True
    txt = _text(item)
    return any(w in txt for w in ("中国", "A股", "沪深", "上证", "创业板", "人民币", "央行", "香港", "台湾",
                                  "China", "Chinese", "Beijing"))


class _SparseIndex:
    """稀疏质心倒排索引：只累加有共享键的簇，不再每来一条素材就扫全部质心。"""

    def __init__(self):
        self.by_key: dict[str, dict[int, float]] = {}

    def add(self, pos: int, vec: dict[str, float]) -> None:
        for key, value in vec.items():
            self.by_key.setdefault(key, {})[pos] = value

    def replace(self, pos: int, old: dict[str, float], new: dict[str, float]) -> None:
        for key in old.keys() - new.keys():
            posting = self.by_key.get(key)
            if posting is not None:
                posting.pop(pos, None)
        for key, value in new.items():
            self.by_key.setdefault(key, {})[pos] = value

    def scores(self, vec: dict[str, float]) -> dict[int, float]:
        out: dict[int, float] = {}
        for key, value in vec.items():
            for pos, weight in self.by_key.get(key, {}).items():
                out[pos] = out.get(pos, 0.0) + value * weight
        return out


def _block_keys(meta: _ItemMeta) -> frozenset:
    """同题重复的必要条件：至少共享一个标题二元组、内容词或通稿指纹。"""
    keys = {("g", g) for g in meta.bigrams} | {("t", t) for t in meta.tokens}
    if meta.wire_norm:
        keys.add(("w", meta.wire_norm))
    return frozenset(keys)


_BLOCK_CAP = 64


def _merge_blockers(block_keys: Sequence[frozenset]):
    """倒排块索引：共享任意块键的簇对必在同一 posting。"""
    postings: dict[tuple, list[int]] = {}
    for pos, keys in enumerate(block_keys):
        for key in keys:
            postings.setdefault(key, []).append(pos)
    return postings


def _bound_allows(shared_grams: int, ga: int, gb: int, shared_tokens: int, ta: int, tb: int) -> bool:
    """标题近重复的必要条件（整数精确）：共享二元组够多，或共享内容词覆盖够多。"""
    if shared_grams and 8 * shared_grams >= 3 * (ga + gb):
        return True
    return bool(shared_tokens) and 5 * shared_tokens >= 3 * min(ta, tb)


def cluster_items(items: Sequence[dict], embedder=None, threshold: float = 0.74) -> dict:
    """时间衰减 + 质心紧密度聚类，返回 clusters 与灰区候选 gray_pairs。"""
    if not items:
        return {"clusters": [], "gray_pairs": [], "vectors": []}

    texts = [_text(item) for item in items]
    vectors = _embed(texts, embedder)
    hours = [_hours(item) for item in items]
    directions = [_direction(item) for item in items]
    metas = [_item_meta(item) for item in items]
    ent_sets = [m.entities for m in metas]
    has_cjk = [bool(_CJK.search(t)) for t in texts]
    is_dense = bool(vectors and not isinstance(vectors[0], dict))

    # 优先用 numpy 加速密集向量质心聚类，防 O(N^2) 慢循环和链式黑洞；numpy 缺失时退回 TF-IDF
    np, mat = None, None
    if is_dense:
        try:
            import numpy as _np

            np = _np
            raw = np.asarray(vectors, dtype=np.float32)
            norms = np.linalg.norm(raw, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            mat = raw / norms
        except Exception:
            log("  cluster: numpy 不可用，密集向量退回 TF-IDF")
            vectors, is_dense, np = _fallback_vectors(texts), False, None

    groups: list[list[int]] = []
    group_hours: list[float] = []
    group_min_h: list[float] = []
    group_max_h: list[float] = []
    group_entities: list[set[str]] = []
    group_cjk: list[bool] = []
    group_dirs: list[Counter] = []
    group_sources: list[set] = []
    centroids_sparse: list[dict[str, float]] = []
    sparse_index = _SparseIndex()
    # dense 质心矩阵预分配 + 倍增，避免每来一条素材都 np.asarray 重建
    centroid_mat, n_groups = None, 0
    if np is not None and mat is not None:
        centroid_mat = np.zeros((max(8, len(items) // 4), int(mat.shape[1])), dtype=np.float32)

    def _group_dir(pos: int) -> int:
        counts = group_dirs[pos]
        return 1 if counts.get(1, 0) > counts.get(-1, 0) else (-1 if counts.get(-1, 0) > counts.get(1, 0) else 0)

    def _adjusted(sim: float, pos: int, h: float, ents: frozenset, cjk: bool, d_item: int, source) -> float:
        # 时间线约束：方向相反且跨转折点（>12h）的报道不合簇
        gap = max(h, group_max_h[pos]) - min(h, group_min_h[pos])
        if _dir_conflict(d_item, _group_dir(pos), gap):
            return -1.0
        delta = abs(h - group_hours[pos])
        if delta > 18:
            # 同媒体或近重复文本的同题续报不受时间衰减（跨日去重合并）
            if not ((source and source in group_sources[pos]) or sim >= 0.88):
                sim -= min(0.22, (delta - 18) / 48 * 0.22)
        if cjk == group_cjk[pos] and ents and group_entities[pos] and not (ents & group_entities[pos]) and sim < 0.88:
            sim -= 0.08
        if len(groups[pos]) >= 18:
            sim -= 0.06
        return sim

    exclude_roundups = any(item.get("is_roundup") is not True for item in items)
    cutoff = threshold - 0.05

    for idx in range(len(items)):
        if exclude_roundups and items[idx].get("is_roundup") is True:
            continue
        best, best_score = None, -1.0
        h, ents, cjk, d_item = hours[idx], ent_sets[idx], has_cjk[idx], directions[idx]
        source = items[idx].get("source")

        if centroid_mat is not None:
            sims = centroid_mat[:n_groups] @ mat[idx]
            for pos in np.nonzero(sims >= cutoff)[0].tolist():
                sim = _adjusted(float(sims[pos]), pos, h, ents, cjk, d_item, source)
                if sim > best_score:
                    best, best_score = pos, sim
        else:
            for pos, raw_sim in sorted(sparse_index.scores(vectors[idx]).items()):
                if raw_sim < cutoff:
                    continue
                sim = _adjusted(raw_sim, pos, h, ents, cjk, d_item, source)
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
            if centroid_mat is not None:
                c = centroid_mat[best] * (n - 1) + mat[idx]
                centroid_mat[best] = c / (float(np.linalg.norm(c)) or 1.0)
            else:
                merged = dict(centroids_sparse[best])
                for key, value in vectors[idx].items():
                    merged[key] = merged.get(key, 0.0) + value
                norm = math.sqrt(sum(v * v for v in merged.values())) or 1.0
                new_vec = {k: v / norm for k, v in merged.items()}
                sparse_index.replace(best, centroids_sparse[best], new_vec)
                centroids_sparse[best] = new_vec
        else:
            groups.append([idx])
            group_hours.append(h)
            group_min_h.append(h)
            group_max_h.append(h)
            group_entities.append(set(ents))
            group_cjk.append(cjk)
            group_dirs.append(Counter({d_item: 1}))
            group_sources.append({source} if source else set())
            if centroid_mat is not None:
                if n_groups == centroid_mat.shape[0]:
                    grown = np.zeros((centroid_mat.shape[0] * 2, centroid_mat.shape[1]), dtype=np.float32)
                    grown[:n_groups] = centroid_mat[:n_groups]
                    centroid_mat = grown
                centroid_mat[n_groups] = mat[idx]
                n_groups += 1
            else:
                centroids_sparse.append(vectors[idx])
                sparse_index.add(len(centroids_sparse) - 1, vectors[idx])

    def _pair_conflict(a: int, b: int) -> bool:
        return _dir_conflict(_group_dir(a), _group_dir(b), abs(group_hours[a] - group_hours[b]))

    def _merge_into(a: int, b: int) -> None:
        groups[a].extend(groups[b])
        n = len(groups[a])
        group_hours[a] = sum(hours[i] for i in groups[a]) / n
        group_entities[a] |= group_entities[b]
        group_dirs[a] += group_dirs[b]
        group_sources[a] |= group_sources[b]
        if centroid_mat is not None:
            merged = mat[groups[a]].mean(axis=0)
            centroid_mat[a] = merged / (np.linalg.norm(merged) or 1.0)
        else:
            merged: dict[str, float] = {}
            for i in groups[a]:
                for key, value in vectors[i].items():
                    merged[key] = merged.get(key, 0.0) + value
            norm = math.sqrt(sum(v * v for v in merged.values())) or 1.0
            centroids_sparse[a] = {k: v / norm for k, v in merged.items()}

    def _rep_key(idx: int) -> tuple:
        return (1 if items[idx].get("zh") else 0, len(ent_sets[idx]), -hours[idx])

    # 簇级近重复合并：同一故事的重复报道跨日也并为一簇；倒排块索引只验证可能同题的簇对
    rep_idx = [max(ids, key=_rep_key) for ids in groups]
    rep_key = [_rep_key(idx) for idx in rep_idx]
    group_keys = []
    for ids in groups:
        keys: set = set()
        for i in ids:
            keys |= _block_keys(metas[i])
        group_keys.append(frozenset(keys))
    cap = max(_BLOCK_CAP, len(groups) // 8)
    postings = _merge_blockers(group_keys)
    hot_count = [sum(1 for key in keys if len(postings[key]) > cap) for keys in group_keys]
    hot_members = [pos for pos, count in enumerate(hot_count) if count]
    hot_min_gb = max(1, min((len(metas[rep_idx[b]].bigrams) for b in hot_members), default=1))
    hot_min_tok = max(1, min((len(metas[rep_idx[b]].tokens) for b in hot_members), default=1))

    def _ranked(pos: int):
        """候选簇 + 共享稀有块键计数；高频块键只按上限估计，避免 O(G²) 逐对比较。"""
        grams: dict[int, int] = {}
        tokens: dict[int, int] = {}
        found: set[int] = set()
        for key in group_keys[pos]:
            posting = postings[key]
            if len(posting) > cap:
                continue
            target = tokens if key[0] == "t" else grams
            for other in posting:
                target[other] = target.get(other, 0) + 1
                found.add(other)
        return found, grams, tokens

    alive = [True] * len(groups)
    for a in range(len(groups)):
        if not alive[a]:
            continue
        cursor = a + 1
        found, grams, tokens = _ranked(a)
        rep = metas[rep_idx[a]]
        hot_a = hot_count[a]
        # 只共享高频键的隐藏候选：先看代表标题的上限够不够，够才展开高频簇
        need_g = (3 * (len(rep.bigrams) + hot_min_gb) + 7) // 8
        need_t = (3 * min(len(rep.tokens), hot_min_tok) + 4) // 5
        if hot_a >= min(need_g, need_t):
            found.update(hot_members)
        ordered = sorted(found)
        ptr = 0
        while ptr < len(ordered):
            b = ordered[ptr]
            ptr += 1
            if b < cursor or not alive[b]:
                continue
            cursor = b + 1
            if _pair_conflict(a, b):
                continue
            other = metas[rep_idx[b]]
            if not (rep.wire_norm and rep.wire_norm == other.wire_norm):
                shared = min(hot_a, hot_count[b])
                if not _bound_allows(grams.get(b, 0) + shared, len(rep.bigrams), len(other.bigrams),
                                     tokens.get(b, 0) + shared, len(rep.tokens), len(other.tokens)):
                    continue
            if not _same_story(rep, other):
                continue
            _merge_into(a, b)
            alive[b] = False
            if rep_key[b] > rep_key[a]:  # 代表换成更新的标题
                rep_idx[a], rep_key[a] = rep_idx[b], rep_key[b]
            new_keys = group_keys[b] - group_keys[a]
            if new_keys:
                group_keys[a] = group_keys[a] | group_keys[b]
                for key in new_keys:
                    postings[key].append(a)
            found, grams, tokens = _ranked(a)  # 合并后块键扩张，重新取候选
            rep = metas[rep_idx[a]]
            hot_a = hot_count[a] = sum(1 for key in group_keys[a] if len(postings[key]) > cap)
            if hot_a and a not in hot_members:
                hot_members.append(a)
            need_g = (3 * (len(rep.bigrams) + hot_min_gb) + 7) // 8
            need_t = (3 * min(len(rep.tokens), hot_min_tok) + 4) // 5
            if hot_a >= min(need_g, need_t):
                found.update(hot_members)
            ordered = sorted(found)
            ptr = 0

    keep = [i for i, ok in enumerate(alive) if ok]
    groups = [groups[i] for i in keep]
    group_hours = [group_hours[i] for i in keep]
    group_dirs = [group_dirs[i] for i in keep]
    group_entities = [group_entities[i] for i in keep]
    rep_idx = [rep_idx[i] for i in keep]
    centroids_np = centroid_mat[keep].copy() if centroid_mat is not None else None
    if centroids_np is None:
        centroids_sparse = [centroids_sparse[i] for i in keep]
    superseded: set[int] = set()

    def note_reversal(a: int, b: int, sim: float) -> None:
        """同主题方向相反、跨转折点的簇对：保留较新簇，较旧簇标记为「已被反转」。"""
        if sim < _REVERSAL_SIM:
            return
        ents_a, ents_b = group_entities[a], group_entities[b]
        if ents_a and ents_b and not (ents_a & ents_b):
            return   # 实体互不重叠，不是同一主题
        superseded.add(a if group_hours[a] > group_hours[b] else b)

    def _note_pair(a: int, b: int, raw_sim: float, gray_hi: float, gray_pairs: list) -> None:
        sim = raw_sim
        delta = abs(group_hours[a] - group_hours[b])
        if delta > 18:
            sim -= min(0.22, (delta - 18) / 48 * 0.22)
        conflict = _pair_conflict(a, b)
        if conflict:
            note_reversal(a, b, raw_sim)
        if _GRAY_LO <= sim < gray_hi:
            pair = {"a": a, "b": b, "similarity": round(sim, 4)}
            if conflict:
                pair["direction_conflict"] = True
            gray_pairs.append(pair)

    # 灰区簇对：只比较质心，矩阵乘法定位 [0.62, max(threshold, 0.84)) 交由 Jev 仲裁
    gray_hi = max(threshold, 0.84)
    gray_pairs: list[dict] = []
    if len(groups) > 1:
        if centroids_np is not None:
            pair_mat = centroids_np @ centroids_np.T
            rows, cols = np.nonzero(np.triu(pair_mat, 1) >= _GRAY_LO)
            for a, b in zip(rows.tolist(), cols.tolist()):
                _note_pair(a, b, float(pair_mat[a, b]), gray_hi, gray_pairs)
        elif np is not None:
            # 稀疏质心：只保留共享键做点积（不共享键的簇对相似度必为 0）
            postings2: dict[str, list[int]] = {}
            for pos, vec in enumerate(centroids_sparse):
                for key in vec:
                    postings2.setdefault(key, []).append(pos)
            keys = [key for key, ps in postings2.items() if len(ps) > 1]
            index = {key: i for i, key in enumerate(keys)}
            dense = np.zeros((len(centroids_sparse), len(keys)), dtype=np.float64)
            for pos, vec in enumerate(centroids_sparse):
                for key, value in vec.items():
                    j = index.get(key)
                    if j is not None:
                        dense[pos, j] = value
            pair_mat = dense @ dense.T
            rows, cols = np.nonzero(np.triu(pair_mat, 1) >= _GRAY_LO)
            for a, b in zip(rows.tolist(), cols.tolist()):
                _note_pair(a, b, float(pair_mat[a, b]), gray_hi, gray_pairs)
        else:
            for a in range(len(groups)):
                for b in range(a + 1, len(groups)):
                    raw_sim = _sparse_cosine(centroids_sparse[a], centroids_sparse[b])
                    if raw_sim >= _GRAY_LO:
                        _note_pair(a, b, raw_sim, gray_hi, gray_pairs)

    gray_pairs.sort(key=lambda row: (-row["similarity"], -(len(groups[row["a"]]) + len(groups[row["b"]]))))

    result = []
    for pos, ids in enumerate(groups):
        if centroids_np is not None:
            sims = [float(np.dot(mat[i], centroids_np[pos])) for i in ids]
            centroid_out = [round(float(x), 5) for x in centroids_np[pos][:16]]
        else:
            sims = [_sparse_cosine(vectors[i], centroids_sparse[pos]) for i in ids]
            centroid_out = []
        result.append({
            "ids": ids,
            "rep_idx": rep_idx[pos],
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
