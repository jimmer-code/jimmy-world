"""形式化验证 + 反例回归套件（Phase 2-D）。

对应文档：``docs/invariants-proofs.md``。三个部分：

* **B1**：Z3 SMT 证明。把实现里的代数 / 几何 / 舍入 / 分区判定编码成一阶公式，
  对定理取反后断言 ``unsat``；每条定理先检查前提 ``sat``，避免空前提下的假证明。
* **B2–B15**：有限域穷举与结构性质（Python + Node 纯函数）。
* **A1–A14**：Phase 1 找到的反例。断言的是**修好之后必须成立的不变量**，
  因此在当前 HEAD 上必然失败并被 ``xfail(strict=True)`` 记为 XFAIL；
  Phase 2-A1b / 2-A2 / 2-B 合并后会自动变成 XPASS(strict)，提醒摘掉标记。

全文件零网络、零 LLM、零文件写入，总运行时间 < 5 秒。
"""

from __future__ import annotations

import itertools
import json
import math
import shutil
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import z3

from jworld import calendar_live, config, edition, stories
from jworld.layers import basis, facts, fed_dotplot
from jworld.layers.fed_rates import _norm_probs, _release_meeting
from jworld.layers.fx import _fx_cny, _fx_pairs
from jworld.stories.context import StoryMetaStore
from jworld.validation import normalizers
from jworld.validation.gate import apply_fact_gate
from jworld.validation.rules import find_violations

ROOT = Path(__file__).resolve().parents[2]
WEB_JS = ROOT / "web" / "js"
NODE = shutil.which("node")


# ======================================================================
# 工具：Z3 证明
# ======================================================================
def prove(theorem, *hypotheses) -> None:
    """证明 ``hypotheses ⊨ theorem``：前提可满足（非空证明），且 前提 ∧ ¬theorem 不可满足。"""
    base = z3.Solver()
    base.add(*hypotheses)
    assert base.check() == z3.sat, "前提本身不可满足：证明会退化成空真"
    solver = z3.Solver()
    solver.add(*hypotheses)
    solver.add(z3.Not(theorem))
    assert solver.check() == z3.unsat, "找到反例，定理不成立"


# ======================================================================
# B1 · Z3 SMT 形式化内核（6 条定理）
# ======================================================================
def test_z3_fx_cross_rate_and_reciprocal_algebra():
    """B1a：交叉汇率与百分比变化的代数恒等式（layers/fx.py:48-100）。

    记 C = USD/CNY（1 美元换多少人民币），X = 外币/美元，per = 计价单位（日元/韩元 100）。
    人民币视角汇率 ``cny_rate = C·per/X``；反向报价对（EUR/USD、GBP/USD）``pair_rate = per/X``。
    """
    c, x, per = z3.Reals("c x per")
    cny_rate = c * per / x
    pair_rate = per / x
    # 交叉汇率：cny_rate / pair_rate == C
    prove(cny_rate / pair_rate == c, x != 0, per != 0)

    cny_chg, usd_chg = z3.Reals("cny_chg usd_chg")
    chg = ((1 + cny_chg / 100) / (1 + usd_chg / 100) - 1) * 100
    # 百分比变化按比值复合：(1+cny_chg/100) == (1+C%/100)/(1+X%/100)
    prove(
        1 + chg / 100 == (1 + cny_chg / 100) / (1 + usd_chg / 100),
        1 + usd_chg / 100 != 0,
    )
    # 逆变换回到本币涨幅
    prove(
        (1 + chg / 100) * (1 + usd_chg / 100) == 1 + cny_chg / 100,
        1 + usd_chg / 100 != 0,
    )

    # 模型落地校验：7.10 元/美元、EUR/USD=1.10 → 7.10/1.10 元/欧元，二者之比恰为 7.10
    # （实现会先把两个报价各 round 到 4 位小数，故容差取 1e-4）
    usdcny, eurusd = 7.10, 1.10
    assert round(usdcny / eurusd, 4) / round(1 / eurusd, 4) == pytest.approx(usdcny, rel=1e-4)
    # 具体数值锚点：USD/CNY +1.0%、EUR/USD −0.5% → 人民币计价欧元 +1.5075%
    cny_pct, usd_pct = 1.0, -0.5
    implied = (1 + cny_pct / 100) / (1 + usd_pct / 100)
    assert round((implied - 1) * 100, 4) == 1.5075
    assert round((implied - 1) * 100, 2) == round(1.51, 2)


def test_z3_overlapr_symmetry():
    """B1b：轴对齐矩形相交谓词对称（web/js/map/layout.js:25）。"""
    ax, ay, aw, ah, bx, by, bw, bh = z3.Reals("ax ay aw ah bx by bw bh")

    def overlap(a, b):
        a_x, a_y, a_w, a_h = a
        b_x, b_y, b_w, b_h = b
        return z3.And(a_x < b_x + b_w, b_x < a_x + a_w, a_y < b_y + b_h, b_y < a_y + a_h)

    rect_a, rect_b = (ax, ay, aw, ah), (bx, by, bw, bh)
    prove(
        overlap(rect_a, rect_b) == overlap(rect_b, rect_a),
        aw >= 0, ah >= 0, bw >= 0, bh >= 0,
    )


def _liang_barsky():
    """把 2D Liang–Barsky 平板裁剪编码成 Z3 表达式（web/js/map/layout.js:33 的闭区间版本）。"""
    ax, ay, bx, by, rx, ry, rw, rh = z3.Reals("ax ay bx by rx ry rw rh")
    dx, dy = bx - ax, by - ay

    def px(t):
        return ax + t * dx

    def py(t):
        return ay + t * dy

    def inside(t):
        return z3.And(rx < px(t), px(t) < rx + rw, ry < py(t), py(t) < ry + rh)

    q = [ax - rx, rx + rw - ax, ay - ry, ry + rh - ay]
    p = [-dx, dx, -dy, dy]
    reject = z3.Or(*[z3.And(pi == 0, qi < 0) for pi, qi in zip(p, q)])
    enter = [z3.If(pi < 0, qi / pi, z3.RealVal(0)) for pi, qi in zip(p, q)]
    exit_ = [z3.If(pi > 0, qi / pi, z3.RealVal(1)) for pi, qi in zip(p, q)]
    t_enter = z3.RealVal(0)
    for candidate in enter:
        t_enter = z3.If(t_enter >= candidate, t_enter, candidate)
    t_exit = z3.RealVal(1)
    for candidate in exit_:
        t_exit = z3.If(t_exit <= candidate, t_exit, candidate)
    return ax, ay, bx, by, rx, ry, rw, rh, inside, reject, t_enter, t_exit


def test_z3_liang_barsky_segrect_soundness():
    """B1c：只要线段穿过开矩形内部，裁剪区间必非空；整段严格在矩形外则必被拒。

    ``segRect`` 当前用严格不等式判 ``segSeg``，角点穿透会漏判（反例 A10）；
    Liang–Barsky 闭区间版本不会漏，因此这里先证明正确算法应满足的性质。
    """
    ax, ay, bx, by, rx, ry, rw, rh, inside, reject, t_enter, t_exit = _liang_barsky()
    t0 = z3.Real("t0")
    prove(
        z3.And(
            z3.Not(reject),
            z3.If(t_enter >= 0, t_enter, z3.RealVal(0)) < z3.If(t_exit <= 1, t_exit, z3.RealVal(1)),
        ),
        rw > 0, rh > 0, t0 >= 0, t0 <= 1, inside(t0),
    )

    # 线段整段位于矩形左侧（严格分离）→ 平行拒绝或裁剪区间为空
    ax2, ay2, bx2, by2, rx2, ry2, rw2, rh2, _, reject2, te2, tx2 = _liang_barsky()
    prove(z3.Or(reject2, te2 >= tx2), rw2 > 0, rh2 > 0, ax2 < rx2, bx2 < rx2)


def test_z3_hamilton_largest_remainder_sum_100():
    """B1d：最大余数法把 5 桶占比分到 1000 个十分位，总和恒为 1000（=100.0%）。

    这里证明两层：① 整数权重 wᵢ 的配额 qᵢ = 1000·wᵢ/S 之和恰为 1000；
    ② floor(qᵢ) 加上按余数分配的 aᵢ ∈ {0,1} 后总和恒为 1000，且待分配席位 R ∈ [0,4]。
    """
    weights = [z3.Int(f"w{i}") for i in range(5)]
    total = z3.Int("S")
    quotas = [z3.Real(f"q{i}") for i in range(5)]
    solver_hyps = [w >= 0 for w in weights] + [total == sum(weights), total > 0]
    for quota, weight in zip(quotas, weights):
        solver_hyps.append(quota * z3.ToReal(total) == z3.RealVal(1000) * z3.ToReal(weight))
    prove(sum(quotas) == z3.RealVal(1000), *solver_hyps)

    quotas = [z3.Real(f"p{i}") for i in range(5)]
    floors = [z3.Int(f"f{i}") for i in range(5)]
    extra = [z3.Int(f"a{i}") for i in range(5)]
    remaining = z3.Int("R")
    hyps = [*[q >= 0 for q in quotas], sum(quotas) == z3.RealVal(1000)]
    for quota, floor in zip(quotas, floors):
        hyps.append(z3.ToReal(floor) <= quota)
        hyps.append(quota < z3.ToReal(floor) + 1)
    hyps.append(remaining == 1000 - sum(floors))
    for seat in extra:
        hyps.append(z3.Or(seat == 0, seat == 1))
    hyps.append(sum(extra) == remaining)
    prove(sum(f + a for f, a in zip(floors, extra)) == 1000, *hyps)

    # 席位 R 必落在 [0, n-1]，否则“按余数补位”会无解
    range_hyps = [*[q >= 0 for q in quotas], sum(quotas) == z3.RealVal(1000), remaining == 1000 - sum(floors)]
    for quota, floor in zip(quotas, floors):
        range_hyps.append(z3.ToReal(floor) <= quota)
        range_hyps.append(quota < z3.ToReal(floor) + 1)
    prove(z3.And(remaining >= 0, remaining <= 4), *range_hyps)

    # 具体实例（fed_rates 的 5 桶等权）：166.6… → 997 个十分位 + 3 席 = 1000
    def hamilton(weights):
        total_w = sum(weights)
        exact = [w * 1000 / total_w for w in weights]
        floors = [math.floor(q) for q in exact]
        seats = 1000 - sum(floors)
        order = sorted(range(len(weights)), key=lambda i: (-(exact[i] - floors[i]), i))
        for i in order[:seats]:
            floors[i] += 1
        return floors

    for weights in itertools.product(range(0, 4), repeat=5):
        if sum(weights) == 0:
            continue
        allocated = hamilton(list(weights))
        assert sum(allocated) == 1000
        assert all(a >= 0 for a in allocated)


def test_z3_calendar_status_partition():
    """B1e：``status_of`` 把 (release_at, has_actual, now) 划分成互斥且穷尽的 released/upcoming/pending。"""
    release, now = z3.Reals("release now")
    has_actual = z3.Bool("has_actual")
    status = z3.If(has_actual, z3.IntVal(0), z3.If(release > now, z3.IntVal(1), z3.IntVal(2)))
    prove(
        z3.And(
            z3.Or(status == 0, status == 1, status == 2),
            z3.Not(z3.And(status == 0, status == 1)),
            z3.Not(z3.And(status == 0, status == 2)),
            z3.Not(z3.And(status == 1, status == 2)),
        )
    )
    prove(z3.Implies(status == 0, has_actual))
    prove(z3.Implies(status == 1, z3.And(z3.Not(has_actual), release > now)))
    prove(z3.Implies(status == 2, z3.And(z3.Not(has_actual), release <= now)))
    prove(z3.Implies(z3.And(z3.Not(has_actual), release > now), status == 1))

    # 落地：实现与模型一致
    when = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
    assert calendar_live.status_of(when, False, when - timedelta(minutes=1)) == "upcoming"
    assert calendar_live.status_of(when, False, when) == "pending"
    assert calendar_live.status_of(when, True, when + timedelta(days=1)) == "released"


def test_z3_severity_partition_and_urgent_implication():
    """B1f：``severity_of`` 划分 {urgent, major, normal}，且 urgent ⇒ urgent_eligible。"""
    eligible = z3.Bool("eligible")
    imp = z3.Int("imp")
    # 0 = urgent, 1 = major, 2 = normal
    severity = z3.If(eligible, z3.IntVal(0), z3.If(imp >= 7, z3.IntVal(1), z3.IntVal(2)))
    prove(
        z3.And(
            z3.Or(severity == 0, severity == 1, severity == 2),
            z3.Not(z3.And(severity == 0, severity == 1)),
            z3.Not(z3.And(severity == 0, severity == 2)),
            z3.Not(z3.And(severity == 1, severity == 2)),
        )
    )
    prove(z3.Implies(severity == 0, eligible))
    prove(z3.Implies(eligible, severity == 0))
    prove(z3.Implies(severity == 2, z3.And(z3.Not(eligible), imp < 7)))
    prove(z3.Implies(z3.And(z3.Not(eligible), imp >= 7), severity == 1))
    # 取值域之外的重要性（负值 / 0）仍然落在 normal，不会漏进 urgent
    prove(z3.Implies(z3.And(z3.Not(eligible), imp <= 0), severity == 2))


# ======================================================================
# B2 · 交易时段收盘时间永不在未来
# ======================================================================
def test_b2_exchange_session_close_never_future():
    """layers/basis.py:23-46：close 口径拼出的北京时间 ≤ 抓取时刻。"""
    timezones = sorted(basis._EXCHANGE_HOURS) + ["Europe/Paris"]
    days = [
        date(2026, 1, 15), date(2026, 3, 7), date(2026, 3, 8), date(2026, 3, 9),
        date(2026, 6, 15), date(2026, 10, 31), date(2026, 11, 1), date(2026, 11, 2),
        date(2026, 12, 15),
    ]
    checked = 0
    for day in days:
        for hour in range(24):
            for minute in (0, 30):
                now = datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc)
                now_bj = now.astimezone(basis._BJ)
                for tz in timezones:
                    local_day = now.astimezone(ZoneInfo(tz)).date()
                    trade_dates = (
                        None,
                        local_day.isoformat(),
                        (local_day - timedelta(days=1)).isoformat(),
                        (local_day + timedelta(days=1)).isoformat(),
                    )
                    for trade_date in trade_dates:
                        session, resolved = basis._exchange_session(tz, now, trade_date)
                        assert session in ("intraday", "close")
                        stamp = basis._bj_basis(tz, session, resolved, now)
                        assert stamp is not None
                        if session == "intraday":
                            # 盘中口径＝抓取时刻本身
                            assert stamp == now_bj.strftime("%Y-%m-%d %H:%M")
                        else:
                            close_at = datetime.strptime(stamp, "%Y-%m-%d %H:%M").replace(tzinfo=basis._BJ)
                            assert close_at <= now_bj, (tz, now.isoformat(), trade_date, resolved, stamp)
                        checked += 1
    assert checked > 20000


# ======================================================================
# B3 · DST 切换黄金向量
# ======================================================================
def test_b3_dst_transition_golden_vectors():
    """calendar_live.earnings_release_at（8:00 / 16:05 ET）与 FOMC（14:00 ET）跨夏令时。"""
    golden = {
        # 2026-03-08 美东进入夏令时（EST→EDT，UTC-5→UTC-4）
        "2026-03-08": (
            datetime(2026, 3, 8, 12, 0, tzinfo=timezone.utc),
            datetime(2026, 3, 8, 20, 5, tzinfo=timezone.utc),
            "2026-03-08T18:00:00Z",
        ),
        # 2026-11-01 美东退出夏令时（EDT→EST，UTC-4→UTC-5）
        "2026-11-01": (
            datetime(2026, 11, 1, 13, 0, tzinfo=timezone.utc),
            datetime(2026, 11, 1, 21, 5, tzinfo=timezone.utc),
            "2026-11-01T19:00:00Z",
        ),
    }
    for day, (bmo, amc, fomc) in golden.items():
        assert calendar_live.earnings_release_at(day, "bmo") == bmo
        assert calendar_live.earnings_release_at(day, "amc") == amc
        assert calendar_live.earnings_release_at(day, "") == amc  # 时段待定按盘后
        assert _release_meeting(date.fromisoformat(day))["release_at"] == fomc

    # 两套 DST 体制的 bmo 相差正好 1 小时（跨 238 天）
    spring = calendar_live.earnings_release_at("2026-03-08", "bmo")
    autumn = calendar_live.earnings_release_at("2026-11-01", "bmo")
    assert autumn - spring == timedelta(days=238, hours=1)


# ======================================================================
# B4 · 点阵图中位数 = 展开多重集中位数
# ======================================================================
def test_b4_exact_median_matches_expanded_multiset():
    """layers/fed_dotplot.py:53-61：_exact_median 与「按人次展开后排序取中位」一致。"""
    def reference(dots):
        values = sorted(rate for rate, count in dots for _ in range(int(count)))
        if not values:
            return None
        mid = len(values) // 2
        value = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2
        return round(value, 3)

    rates = (3.75, 4.0, 4.25, 4.5)
    checked = 0
    for counts in itertools.product(range(0, 4), repeat=4):
        if sum(counts) == 0:
            continue
        dots = [[rate, count] for rate, count in zip(rates, counts) if count]
        expected = reference(dots)
        assert fed_dotplot._exact_median(dots) == expected
        # 奇数 / 偶数人次都覆盖到了
        checked += 1
    assert checked == 4 ** 4 - 1
    assert {sum(c) % 2 for c in itertools.product(range(0, 4), repeat=4) if sum(c)} == {0, 1}
    assert fed_dotplot._exact_median([]) is None
    assert fed_dotplot._exact_median([[4.25, 1]]) == 4.25
    assert fed_dotplot._exact_median([[4.25, 2]]) == 4.25
    assert fed_dotplot._exact_median([[4.0, 1], [4.5, 2]]) == 4.5
    assert fed_dotplot._exact_median([[4.0, 2], [4.5, 2]]) == 4.25


# ======================================================================
# B5 · compute_heat 单调性
# ======================================================================
def test_b5_compute_heat_monotonicity():
    """stories/rank.py:68-77：heat 对独立媒体数 / 篇数单调不减，对年龄单调不增，值域 [0,100]。"""
    statuses = ("new", "developing", "ongoing", None)
    for status in statuses:
        for age in (0, 1, 6, 12, 24, 36, 100):
            for n in (1, 10):
                previous = -math.inf
                for sources in range(0, 31):
                    heat = stories.compute_heat(sources, n, status, age)
                    assert 0.0 <= heat <= 100.0
                    assert heat >= previous - 1e-9, (status, age, n, sources, previous, heat)
                    previous = heat
            for sources in (1, 10):
                previous = -math.inf
                for n in range(0, 61):
                    heat = stories.compute_heat(sources, n, status, age)
                    assert heat >= previous - 1e-9, (status, age, sources, n, previous, heat)
                    previous = heat
            for sources in (1, 10):
                previous = math.inf
                for age_hours in (0, 1, 2, 5, 10, 24, 36, 48, 100):
                    heat = stories.compute_heat(sources, 5, status, age_hours)
                    assert heat <= previous + 1e-9, (status, sources, age_hours, previous, heat)
                    previous = heat
    # 负年龄与越界输入被钳制，不产生 >100 或负值
    assert stories.compute_heat(-3, -9, "new", -5) == stories.compute_heat(0, 0, "new", 0)
    assert stories.compute_heat(999, 999, "new", 0) == 100.0


# ======================================================================
# B6 · 同版次衰减幂等
# ======================================================================
def test_b6_staleness_decay_same_edition_idempotent():
    """stories/rank.py:101-134：同一 generated 调两次，importance / heat / imp 不变。"""
    generated = "2026-11-30T00:00:00Z"

    def rows():
        return [
            {  # 发布 37h：0.6 档
                "id": 0, "scores": {"importance": 50.0, "heat": 0.0},
                "first_seen": "2026-11-28T00:00:00Z", "published_at": "2026-11-28T00:00:00Z",
                "status": "new", "sources_unique": 4, "n": 6, "imp": 5,
            },
            {  # ongoing 且首次出现 40h：取较强档
                "id": 1, "scores": {"importance": 80.0, "heat": 0.0},
                "first_seen": "2026-11-28T08:00:00Z", "published_at": None,
                "status": "ongoing", "sources_unique": 2, "n": 3, "imp": 8,
            },
            {  # 10h 新鲜事件：不打折
                "id": 2, "scores": {"importance": 60.0, "heat": 0.0},
                "first_seen": "2026-11-29T14:00:00Z", "published_at": "2026-11-29T14:00:00Z",
                "status": "developing", "sources_unique": 7, "n": 12, "imp": 6,
            },
        ]

    store = StoryMetaStore()
    batch = rows()
    stories.apply_staleness_decay(batch, generated, store=store)
    assert batch[0]["scores"]["importance"] < 50.0   # 第一次确实打了折，幂等测试才有意义
    assert batch[2]["scores"]["importance"] == 60.0
    snapshot = [(s["scores"]["importance"], s["scores"]["heat"], s["imp"]) for s in batch]
    for _ in range(3):
        stories.apply_staleness_decay(batch, generated, store=store)
        assert [(s["scores"]["importance"], s["scores"]["heat"], s["imp"]) for s in batch] == snapshot


# ======================================================================
# B7 · 关联图不变量与重编号保持
# ======================================================================
def _assert_link_invariants(links, ids, limit):
    seen = set()
    assert len(links) <= limit
    for link in links:
        assert set(link) == {"a", "b", "reason", "kind"}
        assert isinstance(link["a"], int) and isinstance(link["b"], int)
        assert link["a"] != link["b"]
        assert link["a"] in ids and link["b"] in ids
        key = tuple(sorted((link["a"], link["b"])))
        assert key not in seen, "同一对事件出现无向重复"
        seen.add(key)
        assert link["kind"] in config.LINK_KINDS
        assert 0 < len(link["reason"]) <= 30


def test_b7_filter_links_graph_invariants():
    """stories/synthesize.py:145-169：自环 / 越界 / 无向重复 / 非法 kind 全部被清洗。"""
    ids = {0, 1, 2, 3}
    raw = [
        {"a": 0, "b": 1, "reason": " 因果 ", "kind": "cause"},
        {"a": 1, "b": 0, "reason": "无向重复", "kind": "market"},
        {"a": 2, "b": 2, "reason": "自环", "kind": "cause"},
        {"a": 0, "b": 9, "reason": "越界", "kind": "cause"},
        {"a": 0, "b": 2, "reason": "x", "kind": "bogus"},
        {"a": "0", "b": 2, "reason": "字符串端点", "kind": "cause"},
        {"a": 1, "b": 3, "reason": "   ", "kind": "cause"},
        {"a": 2, "b": 3, "reason": "市" * 80, "kind": "market"},
        None,
    ]
    links = stories.filter_links(raw, ids)
    _assert_link_invariants(links, ids, 35)
    assert [tuple(sorted((link["a"], link["b"]))) for link in links] == [(0, 1), (0, 2), (2, 3)]
    assert links[1]["kind"] == "same_thread"       # 非法 kind 回退
    assert len(links[2]["reason"]) == 30           # 超长 reason 截断

    wide_ids = set(range(10))
    many = []
    for i in range(10):
        for j in range(i + 1, 10):
            many.append({"a": i, "b": j, "reason": f"r{i}-{j}", "kind": "cause"})
    assert len(many) == 45
    limited = stories.filter_links(many, wide_ids)
    assert len(limited) == 35
    _assert_link_invariants(limited, wide_ids, 35)

    # 重编号后：端点仍有效、无向键一一对应、kind / reason 逐条保持
    ranked = [
        {"id": 3, "scores": {"importance": 10.0}},
        {"id": 0, "scores": {"importance": 30.0}},
        {"id": 1, "scores": {"importance": 20.0}},
        {"id": 2, "scores": {"importance": 5.0}},
    ]
    old_links = [dict(link) for link in links]
    linked_ids = [set() for _ in old_links]
    for i, link in enumerate(old_links):
        linked_ids[i] = {link["a"], link["b"]}
    objects = {story["scores"]["importance"]: story for story in ranked}
    old_id_of = {importance: story["id"] for importance, story in objects.items()}
    new_links, threads, prev_map = stories._reindex_stories(
        ranked, [dict(link) for link in links], [{"id": "t", "story_ids": [3, 0, 1]}], {3: 7}
    )
    new_ids = {story["id"] for story in ranked}
    _assert_link_invariants(new_links, new_ids, 35)
    assert len(new_links) == len(old_links)
    new_id_of = {old_id_of[importance]: story["id"] for importance, story in objects.items()}
    for old, new, endpoints in zip(old_links, new_links, linked_ids):
        assert new["kind"] == old["kind"] and new["reason"] == old["reason"]
        assert {new["a"], new["b"]} == {new_id_of[endpoint] for endpoint in endpoints}
    assert sorted(ranked[i]["id"] for i in range(4)) == [0, 1, 2, 3]
    assert threads[0]["story_ids"] == sorted(threads[0]["story_ids"])
    assert prev_map == {new_id_of[3]: 7}


# ======================================================================
# B8 · 新旧版次排序键
# ======================================================================
def test_b8_mixed_edition_sort_key_chronology():
    """edition.py:24-36 与 util.js:269 对 am=7 / pm=17 / 00..23 给出同一时序。"""
    assert edition._edition_sort_key("2026-11-24-am") == ("2026-11-24", 7)
    assert edition._edition_sort_key("2026-11-24-pm") == ("2026-11-24", 17)
    assert edition._edition_sort_key("2026-11-24-00") == ("2026-11-24", 0)
    assert edition._edition_sort_key("2026-11-24-06") == ("2026-11-24", 6)
    assert edition._edition_sort_key("2026-11-24-23") == ("2026-11-24", 23)
    assert edition._edition_sort_key("2026-11-24-xx") == ("2026-11-24", -1)

    ids = [
        "2026-11-23-pm", "2026-11-24-am", "2026-11-24-00", "2026-11-24-06",
        "2026-11-24-21", "2026-11-24-pm", "2026-11-25-00",
    ]
    python_order = sorted(ids, key=edition._edition_sort_key, reverse=True)
    assert python_order == [
        "2026-11-25-00", "2026-11-24-21", "2026-11-24-pm", "2026-11-24-am",
        "2026-11-24-06", "2026-11-24-00", "2026-11-23-pm",
    ]
    js = _js_probe()
    assert js["editionOrder"] == python_order
    assert js["editionHours"] == {
        "2026-11-24-am": 7, "2026-11-24-pm": 17, "2026-11-24-00": 0,
        "2026-11-24-06": 6, "2026-11-24-21": 21, "2026-11-23-pm": 17,
        "2026-11-25-00": 0,
    }


# ======================================================================
# B9 · 二元组 Jaccard 去重闸的代数性质
# ======================================================================
def test_b9_bigram_jaccard_symmetry_range_and_monotonicity():
    """edition.py:110-120：J(A,B)=|A∩B|/|A∪B|，对称、值域 [0,1]、同属 C 的子集按基数单调。"""
    alphabet = "甲乙丙丁"
    texts = ["".join(chars) for size in range(0, len(alphabet) + 1)
             for chars in itertools.combinations(alphabet, size)]
    texts += ["甲乙丙丁戊", "甲乙丙", "丙丁"]

    for left, right in itertools.product(texts, repeat=2):
        score = edition.bigram_jaccard(left, right)
        assert 0.0 <= score <= 1.0
        assert score == edition.bigram_jaccard(right, left)

    assert edition.bigram_jaccard("", "任意") == 0.0
    assert edition.bigram_jaccard("同一件事", "同一件事") == 1.0
    assert edition.bigram_jaccard("同一 件事", "同一件事") == 1.0   # 空白归一

    from jworld import kit

    # 定义式：非空时 J(A,B)·|A∪B| == |A∩B|
    for left, right in itertools.product(texts, repeat=2):
        set_left, set_right = kit.bigrams(left), kit.bigrams(right)
        if set_left and set_right:
            union = len(set_left | set_right)
            assert math.isclose(
                edition.bigram_jaccard(left, right) * union,
                len(set_left & set_right), rel_tol=1e-12, abs_tol=1e-12,
            )

    # A ⊆ B ⊆ C 时 J(A,C) ≤ J(B,C)（同属 C 的子集，比值随基数单调）
    for a, b, c in itertools.product(texts, repeat=3):
        set_a, set_b, set_c = kit.bigrams(a), kit.bigrams(b), kit.bigrams(c)
        if set_c and set_a <= set_b <= set_c:
            assert edition.bigram_jaccard(a, c) <= edition.bigram_jaccard(b, c) + 1e-12


# ======================================================================
# B10 · severity 全域性与「核」单字负例
# ======================================================================
def test_b10_severity_totality_and_nuclear_negative_cases():
    """validation/normalizers.py:62-86：severity 全域三值，urgent ⇒ 资格；单字「核」不算核武。"""
    categories = ("conflict", "politics", "economy", "tech", "disaster", "society", "science", "")
    titles = ("", "核", "核心PCE公布", "核武器试验", "边境遭大规模导弹袭击", "强震已致数百人遇难")
    for cat in categories:
        for imp in range(0, 12):
            for title in titles:
                story = {"cat": cat, "imp": imp, "title": title, "brief": ""}
                severity = normalizers.severity_of(story)
                assert severity in ("urgent", "major", "normal")
                assert (severity == "urgent") == normalizers.urgent_eligible(story)

    # 负例：单字「核」、核心 PCE、imp<8、非高危类别
    assert normalizers.severity_of({"cat": "conflict", "imp": 7, "title": "核", "brief": ""}) == "major"
    assert normalizers.severity_of({"cat": "economy", "imp": 9, "title": "核心PCE公布", "brief": ""}) == "major"
    assert normalizers.severity_of({"cat": "politics", "imp": 10, "title": "核", "brief": ""}) == "major"
    assert normalizers.severity_of({"cat": "conflict", "imp": 7, "title": "核武器试验", "brief": ""}) == "major"
    assert not normalizers.urgent_eligible({"cat": "conflict", "imp": 7, "title": "核武器试验", "brief": ""})
    # 正例：高危类别 + imp≥8 + 完整短语
    assert normalizers.severity_of(
        {"cat": "conflict", "imp": 9, "title": "朝鲜进行核试验", "brief": ""}
    ) == "urgent"
    assert normalizers.severity_of(
        {"cat": "disaster", "imp": 9, "title": "印尼海啸", "brief": ""}
    ) == "urgent"
    # 缺字段 / 脏类型不抛异常，退回 normal / major
    for dirty in ({"cat": "conflict"}, {"cat": "conflict", "imp": "9", "title": "核试验"},
                  {"cat": "conflict", "imp": None, "title": None}):
        assert normalizers.severity_of(dirty) in ("major", "normal", "urgent")


# ======================================================================
# B11 · 热度趋势可比性闸
# ======================================================================
def _heat_row(heat):
    return [{"id": 0, "scores": {"heat": heat}}]


def _previous(heat, feeds=("a", "b"), stats_extra=None):
    stats = {"ok_feeds": list(feeds)}
    stats.update(stats_extra or {})
    return {
        "id": "2026-11-29-21", "generated": "2026-11-29T13:00:00Z", "stats": stats,
        "stories": [{"id": 7, "scores": {"heat": heat}}],
    }


def test_b11_heat_trend_comparability_guard():
    """edition.py:240-289：ok_feeds Jaccard ≥ 0.5 才可比；±15% 边界为 flat。"""
    previous = _previous(100.0)

    rows = _heat_row(115.0)
    edition.apply_heat_trend(rows, previous, {0: 7}, ok_feeds=["a", "b"])
    assert rows[0]["scores"]["heat_trend"] == "flat"     # 恰好 +15% → flat
    assert rows[0]["scores"]["heat_delta_pct"] == 15.0

    rows = _heat_row(85.0)
    edition.apply_heat_trend(rows, previous, {0: 7}, ok_feeds=["a", "b"])
    assert rows[0]["scores"]["heat_trend"] == "flat"     # 恰好 -15% → flat
    assert rows[0]["scores"]["heat_delta_pct"] == -15.0

    rows = _heat_row(115.1)
    edition.apply_heat_trend(rows, previous, {0: 7}, ok_feeds=["a", "b"])
    assert rows[0]["scores"]["heat_trend"] == "up"

    rows = _heat_row(84.9)
    edition.apply_heat_trend(rows, previous, {0: 7}, ok_feeds=["a", "b"])
    assert rows[0]["scores"]["heat_trend"] == "down"

    # Jaccard = |{a,b}∩{a,b,c,d}| / |{a,b,c,d}| = 0.5 → 可比
    rows = _heat_row(200.0)
    edition.apply_heat_trend(rows, previous, {0: 7}, ok_feeds=["a", "b", "c", "d"])
    assert rows[0]["scores"]["heat_trend"] == "up"
    # Jaccard = 1/4 = 0.25 → 不可比
    rows = _heat_row(200.0)
    edition.apply_heat_trend(rows, previous, {0: 7}, ok_feeds=["a", "c", "d"])
    assert rows[0]["scores"]["heat_trend"] == "unknown"
    assert rows[0]["scores"]["heat_delta_pct"] is None

    # 旧版次无 ok_feeds：退回 feeds 计数 ±40% 口径（边界 40% 含等号）
    legacy = _previous(100.0)
    legacy["stats"] = {"feeds": 10}
    rows = _heat_row(150.0)
    edition.apply_heat_trend(rows, legacy, {0: 7}, ok_feeds=[f"f{i}" for i in range(15)])
    assert rows[0]["scores"]["heat_trend"] == "unknown"
    rows = _heat_row(150.0)
    edition.apply_heat_trend(rows, legacy, {0: 7}, ok_feeds=[f"f{i}" for i in range(14)])
    assert rows[0]["scores"]["heat_trend"] == "up"      # 恰好 +40% → 可比
    rows = _heat_row(150.0)
    edition.apply_heat_trend(rows, legacy, {0: 7}, ok_feeds=[f"f{i}" for i in range(12)])
    assert rows[0]["scores"]["heat_trend"] == "up"

    # 新事件 / 缺失 / 旧热度为 0 → new / unknown，不给假趋势
    rows = _heat_row(50.0)
    edition.apply_heat_trend(rows, previous, {}, ok_feeds=["a", "b"])
    assert rows[0]["scores"]["heat_trend"] == "new"
    rows = _heat_row(50.0)
    edition.apply_heat_trend(rows, _previous(0.0), {0: 7}, ok_feeds=["a", "b"])
    assert rows[0]["scores"]["heat_trend"] == "unknown"


# ======================================================================
# B12–B15 / A10–A12 · Node 纯函数（一次 node 调用跑完全部）
# ======================================================================
_JS_PROBE = r"""
const L = await import(process.argv[1]);
const U = await import(process.argv[2]);
const T = await import(process.argv[3]);
const C = await import(process.argv[4]);
const fontOf = (fs, wt) => `${wt} ${fs}px mock`;
const measure = (text, font) => {
  const fs = Number(/ (\d+(?:\.\d+)?)px /.exec(` ${font} `)?.[1] || 12);
  return [...String(text)].length * fs * 0.42;
};

// B12：overlapR / segSeg 对称
const rects = [];
for (let i = 0; i < 6; i++) for (let j = 0; j < 6; j++) {
  rects.push({ x: i * 3 - 2, y: j * 2 - 1, w: (i + j) % 5, h: (i * j) % 4 });
}
let rectSymmetry = true;
for (const a of rects) for (const b of rects) {
  if (L.overlapR(a, b) !== L.overlapR(b, a)) rectSymmetry = false;
}
const segs = [];
for (let i = 0; i < 7; i++) segs.push([{ x: i, y: i * 2 }, { x: i * 3 - 1, y: i + 4 }]);
let segSymmetry = true;
for (const [a, b] of segs) for (const [c, d] of segs) {
  if (L.segSeg(a, b, c, d) !== L.segSeg(c, d, a, b)) segSymmetry = false;
}

// B13：clipTitle 按 Unicode 码点计长，不超 n
const clipCases = [
  "测试😀标题abcdefg，结束",
  "COP31未达成协议 欧盟拒绝签字",
  "🎯🎯🎯🎯🎯🎯🎯🎯🎯🎯🎯🎯🎯🎯🎯🎯🎯🎯🎯🎯",
  "短",
  "𠮷𠮷𠮷𠮷𠮷𠮷𠮷𠮷𠮷𠮷𠮷𠮷",
];
let clipBound = true;
for (const s of clipCases) for (let n = 5; n <= 24; n++) {
  if ([...L.clipTitle(s, n)].length > n) clipBound = false;
}

// B14 / A12：splitHeadline 三分量拼接等于 trim 后原文
const splitCases = ["首句。其余", "；开头", "只有一句", "a。b；c。d", " 前后空白。中间 ", ""];
let splitIdentity = true;
for (const s of splitCases) {
  const [a, p, b] = T.splitHeadline(s);
  if (`${a}${p}${b}` !== s.trim()) splitIdentity = false;
}

// B15：往期版次严格隔离（latest=false 或快轨失效 → 原样返回）
const cal = {
  economic: [{ id: "e1", title: "原", status: "upcoming", release_at: "2026-11-30T02:00:00Z" }],
  earnings: [],
};
const live = {
  schema: 1, asof: "2026-11-30T01:00:00Z",
  economic: [{ id: "e1", status: "released", actual: "1.0" }], earnings: [],
};
const nowMs = Date.parse("2026-11-30T01:30:00Z");
const past = C.mergeCalendar(cal, live, { latest: false, nowMs });
const stale = C.mergeCalendar(cal, { ...live, asof: "2026-11-30T05:00:00Z" }, { latest: true, nowMs });
const latest = C.mergeCalendar(cal, live, { latest: true, nowMs });

// A10：角点到角点穿透
const cornerPierce = L.segRect({ x: -5, y: -5 }, { x: 10, y: 10 }, { x: 0, y: 0, w: 10, h: 10 });

// B8：版次排序
const editionIds = [
  "2026-11-23-pm", "2026-11-24-am", "2026-11-24-00", "2026-11-24-06",
  "2026-11-24-21", "2026-11-24-pm", "2026-11-25-00",
];
const editionOrder = editionIds.slice().sort((a, b) => U.editionSortKey(b) - U.editionSortKey(a));
const editionHours = Object.fromEntries(editionIds.map((id) => [id, U.editionSlot(id)?.sortHour ?? null]));

// A11：286×289 拥挤视口下仍尽力出满 5 张卡、坐标有限
const V = { x0: 0, y0: 0, x1: 286, y1: 289 };
const anchors = [[143, 144], [145, 146], [141, 148], [146, 142], [144, 145]].map(([x, y], i) => ({
  s: { id: i + 1, title: `第${i + 1}件全球大事发生在很密集的地方`, cat: "politics", place: "测试地" },
  p: { x, y, a: 1 },
}));
const cards = L.layoutCards(anchors, V, [{ x: 60, y: 60, w: 80, h: 40 }], { measure, fontOf });
const layoutFinite = cards.every((c) => ["x", "y", "w", "h"].every((k) => Number.isFinite(c.b[k])) && c.b.w > 0 && c.b.h > 0);

console.log(JSON.stringify({
  rectSymmetry, segSymmetry, clipBound, splitIdentity,
  pastIsolated: past === cal && JSON.stringify(past) === JSON.stringify(cal),
  staleIsolated: JSON.stringify(stale) === JSON.stringify(cal),
  latestMerged: latest !== cal && latest.economic[0].status === "released",
  cornerPierce, editionOrder, editionHours,
  layoutCards: cards.length, layoutFinite,
}));
"""


def _js_probe():
    """单次 node 探测结果（会话级缓存，避免每个测试都拉起一个 node）。"""
    global _JS_CACHE
    if _JS_CACHE is None:
        if NODE is None:
            pytest.skip("需要 node 跑前端纯函数")
        result = subprocess.run(
            [NODE, "--input-type=module", "-e", _JS_PROBE,
             (WEB_JS / "map" / "layout.js").as_uri(),
             (WEB_JS / "util.js").as_uri(),
             (WEB_JS / "mobile-tabs.js").as_uri(),
             (WEB_JS / "livecal.js").as_uri()],
            capture_output=True, text=True, timeout=30, check=False,
        )
        assert result.returncode == 0, result.stderr
        _JS_CACHE = json.loads(result.stdout)
    return _JS_CACHE


_JS_CACHE = None


def test_b12_js_overlap_and_segment_symmetry():
    """layout.js:25-31：overlapR / segSeg 对调参数结果不变。"""
    js = _js_probe()
    assert js["rectSymmetry"] is True
    assert js["segSymmetry"] is True


def test_b13_js_clip_title_unicode_codepoint_bound():
    """layout.js:9-14：clipTitle 输出按码点计长 ≤ n（emoji / 代理对不炸开）。"""
    assert _js_probe()["clipBound"] is True


def test_b14_js_split_headline_trimmed_concatenation_identity():
    """mobile-tabs.js:24-29：a + p + b == text.trim()，切分不丢字符。"""
    assert _js_probe()["splitIdentity"] is True


def test_b15_js_merge_calendar_past_edition_isolation():
    """livecal.js:55-63：往期版次与失效快轨一律原样返回，只有最新版次吸收快轨。"""
    js = _js_probe()
    assert js["pastIsolated"] is True
    assert js["staleIsolated"] is True
    assert js["latestMerged"] is True


# ======================================================================
# A1–A14 · 形式化反例回归（A1–A10、A14 已全部修复翻绿；A11–A13 固化真实契约）
# ======================================================================
def test_counterexample_a1_gate_fallback_convergence():
    doc = {
        "generated": "2026-11-30T00:00:00Z", "data": {}, "stats": {}, "headline": "",
        "stories": [{
            "id": 1, "title": "重磅消息：央行宣布降息。", "brief": "重磅消息满天飞。",
            "tier": "brief", "severity": "major", "cat": "economy", "imp": 6,
        }],
        "links": [], "threads": [],
    }
    report = apply_fact_gate(doc, client=None)
    story = doc["stories"][0]
    assert report["residual"] == 0
    assert "重磅" not in story["title"]
    assert "重磅" not in story["brief"]


def test_counterexample_a2_negation_predicate_scope():
    facts_view = {"near_inverted": False, "fx": {}, "volume": None, "team": "off", "lines": []}
    cases = [
        "不是汇金的国家队进场。",
        "不看好股市的国家队护盘。",
        "不是因为收益率倒挂才降息。",
    ]
    for sentence in cases:
        assert find_violations(sentence, facts_view, frozenset()), sentence
    # 真否定不能被误伤
    for sentence in ("没有国家队护盘。", "国家队未护盘。", "美债收益率未倒挂。"):
        assert not find_violations(sentence, facts_view, frozenset()), sentence


def test_counterexample_a3_fed_norm_probs_exact_sum_100():
    keys = ("cut_50p", "cut_25", "hold", "hike_25", "hike_50p")
    bp = {"cut_50p": -50, "cut_25": -25, "hold": 0, "hike_25": 25, "hike_50p": 50}
    for weights in ((1, 1, 1, 1, 2), (1, 2, 3, 2, 1), (0, 0, 1, 1, 1)):
        probs = _norm_probs(dict(zip(keys, weights)))
        assert probs is not None
        # 值域是 0.1 的整数倍：在十分位整数域上严格等于 1000，浮点求和按 0.1 精度核对
        assert round(sum(probs.values()), 1) == 100.0
        consensus = max(keys, key=lambda key: (probs[key], -abs(bp[key])))
        hawkish = sum(probs[key] for key in keys if bp[key] > bp[consensus])
        centre = sum(probs[key] for key in keys if bp[key] == bp[consensus])
        dovish = sum(probs[key] for key in keys if bp[key] < bp[consensus])
        assert round(hawkish + centre + dovish, 1) == 100.0


def test_counterexample_a4_parse_num_scientific_and_units():
    assert calendar_live.surprise(1e-5, 0.002) == "miss"     # 1e-5 < 0.002
    assert calendar_live.surprise(1e20, 2e19) == "beat"      # 1e20 > 2e19
    assert calendar_live.surprise("0.3M", "300K") == "inline"  # 0.3M == 300K


def test_counterexample_a5_turnover_conservation_and_zero_prev():
    inconsistent = facts._fact_volume_trend({
        "session": "closed", "turnover_bn": 100.0, "prev_turnover_bn": 50.0, "turnover_delta_bn": -10.0,
    })
    assert inconsistent["delta_bn"] == 50.0
    assert inconsistent["state"] == "up"

    zero = facts._fact_volume_trend({
        "session": "closed", "turnover_bn": 0.0, "prev_turnover_bn": 0.0, "turnover_delta_bn": 0.0,
    })
    assert zero["state"] != "down"


def test_counterexample_a6_spread_3m10y_requires_3m_tenor():
    fact = facts._fact_yield_curve({"US": {"curve": [["1Y", 1, 5.0], ["10Y", 10, 4.0]]}})
    assert fact["spread_3m10y_bp"] is None
    # 有真 3M 时仍然要算
    real = facts._fact_yield_curve({"US": {"curve": [["3M", 0.25, 5.0], ["10Y", 10, 4.0]]}})
    assert real["spread_3m10y_bp"] == -100


def test_counterexample_a7_fx_zero_denom_no_crash():
    usd = [
        {"code": "CNY", "rate": 7.1, "change_pct": 1.0},
        {"code": "EUR", "rate": 1.1, "change_pct": -100.0},   # 1 + (-100)/100 = 0
        {"code": "GBP", "rate": 0.0, "change_pct": -100.0},   # rate = 0
        {"code": "JPY", "rate": 150.0, "change_pct": -100.0},
    ]
    cny = _fx_cny(usd)      # 不得抛 ZeroDivisionError
    pairs = _fx_pairs(usd)  # 同上
    assert "USD" in {row["code"] for row in cny}
    for row in cny:
        assert row["change_pct"] is None or math.isfinite(row["change_pct"])
    for row in pairs:
        assert row["change_pct"] is None or math.isfinite(row["change_pct"])


def test_counterexample_a8_staleness_decay_path_equivalence():
    first_seen = published = "2026-11-28T00:00:00Z"
    gen_25h = "2026-11-29T01:00:00Z"
    gen_37h = "2026-11-29T13:00:00Z"

    def run(schedule):
        rows = [{
            "id": 0, "scores": {"importance": 0.3, "heat": 0.0},
            "first_seen": first_seen, "published_at": published,
            "status": "new", "sources_unique": 3, "n": 5, "imp": 3,
        }]
        store = StoryMetaStore()
        for generated in schedule:
            stories.apply_staleness_decay(rows, generated, store=store)
        return rows[0]["scores"]["importance"]

    direct = run([gen_37h])
    assert direct == 0.2
    assert run([gen_25h, gen_37h]) == direct == 0.2


def test_counterexample_a9_normalize_threads_disjoint_membership():
    raw = [
        {"id": "t1", "name": "甲", "ids": [1, 2]},
        {"id": "t2", "name": "乙", "ids": [2, 3]},
    ]
    threads = stories.normalize_threads(raw, {1, 2, 3}, [])
    seen = [sid for thread in threads for sid in thread["story_ids"]]
    assert len(seen) == len(set(seen)), "同一事件出现在多条主线"
    assert set(seen) == {1, 2, 3}, "去重不能丢事件"


def test_counterexample_a10_segrect_corner_to_corner_pierce():
    assert _js_probe()["cornerPierce"] is True


def test_counterexample_a11_best_effort_layout_congested_viewport():
    """A11：286×289 视口下不追求零重叠，但必须尽力出满 5 张卡且坐标有限。"""
    js = _js_probe()
    assert js["layoutCards"] == 5
    assert js["layoutFinite"] is True


def test_counterexample_a12_split_headline_trimmed_identity():
    """A12：splitHeadline 对首尾空白安全，三分量拼接恒等于 trim 后原文。"""
    assert _js_probe()["splitIdentity"] is True


def test_counterexample_a13_imp_from_importance_pigeonhole_non_strict_monotonicity():
    """A13：0–100 → 1–10 是鸽笼映射，只能保证非严格单调，不能保证严格单调。"""
    mapping = [stories.imp_from_importance(value) for value in range(0, 101)]
    assert all(1 <= imp <= 10 for imp in mapping)
    assert mapping[0] == 1 and mapping[100] == 10 and mapping[50] == 5
    for left, right in zip(mapping, mapping[1:]):
        assert left <= right
    # 鸽笼：101 个输入最多 10 个取值，必然有碰撞
    assert len(set(mapping)) <= 10
    assert any(left == right for left, right in zip(mapping, mapping[1:]))


def test_counterexample_a14_dirty_future_close_and_first_seen_monotonic():
    at = datetime(2026, 11, 27, 10, 0, tzinfo=timezone.utc)
    rows = basis.index_rows_at({"indices": [{
        "id": "dji", "session": "close", "bj_time": "2099-01-01 05:00",
        "trade_date": "2026-11-27", "price": 1.0,
    }]}, at)
    stamp = datetime.strptime(rows[0]["bj_time"], "%Y-%m-%d %H:%M").replace(tzinfo=basis._BJ)
    assert stamp <= at.astimezone(basis._BJ)

    stories_rows = [{"id": 1}]
    edition.apply_first_seen(
        stories_rows,
        {"id": "2026-11-30-06", "generated": "2026-11-30T00:00:00Z",
         "stories": [{"id": 0, "first_seen": "2099-01-01T00:00:00Z"}]},
        {1: 0},
        "2026-11-30T01:00:00Z",
    )
    assert stories_rows[0]["first_seen"] <= "2026-11-30T01:00:00Z"


# ======================================================================
# Phase 3 对抗式审查回归守卫（防止优化引入任何语义退化）
# ======================================================================
def test_review_cluster_merge_expands_blocking_keys_for_transitive_bridge():
    """cluster.py：A-B 合并且代表切到 B 后，必须扩张块键并重排候选，避免漏并 B-C。"""
    from jworld import cluster

    items = [
        {"title": "Alpha Beta Gamma", "summary": "", "source": "S1", "zh": False, "hours_ago": 5.0},
        {"title": "Alpha Beta Gamma Omega Sigma Tau", "summary": "", "source": "S2", "zh": True, "hours_ago": 1.0},
        {"title": "Omega Sigma Tau", "summary": "", "source": "S3", "zh": False, "hours_ago": 2.0},
    ]
    # 三个完全正交的单位向量，强制完全依赖簇级近重复合并路径验证传递桥接
    eye = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    fake_embedder = type("FakeEmbedder", (), {"embed": staticmethod(lambda texts: eye[: len(texts)])})()
    res = cluster.cluster_items(items, embedder=fake_embedder)
    assert [sorted(c["ids"]) for c in res["clusters"]] == [[0, 1, 2]]


def test_review_calendar_surprise_unit_quantum_and_nonfinite_guard():
    """calendar_live.py：K/M/B 按真实量纲末位做四舍五入量子；溢出科学计数不崩溃。"""
    assert calendar_live.surprise("219.6K", "220K") == "inline"
    assert calendar_live.surprise("219.4K", "220K") == "miss"
    assert calendar_live.surprise("250K", "0.3M") == "inline"
    assert calendar_live.surprise("0.3M", "300K") == "inline"
    assert calendar_live.surprise("0.4M", "300K") == "beat"
    assert calendar_live.surprise("1e999", "1e999") is None
    assert calendar_live.surprise("1e999", "10") is None


def test_review_incremental_index_prunes_deleted_editions(tmp_path):
    """edition.py：增量刷新 index.json 必须剔除 editions/ 中已不存在的陈旧条目。"""
    (tmp_path / "editions").mkdir()
    edition.atomic_write_json(
        tmp_path / "index.json",
        [{"id": "2026-10-01-00", "generated": "2026-10-01T00:00:00Z", "headline": "旧", "stories": 1}],
    )
    doc = {
        "version": 1, "id": "2026-11-30-12", "edition_type": "pm",
        "generated": "2026-11-30T04:00:00Z", "headline": "新", "stories": [], "links": [], "threads": [],
    }
    edition.save(tmp_path, doc)
    idx = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    assert [row["id"] for row in idx] == ["2026-11-30-12"]


def test_review_a2_adverbial_predicate_negation_not_false_positive():
    """validation/rules.py：主句谓语否定 + 比喻状语不得误报；定语否定仍须拦截。"""
    facts_view = {"near_inverted": False, "fx": {}, "volume": None, "team": "off", "lines": []}
    assert not find_violations("国家队并没有如传言所说的那样进场。", facts_view, frozenset())
    assert find_violations("不是汇金的国家队进场。", facts_view, frozenset())
    assert find_violations("不看好股市的国家队护盘。", facts_view, frozenset())


def test_review_geo_gaza_maps_to_valid_psx_feature():
    """geo.py：加沙映射到 countries.json 中真实存在的 PSX，不再落空到 PSE。"""
    from jworld.geo import default_geo

    g = default_geo()
    assert g.iso_for_text("加沙停火协议进展") == "PSX"
    assert g.has("PSX") is True
