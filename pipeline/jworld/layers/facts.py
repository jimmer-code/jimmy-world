"""确定性事实层：只从已抓好的数据派生事实，无网络与 LLM 依赖。"""

from __future__ import annotations

from datetime import timedelta

from .. import calendar_live
from .base import _number
from .basis import _SESSION_ZH, basis_tag

# ------------------------------------------------------------------
# 确定性事实层：全部纯 Python 从已抓好的数据算出，LLM 只能引用、不许自己推。
def _fmt_yi(value: float) -> str:
    """成交额中文写法：≥1 万亿用万亿元，否则亿元。"""
    if abs(value) >= 10000:
        return f"{value / 10000:.2f} 万亿元"
    return f"{value:.0f} 亿元"


def _fmt_num(value) -> str:
    number = _number(value)
    return f"{number:.4f}".rstrip("0").rstrip(".") if number is not None else "—"


def _fact_move_text(name: str, change_pct, price, unit: str | None = None) -> str:
    """统一「X 上涨/下跌/持平 Y% 至 Z 单位」句式，缺失涨跌幅时只报价格。"""
    chg = _number(change_pct)
    suffix = f" {unit}" if unit else ""
    if chg is None:
        return f"{name}报 {_fmt_num(price)}{suffix}"
    if chg > 0:
        return f"{name}上涨 {chg:g}% 至 {_fmt_num(price)}{suffix}"
    if chg < 0:
        return f"{name}下跌 {abs(chg):g}% 至 {_fmt_num(price)}{suffix}"
    return f"{name}持平，报 {_fmt_num(price)}{suffix}"


def _fact_volume_trend(ashare: dict | None) -> dict:
    row = ashare or {}
    turnover = _number(row.get("turnover_bn"))
    prev = _number(row.get("prev_turnover_bn"))
    delta = _number(row.get("turnover_delta_bn"))
    if delta is None and turnover is not None and prev is not None:
        delta = round(turnover - prev, 2)
    base = {"turnover_bn": turnover, "prev_turnover_bn": prev, "delta_bn": delta}
    if turnover is None or prev is None or delta is None:
        return {"state": "unknown", **base,
                "text": "成交额数据缺失：禁止判断放缩量"}
    if row.get("session") not in ("closed", "prev_close"):   # prev_close = 上一交易日已收盘数据，可比
        return {"state": "unknown", **base,
                "text": f"当前非收盘状态（session={row.get('session')}）：盘中成交额与上一交易日全天不可比，禁止判断放缩量"}
    if prev > 0 and abs(delta / prev) < 0.01:
        return {"state": "flat", **base,
                "text": f"两市成交 {_fmt_yi(turnover)}，与上一交易日基本持平"}
    if delta > 0:
        return {"state": "up", **base,
                "text": f"两市成交 {_fmt_yi(turnover)}，较上一交易日放量 {abs(delta):.0f} 亿元"}
    return {"state": "down", **base,
            "text": f"两市成交 {_fmt_yi(turnover)}，较上一交易日缩量 {abs(delta):.0f} 亿元"}


def _fact_national_team(ashare: dict | None) -> dict:
    nt = (ashare or {}).get("national_team")
    if not isinstance(nt, dict):
        return {"state": "unknown", "date": None, "p": None, "title": None,
                "text": "国家队数据缺失：禁止判断今日是否进场"}
    level, title = nt.get("level"), nt.get("title")
    p = _number(nt.get("p"))
    prob = f"{p:.2f}" if p is not None else "未知"
    base = {"date": nt.get("date"), "p": p, "title": title}
    if nt.get("date") and (ashare or {}).get("trade_date") and nt.get("date") != ashare.get("trade_date"):
        return {"state": "unknown", **base,
                "text": f"国家队数据日期为 {nt.get('date')}，非今日：禁止判断今日是否进场"}
    texts = {
        "on": f"今日国家队确认进场（panel 判断：{title}，概率 {prob}）",
        "likely": f"今日疑似国家队进场（panel 判断：{title}，概率 {prob}）",
        "maybe": f"今日国家队或有轻微进场迹象（panel 判断：{title}，概率 {prob}）",
        "off": f"今日未见国家队明显进场（panel 判断：{title}，概率 {prob}）",
    }
    if level not in texts:
        return {"state": "unknown", **base,
                "text": "国家队判断数据不完整：禁止断言今日是否进场"}
    return {"state": level, **base, "text": texts[level]}


_TENOR_LABELS = {0.25: "3个月", 1: "1年", 2: "2年", 3: "3年", 5: "5年", 7: "7年",
                 10: "10年", 20: "20年", 30: "30年"}


def _curve_map(country: dict | None) -> dict:
    return {years: value for _, years, value in ((country or {}).get("curve") or [])
            if _number(value) is not None}


def _fact_yield_curve(yields: dict | None) -> dict:
    us = _curve_map((yields or {}).get("US"))

    def y(tenor):
        return us.get(tenor)

    short = min((t for t in us if t <= 1), default=None)  # 最短的 ≤1Y 期限（通常 3M）
    near_3m2y = short is not None and y(2) is not None and y(short) > y(2)
    near_2y10y = y(2) is not None and y(10) is not None and y(2) > y(10)
    near_inverted = near_3m2y or near_2y10y
    far_20y30y = y(20) is not None and y(30) is not None and y(20) > y(30)
    far_10y30y = y(10) is not None and y(30) is not None and y(10) > y(30)
    far_inverted = far_20y30y or far_10y30y
    spread_2s10s = round((y(10) - y(2)) * 100) if y(2) is not None and y(10) is not None else None
    short_val = y(0.25) if y(0.25) is not None else (y(short) if short is not None else None)
    spread_3m10y = round((y(10) - short_val) * 100) if y(10) is not None and short_val is not None else None
    cn = _curve_map((yields or {}).get("CN"))
    cn_us = round((cn.get(10) - y(10)) * 100) if cn.get(10) is not None and y(10) is not None else None
    base = {"near_inverted": near_inverted, "far_inverted": far_inverted,
            "spread_2s10s_bp": spread_2s10s, "spread_3m10y_bp": spread_3m10y,
            "cn_us_10y_bp": cn_us}
    if y(10) is None:
        return {"shape": "unknown", **base,
                "text": "美债收益率数据不足：禁止判断曲线形态"}
    if near_inverted:
        parts = []
        if near_3m2y:
            parts.append(f"{_TENOR_LABELS.get(short, '短端')}高于2年")
        if near_2y10y:
            parts.append("2年高于10年")
        return {"shape": "near_inverted", **base,
                "text": f"美债曲线近端倒挂（{'，'.join(parts)}）"}
    near_note = f"美债曲线近端未倒挂（2年–10年 {spread_2s10s:+d}bp）" if spread_2s10s is not None else "美债曲线近端未倒挂"
    if far_inverted:
        detail = "20年高于30年" if far_20y30y else "10年高于30年"
        return {"shape": "far_inverted", **base,
                "text": f"{near_note}，超长端{detail}"}
    return {"shape": "normal", **base, "text": f"{near_note}，曲线形态正常"}


def _fact_fx(fx: dict | None) -> list[dict]:
    out = []
    for pair in ((fx or {}).get("pairs") or []):
        if not isinstance(pair, dict):
            continue
        out.append({"pair": pair.get("pair"), "rate": pair.get("rate"),
                    "change_pct": pair.get("change_pct"),
                    "text": _fact_move_text(pair.get("name") or pair.get("pair") or "",
                                            pair.get("change_pct"), pair.get("rate"))})
    return out


def _fact_commodities(markets: dict | None) -> list[dict]:
    out = []
    for row in ((markets or {}).get("commodities") or []):
        if not isinstance(row, dict):
            continue
        # Henry Hub 是美国天然气，文案里必须写死，禁止被称作欧洲天然气
        display = "美国 Henry Hub 天然气" if row.get("id") == "natgas" else (row.get("name") or row.get("id") or "")
        out.append({"id": row.get("id"), "name": row.get("name"), "price": row.get("price"),
                    "change_pct": row.get("change_pct"),
                    "text": _fact_move_text(display, row.get("change_pct"), row.get("price"), row.get("unit"))})
    return out


def _fact_indices(markets: dict | None) -> list[dict]:
    """主要股指行情 + 交易日 + 盘中/收盘口径。写稿引用涨跌必须带上括号里的口径，不得把不同交易日混称同日。"""
    out = []
    for row in ((markets or {}).get("indices") or []):
        if not isinstance(row, dict) or row.get("price") is None:
            continue
        day = str(row.get("trade_date") or "")
        session = row.get("session")
        tag = basis_tag(row)
        tag = f"（{tag}）" if tag else ""
        name = str(row.get("name") or row.get("id") or "")
        out.append({"id": row.get("id"), "name": name, "price": row.get("price"), "change_pct": row.get("change_pct"),
                    "trade_date": day or None, "session": session, "bj_time": row.get("bj_time"), "basis": tag.strip("（）"),
                    "text": _fact_move_text(name, row.get("change_pct"), row.get("price"), "点") + tag})
    return out


def _fact_macro_releases(cal: dict | None, limit: int = 6) -> list[dict]:
    """前 12h 内已公布的高影响宏观数据 → 可直接写进正文的中文陈述（数值原样引用，不做判断）。"""
    if not isinstance(cal, dict):
        return []
    asof = calendar_live.parse_iso(cal.get("asof"))
    out = []
    for row in cal.get("economic") or []:
        if not isinstance(row, dict) or row.get("status") != "released" or row.get("impact") != "high":
            continue
        when = calendar_live.parse_iso(row.get("release_at"))
        actual = str(row.get("actual") or "").strip()
        if when is None or not actual or (asof and not (asof - timedelta(hours=12) <= when <= asof)):
            continue
        country = str(row.get("country_zh") or "").strip()
        title = str(row.get("title") or "").strip()
        name = title if not country or title.startswith(country) else country + title
        forecast = str(row.get("forecast") or "").strip()
        previous = str(row.get("previous") or "").strip()
        text = f"{name}公布 {actual}"
        if row.get("surprise_zh") and forecast:
            text += f"，{row['surprise_zh']} {forecast}"
        if previous:
            text += f"（前值 {previous}）"
        out.append({"id": row.get("id"), "release_at": row.get("release_at"), "country_zh": country, "title": title,
                    "actual": actual, "forecast": forecast or None, "previous": previous or None,
                    "surprise": row.get("surprise"), "text": text})
    out.sort(key=lambda x: x["release_at"], reverse=True)
    return out[:limit]


def compute_derived_facts(data: dict | None) -> dict:
    """从一整份数据层 dict 算出 derived_facts（data 即 fetch_layers 的返回）。"""
    data = data or {}
    return {
        "ashare_volume_trend": _fact_volume_trend(data.get("ashare")),
        "ashare_national_team": _fact_national_team(data.get("ashare")),
        "us_yield_curve": _fact_yield_curve(data.get("yields")),
        "fx_facts": _fact_fx(data.get("fx")),
        "commodity_facts": _fact_commodities(data.get("markets")),
        "index_facts": _fact_indices(data.get("markets")),
        "macro_releases": _fact_macro_releases(data.get("calendar")),
    }
