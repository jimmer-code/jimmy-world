from __future__ import annotations

import copy
from pathlib import Path

from jworld import validate
from jworld.geo import Geo

from testdata import make_edition


def test_good_sample_passes():
    errors = validate.validate_edition(make_edition(), geo=Geo())
    assert errors == []


def test_real_sample_fixture_passes():
    path = Path(__file__).parent / "fixtures" / "sample-edition.json"
    if not path.exists():
        return  # 真实跑完一轮后才有这份 fixture
    errors, _ = validate.validate_file(path)
    assert errors == []


def test_bad_iso3_and_region():
    doc = make_edition()
    doc["stories"][0]["iso3"] = "ZZZ"
    errors = validate.validate_edition(doc)
    assert any("iso3" in e for e in errors)

    doc = make_edition()
    doc["stories"][0]["region"] = "europe"  # 中国在亚洲
    errors = validate.validate_edition(doc)
    assert any("不一致" in e for e in errors)

    doc = make_edition()
    doc["stories"][0]["country"] = "美国"
    errors = validate.validate_edition(doc)
    assert any("country" in e for e in errors)


def test_bad_links():
    doc = make_edition()
    doc["links"] = [
        {"a": 0, "b": 0, "reason": "自己连自己", "kind": "cause"},
        {"a": 0, "b": 99, "reason": "不存在的事件", "kind": "cause"},
        {"a": 1, "b": 0, "reason": "重复关系", "kind": "cause"},
        {"a": 0, "b": 1, "reason": "重复关系", "kind": "cause"},
    ]
    errors = validate.validate_edition(doc)
    assert any("相同" in e for e in errors)
    assert any("不存在的事件" in e for e in errors)
    assert any("重复" in e for e in errors)


def test_duplicate_story_id_and_bad_top():
    doc = make_edition()
    doc["stories"][1]["id"] = 0
    doc["top"] = [0, 0, 1, 2, 3]
    errors = validate.validate_edition(doc)
    assert any("重复" in e for e in errors)
    assert any("top" in e for e in errors)


def test_missing_data_layer_and_bad_thread():
    doc = make_edition()
    del doc["data"]["chokepoints"]
    doc["threads"][0]["id"] = "主线一"  # 必须是 ASCII slug
    errors = validate.validate_edition(doc)
    assert any("chokepoints" in e for e in errors)
    assert any("slug" in e for e in errors)


def test_links_and_counts_are_warnings_not_errors():
    doc = make_edition()
    doc["links"] = []
    doc["threads"] = []
    for story in doc["stories"]:
        story["thread"] = None
    warnings: list[str] = []
    errors = validate.validate_edition(doc, warnings=warnings)
    assert errors == []
    assert any("links" in w for w in warnings)
    assert any("threads" in w for w in warnings)


def test_not_an_object():
    assert validate.validate_edition([]) == ["根节点不是对象"]
    assert validate.validate_edition(copy.deepcopy({})) != []


def story_img(**overrides) -> dict:
    img = {
        "src": "data/img/0123456789ab.webp", "sm": "data/img/0123456789ab-320.webp",
        "lg": "data/img/0123456789ab-1280.webp", "w": 640, "h": 360, "credit": "Test Wire", "alt": "",
    }
    img.update(overrides)
    return img


def test_story_img_schema():
    doc = make_edition()
    doc["stories"][0]["img"] = story_img()
    assert validate.validate_edition(doc) == []

    doc = make_edition()
    doc["stories"][0]["img"] = story_img(src="https://img.example.com/x.webp")
    assert any("img.src" in e for e in validate.validate_edition(doc))

    doc = make_edition()
    doc["stories"][0]["img"] = story_img(sm="data/img/abcdef012345-320.webp")
    assert any("img.sm" in e for e in validate.validate_edition(doc))

    for lg in ("data/img/abcdef012345-1280.webp", "data/img/0123456789ab-320.webp", None):
        doc = make_edition()
        doc["stories"][0]["img"] = story_img(lg=lg)
        assert any("img.lg" in e for e in validate.validate_edition(doc))

    doc = make_edition()
    doc["stories"][0]["img"] = story_img(credit="Unknown Source")
    assert any("img.credit" in e for e in validate.validate_edition(doc))

    doc = make_edition()
    doc["stories"][0]["img"] = None
    assert any("img" in e for e in validate.validate_edition(doc))


def test_hh_edition_id_format_and_edition_type():
    """-HH 新版次与 -am/-pm 旧版次都合法；edition_type 与档位一致性双向校验。"""
    doc = make_edition()
    doc["id"] = "2026-11-24-09"
    doc["edition_type"] = "am"
    assert validate.validate_edition(doc) == []

    doc = make_edition()
    doc["id"] = "2026-11-24-21"
    doc["edition_type"] = "pm"
    assert validate.validate_edition(doc) == []

    doc = make_edition()
    doc["id"] = "2026-11-24-00"
    assert validate.validate_edition(doc) == []  # 不设 edition_type 也合法

    doc = make_edition()
    doc["id"] = "2026-11-24-am"
    doc["edition_type"] = "am"
    assert validate.validate_edition(doc) == []

    doc = make_edition()
    doc["id"] = "2026-11-24-09"
    doc["edition_type"] = "pm"  # 09 档对应 am
    assert any("edition_type" in e for e in validate.validate_edition(doc))

    doc = make_edition()
    doc["id"] = "2026-11-24-pm"
    doc["edition_type"] = "am"
    assert any("edition_type" in e for e in validate.validate_edition(doc))


def test_bad_edition_id_formats():
    doc = make_edition()
    doc["id"] = "2026-11-24-25"  # 小时超界
    assert any("小时" in e or "00-23" in e for e in validate.validate_edition(doc))

    doc = make_edition()
    doc["id"] = "2026-11-24-5"  # 单位数
    assert validate.validate_edition(doc)

    doc = make_edition()
    doc["id"] = "2026-11-24-noon"  # 非数字后缀
    assert validate.validate_edition(doc)

    doc = make_edition()
    doc["id"] = "2026-11-24"  # 没有后缀
    assert validate.validate_edition(doc)


# ---------------------------------------------------------------- 语义事实闸门
# 2026-11-24 夜报抓到的 6 类真实翻车案例，全部要被确定性检查命中

def _facts(**overrides) -> dict:
    """按契约构造 derived_facts → fact_view。"""
    derived = {
        "ashare_volume_trend": {
            "state": "up", "turnover_bn": 16550.9, "prev_turnover_bn": 15527.0, "delta_bn": 1023.9,
            "text": "两市成交 1.66 万亿元，较上一交易日放量 1024 亿元",
        },
        "ashare_national_team": {
            "state": "off", "date": "2026-11-24", "p": 0.109, "title": "没看到",
            "text": "今日未见国家队明显进场（panel 判断：没看到，概率 0.11）",
        },
        "us_yield_curve": {
            "shape": "far_inverted", "near_inverted": False, "far_inverted": True,
            "spread_2s10s_bp": 29, "spread_3m10y_bp": 55,
            "text": "美债曲线近端未倒挂（3M 4.37 / 2Y 4.63 / 10Y 4.92）",
        },
        "fx_facts": [
            {"pair": "EUR/USD", "rate": 1.0959, "change_pct": 0.53,
             "text": "欧元兑美元上涨 0.53% 至 1.0959"},
        ],
        "commodity_facts": [
            {"id": "natgas", "name": "美国天然气 (Henry Hub)", "price": 3.603, "change_pct": 2.27,
             "text": "美国 Henry Hub 天然气上涨 2.27% 至 3.603 美元/百万英热"},
        ],
    }
    derived.update(overrides)
    return validate.fact_view({"derived_facts": derived})


def _check_ids(text: str, facts: dict) -> set[str]:
    return {check for check, _ in validate.find_violations(text, facts)}


def test_gate_volume_claim_against_delta():
    """(a) delta=+1023.9（放量）却写「A股缩量」→ 命中。"""
    facts = _facts()
    assert "volume" in _check_ids("A股缩量震荡，两市成交萎缩。", facts)
    assert not _check_ids("两市成交明显放量，资金回流A股。", facts)
    # delta 缺失（state=unknown）时放量/缩量都不许写
    unknown = _facts(ashare_volume_trend={"state": "unknown", "text": "缺失：禁止判断"})
    assert "volume" in _check_ids("今日两市缩量整理。", unknown)
    assert "volume" in _check_ids("今日两市放量上攻。", unknown)
    # 否定表述不算断言
    assert not _check_ids("A股今日未见明显缩量。", facts)


def test_gate_national_team_claim():
    """(b) 国家队 title 没看到（state=off）却写「今日国家队托底」→ 命中。"""
    facts = _facts()
    assert "team" in _check_ids("午后国家队托底进场，沪指翻红。", facts)
    assert "team" in _check_ids("汇金增持护盘，两市跌幅收窄。", facts)
    # 否定句式与「未见进场」的事实本身不违规
    assert not _check_ids("今日未见国家队明显进场。", facts)
    assert not _check_ids("国家队没有出手迹象。", facts)
    # unknown 同样禁止当日进场断言
    unknown = _facts(ashare_national_team={"state": "unknown", "text": "缺失"})
    assert "team" in _check_ids("国家队今日护盘。", unknown)
    # state=on 时允许
    on = _facts(ashare_national_team={"state": "on", "text": "国家队明显进场"})
    assert "team" not in _check_ids("国家队今日护盘。", on)


def test_gate_inversion_claim_against_normal_curve():
    """(c) 曲线 3M4.37/2Y4.63/10Y4.92 正常，却写「近端仍倒挂」→ 命中。"""
    facts = _facts()
    assert "inversion" in _check_ids("美债收益率曲线近端仍倒挂。", facts)
    assert "inversion" in _check_ids("中美利差倒挂加深。", facts)
    # 真倒挂时合法；否定句式合法
    inverted = _facts(us_yield_curve={"shape": "near_inverted", "near_inverted": True, "text": "近端倒挂"})
    assert "inversion" not in _check_ids("美债收益率曲线近端仍倒挂。", inverted)
    assert not _check_ids("美债近端未再倒挂。", facts)


def test_gate_euro_quote_direction_and_reciprocal():
    """(d)「欧元兑美元跌0.53%至0.9125」：方向反了且 0.9x 是倒数报价 → 命中。"""
    facts = _facts()
    ids = _check_ids("欧元兑美元跌0.53%至0.9125。", facts)
    assert "fx" in ids
    # 正确表述不违规
    assert "fx" not in _check_ids("欧元兑美元上涨0.53%至1.0959。", facts)
    # 事实缺失时跳过检查
    empty = _facts(fx_facts=[])
    assert "fx" not in _check_ids("欧元兑美元跌0.53%至0.9125。", empty)


def test_gate_europe_gas_misuses_henry_hub():
    """(e)「欧洲天然气涨2.27%至3.603美元」搬了 Henry Hub 数据 → 命中。"""
    facts = _facts()
    assert "natgas" in _check_ids("欧洲天然气上涨2.27%至3.603美元。", facts)
    assert "natgas" in _check_ids("欧洲天然气涨至3.60美元/百万英热。", facts)
    assert "natgas" not in _check_ids("欧洲天然气期货价格小幅回落。", facts)
    # 正常引用美国天然气不违规
    assert "natgas" not in _check_ids("美国天然气上涨2.27%至3.603美元。", facts)


def test_gate_meta_language_and_residual_english():
    """(f) 穿帮词与残留英文术语。"""
    facts = _facts()
    assert "meta" in _check_ids("材料未提供当日成交额。", facts)
    assert "meta" in _check_ids("根据行情快照，两市缩量。", facts)
    assert "meta" in _check_ids("该数据暂无可用更新。", facts)
    assert "meta" in _check_ids("该变化不在当日行情范围内。", facts)
    assert "english" in _check_ids("双方展开 plurilateral 谈判。", facts)
    # 机构名/指数名/币种/通行缩写是允许的
    assert "english" not in _check_ids("NVIDIA 财报超预期，NASDAQ 期货走高，Brent 油价回落。", facts)
    assert "english" not in _check_ids("欧盟对 US 出口商品加征关税。", facts)


def test_gate_deep_tier_downgrades_when_reaction_empty():
    """tier=deep 但 market_reaction 与 watch_next 都空 → 降为 brief。"""
    doc = make_edition()
    story = doc["stories"][0]
    story["tier"] = "deep"
    story["market_reaction"] = ""
    story["watch_next"] = ""
    report = validate.apply_fact_gate(doc)
    assert story["tier"] == "brief"
    assert report["fixed"] >= 1
    # 有内容的不动
    doc = make_edition()
    story = doc["stories"][0]
    story["tier"] = "deep"
    story["market_reaction"] = "隔夜美股相关板块上涨。"
    story["watch_next"] = ""
    validate.apply_fact_gate(doc)
    assert story["tier"] == "deep"


def test_gate_severity_rules():
    """imp≥8 的修路/混动车/法院判例/新药类事件不得是 urgent；真高危才可以。"""
    for title in ("某市郊区新路开工修建", "新款混动车续航突破一千公里", "最高法院公布反垄断判例", "新药获批治疗罕见病"):
        for cat in ("economy", "society", "tech", "politics"):
            story = {"cat": cat, "imp": 8, "title": title, "brief": "常规进展。"}
            assert validate.severity_of(story) != "urgent", (cat, title)
    assert validate.severity_of({"cat": "conflict", "imp": 9, "title": "边境遭大规模导弹袭击", "brief": ""}) == "urgent"
    assert validate.severity_of({"cat": "disaster", "imp": 9, "title": "强震已致数百人遇难", "brief": ""}) == "urgent"
    # cat 不在高危集合 / imp 不足 → 最多 major
    assert validate.severity_of({"cat": "society", "imp": 10, "title": "仓库爆炸后社区疏散", "brief": ""}) == "major"
    assert validate.severity_of({"cat": "conflict", "imp": 6, "title": "双方互射导弹", "brief": ""}) == "normal"
    assert validate.severity_of({"cat": "tech", "imp": 7, "title": "新模型发布", "brief": ""}) == "major"
    assert validate.severity_of({"cat": "tech", "imp": 5, "title": "新模型发布", "brief": ""}) == "normal"


def test_apply_severity_caps_urgent_at_three():
    rows = [
        {"cat": "conflict", "imp": 9, "title": f"第{i}城遭大规模导弹袭击", "brief": "",
         "scores": {"importance": 90 - i}}
        for i in range(5)
    ]
    validate.apply_severity(rows)
    urgent_scores = sorted(s["scores"]["importance"] for s in rows if s["severity"] == "urgent")
    assert urgent_scores == [88, 89, 90]
    assert [s["severity"] for s in rows].count("major") == 2


def test_gate_corrects_urgent_on_mundane_story():
    doc = make_edition()
    story = doc["stories"][0]
    story["severity"] = "urgent"
    story["cat"] = "economy"
    story["imp"] = 8
    report = validate.apply_fact_gate(doc)
    assert story["severity"] == "major"
    assert report["fixed"] >= 1


class _CleanRewrite:
    """模拟 LLM 局部重写：返回干净文本。"""

    def __init__(self, text: str = "改写后的合规表述。"):
        self.text = text
        self.calls = 0

    def chat_json(self, system, user, tag):
        self.calls += 1
        return {"text": self.text}


def _gate_doc(brief: str) -> dict:
    doc = make_edition()
    doc["data"]["derived_facts"] = {
        "ashare_volume_trend": {"state": "up", "delta_bn": 1023.9,
                                "text": "两市成交 1.66 万亿元，较上一交易日放量 1024 亿元"},
    }
    doc["stories"][0]["brief"] = brief
    return doc


def test_gate_drops_violating_sentence_without_client():
    """无重写通道：直接删掉违规句，合规句保留。"""
    doc = _gate_doc("A股缩量整理。其余两句为正常描述，不涉及行情断言。")
    report = validate.apply_fact_gate(doc)
    brief = doc["stories"][0]["brief"]
    assert "缩量" not in brief
    assert "正常描述" in brief
    assert report["found"] >= 1 and report["fixed"] >= 1
    assert doc["stats"]["gate_violations"] == 0
    assert doc["stats"]["gate_fixed"] >= 1


def test_gate_rewrites_then_drops_if_still_bad():
    """先走 LLM 局部重写；重写仍命中 → 删句降级。"""
    doc = _gate_doc("A股缩量整理。")
    client = _CleanRewrite()
    report = validate.apply_fact_gate(doc, client=client)
    assert doc["stories"][0]["brief"] == "改写后的合规表述。"
    assert client.calls == 1
    assert report["rewrites"] == 1 and doc["stats"]["gate_violations"] == 0

    doc = _gate_doc("A股缩量整理，两市交投活跃。")
    client = _CleanRewrite(text="A股依然缩量。")  # 重写后仍违规 → 删句
    validate.apply_fact_gate(doc, client=client)
    assert "缩量" not in doc["stories"][0]["brief"]
    assert client.calls == 1


def test_gate_fallback_when_field_emptied():
    """整段违规被删空后的兜底：brief 退回标题，deep 附带字段置空串。"""
    doc = _gate_doc("A股缩量整理。")
    story = doc["stories"][0]
    story["watch_next"] = "材料未提供。"
    story["market_reaction"] = "行情快照见下。"
    validate.apply_fact_gate(doc)
    assert story["brief"] and "缩量" not in story["brief"]
    assert story["watch_next"] == ""
    assert story["market_reaction"] == ""


def test_fact_view_raw_fallback():
    """缺 derived_facts 时从原始层推导；数据全缺 → 对应检查跳过。"""
    view = validate.fact_view({
        "ashare": {"turnover_delta_bn": 500.0, "prev_turnover_bn": 15000.0},
        "yields": {"US": {"curve": [["3M", 0.25, 4.9], ["2Y", 2, 4.6], ["10Y", 10, 4.3]]}},
        "fx": {"usd": [{"code": "EUR", "rate": 0.9125, "change_pct": -0.53}]},
        "markets": {"commodities": [{"id": "natgas", "price": 3.603, "change_pct": 2.27}]},
    })
    assert view["volume"] == "up"
    assert view["near_inverted"] is True  # 3M 4.9 > 2Y 4.6 且 2Y > 10Y
    assert view["fx"]["EUR/USD"]["rate"] == 1 / 0.9125
    assert view["natgas"]["price"] == 3.603
    empty = validate.fact_view({})
    assert empty["volume"] is None and empty["near_inverted"] is None
    assert "fx" not in _check_ids("欧元兑美元下跌。", empty)


def test_team_gate_allows_explicit_past_reference():
    from jworld import validate
    facts = {"team": "off"}
    assert validate.find_violations("上周五国家队曾创纪录救市，今日未见进场。", facts) == []
    assert validate.find_violations("今日国家队托底护盘。", facts)


def test_gate_rejects_empty_rewrite_and_keeps_required_fields():
    from jworld import validate

    class EmptyClient:
        def chat_json(self, *a, **k):
            return {"text": ""}

        def chat(self, *a, **k):
            return ""

    doc = {"data": {}, "stories": [{"id": 0, "title": "多边plurilateral协定生效", "brief": "协定今日生效。"}],
           "links": [{"a": 0, "b": 0, "reason": "同属plurilateral框架"}], "stats": {}}
    validate.apply_fact_gate(doc, EmptyClient())
    assert doc["stories"][0]["title"].strip()
    assert all(l.get("reason", "").strip() for l in doc["links"])


def test_english_gate_allows_capitalized_proper_nouns():
    from jworld import validate
    assert validate.find_violations("Workday 与 Netanyahu 今日表态。", {}) == []
    assert validate.find_violations("这是一项 plurilateral 协定。", {})


# 2026-11-25 深夜档：middle-east 主线 note 写「油价延续跌势」，当期布伦特 +0.69%
_OIL_UP_FACTS = [
    {"id": "brent", "name": "布伦特原油", "price": 87.274, "change_pct": 0.69, "text": "布伦特原油上涨 0.69% 至 87.274 美元/桶"},
    {"id": "wti", "name": "WTI原油", "price": 80.649, "change_pct": 0.6, "text": "WTI原油上涨 0.6% 至 80.649 美元/桶"},
]


def test_gate_catches_stale_oil_direction_in_thread_note():
    facts = _facts(commodity_facts=_OIL_UP_FACTS)
    assert facts["oil"]["id"] == "brent"
    assert "oil" in _check_ids("油价延续跌势、美伊外交现迹象；英国制裁胡塞四高官，红海航运风险未消。", facts)
    assert "oil" in _check_ids("布伦特原油回落至87美元。", facts)
    down = _facts(commodity_facts=[{**_OIL_UP_FACTS[0], "change_pct": -1.2}])
    assert "oil" in _check_ids("油价应声上涨。", down)


def test_oil_gate_allows_consistent_past_hypothetical_and_flat():
    facts = _facts(commodity_facts=_OIL_UP_FACTS)
    for ok in (
        "布伦特原油上涨0.69%至87.27美元。",
        "上周油价连续下跌。",                       # 明确指向过去
        "若霍尔木兹海峡封锁，油价或将下跌。",          # 假设 / 预测
        "油价并未下跌。",                            # 否定
        "油价涨跌互现。",                            # 两头都有，不算单向断言
        "黄金下跌2.3%，油价小幅上涨。",               # 「跌」在别的分句，不算油价
    ):
        assert "oil" not in _check_ids(ok, facts), ok
    flat = _facts(commodity_facts=[{**_OIL_UP_FACTS[0], "change_pct": 0.1}])
    assert "oil" not in _check_ids("油价延续跌势。", flat)
    # 没有原油事实时跳过
    assert "oil" not in _check_ids("油价延续跌势。", _facts())


def test_fact_gate_rewrites_stale_oil_thread_note():
    doc = make_edition()
    doc.setdefault("data", {}).setdefault("derived_facts", {})["commodity_facts"] = _OIL_UP_FACTS
    doc["threads"] = [{"id": "middle-east", "title": "中东局势", "note": "油价延续跌势、美伊外交现迹象。"}]

    class Fixer:
        def chat_json(self, system, user, tag=""):
            return {"text": "布伦特原油小幅上涨、美伊外交现迹象。"}

    report = validate.apply_fact_gate(doc, Fixer())
    assert report["residual"] == 0 and report["rewrites"] >= 1
    assert doc["threads"][0]["note"].startswith("布伦特原油小幅上涨")


def test_gate_rejects_overlong_title_rewrite():
    doc = make_edition()
    doc.setdefault("data", {}).setdefault("derived_facts", {})["commodity_facts"] = _OIL_UP_FACTS
    story = doc["stories"][0]
    story["title"] = "油价延续跌势 美伊外交现迹象"
    seen = {}

    class LongFixer:
        def chat_json(self, system, user, tag=""):
            seen["user"] = user
            return {"text": "油价上涨，布伦特原油上涨0.89%至87.451美元/桶，WTI原油上涨0.68%至80.715美元/桶"}

    report = validate.apply_fact_gate(doc, LongFixer())
    assert "不超过 24 字" in seen["user"]
    assert len(story["title"]) <= 24 and "跌势" not in story["title"]
    assert report["residual"] == 0
