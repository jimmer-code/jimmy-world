"""拆分后的回归测试：规则表、确定性前处理、兼容门面。

拆分前这些行为由 test_validate.py 间接覆盖；这里直接盯住新的结构本身，
保证「规则可独立调用、顺序不变、门面不漏」。
"""

from __future__ import annotations

import dataclasses

import pytest

from jworld import validate
from jworld.validation import gate, normalizers, rules as rules_mod
from jworld.validation import schema

# 拆分前的检查顺序；输出顺序由它决定，改动即回归
EXPECTED_RULE_IDS = (
    "volume", "team", "inversion", "fx", "natgas", "oil",
    "index_basis", "cap_basis", "streak_basis", "meta", "english",
    "wording", "grounding", "relative_time",
)

NDX_FACTS = [
    {"id": "ndx", "name": "纳指", "change_pct": -2.02, "basis": "北京时间11月25日05:00收盘"},
    {"id": "dji", "name": "道指", "change_pct": 0.47, "basis": "北京时间11月25日05:00收盘"},
]


# ---------------------------------------------------------------- 规则表结构
def test_rules_registry_ids_and_order():
    assert tuple(rule.id for rule in rules_mod.RULES) == EXPECTED_RULE_IDS
    assert len({rule.id for rule in rules_mod.RULES}) == len(rules_mod.RULES)
    for rule in rules_mod.RULES:
        assert rule.scope in ("always", "same_day")
        assert callable(rule.check)
        assert rule.check.__name__ == f"_check_{rule.id}"


def test_same_day_checks_derived_from_registry():
    assert rules_mod.SAME_DAY_CHECKS == frozenset({"volume", "team", "oil"})
    assert rules_mod.SAME_DAY_CHECKS == frozenset(
        rule.id for rule in rules_mod.RULES if rule.scope == "same_day"
    )
    # 「当日盘面」之外的检查永远不该被豁免
    for rule in rules_mod.RULES:
        if rule.scope == "always":
            assert rule.id not in rules_mod.SAME_DAY_CHECKS


def test_rule_dataclass_is_frozen_and_validates_scope():
    rule = rules_mod.Rule("demo", "always", lambda sent, facts: [])
    with pytest.raises(dataclasses.FrozenInstanceError):
        rule.id = "other"   # type: ignore[misc]
    with pytest.raises(ValueError):
        rules_mod.Rule("demo", "sometimes", lambda sent, facts: [])


# ---------------------------------------------------------------- 单条规则可独立调用
TRIGGERS = {
    "volume": ("今日两市成交额放量。", {"volume": "unknown"}),
    "team": ("今日国家队托底护盘。", {"team": "off"}),
    "inversion": ("美债近端倒挂加深。", {"near_inverted": False}),
    "fx": ("欧元兑美元下跌。", {"fx": {"EUR/USD": {"rate": 1.0842, "change_pct": 0.5}}}),
    "natgas": ("欧洲天然气涨至3.45美元/百万英热。", {"natgas": {"price": 3.45}}),
    "oil": ("油价上涨2%。", {"oil": {"id": "brent", "name": "布伦特", "change_pct": -1.2}}),
    "index_basis": ("纳指涨2%。", {"indices": normalizers.index_view(NDX_FACTS)}),
    "cap_basis": ("英伟达市值增加约1万亿美元。", {}),
    "streak_basis": ("标普500四连跌。", {}),
    "meta": ("材料未提供相关数据。", {}),
    "english": ("这是一项 plurilateral 协定。", {}),
    "wording": ("市场传出重磅炸裂消息。", {}),
    "grounding": ("纳指上涨3.45%。", {"grounding_corpus": "纳指下跌2.02%。"}),
    "relative_time": ("美联储明天公布利率决议。", {}),
}


@pytest.mark.parametrize("rule", rules_mod.RULES, ids=lambda rule: rule.id)
def test_every_rule_fires_independently(rule):
    sent, facts = TRIGGERS[rule.id]
    hits = rule.check(sent, facts)
    assert hits, f"{rule.id} 规则没有被触发"
    assert all(isinstance(item, tuple) and len(item) == 2 for item in hits)
    assert all(item[0] == rule.id for item in hits)
    assert all(isinstance(detail, str) and detail for _, detail in hits)


@pytest.mark.parametrize("rule", rules_mod.RULES, ids=lambda rule: rule.id)
def test_every_rule_is_pure(rule):
    sent, facts = TRIGGERS[rule.id]
    before = repr(facts)
    assert rule.check(sent, facts) == rule.check(sent, facts)
    assert repr(facts) == before, f"{rule.id} 规则改动了事实视图"


@pytest.mark.parametrize("rule", rules_mod.RULES, ids=lambda rule: rule.id)
def test_rules_pass_clean_text(rule):
    assert rule.check("今天没有需要拦下来的说法。", {}) == []


# ---------------------------------------------------------------- 组合与顺序
def test_check_sentence_keeps_registry_order():
    sent = "两市放量，国家队入场，材料未提供 plurilateral 数据。"
    hits = rules_mod._check_sentence(sent, {"volume": "unknown", "team": "off"})
    got = [check for check, _ in hits]
    assert got == ["volume", "team", "meta", "english"]
    order = {rule.id: index for index, rule in enumerate(rules_mod.RULES)}
    assert got == sorted(got, key=order.__getitem__)


def test_same_day_checks_are_skippable_and_always_checks_are_not():
    sent = "两市放量，国家队入场，材料未提供。"
    facts = {"volume": "unknown", "team": "off"}
    skipped = rules_mod._check_sentence(sent, facts, rules_mod.SAME_DAY_CHECKS)
    assert [check for check, _ in skipped] == ["meta"]

    # always 规则不受 skip 影响（豁免只给「当日盘面」类）
    forced = rules_mod._check_sentence(sent, facts, frozenset({"meta"}))
    assert [check for check, _ in forced] == ["volume", "team", "meta"]


def test_find_violations_walks_sentences_in_order():
    text = "英伟达市值增加约1万亿美元。材料未提供相关数据。"
    hits = rules_mod.find_violations(text, {})
    assert [check for check, _ in hits] == ["cap_basis", "meta"]


def test_drop_violating_sentences_keeps_only_clean_ones():
    text = "纳指涨2%。今天天气不错。"
    facts = {"indices": normalizers.index_view(NDX_FACTS)}
    assert rules_mod._drop_violating_sentences(text, facts) == "今天天气不错。"
    assert rules_mod._drop_violating_sentences("今天天气不错。", facts) == "今天天气不错。"


def test_split_sentences_handles_newlines_and_terminators():
    assert rules_mod._split_sentences("一。二！三？四；五\n六") == ["一。", "二！", "三？", "四；", "五", "六"]
    assert rules_mod._split_sentences("") == []


# ---------------------------------------------------------------- 确定性前处理
def test_is_int_and_is_num_exclude_bool():
    assert normalizers._is_int(1) and not normalizers._is_int(True)
    assert normalizers._is_num(1.5) and normalizers._is_num(2) and not normalizers._is_num(False)
    assert not normalizers._is_num("1") and not normalizers._is_num(None)


def test_extreme_move_only_counts_market_context():
    assert normalizers._extreme_move("芯片股暴跌6.2%。")
    assert not normalizers._extreme_move("CPI 同比上涨6.2%。")
    assert not normalizers._extreme_move("芯片股下跌2.1%。")
    assert not normalizers._extreme_move("沪指暴跌6.2%。")   # 没有市场语境词，按原行为不认


def test_urgent_eligible_needs_category_and_impact():
    assert normalizers.urgent_eligible({"cat": "conflict", "imp": 9, "title": "边境遭大规模导弹袭击"})
    assert not normalizers.urgent_eligible({"cat": "conflict", "imp": 6, "title": "边境遭大规模导弹袭击"})
    assert not normalizers.urgent_eligible({"cat": "tech", "imp": 10, "title": "仓库爆炸"})
    assert normalizers.urgent_eligible({"cat": "economy", "imp": 8, "title": "芯片股暴跌逾6%"})
    assert not normalizers.urgent_eligible({"cat": "economy", "imp": 8, "title": "CPI 同比上涨6.2%"})


def test_severity_of_and_cap_of_three_urgent():
    assert normalizers.severity_of({"cat": "tech", "imp": 7}) == "major"
    assert normalizers.severity_of({"cat": "tech", "imp": 5}) == "normal"
    assert normalizers.severity_of({"cat": "disaster", "imp": 9, "title": "强震已致数百人遇难"}) == "urgent"

    rows = [
        {"cat": "disaster", "imp": 9, "title": "强震已致数百人遇难", "scores": {"importance": 90}},
        {"cat": "conflict", "imp": 9, "title": "边境遭大规模导弹袭击", "scores": {"importance": 80}},
        {"cat": "economy", "imp": 8, "title": "芯片股暴跌逾6%", "scores": {"importance": 70}},
        {"cat": "conflict", "imp": 8, "title": "双方互射导弹", "scores": {"importance": 60}},
    ]
    normalizers.apply_severity(rows)
    assert [row["severity"] for row in rows] == ["urgent", "urgent", "urgent", "major"]


def test_index_view_and_annotate_index_basis():
    view = normalizers.index_view(NDX_FACTS)
    assert view["ndx"] == {"name": "纳指", "change_pct": -2.02, "basis": "北京时间11月25日05:00收盘"}
    assert normalizers.index_view(None) == {}

    text, count = normalizers.annotate_index_basis("纳指跌2.02%。", NDX_FACTS)
    assert count == 1
    assert "北京时间11月25日05:00收盘" in text
    # 数字对不上就不动，交给闸门规则
    assert normalizers.annotate_index_basis("纳指涨6.51%。", NDX_FACTS) == ("纳指涨6.51%。", 0)


def test_annotate_index_basis_accepts_prebuilt_view():
    view = normalizers.index_view(NDX_FACTS)
    assert normalizers.annotate_index_basis("纳指跌2.02%。", view)[1] == 1


def test_fix_index_percent_only_touches_point_levels():
    assert normalizers.fix_index_percent("美元指数跌0.49%至103.82%。") == ("美元指数跌0.49%至103.82。", 1)
    assert normalizers.fix_index_percent("纳指跌1.2%。") == ("纳指跌1.2%。", 0)


def test_title_helpers():
    assert normalizers._title_needs_repair("北京时间11月25日05:00收盘，")
    assert normalizers._title_needs_repair("纳指收涨，")
    assert not normalizers._title_needs_repair("纳指收涨")
    assert normalizers._strip_title_lead("北京时间11月25日05:00收盘，纳指收涨") == "纳指收涨"
    assert normalizers._fallback_title("北京时间11月25日05:00收盘，英伟达复职消息提振芯片股。") == "英伟达复职消息提振芯片股"
    assert normalizers._fallback_title("北京时间11月25日05:00收盘，") == "今日要闻"
    assert normalizers._repair_title_text("纳指收涨，", "北京时间11月25日05:00收盘，纳指收涨1%。") == "纳指收涨"
    assert normalizers._repair_title_text("", "英伟达复职消息提振芯片股。") == "英伟达复职消息提振芯片股"


# ---------------------------------------------------------------- 兼容门面
FACADE_ORIGINS = {
    "validate_edition": schema,
    "validate_file": schema,
    "ID_RE": schema,
    "SLUG_RE": schema,
    "_BJ": schema,
    "_parse_dt": schema,
    "_iso": schema,
    "urgent_eligible": normalizers,
    "severity_of": normalizers,
    "apply_severity": normalizers,
    "index_view": normalizers,
    "_index_moves": normalizers,
    "annotate_index_basis": normalizers,
    "fix_index_percent": normalizers,
    "_fallback_title": normalizers,
    "_strip_title_lead": normalizers,
    "_repair_title_text": normalizers,
    "_title_needs_repair": normalizers,
    "GATE_META_RE": rules_mod,
    "SAME_DAY_CHECKS": rules_mod,
    "RULES": rules_mod,
    "Rule": rules_mod,
    "find_violations": rules_mod,
    "_check_sentence": rules_mod,
    "_split_sentences": rules_mod,
    "_drop_violating_sentences": rules_mod,
    "fact_view": gate,
    "_text_targets": gate,
    "_gate_rewrite": gate,
    "_story_is_past": gate,
    "apply_fact_gate": gate,
    "_log": gate,
}


def test_facade_reexports_are_the_same_objects():
    for name, origin in FACADE_ORIGINS.items():
        assert hasattr(validate, name), f"门面漏了 {name}"
        assert getattr(validate, name) is getattr(origin, name), f"{name} 不是同一个对象"


def test_facade_module_paths_are_documented():
    assert validate.validate_edition.__module__ == "jworld.validation.schema"
    assert validate.find_violations.__module__ == "jworld.validation.rules"
    assert validate.apply_fact_gate.__module__ == "jworld.validation.gate"
    assert validate.severity_of.__module__ == "jworld.validation.normalizers"


def test_package_exposes_public_api():
    from jworld import validation as package

    for name in package.__all__:
        assert hasattr(package, name), f"validation 包漏了 {name}"
    assert set(package.__all__) <= set(dir(validate))
