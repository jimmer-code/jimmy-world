"""Jev 盲评、roundup 隔离、来源权威排序与卡片缓存提示词指纹回归测试。"""

from __future__ import annotations

import jworld.stories.write as write_module
from jworld import cluster, news
from jworld.geo import Geo
from jworld.jev import SCORE_DIMS, JevClient
from jworld.stories.context import source_authority_tier
from jworld.stories.write import _cap_source_list, _sources


def test_jev_score_clusters_blind_state_omits_source_names(monkeypatch):
    client = JevClient(api_key="secret")
    seen = {}

    def fake_decide(state, questions, tag=""):
        seen["state"] = state
        seen["questions"] = questions
        return {
            "is_real_news": 0.9,
            "china_relevance": 0.2,
            **{dim: {"score": 2} for dim in SCORE_DIMS},
        }

    monkeypatch.setattr(client, "decide", fake_decide)
    items = [{"title": "美联储宣布维持利率不变", "summary": "鲍威尔称仍需更多通胀证据。", "source": "Reuters"}]
    scored = client.score_clusters([{"ids": [0], "sources_n": 1, "min_hours_ago": 1}], items)

    assert scored[0]["is_real_news"] == 0.9
    assert "[Reuters]" not in seen["state"]
    assert "Reuters" not in seen["state"]
    assert "美联储宣布维持利率不变" in seen["state"]
    assert "鲍威尔称仍需更多通胀证据" in seen["state"]
    assert "intentionally omitted" in seen["questions"]["impact"]["instructions"]


def test_is_roundup_matches_zh_en_collections_without_single_event_false_positives():
    positive = [
        "早报：隔夜美股收涨，油价下跌",
        "晚报｜今日全球市场要闻",
        "【美股早报】纳指与油价齐涨",
        "财经早餐：三件事读懂今日市场",
        "《盘前必读》美联储、英伟达与油价",
        "一周要闻回顾",
        "市场综述:AI交易反弹 股市与纳指期货齐涨",
        "Morning Bid: Stocks climb after CPI",
        "Evening briefing: markets and politics",
        "Five things to know today",
        "Markets wrap: shares rebound",
        "News roundup: the day's top stories",
    ]
    negative = [
        "美联储发布经济褐皮书",
        "伊朗早报称核谈判仍在继续",
        "伊朗《早报》称核谈判仍在继续",
        "Reuters exclusive: Fed releases Beige Book",
        "以色列内阁批准停火协议",
    ]
    assert all(news.is_roundup(title) for title in positive)
    assert not any(news.is_roundup(title) for title in negative)
    assert news.is_roundup("盘中异动", "Morning briefing: stocks, bonds and oil in one note") is True
    footer = "关税成为其经济政策的一大支柱，出口民调显示选民不满。" * 3 + "在此订阅《Morning Briefing Español》简报"
    assert news.is_roundup("特朗普关税对经济有何影响？", footer) is False


def test_annotate_marks_roundup_items():
    item = news.annotate({"title": "新闻早餐：美伊谈判与美联储决议", "summary": "多条要闻汇总"})
    assert item["is_roundup"] is True
    single = news.annotate({"title": "美联储宣布维持利率不变", "summary": "单一事件"})
    assert single["is_roundup"] is False
    translated = news.annotate({
        "title": "纳斯达克100指数跌2%：AI股遭抛售、关税言论施压",
        "title_en": "Nasdaq 100 Falls 2% on AI Rout, Tariff Hike Talk: Markets Wrap",
        "summary": "单一语种译文没有汇总栏目词",
    })
    assert translated["is_roundup"] is True


class _BridgeEmbedder:
    def embed(self, texts):
        return [[0.71, 0.71], [1.0, 0.0], [0.0, 1.0]][: len(texts)]


def test_cluster_items_isolates_roundup_and_prevents_bridge_cluster():
    items = [
        {"title": "隔夜要闻：美伊谈判、美联储决议与市场综述", "summary": "汇总多件事", "hours_ago": 1, "source": "x", "is_roundup": True},
        {"title": "伊朗与美国恢复核谈判", "summary": "双方在马斯喀特会面", "hours_ago": 1, "source": "a"},
        {"title": "美联储宣布维持利率不变", "summary": "鲍威尔召开记者会", "hours_ago": 1, "source": "b"},
    ]
    out = cluster.cluster_items(items, embedder=_BridgeEmbedder(), threshold=0.6)
    groups = [set(row["ids"]) for row in out["clusters"]]

    assert groups == [{1}, {2}]
    assert all(0 not in ids for ids in groups)


def test_cluster_items_all_roundup_fallback_still_clusters():
    items = [
        {"title": "隔夜要闻：美伊谈判与市场综述", "summary": "汇总", "hours_ago": 1, "is_roundup": True},
        {"title": "财经早餐：美股与油价", "summary": "汇总", "hours_ago": 1, "is_roundup": True},
    ]
    out = cluster.cluster_items(items, embedder=_BridgeEmbedder(), threshold=0.6)
    clustered_ids = {idx for row in out["clusters"] for idx in row["ids"]}
    assert clustered_ids == {0, 1}


def test_source_authority_tiers_and_official_domains():
    for name in ("Reuters", "彭博", "新华社", "BBC World", "NYT Business", "华尔街见闻·A股快讯"):
        assert source_authority_tier(name) == 0
    assert source_authority_tier("未知机构", "https://www.federalreserve.gov/monetarypolicy/") == 0
    assert source_authority_tier("未知机构", "https://www.gov.cn/zhengce/") == 0
    assert source_authority_tier("未知机构", "https://news.un.org/zh/story/") == 0
    for name in ("CNBC", "Nikkei Asia", "澎湃新闻", "The Guardian Asia", "SCMP"):
        assert source_authority_tier(name) == 1
    assert source_authority_tier("普通聚合站", "https://example.com/news") == 2


def test_sources_keep_chinese_first_and_sort_each_language_by_authority():
    items = [
        {"source": "普通中文站", "title": "中文普通稿", "url": "https://zh.example/1", "zh": True},
        {"source": "Yahoo News", "title": "generic english", "url": "https://en.example/1", "zh": False},
        {"source": "新华社", "title": "中文权威稿", "url": "https://zh.example/2", "zh": True},
        {"source": "CNBC", "title": "mainstream english", "url": "https://en.example/2", "zh": False},
        {"source": "Reuters", "title": "wire english", "url": "https://en.example/3", "zh": False},
    ]
    expected = ["新华社", "普通中文站", "Reuters", "CNBC", "Yahoo News"]
    assert [row["name"] for row in _sources(range(len(items)), items)] == expected

    entries = [
        {"name": str(item["source"]), "title": item["title"], "url": item["url"], "zh": item["zh"]}
        for item in items
    ]
    assert [row["name"] for row in _cap_source_list(entries)] == expected


def test_source_representative_prefers_non_opinion_report():
    items = [
        {"source": "Reuters", "title": "Opinion: why the rate decision matters", "url": "https://reuters.example/opinion", "zh": False},
        {"source": "Reuters", "title": "Fed holds rates steady", "url": "https://reuters.example/news", "zh": False},
    ]
    out = _sources(range(len(items)), items)
    assert out[0]["title"] == "Fed holds rates steady"


def test_cap_source_list_never_lets_second_entry_displace_first_per_media():
    entries = [
        {"name": "Reuters", "title": "wire one", "url": "https://reuters.example/1", "zh": False},
        {"name": "Reuters", "title": "wire two", "url": "https://reuters.example/2", "zh": False},
    ]
    entries.extend(
        {"name": f"媒体{i}", "title": f"t{i}", "url": f"https://x.example/{i}", "zh": False}
        for i in range(8)
    )
    out = _cap_source_list(entries, limit=8)
    names = [row["name"] for row in out]
    assert len(out) == 8
    assert len(set(names)) == 8
    assert names.count("Reuters") == 1


class _PromptCacheLLM:
    concurrency = 1
    use_cache = True
    model = "prompt-cache-test"

    def __init__(self):
        self.calls: list[str] = []

    def chat_json(self, system, user, tag=""):
        self.calls.append(tag)
        ids = [
            int(line.split("事件 ", 1)[1].split()[0].split("（", 1)[0])
            for line in user.splitlines()
            if line.startswith("事件 ")
        ]
        return {
            "cards": [
                {
                    "id": sid,
                    "title": f"伊朗事件{sid}",
                    "brief": "伊朗发生了一件大事。",
                    "why": "影响油价。",
                    "market_reaction": "布伦特原油盘中走高。",
                    "watch_next": "下周维也纳核谈判复会。",
                    "cat": "politics",
                    "place": "德黑兰，伊朗",
                    "country": "伊朗",
                    "iso3": "IRN",
                    "lat": 35.7,
                    "lng": 51.4,
                }
                for sid in ids
            ]
        }


def test_card_cache_key_includes_sys_c_and_sys_c_deep_hashes(tmp_path, monkeypatch):
    monkeypatch.setattr(write_module.config, "CARD_CACHE_DIR", tmp_path / "cards")
    items = [{"source": "S0", "title": "标题0", "url": "https://x/0", "summary": "s"}]
    cands = [{"e": "伊朗发生大事", "ids": [0], "imp": 8, "where": "德黑兰，伊朗"}]
    groups = [{"cands": [0], "imp": 8}]
    client = _PromptCacheLLM()
    original_c, original_deep = write_module.SYS_C, write_module.SYS_C_DEEP

    write_module.step_c(client, Geo(), cands, items, groups, deep_ids={0})
    write_module.step_c(client, Geo(), cands, items, groups, deep_ids={0})
    assert len(client.calls) == 1

    monkeypatch.setattr(write_module, "SYS_C", original_c + "\n# SYS_C v2")
    write_module.step_c(client, Geo(), cands, items, groups, deep_ids={0})
    assert len(client.calls) == 2

    monkeypatch.setattr(write_module, "SYS_C", original_c)
    write_module.step_c(client, Geo(), cands, items, groups, deep_ids={0})
    assert len(client.calls) == 2

    monkeypatch.setattr(write_module, "SYS_C_DEEP", original_deep + "\n# SYS_C_DEEP v2")
    write_module.step_c(client, Geo(), cands, items, groups, deep_ids={0})
    assert len(client.calls) == 3
