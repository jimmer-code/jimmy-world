"""历史 Bug #25、#28–#80 的 Hypothesis 属性测试：新闻、聚类、评分、写稿、版次、闸门、快轨（#59 静态部署检查归 C2）。

每个测试标注 Bug 编号与修复提交 SHA。断言的是对所有生成输入成立的不变量；若当前实现
与文档不变量冲突，测试标 ``xfail(strict=True)`` 并在 reason 中写明精确反例，绝不削弱属性。

零网络、零 LLM：所有抓取与模型调用都注入假实现。
"""

from __future__ import annotations

import copy
import json
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime
from itertools import count
from pathlib import Path
from zoneinfo import ZoneInfo

from hypothesis import HealthCheck, given, settings, strategies as st

from jworld import (
    calendar_live,
    cluster,
    config,
    data_notes,
    edition,
    jev,
    market_live,
    news,
    news_store,
    syndication,
)
from jworld.geo import Geo
from jworld.stories import _fill_prev_map
from jworld.stories.context import (
    StoryMetaStore,
    _valid_published_time,
    merge_time_values,
    norm_text,
    publication_bounds,
)
from jworld.stories.dedupe import merge_story
from jworld.stories.rank import (
    _is_multi_source,
    _uncapped_importance_of,
    apply_staleness_decay,
    imp_from_importance,
    pick_top,
)
from jworld.stories.synthesize import _d_line, data_summary, fit_headline
from jworld.stories.translate import (
    _CALENDAR_ZH_VERSION,
    _has_cjk,
    translate_calendar,
    translate_hazards,
)
from jworld.stories.write import step_c
from jworld.validation import gate as gate_mod
from jworld.validation import normalizers, rules, schema

FAST = settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)

UTC = timezone.utc
BJ = ZoneInfo("Asia/Shanghai")

aware_dt = st.datetimes(
    min_value=datetime(2024, 1, 1), max_value=datetime(2032, 12, 31)
).map(lambda d: d.replace(tzinfo=UTC))
iso_day = st.dates(min_value=date(2024, 1, 1), max_value=date(2031, 12, 31)).map(str)
iso_stamp = st.datetimes(
    min_value=datetime(2024, 1, 1), max_value=datetime(2032, 12, 31)
).map(lambda d: d.replace(tzinfo=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
finite_float = st.floats(allow_nan=False, allow_infinity=False, width=32)
small_pct = st.floats(min_value=-20.0, max_value=20.0, allow_nan=False).map(lambda x: round(x, 2))
cjk_text = st.text(alphabet="经济金融政策市场数据公司发布报告增长下降冲突协议", min_size=1, max_size=20)
safe_cjk = st.text(alphabet="经济金融政策市场数据公司发布报告增长下降冲突协议", min_size=4, max_size=20)

GEO = Geo()
_RUNS = count()


class FakeLLM:
    """记录调用并按 tag 返回预置 JSON 的假 LLM 客户端。"""

    def __init__(self, responses=None, default=None):
        self.calls = []
        self.responses = responses or {}
        self.default = {} if default is None else default

    def chat_json(self, system, user, tag=""):
        self.calls.append((system, user, tag))
        return self.responses.get(tag, self.default)


def _parse_item(xml_text: str):
    return ET.fromstring(xml_text)


# ---------------------------------------------------------------- #25 灾害翻译
@FAST
@given(st.lists(st.dictionaries(st.text(min_size=0, max_size=4), st.text(max_size=8), max_size=2), max_size=0))
def test_bug25_translate_hazards_empty_inputs_make_no_calls(quakes):
    # Bug #25 (8dc3aad) stories/translate.py:translate_hazards：没有灾害数据时不得调用 LLM
    client = FakeLLM()
    assert translate_hazards(client, quakes, quakes) == ([], [])
    assert client.calls == []


@FAST
@given(safe_cjk, safe_cjk, st.sampled_from(("Red", "Orange", "Green", "Grey")))
def test_bug25_translate_hazards_keeps_existing_chinese(place_zh, name_zh, level):
    # Bug #25 (8dc3aad)：已是中文的地名/灾害名/国家名原样保留；预警等级走固定映射，不依赖模型
    client = FakeLLM(default={})
    quake = {"place": "Somewhere", "place_zh": place_zh}
    disaster = {"name": name_zh, "name_zh": name_zh, "country": name_zh,
                "country_zh": name_zh, "level": level}
    qout, dout = translate_hazards(client, [quake], [disaster])
    assert qout[0]["place_zh"] == place_zh
    assert dout[0]["name_zh"] == name_zh and dout[0]["country_zh"] == name_zh
    expected = {"Red": "红色预警", "Orange": "橙色预警", "Green": "绿色关注"}.get(level, level)
    assert dout[0]["level_zh"] == expected
    assert qout[0] is not quake and dout[0] is not disaster


# ---------------------------------------------------------------- #28 world-feed 时间窗
@FAST
@given(
    st.lists(
        st.tuples(safe_cjk, st.integers(min_value=-200, max_value=200)),
        min_size=1,
        max_size=8,
    )
)
def test_bug28_parse_world_feed_drops_items_older_than_window(rows):
    # Bug #28 (8da2f2c) news.py:parse_world_feed(max_hours)：早于 now-max_hours 的条目直接丢弃
    now = datetime(2026, 11, 29, 12, tzinfo=UTC)
    max_hours = 26
    payload = [
        {"title_zh": title, "published_at": (now + timedelta(hours=offset)).isoformat()}
        for title, offset in rows
    ]
    out = news.parse_world_feed({"items": payload}, now=now, max_hours=max_hours)
    cutoff = now - timedelta(hours=max_hours)
    assert [item["title"] for item in out] == [
        title for title, offset in rows
        if now + timedelta(hours=offset) >= cutoff and title
    ]
    for item in out:
        assert datetime.fromisoformat(item["time"]) >= cutoff


@FAST
@given(st.integers(min_value=1, max_value=200))
def test_bug28_fetch_acity_healthy_but_stale_feed_never_falls_back(overshoot):
    # Bug #28 (8da2f2c) news.py:fetch_acity：world-feed 正常但窗口内无新条目时返回空列表，
    # 不得回退到没有时间戳的 search.json
    max_h = config.NEWS_HOURS + config.WORLD_FEED_GRACE_HOURS
    stale = (datetime.now(UTC) - timedelta(hours=max_h + overshoot)).strftime("%Y-%m-%dT%H:%M:%SZ")
    doc = {"items": [{"title_zh": "一条旧闻", "published_at": stale, "source_name": "S"}]}
    requested = []

    class Response:
        def read(self):
            return json.dumps(doc).encode()

    def fake_urlopen(req, timeout=None):
        requested.append(req.full_url)
        if req.full_url != news.ACITY_FEED_URL:
            raise AssertionError("stale world-feed must not fall back to search.json")
        return Response()

    original = news.urllib.request.urlopen
    news.urllib.request.urlopen = fake_urlopen
    try:
        result = news.fetch_acity(timeout=1)
    finally:
        news.urllib.request.urlopen = original
    assert result == {"items": [], "feed": "world-feed"}
    assert requested == [news.ACITY_FEED_URL]


# ---------------------------------------------------------------- #29 滚动标题库
@FAST
@given(
    st.lists(st.tuples(safe_cjk, st.integers(min_value=1, max_value=20)), min_size=1, max_size=4),
    st.lists(st.tuples(safe_cjk, st.integers(min_value=1, max_value=20)), min_size=1, max_size=4),
)
def test_bug29_merge_store_keeps_window_items_unique_and_bounded(tmp_path, old_rows, new_rows):
    # Bug #29 (98dd6b4) news_store.py:merge_store：
    # 窗口内条目保留、无重复键、输出 ⊆ store ∪ fetched、carried 不重复本轮条目
    now = datetime(2026, 11, 29, 12, tzinfo=UTC)
    cutoff = now - timedelta(hours=config.NEWS_HOURS)
    path = tmp_path / f"store-{next(_RUNS)}.json"

    def make(rows, prefix):
        out, seen = [], set()
        for title, hours_ago in rows:
            key = f"{prefix}{title}"
            if key in seen:   # 调用方（news.dedupe）已去重，这里模拟唯一输入
                continue
            seen.add(key)
            out.append({"title": key, "source": "S", "time": (now - timedelta(hours=hours_ago)).isoformat()})
        return out

    old = make(old_rows, "旧")
    fetched = make(new_rows, "新")
    assert news_store.merge_store(old, now, path) == []
    carried = news_store.merge_store(fetched, now, path)
    stored = json.loads(path.read_text())["items"]

    current_keys = {news_store._key(item) for item in fetched}
    assert all(news_store._key(item) not in current_keys for item in carried)
    keys = [news_store._key(item) for item in stored]
    assert len(keys) == len(set(keys))
    for item in stored:
        assert news_store._when(item) > cutoff
    allowed = {news_store._key(item) for item in old + fetched}
    assert set(keys) <= allowed
    assert current_keys <= set(keys)


# ---------------------------------------------------------------- #30 分页抓取
@FAST
@given(st.integers(min_value=1, max_value=4), st.sampled_from(("ok", "mid_error", "first_error")))
def test_bug30_fetch_feed_pages_bounded_and_increments_page(pages, mode):
    # Bug #30 (98dd6b4/4e888f6) news.py:fetch_feed：pages=n 时最多 n 次请求，
    # 第 k 页用 page=k；中途失败保留此前已抓到的页
    cutoff = datetime(2026, 11, 27, tzinfo=UTC)
    urls = []
    rss = (
        b"<rss><channel><item><title>T</title><link>http://x</link>"
        b"<pubDate>Sat, 28 Nov 2026 00:00:00 GMT</pubDate></item></channel></rss>"
    )

    class Response:
        def read(self):
            return rss

    def fake_urlopen(req, timeout=None):
        url = req.full_url
        urls.append(url)
        if mode == "first_error" and len(urls) == 1:
            raise OSError("boom")
        if mode == "mid_error" and len(urls) == 2:
            raise OSError("boom")
        return Response()

    original = news.urllib.request.urlopen
    news.urllib.request.urlopen = fake_urlopen
    try:
        items, err = news.fetch_feed(
            {"url": "https://h/x?page=1&y=1", "pages": pages, "name": "F", "max_items": 25},
            cutoff,
            1,
        )
    finally:
        news.urllib.request.urlopen = original

    assert len(urls) <= pages
    for index, url in enumerate(urls, start=1):
        assert f"page={index}&" in url
    if mode == "first_error":
        assert items == [] and err == "OSError"
    elif mode == "mid_error":
        assert items and err is None
    else:
        assert len(items) == pages


# ---------------------------------------------------------------- #31 媒体频道与【标题】
@FAST
@given(
    st.text(alphabet="华尔街见闻财联社新浪财经第一财经", min_size=2, max_size=8),
    st.text(alphabet="A股全球快讯要闻", min_size=1, max_size=6),
)
def test_bug31_media_key_collapses_outlet_channels(outlet, channel):
    # Bug #31 (6c0e7c7) cluster.py:_media_key：同一媒体的「·频道」后缀不重复计为独立信源
    assert cluster._media_key(f"{outlet}·{channel}") == cluster._media_key(outlet)


@FAST
@given(safe_cjk)
def test_bug31_parse_feed_extracts_bracket_title(bracket_title):
    # Bug #31 (6c0e7c7) news.py:parse_feed：快讯正文以「【标题】正文」开头时标题取括号内文字
    now = datetime(2026, 11, 29, 12, tzinfo=UTC)
    row = {"content_text": f"【{bracket_title}】后面的正文内容。", "display_time": now.isoformat()}
    raw = json.dumps([row]).encode()
    feed = {"name": "F", "zh": True, "topic": "", "region": "global", "max_items": 25}
    parsed = news.parse_feed(raw, feed, now - timedelta(hours=24))
    assert parsed and parsed[0]["title"] == bracket_title


# ---------------------------------------------------------------- #32 通稿折叠与汇总稿隔离
@FAST
@given(
    st.lists(st.text(alphabet="甲乙丙丁戊己庚辛壬癸", min_size=1, max_size=3), min_size=2, max_size=6),
    st.integers(min_value=0, max_value=3),
)
def test_bug32_identical_long_wire_title_counts_one_source(sources, _unused):
    # Bug #32 (22fc185/ba2af8f) cluster.py:count_independent_sources / _wire_title_norm：
    # n 家媒体逐字转载同一条长通稿只算 1 个独立信源
    title = "美联储宣布将联邦基金利率目标区间下调二十五个基点并暗示后续路径"
    entries = [{"source": f"媒体{index}{name}", "title": title} for index, name in enumerate(sources)]
    assert cluster._wire_title_norm(title) != ""
    assert cluster.count_independent_sources(entries) == 1


@FAST
@given(st.sampled_from(("油价上涨", "市场综述", "Oil rises", "每日快讯")))
def test_bug32_short_generic_titles_are_not_wire_folded(title):
    # Bug #32 (22fc185/ba2af8f)：泛化短标题不做通稿指纹，n 家媒体仍算 n 个独立信源
    assert cluster._wire_title_norm(title) == ""
    entries = [{"source": f"媒体{i}", "title": title} for i in range(3)]
    assert cluster.count_independent_sources(entries) == 3


@FAST
@given(st.lists(cjk_text, min_size=1, max_size=4), st.integers(min_value=0, max_value=3))
def test_bug32_roundup_items_are_isolated_from_clusters(titles, roundup_index):
    # Bug #32 (22fc185/ba2af8f) cluster.py:cluster_items：汇总稿（is_roundup）不参与聚类
    class Embedder:
        def embed(self, texts):
            return [[1.0, float(len(text)), 0.0] for text in texts]

    items = [{"title": title, "summary": "", "source": f"S{i}"} for i, title in enumerate(titles)]
    items.append({"title": "一周回顾：本周全球大事汇总", "summary": "", "is_roundup": True, "source": "R"})
    result = cluster.cluster_items(items, embedder=Embedder())
    clustered = {index for cluster_row in result["clusters"] for index in cluster_row["ids"]}
    assert len(items) - 1 not in clustered


# ---------------------------------------------------------------- #33 反转标注
@FAST
@given(
    st.text(alphabet="甲乙丙丁戊己庚辛", min_size=1, max_size=4),
    st.sampled_from(("大涨", "上涨", "暴涨")),
    st.sampled_from(("大跌", "下跌", "暴跌")),
    st.integers(min_value=13, max_value=60),
)
def test_bug33_reversal_marks_only_the_older_cluster(entity, up_word, down_word, gap_hours):
    # Bug #33 (8da2f2c) cluster.py:note_reversal：同主题方向相反且跨转折点的簇对，
    # 只把较旧的簇标 superseded，较新簇保留
    class Embedder:
        def embed(self, texts):
            return [[1.0, 0.0] for _ in texts]

    items = [
        {"title": f"{entity} 宣布 政策 {up_word}", "summary": "", "source": "A", "hours_ago": 0},
        {"title": f"{entity} 宣布 政策 {down_word}", "summary": "", "source": "B", "hours_ago": gap_hours},
    ]
    result = cluster.cluster_items(items, embedder=Embedder())
    superseded = {row["min_hours_ago"]: row["superseded"] for row in result["clusters"]}
    assert superseded == {0.0: False, float(gap_hours): True}


@FAST
@given(
    st.text(alphabet="甲乙丙丁", min_size=1, max_size=2),
    st.text(alphabet="戊己庚辛", min_size=1, max_size=2),
    st.integers(min_value=13, max_value=60),
)
def test_bug33_disjoint_entities_are_never_marked_superseded(left, right, gap_hours):
    # Bug #33 (8da2f2c)：实体互不重叠的簇对即使方向相反也不算「同主题被反转」
    class Embedder:
        def embed(self, texts):
            return [[1.0, 0.0] for _ in texts]

    items = [
        {"title": f"{left} 大涨", "summary": "", "source": "A", "hours_ago": 0},
        {"title": f"{right} 暴跌", "summary": "", "source": "B", "hours_ago": gap_hours},
    ]
    result = cluster.cluster_items(items, embedder=Embedder())
    assert all(row["superseded"] is False for row in result["clusters"])


# ---------------------------------------------------------------- #34 向量缓存与去重
@FAST
@given(cjk_text)
def test_bug34_duplicate_titles_share_one_embed_key(text):
    # Bug #34 (242a5cf) cluster.py:_embed：相同标题的缓存键相同，只需算一次向量
    assert cluster._embed_key(text) == cluster._embed_key(text)
    assert cluster._embed_key(text) != cluster._embed_key(text + "x")


@FAST
@given(st.lists(cjk_text, min_size=1, max_size=6))
def test_bug34_default_embedder_dedupes_titles_and_warm_equals_cold(tmp_path, monkeypatch, texts):
    # Bug #34 (242a5cf) cluster.py:_embed：默认向量路径先按内容去重再送 embedder，
    # 第二轮全部命中磁盘缓存且向量与冷启动完全一致
    import sys
    import types

    calls = []

    class FakeEmbedding:
        def __init__(self, model):
            self.model = model

        def embed(self, batch):
            calls.append(list(batch))
            return [[float(len(text)), 1.0] for text in batch]

    module = types.ModuleType("fastembed")
    module.TextEmbedding = FakeEmbedding
    monkeypatch.setitem(sys.modules, "fastembed", module)
    monkeypatch.setattr(cluster, "_EMBEDDER_CACHE", {})
    cache_dir = tmp_path / str(next(_RUNS))
    monkeypatch.setattr(cluster, "_embed_cache_dir", lambda: cache_dir)

    prefix = "passage: " if "e5" in config.EMBED_MODEL.lower() else ""
    unique = list(dict.fromkeys(texts))
    vectors = cluster._embed(texts)
    assert calls == [[prefix + text for text in unique]]
    for index, text in enumerate(texts):
        assert vectors[index] == vectors[texts.index(text)]

    warm = cluster._embed(texts)
    assert len(calls) == 1  # 第二轮不再调用 embedder
    assert warm == vectors


@FAST
@given(st.lists(cjk_text, min_size=1, max_size=5))
def test_bug34_custom_embedder_bypasses_disk_cache(tmp_path, texts):
    # Bug #34 (242a5cf)：自定义 embedder（单测 mock）完全绕过磁盘缓存，不写任何文件
    cache_dir = tmp_path / str(next(_RUNS))

    class Embedder:
        def embed(self, batch):
            return [[float(len(t)), 1.0] for t in batch]

    original = cluster._embed_cache_dir
    cluster._embed_cache_dir = lambda: cache_dir
    try:
        vectors = cluster._embed(texts, embedder=Embedder())
    finally:
        cluster._embed_cache_dir = original
    assert len(vectors) == len(texts)
    assert not cache_dir.exists() or list(cache_dir.iterdir()) == []


# ---------------------------------------------------------------- #35 盲评提示词
@FAST
@given(safe_cjk, st.text(alphabet="ABCDEF", min_size=1, max_size=6))
def test_bug35_scoring_prompt_blind_to_source(tmp_path, title, source):
    # Bug #35 (ba2af8f) jev.py：仅来源不同的两条素材，送打分的 state 必须完全相同
    states = []
    for name in (source, source + "2"):
        client = jev.JevClient(api_key="test", cache_dir=str(tmp_path / "jev"))
        client.decide = lambda state, questions, tag="": states.append(state) or {}
        client.score_clusters([{"ids": [0, 1]}], [
            {"title": title, "summary": "摘要", "source": name},
            {"title": title + "二", "summary": "摘要", "source": name},
        ])
    assert states[0] == states[1]
    assert source not in states[0]


# ---------------------------------------------------------------- #36 重要性公式
@FAST
@given(
    st.floats(min_value=1, max_value=5, allow_nan=False),
    st.floats(min_value=1, max_value=5, allow_nan=False),
    st.floats(min_value=1, max_value=5, allow_nan=False),
    st.floats(min_value=1, max_value=5, allow_nan=False),
    st.floats(min_value=0, max_value=1, allow_nan=False),
)
def test_bug36_weighted_importance_bounds_and_monotonicity(impact, materiality, durability, market, china):
    # Bug #36 (c533333) jev.py:weighted_importance / rank.py:imp_from_importance：
    # 0<=分<=100、对 impact/durability/materiality/market 单调不降、imp 映射在 [1,10] 且单调
    dims = {"impact": impact, "materiality": materiality, "durability": durability, "market_impact": market}
    base = jev.weighted_importance(dims, china_relevance=china)
    assert 0.0 <= base <= 100.0
    for key in ("impact", "durability", "materiality", "market_impact"):
        bumped = dict(dims)
        bumped[key] = min(5.0, dims[key] + 0.5)
        assert jev.weighted_importance(bumped, china_relevance=china) >= base
    low, high = sorted((base, max(0.0, base - 25.0)))
    assert 1 <= imp_from_importance(low) <= 10
    assert imp_from_importance(low) <= imp_from_importance(high)


@FAST
@given(st.floats(min_value=0, max_value=100, allow_nan=False),
       st.floats(min_value=0, max_value=100, allow_nan=False))
def test_bug36_imp_mapping_is_in_range_and_monotone(a, b):
    # Bug #36 (c533333) stories/rank.py:imp_from_importance：0-100 -> 1-10 整数，严格单调
    low, high = sorted((a, b))
    assert 1 <= imp_from_importance(low) <= imp_from_importance(high) <= 10


# ---------------------------------------------------------------- #37 多源判定
@FAST
@given(
    st.one_of(st.none(), st.integers(min_value=0, max_value=10)),
    st.one_of(st.none(), st.integers(min_value=0, max_value=10)),
)
def test_bug37_multi_source_requires_two_independent_media(sources_unique, n):
    # Bug #37 (c533333) stories/rank.py:_is_multi_source：
    # 提供 sources_unique>0 时严格等价于 >=2；缺字段才退回 n>=2
    story = {}
    if sources_unique is not None:
        story["sources_unique"] = sources_unique
    if n is not None:
        story["n"] = n
    result = _is_multi_source(story)
    if sources_unique:
        assert result is (sources_unique >= 2)
    else:
        assert result is ((n or 0) >= 2)


# ---------------------------------------------------------------- #38 投资者视角
@FAST
@given(
    st.floats(min_value=1, max_value=5, allow_nan=False),
    st.floats(min_value=2.6, max_value=5, allow_nan=False),
    st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
)
def test_bug38_investor_lens_china_bonus_requires_market_or_major_event(impact, materiality, china):
    # Bug #38 (b2e8045) + PR-4: 投资者视角给有市场传导或高实质重大涉华事件加成，低影响国内小事仍不加
    dims = {"impact": impact, "materiality": materiality, "durability": 3.0, "market_impact": 1.0}
    with_china = jev.weighted_importance(dims, china_relevance=china, lens="investor")
    without = jev.weighted_importance(dims, china_relevance=0.0, lens="investor")
    major_china_event = china >= 0.70 and materiality >= 3.2 and impact >= 3.6
    if major_china_event:
        assert with_china >= without
        if without < 100.0:
            assert with_china > without
    else:
        assert with_china == without
    transmitted = {**dims, "market_impact": 3.0}
    assert jev.weighted_importance(transmitted, china_relevance=0.95, lens="investor") >= \
        jev.weighted_importance(transmitted, china_relevance=0.0, lens="investor")


# ---------------------------------------------------------------- #39–#40 top 选择
def _story(sid, importance, *, sources_unique=2, thread=None, iso3="USA", n=None):
    return {
        "id": sid,
        "scores": {"importance": importance},
        "sources_unique": sources_unique,
        "n": n if n is not None else sources_unique,
        "iso3": iso3,
        "thread": thread,
    }


@FAST
@given(st.lists(st.floats(min_value=1, max_value=99, allow_nan=False), min_size=5, max_size=7))
def test_bug39_pick_top_prefers_multi_source_when_enough_exist(importances):
    # Bug #39 (14fa5e2) stories/rank.py:pick_top：多源非反转事件够 n 件时只选它们
    store = StoryMetaStore()
    multi = [_story(i, importance) for i, importance in enumerate(importances)]
    single = [_story(100 + i, 99.0, sources_unique=1) for i in range(3)]
    top = pick_top(multi + single, n=5, store=store)
    multi_ids = {story["id"] for story in multi}
    assert len(top) == 5
    assert set(top) <= multi_ids


@FAST
@given(
    st.floats(min_value=20, max_value=80, allow_nan=False),
    st.floats(min_value=5, max_value=15, allow_nan=False),
)
def test_bug40_thread_member_with_big_gap_leads_and_thread_gets_one_slot(lead_imp, gap):
    # Bug #40 (7f9673e) stories/rank.py:pick_top：
    # 主线内重要度领先 >= THREAD_LEAD_IMP_GAP 的事件取代代表；同一主线最多 1 席
    store = StoryMetaStore()
    lead = _story(0, lead_imp, thread="t1")
    member = _story(1, lead_imp + max(gap, config.THREAD_LEAD_IMP_GAP), thread="t1")
    others = [_story(2, 90.0), _story(3, 80.0)]
    top = pick_top([lead, member, *others], n=5, store=store)
    assert 1 in top and 0 not in top
    assert sum(1 for sid in top if sid in (0, 1)) == 1


@FAST
@given(st.lists(st.floats(min_value=1, max_value=99, allow_nan=False), min_size=2, max_size=6))
def test_bug40_same_thread_occupies_at_most_one_top_slot(importances):
    # Bug #40 (7f9673e)：同一 thread 再重要也只占 1 个 top 席位
    store = StoryMetaStore()
    stories = [_story(i, imp, thread="same") for i, imp in enumerate(importances)]
    top = pick_top(stories, n=5, store=store)
    assert len(top) <= 1


# ---------------------------------------------------------------- #41 衰减幂等
@FAST
@given(
    st.floats(min_value=1, max_value=100, allow_nan=False),
    st.sampled_from(("new", "developing", "ongoing")),
    st.integers(min_value=1, max_value=72),
)
def test_bug41_staleness_decay_is_idempotent_and_bounded(importance, status, age_hours):
    # Bug #41 (8da2f2c) stories/rank.py:apply_staleness_decay：重复调用不重复打折，factor ∈ (0,1]
    generated = datetime(2026, 11, 29, 12, tzinfo=UTC)
    store = StoryMetaStore()
    story = {
        "id": 0,
        "status": status,
        "first_seen": (generated - timedelta(hours=age_hours)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "published_at": (generated - timedelta(hours=age_hours + 1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sources_unique": 3,
        "n": 4,
        "scores": {"importance": importance},
    }
    apply_staleness_decay([story], generated.strftime("%Y-%m-%dT%H:%M:%SZ"), store=store)
    first = dict(story["scores"])
    factor = store.get(story).decay_applied
    apply_staleness_decay([story], generated.strftime("%Y-%m-%dT%H:%M:%SZ"), store=store)
    second = dict(story["scores"])
    assert first == second
    assert 0.0 < factor <= 1.0
    assert 0.0 <= story["scores"]["importance"] <= importance


# ---------------------------------------------------------------- #42 状态标注
@FAST
@given(iso_stamp, iso_stamp, st.booleans())
def test_bug42_story_status_follows_publication_time(prev_generated, published_at, mapped):
    # Bug #42 (044edf8) edition.py:apply_story_status：
    # 未映射 -> new；映射且发布时间晚于上一版 -> developing；否则 ongoing
    prev = {
        "generated": prev_generated,
        "stories": [{"id": 7, "title": "旧标题", "brief": "旧简介", "n": 2}],
    }
    story = {"id": 0, "title": "新标题", "brief": "新简介", "published_at": published_at, "n": 3}
    edition.apply_story_status([story], prev, {0: 7} if mapped else {})
    if not mapped:
        assert story["status"] == "new"
    else:
        published = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
        generated = datetime.fromisoformat(prev_generated.replace("Z", "+00:00"))
        assert story["status"] == ("developing" if published > generated else "ongoing")


@FAST
@given(st.text(alphabet="甲乙丙丁", min_size=1, max_size=6),
       st.text(alphabet="戊己庚辛", min_size=1, max_size=6),
       st.integers(min_value=1, max_value=5))
def test_bug42_missing_time_falls_back_to_similarity(title, old_title, n):
    # Bug #42 (044edf8)：映射事件缺发布时间时按标题+简介相似度与篇数增长判断
    generated = "2026-11-29T12:00:00Z"
    story = {"id": 0, "title": title, "brief": "简介", "published_at": None, "n": n}
    same = {"id": 7, "title": title, "brief": "简介", "n": 1}
    edition.apply_story_status([story], {"generated": generated, "stories": [same]}, {0: 7})
    assert story["status"] == ("developing" if n >= 3 else "ongoing")

    other = {"id": 7, "title": old_title, "brief": "异文", "n": 1}
    fresh = {"id": 0, "title": title, "brief": "简介", "published_at": None, "n": n}
    edition.apply_story_status([fresh], {"generated": generated, "stories": [other]}, {0: 7})
    assert fresh["status"] == "developing"


# ---------------------------------------------------------------- #43 国内保底席
@FAST
@given(st.floats(min_value=75, max_value=100, allow_nan=False),
       st.lists(st.floats(min_value=1, max_value=99, allow_nan=False), min_size=5, max_size=6))
def test_bug43_pick_top_reserves_a_slot_for_a_strong_china_story(china_imp, others):
    # Bug #43 (98dd6b4) stories/rank.py:pick_top：
    # 存在重要度 >= DOMESTIC_SLOT_MIN 的 CHN 事件时，前五必有一件 CHN
    store = StoryMetaStore()
    stories = [_story(i, imp) for i, imp in enumerate(others)]
    stories.append(_story(99, china_imp, iso3="CHN"))
    top = pick_top(stories, n=5, store=store, perspective="china")
    assert 99 in top


# ---------------------------------------------------------------- #44–#46 合并
def _merge_pair(store, a_imp, b_imp, **kwargs):
    a = {
        "id": 1, "title": "标题甲", "brief": kwargs.get("a_brief", "甲简介"),
        "scores": {"importance": a_imp}, "sources_unique": 1, "n": 1,
        "sources": [{"name": "alpha", "title": "原文甲", "url": "http://a/1", "zh": True, "published_at": None}],
        "tier": kwargs.get("a_tier", "brief"),
        "market_reaction": kwargs.get("a_market", ""), "watch_next": kwargs.get("a_watch", ""),
        "why": kwargs.get("a_why", ""),
    }
    b = {
        "id": 2, "title": "标题乙", "brief": kwargs.get("b_brief", "乙简介"),
        "scores": {"importance": b_imp}, "sources_unique": 2, "n": 2,
        "sources": [{"name": "beta", "title": "原文乙", "url": "http://b/2", "zh": False, "published_at": None}],
        "tier": kwargs.get("b_tier", "brief"),
        "market_reaction": kwargs.get("b_market", ""), "watch_next": kwargs.get("b_watch", ""),
        "why": kwargs.get("b_why", ""),
    }
    store.set(a, uncapped_importance=a_imp)
    store.set(b, uncapped_importance=b_imp)
    return a, b


@FAST
@given(st.floats(min_value=10, max_value=100, allow_nan=False),
       st.floats(min_value=10, max_value=100, allow_nan=False))
def test_bug44_merge_keeps_kept_brief_when_both_present(a_imp, b_imp):
    # Bug #44 (206efba) stories/dedupe.py:merge_story：保留方 title/brief 不被被并方覆盖
    store = StoryMetaStore()
    a, b = _merge_pair(store, a_imp, b_imp, a_brief="甲有简介", b_brief="乙有简介")
    merged = merge_story(a, b, store)
    keep = a if a_imp >= b_imp else b
    assert merged["title"] == keep["title"]
    assert merged["brief"] == keep["brief"]


@FAST
@given(
    st.sampled_from(("", "深度解读")), st.sampled_from(("", "后续观察")),
    st.sampled_from(("", "原因说明")), st.booleans(), st.booleans(),
    st.booleans(), st.booleans(),
)
def test_bug45_merge_preserves_deep_fields_superseded_and_tier(
    a_market, b_market, a_why, a_sup, b_sup, a_deep, b_deep
):
    # Bug #45 (8da2f2c) stories/dedupe.py:merge_story：
    # 深度字段任一方有就保留；superseded 仅当双方都被反转；deep tier 优先
    store = StoryMetaStore()
    a, b = _merge_pair(
        store, 60.0, 40.0,
        a_market=a_market, b_market=b_market, a_why=a_why,
        a_tier="deep" if a_deep else "brief", b_tier="deep" if b_deep else "brief",
    )
    store.set(a, superseded=a_sup)
    store.set(b, superseded=b_sup)
    merged = merge_story(a, b, store)
    assert bool(norm_text(merged["market_reaction"])) == bool(
        norm_text(a_market) or norm_text(b_market)
    )
    assert bool(norm_text(merged["why"])) == bool(
        norm_text(a_why) or norm_text(b.get("why") or "")
    )
    assert store.get(merged).superseded is (a_sup and b_sup)
    if a_deep or b_deep:
        assert merged["tier"] == "deep"


@FAST
@given(st.floats(min_value=57, max_value=100, allow_nan=False),
       st.floats(min_value=1, max_value=56, allow_nan=False),
       st.floats(min_value=1, max_value=50, allow_nan=False))
def test_bug46_merge_to_multi_source_lifts_single_source_cap(uncapped, capped, gap):
    # Bug #46 (612c082) stories/dedupe.py:merge_story + rank.py:_uncapped_importance_of：
    # 合并后成为多源即解除单源封顶，且保留未封顶重要度更高的一方
    store = StoryMetaStore()
    a, b = _merge_pair(store, uncapped, max(1.0, uncapped - 1.0 - gap))
    a["scores"]["importance"] = min(capped, uncapped)  # 单源封顶后的展示分
    merged = merge_story(a, b, store)
    assert merged["sources_unique"] >= 2
    assert merged["scores"]["importance"] == round(uncapped, 1)
    assert merged["title"] == a["title"]
    assert _uncapped_importance_of(merged, store) == uncapped


# ---------------------------------------------------------------- #47–#49 标题与摘要
@FAST
@given(
    st.lists(st.text(alphabet="经济金融政策市场公司数据增长冲突协议", min_size=3, max_size=12), min_size=6, max_size=12),
    st.sampled_from(("；", "。", "！", "？", "，", "、", " ")),
)
def test_bug47_fit_headline_stays_within_cap_and_cuts_at_separator(parts, separator):
    # Bug #47 (5e263ef) stories/synthesize.py:fit_headline：
    # 长度 <= high、是规范化文本的子串、不在标点收尾、在 [low, high) 内最后一个分隔符处断开
    text = separator.join(parts)
    if len(text) <= 80:
        assert fit_headline(text) == norm_text(text)
        return
    out = fit_headline(text, low=40, high=80)
    assert len(out) <= 80
    assert out in norm_text(text)
    assert not out.endswith(("，", "、", "；", " ", "。", "！", "？"))


@FAST
@given(st.integers(min_value=0, max_value=40), safe_cjk)
def test_bug48_d_line_has_story_id_without_duplicate_rank_prefix(story_id, title):
    # Bug #48 (26915a5) stories/synthesize.py:_d_line：行首只有事件编号，不再另写「#排名」
    story = {
        "id": story_id, "title": title, "brief": "简介", "place": "北京",
        "sources_unique": 2, "n": 3,
        "published_at": "2026-11-28T00:00:00Z",
        "scores": {"importance": 60.0}, "tier": "brief", "sources": [],
    }
    line = _d_line(story, 3, prev=None, generated="2026-11-29T00:00:00Z")
    assert line.startswith(f"{story_id}. ")
    assert "#3" not in line
    assert f"#{story_id + 1}" not in line
    assert title in line


@FAST
@given(st.floats(min_value=0.1, max_value=10, allow_nan=False))
def test_bug49_data_summary_fx_keeps_only_pairs_cny_asof(rate):
    # Bug #49 (8da2f2c) stories/synthesize.py:data_summary：
    # 汇率摘要只给 asof/pairs/cny，不透出 usd 倒数与 ECB 一周涨跌
    fx = {
        "asof": "2026-11-29T12:00:00Z",
        "usd": [{"code": "GBP", "rate": rate}],
        "change": {"GBP": -1.0},
        "pairs": [{"pair": "EUR/USD", "rate": 1.1, "change_pct": 0.1}],
        "cny": [{"code": "USD", "rate": 7.1, "change_pct": 0.0}],
    }
    summary = data_summary({"fx": fx})
    assert set(summary["fx"]) == {"asof", "pairs", "cny"}
    assert summary["fx"]["pairs"] == fx["pairs"]
    assert summary["fx"]["cny"] == fx["cny"]


# ---------------------------------------------------------------- #50 深度卡生命周期
class CardClient:
    use_cache = True
    model = "fake-model"
    concurrency = 1

    def __init__(self, card):
        self.card = card
        self.calls = 0

    def chat_json(self, system, user, tag=""):
        self.calls += 1
        if tag.startswith("C") and not tag.startswith("C-fill"):
            return {"cards": [dict(self.card, id=0)]}
        return {"cards": []}


def _step_c_inputs():
    items = [{"source": "甲媒体", "title": "某件大事", "url": "http://a/1", "zh": True,
              "time": "2026-11-28T00:00:00Z"}]
    cands = [{"e": "某件大事", "ids": [0], "imp": 7, "cluster": {"min_hours_ago": 1.0}}]
    groups = [{"cands": [0], "imp": 7}]
    return items, cands, groups


@FAST
@given(st.sampled_from(("", "   ", "\n")))
def test_bug50_empty_deep_cards_are_never_cached_or_served(tmp_path, monkeypatch, blank):
    # Bug #50 (8da2f2c) stories/write.py:_read_card/_write_card + synthesize.py:fill_deep_fields：
    # 深度字段为空的卡绝不当成有效深度卡落盘/复用，下一轮必须重新生成
    card_dir = tmp_path / str(next(_RUNS))
    monkeypatch.setattr(config, "CARD_CACHE_DIR", str(card_dir))
    card = {
        "title": "某件大事", "brief": "简介", "why": "原因", "cat": "economy", "imp": 7,
        "place": "北京", "country": "中国", "iso3": "CHN", "lat": 39.9, "lng": 116.4,
        "market_reaction": blank, "watch_next": blank,
    }
    client = CardClient(card)
    items, cands, groups = _step_c_inputs()
    for _ in range(2):
        stories = step_c(client, GEO, cands, items, groups, deep_ids={0})
        assert len(stories) == 1
    assert not card_dir.exists() or not list(card_dir.glob("*.json"))
    assert client.calls >= 4  # 两轮各一次卡片 + 一次深度补写


# ---------------------------------------------------------------- #51 日程汉化
@FAST
@given(
    safe_cjk, st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=3, max_size=12),
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=3, max_size=12),
)
def test_bug51_translate_calendar_translates_english_and_preserves_chinese(zh_title, suffix, topic_suffix):
    # Bug #51 (865832a) stories/translate.py:translate_calendar：
    # speaker/topic/title 的英文都翻；已是中文的原样保留；提示词带版本号（缓存键随版本变化）
    en_title = f"title {suffix}"
    en_topic = f"topic {topic_suffix}"
    client = FakeLLM()
    client.default = {"translations": {en_title: "中文标题", en_topic: "中文议题"}}
    calendar = {
        "economic": [
            {"title": zh_title},
            {"title": en_title, "title_en": en_title},
        ],
        "fed_speakers": [{"speaker": "Jerome Powell", "topic": en_topic, "title": en_title}],
    }
    out = translate_calendar(client, calendar)
    assert out["economic"][0]["title"] == zh_title
    assert out["economic"][1]["title"] == "中文标题"
    assert out["economic"][1]["title_en"] == en_title
    speaker = out["fed_speakers"][0]
    assert speaker["topic"] == "中文议题" and speaker["title"] == "中文标题"
    assert speaker["topic_en"] == en_topic and speaker["title_en"] == en_title
    system, user, _tag = client.calls[0]
    assert f"v{_CALENDAR_ZH_VERSION}" in system
    assert en_title in json.loads(user)


@FAST
@given(st.sampled_from(("", "  ")), st.text(alphabet="abc ", min_size=1, max_size=8))
def test_bug51_translate_calendar_ignores_non_dict_and_blank_values(blank, value):
    # Bug #51 (865832a)：非 dict 日历原样返回；空字段不发起翻译
    client = FakeLLM()
    assert translate_calendar(client, None) is None
    out = translate_calendar(client, {"economic": [{"title": blank}], "fed_speakers": []})
    assert out["economic"][0]["title"] == blank
    assert client.calls == []
    assert _has_cjk("中文") is True and _has_cjk(value) is False


# ---------------------------------------------------------------- #52 发布时间规范化
@FAST
@given(st.integers(min_value=-120, max_value=120))
def test_bug52_future_publication_time_is_rejected(offset_minutes):
    # Bug #52 (044edf8) stories/context.py:_valid_published_time：
    # 晚于 generated + 10 分钟的时间视为脏数据（None）
    generated = datetime(2026, 11, 29, 12, tzinfo=UTC)
    value = (generated + timedelta(minutes=offset_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    when = _valid_published_time(value, generated.strftime("%Y-%m-%dT%H:%M:%SZ"))
    if offset_minutes > 10:
        assert when is None
    else:
        assert when is not None and when.tzinfo == UTC


@FAST
@given(st.lists(iso_stamp, min_size=1, max_size=8))
def test_bug52_publication_bounds_are_ordered_and_utc(stamps):
    # Bug #52 (044edf8)：first_published_at <= published_at，且都归一化为 UTC「...Z」
    items = [{"time": stamp} for stamp in stamps]
    first, last = publication_bounds(range(len(items)), items, generated=None)
    assert first is not None and last is not None
    first_dt = datetime.fromisoformat(first.replace("Z", "+00:00"))
    last_dt = datetime.fromisoformat(last.replace("Z", "+00:00"))
    assert first_dt.tzinfo == UTC and last_dt.tzinfo == UTC
    assert first_dt <= last_dt
    assert first.endswith("Z") and last.endswith("Z")


@FAST
@given(st.one_of(st.none(), iso_stamp), st.one_of(st.none(), iso_stamp))
def test_bug52_merge_time_values_picks_earliest_or_latest_in_utc(a, b):
    # Bug #52 (044edf8)：合并去重时取最早 / 最新值，统一 UTC 格式
    oldest = merge_time_values((a, b), newest=False)
    newest = merge_time_values((a, b), newest=True)
    if a is None and b is None:
        assert oldest is None and newest is None
    else:
        assert oldest is not None and newest is not None
        assert oldest.endswith("Z") and newest.endswith("Z")
        assert datetime.fromisoformat(oldest.replace("Z", "+00:00")) <= \
            datetime.fromisoformat(newest.replace("Z", "+00:00"))


# ---------------------------------------------------------------- #53 prev 映射补配
@FAST
@given(st.lists(st.integers(min_value=0, max_value=6), min_size=1, max_size=5),
       st.booleans(), st.booleans())
def test_bug53_fill_prev_map_is_injective_and_evidence_based(indices, use_url, use_title):
    # Bug #53 (6231888) stories/__init__.py:_fill_prev_map：
    # 共享原文链接或标题二元组 Jaccard>=0.8 才补配；上一版事件 1-to-1，绝不重复
    size = len(indices)
    stories = [
        {"id": i, "title": f"第{i}号新闻事件标题", "sources": [{"url": f"http://n/{i}"}]}
        for i in range(size)
    ]
    olds = [
        {"id": 10 + i, "title": f"第{i}号新闻事件标题", "sources": [{"url": f"http://o/{i}"}]}
        for i in range(size)
    ]
    for i in range(size):
        if use_url:
            stories[i]["sources"][0]["url"] = f"http://same/{i}"
            olds[i]["sources"][0]["url"] = f"http://same/{i}"
        if not use_title:
            olds[i]["title"] = f"完全不同的事件描述{i}甲乙丙丁"
    prev_map: dict[int, int] = {}
    _fill_prev_map(stories, {"stories": olds}, prev_map)
    assert len(set(prev_map.values())) == len(prev_map)
    for sid, old_id in prev_map.items():
        story = next(s for s in stories if s["id"] == sid)
        old = next(o for o in olds if o["id"] == old_id)
        urls = {src.get("url") for src in story["sources"]}
        old_urls = {src.get("url") for src in old["sources"]}
        assert urls & old_urls or edition.bigram_jaccard(old["title"], story["title"]) >= 0.8
    if use_url:
        assert len(prev_map) == size


# ---------------------------------------------------------------- #54 卡片缓存键
@FAST
@given(safe_cjk, st.text(alphabet="abcdefgh", min_size=1, max_size=5))
def test_bug54_card_key_is_deterministic_and_prompt_sensitive(tmp_path, monkeypatch, title, prompt_tag):
    # Bug #54 (ba2af8f) stories/write.py:_card_key：同输入同键；提示词变化必须换键
    card_dir = tmp_path / str(next(_RUNS))
    monkeypatch.setattr(config, "CARD_CACHE_DIR", str(card_dir))
    card = {
        "title": title, "brief": "简介", "why": "原因", "cat": "economy", "imp": 7,
        "place": "北京", "country": "中国", "iso3": "CHN", "lat": 39.9, "lng": 116.4,
        "market_reaction": "", "watch_next": "",
    }
    client = CardClient(card)
    items, cands, groups = _step_c_inputs()
    items[0]["url"] = f"http://a/{prompt_tag}"
    step_c(client, GEO, cands, items, groups, deep_ids=set())
    after_first = len(list(card_dir.glob("*.json")))
    calls_after_first = client.calls
    step_c(client, GEO, cands, items, groups, deep_ids=set())
    assert len(list(card_dir.glob("*.json"))) == after_first == 1
    assert client.calls == calls_after_first  # 同输入命中缓存，没有再调模型

    from jworld.stories import write as write_mod

    original_prompt = write_mod.SYS_C
    monkeypatch.setattr(write_mod, "SYS_C", original_prompt + "（改版提示词）")
    step_c(client, GEO, cands, items, groups, deep_ids=set())
    assert len(list(card_dir.glob("*.json"))) == 2
    assert client.calls > calls_after_first


# ---------------------------------------------------------------- #55–#57 版次延续
@FAST
@given(iso_stamp, iso_stamp, st.booleans(), st.integers(min_value=0, max_value=20))
def test_bug55_first_seen_reuses_previous_or_sets_generated(generated, prev_first, mapped, prev_id):
    # Bug #55 (51fe421) edition.py:apply_first_seen：对上上一版沿用 first_seen，否则用本版生成时间
    prev = {
        "id": "2026-11-29-09",
        "generated": generated,
        "stories": [{"id": prev_id, "first_seen": prev_first}],
    }
    story = {"id": 0}
    edition.apply_first_seen([story], prev, {0: prev_id} if mapped else {}, generated)
    if mapped:
        # Bug #55 + A14b：沿用上一版 first_seen，若时钟倒流晚于本版 generated 则钳制到 generated
        assert story["first_seen"] == min(prev_first, generated)
    else:
        assert story["first_seen"] == generated
    assert story["event_key"]


@FAST
@given(aware_dt, st.integers(min_value=0, max_value=23), st.integers(min_value=0, max_value=23))
def test_bug56_edition_slot_and_kind_follow_beijing_clock(now, slot_hour, kind_hour):
    # Bug #56 (0d9d459) config.py:edition_id/edition_kind：
    # 档位取 EDITION_SLOTS 里 <= 当前北京小时的最大值；-HH 后缀 <12 为 am
    local = now.astimezone(config.BEIJING)
    edition_id = config.edition_id(now)
    suffix = edition_id.rsplit("-", 1)[-1]
    assert int(suffix) in config.EDITION_SLOTS
    assert int(suffix) == max(s for s in config.EDITION_SLOTS if s <= local.hour)
    assert edition_id.startswith(local.date().isoformat())
    assert config.edition_kind(f"2026-11-29-{kind_hour:02d}") == ("am" if kind_hour < 12 else "pm")
    assert config.edition_kind("2026-11-29-am") == "am"
    assert config.edition_kind("2026-11-29-pm") == "pm"


@FAST
@given(
    st.lists(
        st.tuples(iso_day, st.sampled_from(("am", "pm", "00", "06", "09", "12", "15", "18", "21"))),
        min_size=2,
        max_size=8,
    )
)
def test_bug56_edition_sort_key_is_chronological(ids):
    # Bug #56 (0d9d459) edition.py:_edition_sort_key：新旧版次（-HH / -am / -pm）混排仍按时间排序
    slots = {"am": 7, "pm": 17}
    edition_ids = [f"{day}-{suffix}" for day, suffix in ids]
    expected = [
        f"{day}-{suffix}"
        for day, suffix in sorted(
            ids, key=lambda pair: (pair[0], slots[pair[1]] if pair[1] in slots else int(pair[1]))
        )
    ]
    assert sorted(edition_ids, key=edition._edition_sort_key) == expected


@FAST
@given(
    st.integers(min_value=0, max_value=5),
    st.sampled_from(("跌", "涨")),
    st.sampled_from(("跌", "涨")),
)
def test_bug57_history_note_drops_self_contradictory_streak(pad, first_dir, second_dir):
    # Bug #57 (bdaba58) edition.py:annotate_history_note：
    # 同一 note 同时说「终结 X 连跌/涨」又「重演同方向连跌/涨」时整条丢弃
    note = f"终结三连{first_dir}{'走稳' * pad}；随后重演三连{second_dir}。"
    doc = {"data": {"derived_facts": {"index_facts": []}}}
    result = edition.annotate_history_note(note, doc)
    if first_dir == second_dir:
        assert result == ""
    assert edition.annotate_history_note("终结三连跌后，收盘企稳。", doc) != ""


# ---------------------------------------------------------------- #58 冲突分句
@FAST
@given(st.integers(min_value=1, max_value=999), st.integers(min_value=1, max_value=999))
def test_bug58_conflicting_quantity_clauses_dropped_clock_times_kept(found, cited):
    # Bug #58 (1974e5d) edition.py:apply_thread_history + normalizers.py:drop_conflicting_clauses：
    # 同一量纲+名词给出不同数字的分句删除；HH:MM 钟点不算数量
    note = f"金属业{found}万名工人；其他内容。"
    current = f"金属业{cited}万名工人。"
    out = normalizers.drop_conflicting_clauses(note, current)
    if found == cited:
        assert out == note
    else:
        assert out == "其他内容。"

    clock_note = "12:30 开会。"
    assert normalizers.drop_conflicting_clauses(clock_note, "12:45 开会。") == clock_note


@FAST
@given(
    st.lists(
        st.tuples(
            st.sampled_from(("2026-11-27-21", "2026-11-28-06", "2026-11-28-12", "2026-11-29-06", "2026-11-29-09")),
            safe_cjk,
        ),
        min_size=1,
        max_size=5,
    ),
    st.sampled_from(("2026-11-29-12", "2026-11-29-15")),
)
def test_bug60_thread_history_unique_excludes_current_and_bounded(history_rows, current_edition):
    # Bug #60 (45061b7) edition.py:apply_thread_history：
    # 往期回顾 edition 唯一、不含本期、长度 <= HISTORY_MAX、顺序保持新的在前
    seen, rows = set(), []
    for ed_id, note in history_rows:  # 去重输入，模拟流水线自己产出的唯一历史
        if ed_id not in seen and ed_id != "2026-11-29-09":
            seen.add(ed_id)
            rows.append({"edition": ed_id, "note": note})
    prev = {
        "id": "2026-11-29-09",
        "generated": "2026-11-29T01:00:00Z",
        "threads": [{"id": "t1", "note": "上一版进展", "history": rows}],
    }
    threads = [{"id": "t1", "note": "本版有新的进展", "history": []}]
    edition.apply_thread_history(
        threads, prev, current_edition, "2026-11-29T08:00:00Z",
        load_edition=lambda _id: {"data": {"derived_facts": {"index_facts": []}}},
    )
    history = threads[0]["history"]
    editions_in_history = [row["edition"] for row in history]
    assert len(editions_in_history) == len(set(editions_in_history))
    assert current_edition not in editions_in_history
    assert len(history) <= config.HISTORY_MAX
    source = (["2026-11-29-09"] if prev["threads"][0]["note"] else []) + [
        row["edition"] for row in rows
    ]
    assert editions_in_history == [e for e in source if e in set(editions_in_history)]


# ---------------------------------------------------------------- #61 RSS 分发
@FAST
@given(st.integers(min_value=1, max_value=5))
def test_bug61_build_rss_unique_guids_pubdate_and_feed_cap(edition_count):
    # Bug #61 (0317048/1974e5d) syndication.py:build_rss：
    # event_key 在 feed 内唯一、pubDate 取 first_seen、整个 feed <= 60 条
    docs = []
    for e in range(edition_count):
        stories = []
        for s in range(15):
            story_id = e * 100 + s
            stories.append({
                "id": story_id,
                "title": f"事件{story_id}",
                "brief": "简介",
                "cat": "economy",
                "tier": "deep",
                "event_key": f"event-{story_id}",
                "first_seen": f"2026-11-28T{(s + e) % 24:02d}:00:00Z",
            })
        docs.append({
            "id": f"2026-11-29-{e:02d}",
            "generated": f"2026-11-29T{e:02d}:00:00Z",
            "headline": "总述",
            "top": [e * 100],
            "stories": stories,
        })
    xml = syndication.build_rss(docs[0], recent=docs[1:])
    root = _parse_item(xml)
    items = root.findall("./channel/item")
    guids = [item.findtext("guid") for item in items]
    assert len(guids) <= syndication.MAX_FEED_ITEMS
    assert len(guids) == len(set(guids))
    by_guid = {}
    for doc in docs:
        for story in doc["stories"]:
            by_guid[story["event_key"]] = story
    for item in items:
        story = by_guid[item.findtext("guid")]
        expected = format_datetime(
            datetime.fromisoformat(story["first_seen"].replace("Z", "+00:00")).astimezone(UTC),
            usegmt=True,
        )
        assert item.findtext("pubDate") == expected


@FAST
@given(st.lists(st.integers(min_value=0, max_value=48), min_size=2, max_size=5))
def test_bug61_recent_editions_only_last_24h_and_newest_first(tmp_path, offsets):
    # Bug #61 (0317048)：往期版次只收 24 小时内、排除本期、新的在前
    current = {"id": "2026-11-29-21", "generated": "2026-11-29T13:00:00Z"}
    now = datetime(2026, 11, 29, 13, tzinfo=UTC)
    out_dir = tmp_path / str(next(_RUNS))
    directory = out_dir / edition.EDITIONS
    directory.mkdir(parents=True)
    for index, hours in enumerate(offsets):
        doc = {
            "id": f"e{index}",
            "generated": (now - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "stories": [{"event_key": f"k{index}"}],
        }
        (directory / f"e{index}.json").write_text(json.dumps(doc), encoding="utf-8")
    (directory / f"{current['id']}.json").write_text(json.dumps(
        {"id": current["id"], "generated": current["generated"], "stories": [{"event_key": "cur"}]}
    ), encoding="utf-8")

    out = edition.recent_editions(out_dir, current)
    stamps = [datetime.fromisoformat(doc["generated"].replace("Z", "+00:00")) for doc in out]
    assert all(0 < (now - stamp).total_seconds() <= 24 * 3600 for stamp in stamps)
    assert all(doc["id"] != current["id"] for doc in out)
    assert stamps == sorted(stamps, reverse=True)


# ---------------------------------------------------------------- #62 报道钟点
@FAST
@given(
    st.integers(min_value=1, max_value=12),
    st.integers(min_value=1, max_value=28),
    st.integers(min_value=0, max_value=23),
    st.integers(min_value=0, max_value=59),
)
def test_bug62_strip_report_clock_removes_stamp_keeps_date(month, day, hour, minute):
    # Bug #62 (7781219) validation/normalizers.py:strip_report_clock：
    # 去掉 MM-DD HH:MM 与分句前导 HH:MM，日期保留为 M月D日，且幂等
    stamp = f"{month:02d}-{day:02d} {hour:02d}:{minute:02d}"
    text = f"报道 {stamp} 发布。"
    out, count = normalizers.strip_report_clock(text)
    assert count == 1
    assert f"{month}月{day}日" in out
    assert f"{hour:02d}:{minute:02d}" not in out
    assert normalizers.strip_report_clock(out) == (out, 0)

    lead = f"背景；{hour:02d}:{minute:02d} 行情突变。"
    lead_out, lead_count = normalizers.strip_report_clock(lead)
    assert lead_count == 1
    assert f"{hour:02d}:{minute:02d}" not in lead_out
    assert normalizers.strip_report_clock(lead_out) == (lead_out, 0)


# ---------------------------------------------------------------- #63 成交额对齐
@FAST
@given(
    st.floats(min_value=1000, max_value=30000, allow_nan=False),
    st.floats(min_value=-3000, max_value=3000, allow_nan=False),
    st.sampled_from(("up", "down")),
    st.floats(min_value=100, max_value=5000, allow_nan=False),
)
def test_bug63_turnover_figures_sync_to_volume_fact(turnover_bn, delta_bn, state, cited):
    # Bug #63 (0f14935) validation/normalizers.py:sync_turnover_figures：
    # 「两市成交」与放量/缩量按当日量能事实改写；前一交易日的表述不动
    vol = {"state": state, "turnover_bn": turnover_bn, "delta_bn": delta_bn}
    text = f"两市成交{cited / 10000:.2f}万亿元。"
    out, count = normalizers.sync_turnover_figures(text, vol)
    expected_total = f"{turnover_bn / 10000:.2f}"
    if text.split("成交")[1].startswith(expected_total):
        assert out == text
    else:
        assert expected_total in out and count >= 1
    assert "None" not in out

    prev_day = f"上一交易日两市成交{cited / 10000:.2f}万亿元。"
    assert normalizers.sync_turnover_figures(prev_day, vol) == (prev_day, 0)
    assert normalizers.sync_turnover_figures(text, {"state": "unknown"}) == (text, 0)

    verb = "放量" if state == "up" else "缩量"
    delta_text = f"两市成交{turnover_bn / 10000:.2f}万亿元，较上一交易日{verb}{cited:.0f}亿。"
    delta_out, delta_count = normalizers.sync_turnover_figures(delta_text, vol)
    assert "None" not in delta_out
    if abs(cited - abs(delta_bn)) >= 1:
        assert f"{verb}{abs(delta_bn):.0f}亿" in delta_out and delta_count >= 1
    else:
        assert delta_out == delta_text


# ---------------------------------------------------------------- #64 涨跌家数对齐
@FAST
@given(
    st.integers(min_value=1000, max_value=6000),
    st.integers(min_value=1000, max_value=6000),
    st.booleans(),
)
def test_bug64_breadth_figures_sync_only_for_market_scale(up, down, use_up):
    # Bug #64 (1974e5d) validation/normalizers.py:sync_breadth_figures：
    # N>=1000 的涨跌家数对齐数据层；<1000（板块量级）与前一交易日表述不动
    breadth = {"up": up, "down": down}
    verb = "上涨" if use_up else "下跌"
    real = up if use_up else down
    cited = real + 700
    text = f"{cited}只个股{verb}。"
    out, count = normalizers.sync_breadth_figures(text, breadth)
    assert f"{int(real)}只个股{verb}" in out and count == 1
    assert "None" not in out

    small = f"800只个股{verb}。"
    assert normalizers.sync_breadth_figures(small, breadth) == (small, 0)
    yesterday = f"昨日{cited}只个股{verb}。"
    assert normalizers.sync_breadth_figures(yesterday, breadth) == (yesterday, 0)


# ---------------------------------------------------------------- #65 股指口径标注
@FAST
@given(st.floats(min_value=-9, max_value=9, allow_nan=False))
def test_bug65_annotate_index_basis_inserts_only_on_matching_pct_and_is_idempotent(cp):
    # Bug #65 (ca2618f) validation/normalizers.py:annotate_index_basis：
    # 幅度与本版事实一致且没写时间才补口径；重复调用不再插入
    fact = [{"id": "dax", "name": "德国DAX", "change_pct": cp, "basis": "北京时间11月25日01:06收盘"}]
    word = "涨" if cp >= 0 else "跌"
    text = f"德国DAX{word}{abs(cp):.2f}%"
    out, count = normalizers.annotate_index_basis(text, fact)
    assert "北京时间11月25日01:06收盘" in out and count == 1
    assert normalizers.annotate_index_basis(out, fact) == (out, 0)
    opposite = "跌" if cp >= 0 else "涨"
    mismatch = f"德国DAX{opposite}{abs(cp) + 5:.2f}%"
    assert normalizers.annotate_index_basis(mismatch, fact) == (mismatch, 0)
    dated = f"北京时间11月24日收盘，德国DAX{word}{abs(cp):.2f}%"
    assert normalizers.annotate_index_basis(dated, fact) == (dated, 0)


# ---------------------------------------------------------------- #66–#67 标题形状与闸门字数
TIME_ONLY = st.sampled_from(
    ("北京时间11月24日05:00收盘", "11月24日", "昨日", "今日收盘", "上周五", "据报道", "北京时间11月24日")
)
EVENT_CLAUSE = st.sampled_from(
    ("德国DAX上涨1.2%", "美联储宣布降息", "原油价格回落", "某公司发布财报", "地震造成损失", "两国签署协议")
)


@FAST
@given(st.lists(st.one_of(TIME_ONLY, EVENT_CLAUSE), min_size=1, max_size=4))
def test_bug66_fallback_and_repair_never_return_time_only_title(clauses):
    # Bug #66 (bdaba58) validation/normalizers.py:_fallback_title / _title_needs_repair / _repair_title_text：
    # 标题兜底绝不把时间口径当标题；修完的标题必然通过形状检查
    brief = "。".join(clauses)
    fallback = normalizers._fallback_title(brief)
    assert fallback
    assert not normalizers._title_needs_repair(fallback)
    repaired = normalizers._repair_title_text(clauses[0], brief)
    assert repaired and not normalizers._title_needs_repair(repaired)


def test_bug67_title_field_cap_is_24():
    # Bug #67 (48d713c) validation/gate.py:_FIELD_MAX：标题硬上限 24 字
    assert gate_mod._FIELD_MAX["title"] == 24


@FAST
@given(st.integers(min_value=25, max_value=120))
def test_bug67_gate_rejects_rewrite_longer_than_cap(rewrite_len):
    # Bug #67 (48d713c)：闸门改写的标题超过 24 字不算修好，必须回退到形状兜底
    doc = {"stories": [{"id": 0, "title": "重磅：某地冲突升级", "brief": "某地发生冲突。", "tier": "brief"}],
           "stats": {}}
    client = FakeLLM(default={"text": "超" * rewrite_len})
    gate_mod.apply_fact_gate(doc, client=client)
    title = doc["stories"][0]["title"]
    assert len(title) <= 24
    assert not normalizers._title_needs_repair(title)


# ---------------------------------------------------------------- #68–#71 规则
@FAST
@given(st.sampled_from(("上周", "昨日", "此前", "去年", "上个月", "前日")))
def test_bug68_past_markers_exempt_team_violation(past):
    # Bug #68 (98c32c5) validation/rules.py:_check_sentence：明确指向过去的句子不按「当日进场」判违规
    facts = {"team": "off"}
    past_text = f"{past}国家队进场护盘。"
    assert not any(check == "team" for check, _ in rules.find_violations(past_text, facts))
    present = "国家队今日进场护盘。"
    assert any(check == "team" for check, _ in rules.find_violations(present, facts))


@FAST
@given(
    st.sampled_from(tuple(config.CATS) + ("rumor", "")),
    st.integers(min_value=0, max_value=10),
    st.sampled_from(("核武器试射", "地震死亡人数上升", "市场崩盘", "普通政策发布", "核电站例行检修")),
)
def test_bug69_urgent_requires_category_and_importance(cat, imp, text):
    # Bug #69 (8da2f2c) validation/normalizers.py:urgent_eligible：urgent 必须有高危类别 + imp>=8
    story = {"cat": cat, "imp": imp, "title": text, "brief": ""}
    eligible = normalizers.urgent_eligible(story)
    if eligible:
        assert cat in ("conflict", "disaster", "economy")
        assert imp >= 8


@FAST
@given(st.sampled_from(("核心PCE上涨3%", "核实相关消息", "审核通过", "核心区房价上涨2%")))
def test_bug69_bare_he_is_never_urgent(phrase):
    # Bug #69 (8da2f2c)：单独的「核」（核心/核实/审核）绝不触发 urgent
    story = {"cat": "conflict", "imp": 9, "title": phrase, "brief": ""}
    assert normalizers.urgent_eligible(story) is False


@FAST
@given(st.sampled_from(("CPI同比上涨8%", "GDP增长7%", "PMI回落至45", "核心PCE涨6%")))
def test_bug69_macro_extreme_move_is_not_urgent(phrase):
    # Bug #69 (8da2f2c)：CPI/GDP 等宏观同比不属于「单日剧烈涨跌」，不触发经济类 urgent
    story = {"cat": "economy", "imp": 9, "title": phrase, "brief": ""}
    assert normalizers.urgent_eligible(story) is False


@FAST
@given(st.floats(min_value=0.3, max_value=5, allow_nan=False), st.booleans())
def test_bug70_oil_direction_check_needs_basis_and_magnitude(pct, use_up_sentence):
    # Bug #70 (865832a) validation/rules.py 油价方向：|fact|>=0.3% 且无对冲/过去标记时按方向判违规
    facts = {"oil": {"id": "brent", "name": "布伦特原油", "change_pct": pct}}
    up_sentence = "油价上涨。"
    down_sentence = "油价下跌。"
    up_hits = any(check == "oil" for check, _ in rules.find_violations(up_sentence, facts))
    down_hits = any(check == "oil" for check, _ in rules.find_violations(down_sentence, facts))
    assert up_hits is False
    assert down_hits is True
    if use_up_sentence:
        assert not any(check == "oil" for check, _ in rules.find_violations("油价或将下跌。", facts))
        assert not any(check == "oil" for check, _ in rules.find_violations("上周油价下跌。", facts))
        assert not any(check == "oil" for check, _ in rules.find_violations("油价涨跌互现。", facts))


@FAST
@given(st.floats(min_value=-0.29, max_value=0.29, allow_nan=False))
def test_bug70_small_oil_move_is_treated_as_flat(pct):
    # Bug #70 (865832a)：|涨跌| < 0.3% 视为横盘，不判方向
    facts = {"oil": {"id": "brent", "name": "布伦特原油", "change_pct": pct}}
    assert not any(check == "oil" for check, _ in rules.find_violations("油价下跌。", facts))
    assert not any(check == "oil" for check, _ in rules.find_violations("油价上涨。", facts))


@FAST
@given(st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=3, max_size=8))
def test_bug71_english_check_allows_proper_nouns_and_acronyms_only(word):
    # Bug #71 (a23d9c2) validation/rules.py 残留英文：首字母大写专有名词与短全大写缩写放过，
    # 小写非白名单单词必须拦下
    lowercase_flagged = any(
        check == "english" for check, _ in rules.find_violations(f"今天 {word} 公布。", {})
    )
    assert lowercase_flagged is (word not in rules._EN_ALLOW)
    assert not any(check == "english" for check, _ in rules.find_violations(f"今天 {word.capitalize()} 公布。", {}))
    short_upper = word[:6].upper()
    assert not any(check == "english" for check, _ in rules.find_violations(f"今天 {short_upper} 公布。", {}))


# ---------------------------------------------------------------- #72–#76 闸门行为
def _past_story_doc(title, brief, trade_date="2026-11-28"):
    return {
        "generated": "2026-11-29T12:00:00Z",
        "data": {"ashare": {"trade_date": trade_date, "session": "closed"}},
        "stories": [{
            "id": 0, "title": title, "brief": brief, "tier": "brief",
            "published_at": "2026-11-26T00:00:00Z",
        }],
        "stats": {},
    }


@FAST
@given(st.sampled_from(("A股放量上涨", "两市放量拉升", "沪指放量走高")))
def test_bug72_past_story_title_and_brief_skip_same_day_checks_but_other_fields_checked(title):
    # Bug #72 (8da2f2c) validation/gate.py:_story_is_past + SAME_DAY_CHECKS：
    # 旧闻标题与 brief 豁免当日盘面检查，其它字段仍照常检查
    doc = _past_story_doc(title, "两市成交放大，量能明显放大。")
    doc["stories"][0]["why"] = "两市成交放大，量能明显放大。"
    report = gate_mod.apply_fact_gate(doc)
    assert doc["stories"][0]["title"] == title
    assert doc["stories"][0]["brief"] == "两市成交放大，量能明显放大。"
    assert report["found"] >= 1
    assert doc["stories"][0]["why"] != "两市成交放大，量能明显放大。"


@FAST
@given(safe_cjk, safe_cjk)
def test_bug73_gate_rewrite_prompt_has_brief_and_anti_grafting_rule(brief, bad_rewrite):
    # Bug #73 (8da2f2c) validation/gate.py:_gate_rewrite：
    # 标题改写提示词必须包含事件正文与「不得塞入无关已核实事实」的约束；不合规改写不被接受
    doc = {"stories": [{"id": 0, "title": "重磅：冲突升级", "brief": brief, "tier": "brief"}], "stats": {}}
    client = FakeLLM(default={"text": bad_rewrite})
    gate_mod.apply_fact_gate(doc, client=client)
    system, user, _tag = client.calls[0]
    assert brief in user
    assert "严禁把与本事件无关" in user
    assert "不超过 24 字" in user
    if len(bad_rewrite) > 24 or normalizers._title_needs_repair(bad_rewrite):
        assert doc["stories"][0]["title"] != bad_rewrite


@FAST
@given(st.integers(min_value=0, max_value=4), st.integers(min_value=0, max_value=4), st.integers(min_value=0, max_value=500))
def test_bug74_gate_keeps_deep_story_stats_in_sync(deep_with_text, deep_empty, wrong_count):
    # Bug #74 (8da2f2c) validation/gate.py:apply_fact_gate：闸门后 stats.deep_stories == tier=="deep" 件数
    stories = [
        {"id": i, "title": f"事件{i}", "brief": "简介", "tier": "deep", "market_reaction": "反应", "watch_next": "看点"}
        for i in range(deep_with_text)
    ]
    base = len(stories)
    stories += [
        {"id": base + i, "title": f"空壳{i}", "brief": "简介", "tier": "deep", "market_reaction": "", "watch_next": ""}
        for i in range(deep_empty)
    ]
    stories.append({"id": 100, "title": "快讯", "brief": "简介", "tier": "brief"})
    doc = {"stories": stories, "stats": {"deep_stories": wrong_count}}
    gate_mod.apply_fact_gate(doc)
    assert doc["stats"]["deep_stories"] == sum(1 for s in stories if s.get("tier") == "deep")


@FAST
@given(st.sampled_from(("title", "brief")))
def test_bug75_empty_rewrite_never_blanks_required_fields(field):
    # Bug #75 (a23d9c2) validation/gate.py:apply_fact_gate：空串改写不算修好，必填字段不得被清空
    story = {"id": 0, "title": "重磅：冲突升级", "brief": "重磅事件传来。", "tier": "brief"}
    doc = {"stories": [story], "stats": {}}
    gate_mod.apply_fact_gate(doc, client=FakeLLM(default={"text": ""}))
    assert story["title"].strip()
    assert story["brief"].strip()


def test_bug76_text_targets_cover_every_reader_facing_field():
    # Bug #76 (8da2f2c) validation/gate.py:_text_targets：覆盖大标题、事件标题/简介/why/行情/看点、
    # 主线 note、关联 reason、政策 title/impact
    story = {"id": 0, "title": "标题", "brief": "简介", "why": "原因",
             "market_reaction": "反应", "watch_next": "看点"}
    thread = {"id": "t", "note": "主线"}
    link = {"a": 0, "b": 1, "reason": "关联"}
    policy = {"title": "政策", "impact": "影响"}
    doc = {
        "headline": "大标题",
        "stories": [story],
        "threads": [thread],
        "links": [link],
        "data_notes": {"markets": "市场", "ashare": "A股"},
        "data": {"ashare": {"policy_highlights": [policy]}},
    }
    pairs = {(id(obj), field) for obj, field in gate_mod._text_targets(doc)}
    expected = {
        (id(doc), "headline"),
        *{(id(story), field) for field in ("title", "brief", "why", "market_reaction", "watch_next")},
        (id(thread), "note"),
        (id(link), "reason"),
        (id(doc["data_notes"]), "markets"),
        (id(doc["data_notes"]), "ashare"),
        (id(policy), "title"),
        (id(policy), "impact"),
    }
    assert pairs == expected


# ---------------------------------------------------------------- #77 市值/连跌口径
@FAST
@given(st.sampled_from(("市值单日增加近万亿元", "市值一天蒸发8000亿元", "市值当日增长1.2万亿元")))
def test_bug77_cap_delta_requires_basis(phrase):
    # Bug #77 (ca2618f) validation/rules.py：市值单日增减不交代盘中/收盘/日期必须报违规
    assert any(check == "cap_basis" for check, _ in rules.find_violations(f"{phrase}。", {}))
    assert not any(check == "cap_basis" for check, _ in rules.find_violations(f"盘中一度{phrase}。", {}))
    assert not any(check == "cap_basis" for check, _ in rules.find_violations(f"11月24日{phrase}。", {}))


@FAST
@given(st.sampled_from(("三连跌", "五连涨", "十连阴", "跌入熊市")))
def test_bug77_streak_phrases_require_basis(phrase):
    # Bug #77 (ca2618f)：连跌/入熊这类判断必须带盘中/收盘/此前/日期口径
    assert any(check == "streak_basis" for check, _ in rules.find_violations(f"纳指{phrase}。", {}))
    assert not any(check == "streak_basis" for check, _ in rules.find_violations(f"纳指收盘{phrase}。", {}))
    assert not any(check == "streak_basis" for check, _ in rules.find_violations(f"11月24日纳指{phrase}。", {}))


# ---------------------------------------------------------------- #78 版次 schema
_EDITION_FIXTURE = json.loads(
    (Path(__file__).resolve().parent / "fixtures" / "sample-edition.json").read_text(encoding="utf-8")
)
_BAD_TIME = st.one_of(
    st.text(alphabet="abcdefghij", min_size=1, max_size=12),
    st.sampled_from(("2026-13-45", "2026/11/24", "24:00:00", "not-a-date", "2026-11-24T99:99")),
)


@FAST
@given(st.sampled_from(("published_at", "first_published_at", "first_seen")), _BAD_TIME)
def test_bug78_non_iso_times_are_rejected(field, bad_value):
    # Bug #78 (044edf8) validation/schema.py:validate_edition：
    # 非 ISO 的 published_at / first_published_at / first_seen 必须报错
    doc = copy.deepcopy(_EDITION_FIXTURE)
    doc["stories"][0][field] = bad_value
    errors = schema.validate_edition(doc, GEO)
    assert any(field in error for error in errors), (bad_value, errors)


@FAST
@given(_BAD_TIME)
def test_bug78_non_iso_source_time_is_rejected(bad_value):
    # Bug #78 (044edf8)：sources[].published_at 同样必须是 ISO 或 null
    doc = copy.deepcopy(_EDITION_FIXTURE)
    doc["stories"][0]["sources"][0]["published_at"] = bad_value
    errors = schema.validate_edition(doc, GEO)
    assert any("sources" in error and "published_at" in error for error in errors)


# ---------------------------------------------------------------- #79–#80 data_notes
@FAST
@given(aware_dt)
def test_bug79_data_notes_missing_layers_are_empty_and_deterministic(now):
    # Bug #79 (8da2f2c) data_notes.py:build_data_notes：缺层输出空串；纯确定性、可重复
    notes = data_notes.build_data_notes({}, "am", now=now)
    assert set(notes) == set(data_notes.KEYS)
    assert all(value == "" for value in notes.values())
    assert data_notes.build_data_notes({}, "am", now=now) == notes


@FAST
@given(
    st.floats(min_value=4.5, max_value=8.9, allow_nan=False),
    safe_cjk,
    st.floats(min_value=0, max_value=500, allow_nan=False),
    st.floats(min_value=0, max_value=500, allow_nan=False),
    safe_cjk,
)
def test_bug79_data_notes_quote_input_numbers(mag, place, week, base, choke_name):
    # Bug #79 (8da2f2c)：引用的数值必须原样来自输入数据
    now = datetime(2026, 11, 29, 12, tzinfo=UTC)
    data = {
        "quakes": [
            {"mag": mag, "place": place, "place_zh": place, "time": "2026-11-29T00:00:00Z"},
            {"mag": 4.6, "place": "x", "place_zh": "x", "time": "2026-11-29T01:00:00Z"},
        ],
        "chokepoints": [{
            "name": choke_name, "name_zh": choke_name, "week": week, "base": base,
            "asof": "2026-11-28", "lag_days": 1,
        }],
    }
    notes = data_notes.build_data_notes(data, "am", now=now)
    assert f"{mag:g}级 {place}" in notes["quakes"]
    assert f"近7天日均{week:g}艘" in notes["chokepoints"]
    assert f"前4周日均{base:g}艘" in notes["chokepoints"]


@FAST
@given(st.integers(min_value=0, max_value=6000), st.integers(min_value=0, max_value=6000))
def test_bug80_zero_breadth_emits_no_household_counts(up, down):
    # Bug #80 (0616701) data_notes.py:_ashare_note：up/down 都为 0 时不得写出「N 家」涨跌家数
    data = {"ashare": {
        "trade_date": "2026-11-28", "session": "closed", "indices": [],
        "breadth": {"up": up, "down": down, "flat": 4000, "limit_up": 10, "limit_down": 5},
        "leaders": [], "laggards": [], "national_team": None,
    }}
    note = data_notes._ashare_note(data, {})
    if up == 0 and down == 0:
        assert "家" not in note
    else:
        assert "家" in note


# ---------------------------------------------------------------- 快轨：calendar_live
@FAST
@given(st.integers(min_value=-10**6, max_value=10**6), st.integers(min_value=0, max_value=3))
def test_live_parse_num_roundtrips_decimals_and_negatives(value, decimals):
    # calendar_live.parse_num：数值、小数位、千分位、括号负数、百分号/货币符号
    raw = f"{value / 10 ** decimals:.{decimals}f}"
    expected = float(raw) or 0.0
    assert calendar_live.parse_num(raw) == (expected, decimals)
    assert calendar_live.parse_num(f"{raw}%") == (expected, decimals)
    assert calendar_live.parse_num(f"${raw}") == (expected, decimals)
    assert calendar_live.parse_num(f"({raw})") == (-abs(expected), decimals)
    assert calendar_live.parse_num(None) == (None, 0)
    assert calendar_live.parse_num(True) == (None, 0)


@FAST
@given(st.integers(min_value=1990, max_value=2100), st.integers(min_value=1, max_value=12))
def test_live_quarter_key_normalizes_month_year(year, month):
    # calendar_live.quarter_key：'Oct/2026' / '10/2026' -> 'YYYY-MM'
    abbrev = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")[month - 1]
    expected = f"{year}-{month:02d}"
    for raw in (f"{abbrev}/{year}", f"{abbrev.capitalize()} {year}", f"{month}/{year}", f"{month:02d}.{year}"):
        assert calendar_live.quarter_key(raw) == expected
    assert calendar_live.quarter_key("zzz/2026") is None
    assert calendar_live.quarter_key("13/2026") is None


@FAST
@given(st.integers(min_value=-72, max_value=72), st.booleans())
def test_live_status_of_follows_actual_and_clock(offset_hours, has_actual):
    # calendar_live.status_of：有实际值 -> released；否则按 release_at 与 now 比较
    now = datetime(2026, 11, 29, 12, tzinfo=UTC)
    release_at = now + timedelta(hours=offset_hours)
    expected = "released" if has_actual else ("upcoming" if release_at > now else "pending")
    assert calendar_live.status_of(release_at, has_actual, now) == expected


@FAST
@given(
    st.integers(min_value=-500, max_value=500),
    st.integers(min_value=-500, max_value=500),
    st.integers(min_value=0, max_value=2),
)
def test_live_surprise_compares_after_forecast_precision(actual_raw, forecast_raw, decimals):
    # calendar_live.surprise：按 forecast 的小数位四舍五入相等 -> inline，否则 beat/miss
    from decimal import ROUND_HALF_UP, Decimal

    forecast = f"{forecast_raw / 10 ** decimals:.{decimals}f}"
    actual = f"{actual_raw / 10 ** decimals:.{decimals}f}"
    quant = Decimal(1).scaleb(-decimals)
    a = Decimal(actual).quantize(quant, rounding=ROUND_HALF_UP)
    f = Decimal(forecast).quantize(quant, rounding=ROUND_HALF_UP)
    expected = "inline" if a == f else ("beat" if float(actual) > float(forecast) else "miss")
    assert calendar_live.surprise(actual, forecast) == expected
    assert calendar_live.surprise("n/a", forecast) is None


@FAST
@given(
    st.lists(
        st.tuples(
            st.sampled_from(("US", "CN", "EA", "JP", "GB")),
            st.sampled_from(("high", "medium")),
            st.integers(min_value=-30, max_value=30),
            st.booleans(),
            st.integers(min_value=1, max_value=3),
        ),
        min_size=0,
        max_size=10,
    )
)
def test_live_select_economic_prefers_high_impact_and_annotates(rows):
    # calendar_live.select_economic：有高影响就只取高影响；无高影响最多补 2 条中影响；
    # 输出按时间排序、带 status/surprise、内部字段不落盘
    now = datetime(2026, 11, 29, 12, tzinfo=UTC)
    payload = [
        {
            "id": f"row-{i}", "country": country, "impact": impact, "_imp": weight,
            "release_at": (now + timedelta(hours=offset)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "actual": ("1.0" if released else None), "forecast": "1.0",
        }
        for i, (country, impact, offset, released, weight) in enumerate(rows)
    ]
    out = calendar_live.select_economic(payload, now)
    assert all(not key.startswith("_") for row in out for key in row)
    assert all(row["status"] in ("released", "upcoming", "pending") for row in out)
    if any(row["impact"] == "high" for row in payload):
        assert all(row["impact"] == "high" for row in out)
        assert len(out) <= calendar_live.ECO_MAX
    else:
        assert len(out) <= min(calendar_live.ECO_MAX, calendar_live.ECO_FALLBACK_MEDIUM)
    stamps = [row["release_at"] for row in out]
    assert stamps == sorted(stamps)


@FAST
@given(st.integers(min_value=-36, max_value=36), st.booleans(), st.integers(min_value=0, max_value=59))
def test_live_calendar_schedule_picks_burst_or_idle(offset_minutes, released, minute):
    # calendar_live.schedule：窗口内未公布 -> burst/45s；否则 idle 且睡眠 <= 1800s、>= 5s
    now = datetime(2026, 11, 29, 12, minute, tzinfo=UTC)
    when = now + timedelta(minutes=offset_minutes)
    row = {
        "status": "released" if released else "upcoming",
        "release_at": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    sleep, mode, next_at = calendar_live.schedule([row], [], now)
    in_window = (not released) and when <= now <= when + calendar_live.MACRO_WINDOW
    if in_window:
        assert mode == "burst" and sleep == calendar_live.BURST_SECONDS
    else:
        assert mode == "idle" and 5 <= sleep <= calendar_live.IDLE_SECONDS
    if mode == "idle" and not released and when > now and not in_window:
        assert next_at == row["release_at"]


# ---------------------------------------------------------------- 快轨：market_live
@FAST
@given(aware_dt, st.booleans())
def test_live_cn_session_matches_beijing_trading_windows(now, wrong_quote_day):
    # market_live.cn_session：周末/节假日 closed；09:15-09:30 pre；午休 lunch；早盘午后 open
    local = now.astimezone(market_live.BJ)
    hm = (local.hour, local.minute)
    quote_day = None if not wrong_quote_day else (local.date() - timedelta(days=1)).isoformat()
    if local.weekday() >= 5:
        expected = "closed"
    elif quote_day and quote_day != local.date().isoformat() and hm >= (9, 35):
        expected = "closed"
    elif (9, 15) <= hm < (9, 30):
        expected = "pre"
    elif (9, 30) <= hm < (11, 30) or (13, 0) <= hm < (15, 0):
        expected = "open"
    elif (11, 30) <= hm < (13, 0):
        expected = "lunch"
    else:
        expected = "closed"
    assert market_live.cn_session(now, quote_day) == expected


@FAST
@given(aware_dt, st.booleans())
def test_live_us_session_matches_new_york_trading_windows(now, wrong_quote_day):
    # market_live.us_session：美东周末 closed；04:00-09:30 pre；09:30-16:00 open
    local = now.astimezone(market_live.ET)
    hm = (local.hour, local.minute)
    quote_day = None if not wrong_quote_day else (local.date() - timedelta(days=1)).isoformat()
    if local.weekday() >= 5:
        expected = "closed"
    elif (9, 30) <= hm < (16, 0):
        expected = "closed" if (quote_day and quote_day != local.date().isoformat() and hm >= (9, 35)) else "open"
    elif (4, 0) <= hm < (9, 30):
        expected = "pre"
    else:
        expected = "closed"
    assert market_live.us_session(now, quote_day) == expected


@FAST
@given(st.integers(min_value=0, max_value=23), st.integers(min_value=0, max_value=59))
def test_live_cn_minute_index_maps_only_trading_minutes(hour, minute):
    # market_live.cn_minute_index：只接受 09:30–11:30 与 13:00–15:00，压掉午休、索引 0..240
    hhmm = f"{hour:02d}{minute:02d}"
    index = market_live.cn_minute_index(hhmm)
    minutes = hour * 60 + minute
    if 570 <= minutes <= 690:
        assert index == minutes - 570
    elif 780 <= minutes <= 900:
        assert index == 120 + minutes - 780
    else:
        assert index is None
    if index is not None:
        assert 0 <= index <= market_live.CN_SPAN
    assert market_live.cn_minute_index("xx") is None


@FAST
@given(iso_day, st.sampled_from(("cn", "us")))
def test_live_close_bj_is_expected_beijing_close(day, market):
    # market_live.close_bj：A 股 15:00；美股美东 16:00 换算北京时间（夏令时 04:00 / 冬令时 05:00）
    result = market_live.close_bj(market, day)
    if market == "cn":
        assert result == f"{day} 15:00"
    else:
        y, m, d = (int(x) for x in day.split("-"))
        expected = market_live.bj_str(
            datetime(y, m, d, 16, 0, tzinfo=market_live.ET)
        )
        assert result == expected
        assert result[:10] >= day
    assert market_live.close_bj(market, None) is None


@FAST
@given(iso_day, st.sampled_from(("cn", "us")))
def test_live_hours_bj_is_ordered_session_span(day, market):
    # market_live.hours_bj：A 股固定 09:30–15:00；美股跨夜（22:30/21:30 -> 05:00/04:00）
    hours = market_live.hours_bj(market, day)
    assert len(hours) == 2
    if market == "cn":
        assert hours == ["09:30", "15:00"]
    else:
        assert re.fullmatch(r"\d{2}:\d{2}", hours[0]) and re.fullmatch(r"\d{2}:\d{2}", hours[1])
        assert hours[0] > hours[1]


@FAST
@given(
    st.floats(min_value=0.01, max_value=100000, allow_nan=False),
    st.floats(min_value=0.01, max_value=100000, allow_nan=False),
    st.booleans(),
    st.integers(min_value=0, max_value=23),
    st.integers(min_value=0, max_value=59),
)
def test_live_quote_row_reads_price_change_and_ignores_bad_rows(price, prev, with_pct, hour, minute):
    # market_live.quote_row：价格/昨收/涨跌幅按字段解析；price<=0 或缺失返回 None
    fields = ["0"] * 40
    fields[3] = str(price)
    fields[4] = str(prev)
    if with_pct:
        fields[32] = "1.25"
    fields[30] = f"2026-11-30 {hour:02d}:{minute:02d}:00"
    fields[31] = "1.5"
    if not with_pct:
        fields[32] = ""
    fields[33] = str(price + 1)
    fields[34] = str(prev)
    row = market_live.quote_row("spx", "标普500", fields, "us")
    assert row is not None
    assert row["price"] == round(price, 2)
    assert row["prev_close"] == round(prev, 2)
    if with_pct:
        assert row["change_pct"] == 1.25
    else:
        assert row["change_pct"] == round((price / prev - 1) * 100, 2)
    assert row["time_bj"] == market_live.bj_str(
        datetime(2026, 11, 30, hour, minute, tzinfo=market_live.ET)
    )
    bad = list(fields)
    bad[3] = "0"
    assert market_live.quote_row("spx", "标普500", bad, "us") is None
    assert market_live.quote_row("spx", "标普500", None, "us") is None
