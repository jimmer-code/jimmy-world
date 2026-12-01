"""美国经济基本面数据层：圣路易斯联储 FRED 公开 CSV（免注册、免 key）。
只做确定性换算（同比 / 环比 / 月度增量 / 单位换算），不做好坏判断；
单项抓不到就跳过，全部失败返回 None（runner 会回退上一版）。
"""
from __future__ import annotations
import csv
import io
import sys
from datetime import date, datetime, timedelta, timezone
from .base import _log, _number, _pkg_attr, get
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd={start}"
FRED_PAGE = "https://fred.stlouisfed.org/series/{sid}"
# FRED 的 CDN 会挂起浏览器式 UA（全局 UA）的 CSV 请求，用 urllib 自己的默认 UA 才放行
FRED_HEADERS = {"User-Agent": f"Python-urllib/{sys.version_info[0]}.{sys.version_info[1]}"}
# (id, FRED 序列, 中文名, 变换, 单位, 频率, 小数位, 缩放)
#   变换：level 原值 / yoy 同比 % / mom 环比 % / diff 较上期增量
#   缩放：原值除以它再展示（PAYEMS 千人 → 万人 ÷10；ICSA 人 → 万人 ÷10000）
SERIES = (
    ("cpi", "CPIAUCSL", "CPI 同比", "yoy", "%", "M", 1, 1),
    ("core_cpi", "CPILFESL", "核心 CPI 同比", "yoy", "%", "M", 1, 1),
    ("core_pce", "PCEPILFE", "核心 PCE 同比", "yoy", "%", "M", 1, 1),
    ("unemployment", "UNRATE", "失业率", "level", "%", "M", 1, 1),
    ("payrolls", "PAYEMS", "非农新增就业", "diff", "万人", "M", 1, 10),
    ("jobless_claims", "ICSA", "初请失业金人数", "level", "万人", "W", 1, 10000),
    ("gdp", "A191RL1Q225SBEA", "实际 GDP 增速", "level", "%", "Q", 1, 1),
    ("retail_sales", "RSAFS", "零售销售环比", "mom", "%", "M", 1, 1),
    ("mortgage30", "MORTGAGE30US", "30 年房贷利率", "level", "%", "W", 2, 1),
    ("sentiment", "UMCSENT", "密歇根消费者信心", "level", "", "M", 1, 1),
)
SPARK_N = {"M": 24, "W": 26, "Q": 12}
LOOKBACK_DAYS = 4 * 366  # 同比要多 12 个月，24 个月走势再往前留余量
def parse_fred_csv(raw) -> list[tuple[str, float]]:
    """FRED fredgraph.csv → [(YYYY-MM-DD, value)]，跳过缺失值「.」与坏行。"""
    text = raw.decode("utf-8-sig", "replace") if isinstance(raw, bytes) else str(raw or "")
    rows = list(csv.reader(io.StringIO(text)))
    out = []
    for row in rows[1:]:
        if len(row) < 2: continue
        value = _number(row[1])
        if value is None or len(row[0]) != 10: continue
        out.append((row[0], float(value)))
    return out
def _year_ago(day: str) -> str:
    d = date.fromisoformat(day)
    return d.replace(year=d.year - 1).isoformat()
def transform(obs: list[tuple[str, float]], how: str) -> list[tuple[str, float]]:
    if how == "level": return list(obs)
    if how == "yoy":
        by_day = dict(obs)
        return [(d, (v / by_day[_year_ago(d)] - 1) * 100) for d, v in obs if by_day.get(_year_ago(d))]
    pairs = list(zip(obs, obs[1:]))
    if how == "mom": return [(d, (v / pv - 1) * 100) for (_, pv), (d, v) in pairs if pv]
    if how == "diff": return [(d, v - pv) for (_, pv), (d, v) in pairs]
    raise ValueError(how)
def _yoy_gap_note(obs: list[tuple[str, float]], raw_day: str, day: str) -> str:
    """原始序列比同比新一期以上（去年同期缺值算不出同比）：说明为何同比停在更早月份，能算就附最新月环比。"""
    by_day = dict(obs)
    raw, shown = date.fromisoformat(raw_day), date.fromisoformat(day)
    shown_zh = f"{shown.month}月" if shown.year == raw.year else f"{shown.year}年{shown.month}月"
    note = f"{raw.month}月因{raw.year - 1}年同期缺值无同比，暂示{shown_zh}同比"
    prev = by_day.get((raw.replace(day=1) - timedelta(days=1)).replace(day=1).isoformat())
    return note + (f"；{raw.month}月环比{(by_day[raw_day] / prev - 1) * 100:+.2f}%" if prev else "")
def build_item(spec, obs: list[tuple[str, float]]) -> dict | None:
    key, sid, name, how, unit, freq, digits, scale = spec
    series = [(d, round(v / scale, digits)) for d, v in transform(obs, how)]
    if len(series) < 2: return None
    (_, prev), (day, value) = series[-2], series[-1]
    gap = how == "yoy" and obs[-1][0] > day
    return {
        "id": key,
        "series": sid,
        "name": name,
        "value": value,
        "prev": prev,
        "change": round(value - prev, digits),
        "unit": unit,
        "freq": freq,
        "period": day,  # 该观测值所属期的起始日（月度 = 当月 1 日，季度 = 季初，周度 = 周六截止日）
        "spark": [v for _, v in series[-SPARK_N[freq]:]],
        "url": FRED_PAGE.format(sid=sid),
        **({"latest_raw_period": obs[-1][0], "note": _yoy_gap_note(obs, obs[-1][0], day)} if gap else {}),
    }
def us_macro(now: datetime | None = None) -> dict | None:
    now = now or datetime.now(timezone.utc)
    start = (now - timedelta(days=LOOKBACK_DAYS)).date().isoformat()
    fetch = _pkg_attr("get", get)
    items, failures = [], 0
    for spec in SERIES:
        try:
            item = build_item(spec, parse_fred_csv(fetch(FRED_CSV.format(sid=spec[1], start=start), timeout=30, headers=FRED_HEADERS)))
        except Exception as exc:
            failures += 1
            _log(f"  layers: us_macro {spec[1]} 失败 {type(exc).__name__}: {exc}")
            if failures >= 3 and not items: break  # FRED 整体不通：别再一项项等超时
            continue
        if item:
            items.append(item)
    if not items: return None
    return {
        "asof": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "source": "fred",
        "source_label": "圣路易斯联储 FRED",
        "items": items,
    }
