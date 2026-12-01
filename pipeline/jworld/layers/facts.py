"""确定性事实层：只从已抓好的数据派生事实，无网络与 LLM 依赖。"""
from __future__ import annotations
from datetime import timedelta
from .. import calendar_live
from .base import _number
from .basis import basis_tag
def _fmt_yi(value: float) -> str:
    """成交额中文写法：≥1 万亿用万亿元，否则亿元。"""
    return f"{value / 10000:.2f} 万亿元" if abs(value) >= 10000 else f"{value:.0f} 亿元"
def _fmt_num(value) -> str:
    number = _number(value)
    return f"{number:.4f}".rstrip("0").rstrip(".") if number is not None else "—"
def _fact_move_text(name: str, change_pct, price, unit: str | None = None) -> str:
    """统一「X 上涨/下跌/持平 Y% 至 Z 单位」句式，缺失涨跌幅时只报价格。"""
    chg, suffix = _number(change_pct), f" {unit}" if unit else ""
    if chg is None: return f"{name}报 {_fmt_num(price)}{suffix}"
    if chg == 0: return f"{name}持平，报 {_fmt_num(price)}{suffix}"
    return f"{name}{'上涨' if chg > 0 else '下跌'} {abs(chg):g}% 至 {_fmt_num(price)}{suffix}"
def _fact_volume_trend(ashare: dict | None) -> dict:
    row = ashare or {}
    turnover, prev = _number(row.get("turnover_bn")), _number(row.get("prev_turnover_bn"))
    turnover = round(turnover, 2) if turnover is not None else None
    prev = round(prev, 2) if prev is not None else None
    # 口径守恒：有前后值就只用 turnover - prev 现算，绝不采信上游矛盾的手写差值
    delta = (round(turnover - prev, 2) if turnover is not None and prev is not None
             else _number(row.get("turnover_delta_bn")))
    base = {"turnover_bn": turnover, "prev_turnover_bn": prev, "delta_bn": delta}
    if turnover is None or prev is None or delta is None: return {"state": "unknown", **base, "text": "成交额数据缺失：禁止判断放缩量"}
    if prev <= 0: return {"state": "unknown", **base, "text": "上一交易日成交额缺失或为 0：禁止判断放缩量"}
    if row.get("session") not in ("closed", "prev_close"):   # prev_close = 上一交易日已收盘数据，可比
        return {"state": "unknown", **base,
                "text": f"当前非收盘状态（session={row.get('session')}）：盘中成交额与上一交易日全天不可比，禁止判断放缩量"}
    if abs(delta / prev) < 0.01: return {"state": "flat", **base, "text": f"两市成交 {_fmt_yi(turnover)}，与上一交易日基本持平"}
    if delta > 0: return {"state": "up", **base, "text": f"两市成交 {_fmt_yi(turnover)}，较上一交易日放量 {abs(delta):.0f} 亿元"}
    return {"state": "down", **base, "text": f"两市成交 {_fmt_yi(turnover)}，较上一交易日缩量 {abs(delta):.0f} 亿元"}
def _fact_national_team(ashare: dict | None) -> dict:
    nt = (ashare or {}).get("national_team")
    if not isinstance(nt, dict): return {"state": "unknown", "date": None, "p": None, "title": None,
                "text": "国家队数据缺失：禁止判断今日是否进场"}
    level, title = nt.get("level"), nt.get("title")
    p = _number(nt.get("p"))
    prob = f"{p:.2f}" if p is not None else "未知"
    base = {"date": nt.get("date"), "p": p, "title": title}
    if nt.get("date") and (ashare or {}).get("trade_date") and nt.get("date") != ashare.get("trade_date"): return {"state": "unknown", **base,
                "text": f"国家队数据日期为 {nt.get('date')}，非今日：禁止判断今日是否进场"}
    texts = {
        "on": f"今日国家队确认进场（panel 判断：{title}，概率 {prob}）",
        "likely": f"今日疑似国家队进场（panel 判断：{title}，概率 {prob}）",
        "maybe": f"今日国家队或有轻微进场迹象（panel 判断：{title}，概率 {prob}）",
        "off": f"今日未见国家队明显进场（panel 判断：{title}，概率 {prob}）",
    }
    if level not in texts: return {"state": "unknown", **base, "text": "国家队判断数据不完整：禁止断言今日是否进场"}
    return {"state": level, **base, "text": texts[level]}
_TENOR_LABELS = {0.25: "3个月", 1: "1年", 2: "2年", 3: "3年", 5: "5年", 7: "7年",
                 10: "10年", 20: "20年", 30: "30年"}
def _curve_map(country: dict | None) -> dict:
    return {years: value for _, years, value in ((country or {}).get("curve") or [])
            if _number(value) is not None}
def _fact_yield_curve(yields: dict | None) -> dict:
    us = _curve_map((yields or {}).get("US"))
    y = us.get
    short = min((t for t in us if t <= 1), default=None)  # 最短的 ≤1Y 期限（通常 3M）
    near_3m2y = short is not None and y(2) is not None and y(short) > y(2)
    near_2y10y = y(2) is not None and y(10) is not None and y(2) > y(10)
    near_inverted = near_3m2y or near_2y10y
    far_20y30y = y(20) is not None and y(30) is not None and y(20) > y(30)
    far_10y30y = y(10) is not None and y(30) is not None and y(10) > y(30)
    far_inverted = far_20y30y or far_10y30y
    spread_2s10s = round((y(10) - y(2)) * 100) if y(2) is not None and y(10) is not None else None
    # 3M–10Y 只在真有 3M 期限时成立，绝不拿 1Y 冒充
    spread_3m10y = round((y(10) - y(0.25)) * 100) if y(10) is not None and y(0.25) is not None else None
    cn = _curve_map((yields or {}).get("CN"))
    base = {"near_inverted": near_inverted, "far_inverted": far_inverted,
            "spread_2s10s_bp": spread_2s10s, "spread_3m10y_bp": spread_3m10y,
            "cn_us_10y_bp": round((cn.get(10) - y(10)) * 100) if cn.get(10) is not None and y(10) is not None else None}
    if y(10) is None: return {"shape": "unknown", **base, "text": "美债收益率数据不足：禁止判断曲线形态"}
    if near_inverted:
        parts = []
        if near_3m2y:
            parts.append(f"{_TENOR_LABELS.get(short, '短端')}高于2年")
        if near_2y10y:
            parts.append("2年高于10年")
        return {"shape": "near_inverted", **base, "text": f"美债曲线近端倒挂（{'，'.join(parts)}）"}
    near_note = f"美债曲线近端未倒挂（2年–10年 {spread_2s10s:+d}bp）" if spread_2s10s is not None else "美债曲线近端未倒挂"
    if far_inverted:
        return {"shape": "far_inverted", **base,
                "text": f"{near_note}，超长端{'20年高于30年' if far_20y30y else '10年高于30年'}"}
    return {"shape": "normal", **base, "text": f"{near_note}，曲线形态正常"}
def _fact_fx(fx: dict | None) -> list[dict]:
    return [{"pair": pair.get("pair"), "rate": pair.get("rate"), "change_pct": pair.get("change_pct"),
             "text": _fact_move_text(pair.get("name") or pair.get("pair") or "",
                                     pair.get("change_pct"), pair.get("rate"))}
            for pair in ((fx or {}).get("pairs") or []) if isinstance(pair, dict)]
def quote_basis(row: dict) -> str:
    """报价口径「ICE期货，北京时间12月1日18:00盘中，较昨结90.44」：交易所/品种、北京时间与涨跌基准，缺项省略。
    期货的基准是昨日结算价，现货与指数是昨收。"""
    prev = _number(row.get("prev_close"))
    parts = [f"{row.get('venue') or ''}{row.get('instrument') or ''}", basis_tag(row),
             f"较{'昨结' if row.get('instrument') == '期货' else '昨收'}{_fmt_num(prev)}" if prev is not None else ""]
    return "，".join(p for p in parts if p)
def _fact_commodities(markets: dict | None) -> list[dict]:
    out = []
    for row in ((markets or {}).get("commodities") or []):
        if not isinstance(row, dict): continue
        # Henry Hub 是美国天然气，文案里必须写死，禁止被称作欧洲天然气
        display = "美国 Henry Hub 天然气" if row.get("id") == "natgas" else (row.get("name") or row.get("id") or "")
        basis = quote_basis(row)
        out.append({"id": row.get("id"), "name": row.get("name"), "price": row.get("price"),
                    "change_pct": row.get("change_pct"),
                    **{key: row.get(key) for key in ("bj_time", "session", "instrument", "venue", "prev_close")},
                    "text": _fact_move_text(display + (f"（{basis}）" if basis else ""), row.get("change_pct"),
                                            row.get("price"), row.get("unit"))})
    return out
def _fact_indices(markets: dict | None) -> list[dict]:
    """主要股指行情 + 交易日 + 盘中/收盘口径。写稿引用涨跌必须带上括号里的口径，不得把不同交易日混称同日。"""
    out = []
    for row in ((markets or {}).get("indices") or []):
        if not isinstance(row, dict) or row.get("price") is None: continue
        name, tag = str(row.get("name") or row.get("id") or ""), basis_tag(row)
        out.append({"id": row.get("id"), "name": name, "price": row.get("price"), "change_pct": row.get("change_pct"),
                    "trade_date": str(row.get("trade_date") or "") or None, "session": row.get("session"),
                    "bj_time": row.get("bj_time"), "basis": tag,
                    "text": _fact_move_text(name, row.get("change_pct"), row.get("price"), "点")
                            + (f"（{tag}）" if tag else "")})
    return out
def _fact_macro_releases(cal: dict | None, limit: int = 6) -> list[dict]:
    """前 12h 内已公布的高影响宏观数据 → 可直接写进正文的中文陈述（数值原样引用，不做判断）。"""
    if not isinstance(cal, dict): return []
    asof = calendar_live.parse_iso(cal.get("asof"))
    out = []
    for row in cal.get("economic") or []:
        if not isinstance(row, dict) or row.get("status") != "released" or row.get("impact") != "high": continue
        when = calendar_live.parse_iso(row.get("release_at"))
        actual = str(row.get("actual") or "").strip()
        if when is None or not actual or (asof and not (asof - timedelta(hours=12) <= when <= asof)): continue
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
def _bj_md_hm(value) -> str:
    """「YYYY-MM-DD HH:MM」（北京时间字符串）→「M月D日 HH:MM」。"""
    try:
        day, hm = str(value or "").strip().split(" ", 1)
        _year, month, date = [int(x) for x in day.split("-")]
        return f"{month}月{date}日 {hm[:5]}"
    except (ValueError, TypeError):
        return ""
def _fed_range_text(rng) -> str:
    return f"{rng[0]:.2f}%–{rng[1]:.2f}%" if isinstance(rng, list) and len(rng) == 2 else ""
def _fed_target_phrase(consensus: dict) -> str:
    low, high = consensus.get("target_low"), consensus.get("target_high")
    if low is None or high is None: return ""
    target = [low, high]
    bp = consensus.get("bp")
    if bp == 50: return f"升至 {target[0]:.2f}% 以上"
    if bp == -50: return f"降至 {target[1]:.2f}% 以下"
    rng = _fed_range_text(target)
    if bp == 0: return f"维持 {rng}"
    return f"{'升至' if isinstance(bp, (int, float)) and bp > 0 else '降至'} {rng}"
def _fact_fed_rates(fed_rates: dict | None) -> dict:
    """美联储利率预期事实句：现行区间、下次会议、主流预期、鹰鸽尾部与上次决议对比。"""
    fed = fed_rates if isinstance(fed_rates, dict) else None
    meeting = (fed or {}).get("next_meeting")
    if not isinstance(meeting, dict): return {"state": "unknown", "text": ""}
    parts = []
    current = fed.get("current") if isinstance(fed.get("current"), dict) else {}
    low, high, effr = (_number(current.get(k)) for k in ("low", "high", "effr"))
    if low is not None and high is not None:
        effr_txt = f"，EFFR 为 {effr:.2f}%" if effr is not None else ""
        parts.append(f"现行联邦基金目标区间为 {low:.2f}%–{high:.2f}%{effr_txt}")
    when = _bj_md_hm(meeting.get("time_bj"))
    if when:
        sep = "，本场含点阵图" if meeting.get("has_sep") else ""
        parts.append(f"下次 FOMC 决议将于北京时间 {when} 公布{sep}")
    consensus = meeting.get("consensus") if isinstance(meeting.get("consensus"), dict) else {}
    if consensus.get("label") and _number(consensus.get("prob")) is not None:
        delta = _number(consensus.get("delta_1d"))
        move = f"，较昨日 {delta:+.1f} 个百分点" if delta not in (None, 0) else ""
        target = _fed_target_phrase(consensus)
        target_txt = f"，对应利率{target}" if target else ""
        parts.append(f"市场预期{consensus['label']} 的概率为 {consensus['prob']:.1f}%{move}{target_txt}")
    scenarios = meeting.get("scenarios") if isinstance(meeting.get("scenarios"), dict) else {}
    hawk, dove = scenarios.get("hawkish") or {}, scenarios.get("dovish") or {}
    if hawk.get("label") and dove.get("label"):
        parts.append(f"高于预期（偏鹰）概率 {_number(hawk.get('prob')) or 0:.1f}%，低于预期（偏鸽）概率 {_number(dove.get('prob')) or 0:.1f}%")
    last = fed.get("last_decision") if isinstance(fed.get("last_decision"), dict) else {}
    if last.get("actual_label") and last.get("surprise_zh"):
        day = _bj_md_hm(last.get("time_bj")).split(" ", 1)[0]
        exp = f"（会前预期{last.get('expected_label')} {_number(last.get('expected_prob')) or 0:.1f}%）" if last.get("expected_label") else ""
        parts.append(f"上次{day}决议{last['actual_label']}，{last['surprise_zh']}{exp}")
    dot_plot = fed.get("dot_plot") if isinstance(fed.get("dot_plot"), dict) else {}
    cols = [c for c in dot_plot.get("columns") or [] if isinstance(c, dict) and _number(c.get("median")) is not None]
    if cols:
        meds = "、".join(f"{c.get('label') or c.get('key')} {c['median']:.2f}%" for c in cols[:3])
        lr = next((c for c in cols if c.get("key") == "longer_run"), None)
        if lr and lr not in cols[:3]:
            meds += f"、长期 {lr['median']:.2f}%"
        parts.append(f"{dot_plot['label'] + ' ' if dot_plot.get('label') else ''}SEP 点阵图中位数：{meds}")
    return {"state": "ready", "consensus_key": consensus.get("key"), "consensus_prob": consensus.get("prob"),
            "hawkish_prob": hawk.get("prob"), "dovish_prob": dove.get("prob"),
            "text": "；".join(parts) + ("。" if parts else "")}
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
        "fed_rates": _fact_fed_rates(data.get("fed_rates")),
    }
