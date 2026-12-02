"""回归测试：通讯社通稿转载去重、同主线主新闻优选与大标题/五件大事对齐。"""

from __future__ import annotations

from jworld import stories
from jworld.geo import Geo
from jworld.stories.context import StoryMetaStore


# ---------------------------------------------------------------- 1. 通稿转载去重


def test_syndicated_wire_reprint_counted_as_single_source():
    """Reuters 原稿被 Japan Times 原题转载（2026-11-26-12 真实案例），只能算 1 个独立信源。"""
    entries = [
        {
            "source": "Reuters",
            "title": "For Trump, doubling down on tariffs is about power, not popularity - Reuters",
        },
        {
            "source": "Japan Times",
            "title": "For Trump, doubling down on tariffs is about power, not popularity",
        },
    ]
    assert stories.count_independent_sources(entries) == 1


def test_syndicated_wire_prefix_and_extra_independent_outlet():
    """带 ANALYSIS/UPDATE 前缀的同稿转载仍合并为 1 家；叠加真正独立报道则计为 2 家。"""
    reprint_only = [
        {"name": "Reuters", "title": "ANALYSIS-For Trump, doubling down on tariffs is about power, not popularity"},
        {"name": "Yahoo News", "title": "For Trump, doubling down on tariffs is about power, not popularity | Reuters"},
    ]
    assert stories.count_independent_sources(reprint_only) == 1

    with_bloomberg = reprint_only + [
        {"name": "Bloomberg", "title": "Trump Readies 20% Tariffs on China and 15% Levies on EU Imports"},
    ]
    assert stories.count_independent_sources(with_bloomberg) == 2


def test_short_generic_titles_not_over_collapsed():
    """短占位/泛化标题不应被误判为通稿转载。"""
    entries = [
        {"name": "Bloomberg", "title": "Oil rises"},
        {"name": "Reuters", "title": "Oil rises"},
        {"name": "CNBC", "title": "Oil rises"},
    ]
    assert stories.count_independent_sources(entries) == 3


def test_step_c_caps_syndicated_commentary_reprint():
    """两条不同媒体但逐字转载的评论稿，在 step_c 里 sources_unique=1 且触发单源评论封顶 45。"""
    geo = Geo()
    items = [
        {
            "source": "Reuters",
            "title": "特朗普为何坚持加码关税",
            "title_en": "For Trump, doubling down on tariffs is about power, not popularity - Reuters",
            "summary": "Analysis of Trump tariff politics.",
            "url": "https://reuters.example/1",
            "hours_ago": 2.0,
        },
        {
            "source": "Japan Times",
            "title": "特朗普为何坚持加码关税",
            "title_en": "For Trump, doubling down on tariffs is about power, not popularity",
            "summary": "Analysis of Trump tariff politics.",
            "url": "https://japantimes.example/1",
            "hours_ago": 2.5,
        },
    ]
    cands = [
        {
            "e": "特朗普为何坚持加码关税",
            "ids": [0, 1],
            "imp": 9,
            "scores": {"importance": 87.5, "impact": 4.2, "materiality": 4.0, "durability": 4.0, "market": 4.0},
            "cluster": {"min_hours_ago": 2.0},
        }
    ]
    groups = [{"cands": [0], "imp": 9}]

    class StubLLM:
        concurrency = 1

        def chat_json(self, system, user, tag=""):
            return {
                "cards": [
                    {
                        "id": 0,
                        "title": "特朗普为何坚持加码关税",
                        "brief": "分析指出特朗普将关税视为权力工具。",
                        "why": "影响美国贸易政策预期。",
                        "market_reaction": "市场避险情绪升温。",
                        "watch_next": "观察白宫是否发布正式行政令。",
                        "cat": "politics",
                        "place": "华盛顿，美国",
                        "country": "美国",
                        "iso3": "USA",
                        "lat": 38.9,
                        "lng": -77.0,
                    }
                ]
            }

    store = StoryMetaStore()
    out = stories.step_c(StubLLM(), geo, cands, items, groups, store=store)
    assert len(out) == 1
    assert out[0]["sources_unique"] == 1
    assert out[0]["scores"]["importance"] == 45.0
    assert stories.is_analysis_story(out[0], store) is True


# ---------------------------------------------------------------- 2. 同主线主新闻优选


def _make_story(sid, title, imp, heat, u, n, thread=None, sources=None):
    return {
        "id": sid,
        "title": title,
        "brief": f"{title}核心事实。",
        "imp": stories.imp_from_importance(imp),
        "n": n,
        "sources_unique": u,
        "thread": thread,
        "scores": {"importance": float(imp), "heat": float(heat)},
        "sources": sources or [],
    }


def test_pick_top_prefers_high_coverage_hard_news_over_thread_commentary():
    """2026-11-26-12 真实回归：同属 us-tariffs，22 篇 8 媒体的重磅加税实事必须击败 2 篇评论进五件大事。"""
    rows = [
        _make_story(0, "美伊局势升级", 90.3, 62.0, 5, 9, thread="us-iran"),
        _make_story(1, "英伟达发布新架构", 89.6, 58.0, 4, 7, thread="ai-chips"),
        _make_story(2, "美联储释放加息信号", 88.3, 66.0, 6, 11, thread="fed-rates"),
        _make_story(
            3,
            "特朗普为何坚持加码关税",
            87.5,
            40.2,
            2,
            2,
            thread="us-tariffs",
            sources=[
                {"name": "Reuters", "title": "For Trump, doubling down on tariffs is about power, not popularity"},
                {"name": "WSJ", "title": "Why Trump refuses to back down on tariffs"},
            ],
        ),
        _make_story(4, "俄乌前线爆发新冲突", 86.6, 54.0, 4, 6, thread="russia-ukraine"),
        _make_story(5, "日本央行维持政策观察", 85.5, 42.0, 3, 4, thread="boj"),
        _make_story(6, "特朗普拟对华加税至20%、欧盟15%", 85.2, 83.8, 8, 22, thread="us-tariffs"),
    ]
    top = stories.pick_top(rows, n=5)
    assert 6 in top
    assert 3 not in top
    assert top == [0, 1, 2, 4, 6]
    by_id = {s["id"]: s for s in rows}
    imps = [by_id[i]["scores"]["importance"] for i in top]
    assert imps == sorted(imps, reverse=True)


def test_pick_top_keeps_clearly_higher_importance_story_within_thread():
    """同主线内若主事件重要度大幅领先（92 vs 70），不因轻微热度差被次要消息抢走席位。"""
    rows = [
        _make_story(0, "美联储宣布紧急降息50基点", 92.0, 65.0, 4, 8, thread="fed"),
        _make_story(1, "地区联储官员发表常规讲话", 70.0, 75.0, 6, 10, thread="fed"),
        _make_story(2, "事件2", 85.0, 50.0, 3, 4),
        _make_story(3, "事件3", 84.0, 50.0, 3, 4),
        _make_story(4, "事件4", 83.0, 50.0, 3, 4),
        _make_story(5, "事件5", 82.0, 50.0, 3, 4),
    ]
    top = stories.pick_top(rows, n=5)
    assert 0 in top and 1 not in top


# ---------------------------------------------------------------- 3. D 步标注与 headline 对齐


def test_d_line_emits_coverage_analysis_and_store_superseded():
    store = StoryMetaStore()
    hard = _make_story(6, "特朗普拟对华加税至20%", 85.2, 83.8, 8, 22)
    commentary = _make_story(3, "特朗普为何坚持加码关税", 87.5, 40.2, 2, 2)
    old = _make_story(7, "旧走势", 80.0, 30.0, 3, 4)
    store.set(old, superseded=True)

    line_hard = stories._d_line(hard, 1, None, None, store=store)
    line_comm = stories._d_line(commentary, 2, None, None, store=store)
    line_old = stories._d_line(old, 3, None, None, store=store)

    assert "[8家媒体/22篇]" in line_hard
    assert "[分析/评论]" not in line_hard
    assert "[2家媒体]" in line_comm
    assert "[分析/评论]" in line_comm
    assert "[已被反转]" in line_old
    assert "五件大事候选" not in line_old


def test_ensure_headline_rewrites_when_misaligned_with_top():
    """当 headline 开头主新闻不在最终 top 5 里时，自动锚定 top 5 重写；对齐时零额外调用。"""
    rows = [
        {"id": 0, "title": "美伊局势紧张推高油价", "brief": "霍尔木兹海峡航运受阻，布伦特原油走高。", "imp": 9},
        {"id": 1, "title": "英伟达推出新一代芯片", "brief": "AI 算力订单强劲，科技股领涨。", "imp": 9},
        {"id": 2, "title": "特朗普为何坚持加码关税", "brief": "评论分析白宫贸易博弈逻辑。", "imp": 8},
        {"id": 6, "title": "巴西雨林火灾面积创十年新高", "brief": "巴西亚马逊流域遭遇罕见旱情与山火，农作物出口承压。", "imp": 7},
    ]

    class SpyClient:
        def __init__(self, reply: str):
            self.reply = reply
            self.calls = []

        def chat_json(self, system, user, tag=""):
            self.calls.append((system, user, tag))
            return {"headline": self.reply}

    aligned_hl = "美伊局势紧张推高国际油价，英伟达推出新一代芯片带动科技股走强，全球市场聚焦后续能源与算力动态。"
    spy1 = SpyClient("不应触发")
    out1 = stories.ensure_headline(spy1, aligned_hl, rows, top=[0, 1, 2])
    assert out1 == aligned_hl
    assert spy1.calls == []

    misaligned_hl = "巴西雨林火灾面积创十年新高且亚马逊流域遭遇罕见旱情，国际农产品期货大涨，全球市场持续震荡。"
    fixed_hl = "美伊局势紧张推高油价，英伟达推出新一代芯片提振科技股，全球投资者紧盯中东航运与算力需求变化。"
    spy2 = SpyClient(fixed_hl)
    out2 = stories.ensure_headline(spy2, misaligned_hl, rows, top=[0, 1, 2])
    assert out2 == fixed_hl
    assert len(spy2.calls) == 1
    assert "美伊局势紧张推高油价" in spy2.calls[0][1]
    assert "巴西雨林火灾" not in spy2.calls[0][1].split("本期五件大事：", 1)[1]


def test_prompts_require_key_numbers_and_top_alignment():
    assert "20%" in stories.SYS_C
    assert "世界大事候选" in stories.SYS_D and "中国视角候选" in stories.SYS_D
    assert "[分析/评论]" in stories.SYS_D


def test_channels_of_one_outlet_count_once():
    entries = [
        {"source": "华尔街见闻·A股快讯", "title": "10年期美债收益率升至4.93%"},
        {"source": "华尔街见闻·全球快讯", "title": "美债收益率走高"},
    ]
    assert stories.count_independent_sources(entries) == 1
    assert stories.count_independent_sources(entries + [{"source": "新浪财经·7x24", "title": "美债收益率升至4.93%"}]) == 2


def test_pick_top_thread_lead_prefers_policy_cause_over_market_effect():
    """2026-11-28-21 真实回归：同属 ashare-rally，国常会稳市（85.4，2 家、热度低）应压过
    中概股大涨（80.3，4 家、热度高）代表主线进五件大事——对投资者，政策起因比行情结果重要。"""
    rows = [
        _make_story(0, "国常会稳市场 A股午后放量大涨", 85.4, 30.0, 2, 3, thread="ashare-rally"),
        _make_story(1, "中概股大涨 金龙指数收涨3.02%", 80.3, 70.0, 4, 6, thread="ashare-rally"),
        _make_story(2, "黄金涨2.43%", 74.7, 50.0, 3, 4),
        _make_story(3, "央企专业化整合涉资6.8万亿元", 73.4, 50.0, 2, 3),
        _make_story(4, "美军在阿曼湾击瘫货船", 68.8, 60.0, 10, 20),
        _make_story(5, "利乐反垄断案终审判赔", 65.5, 40.0, 2, 2),
    ]
    top = stories.pick_top(rows, n=5)
    assert 0 in top and 1 not in top
