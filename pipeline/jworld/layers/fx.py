"""汇率数据层。"""
from __future__ import annotations
import json
import math
import re
from datetime import datetime, timedelta, timezone
from .base import _log, _market_get, _number, _pct, _pkg_attr, _sina_fields, get
# 美元为基准的主流汇率（新浪实时）：1 美元 = rate 个该货币；invert 表示新浪报价是「该货币兑美元」
USD_FX_SPECS = (
    ("CNY", "fx_susdcny", "在岸人民币", "元", False),
    ("CNH", "fx_susdcnh", "离岸人民币", "元", False),
    ("JPY", "fx_susdjpy", "日元", "日元", False),
    ("EUR", "fx_seurusd", "欧元", "欧元", True),
    ("GBP", "fx_sgbpusd", "英镑", "英镑", True),
    ("HKD", "fx_susdhkd", "港币", "港元", False),
    ("KRW", "fx_susdkrw", "韩元", "韩元", False),
)
# 人民币视角：per 个外币 = rate 元（JPY/KRW 按 100 计）；全部由 usd 报价确定性换算
FX_CNY_SPECS = (("USD", "美元", 1), ("EUR", "欧元", 1), ("JPY", "日元", 100),
                ("GBP", "英镑", 1), ("HKD", "港币", 1), ("KRW", "韩元", 100))
# 国际惯例报价：EUR/USD、GBP/USD 为 1 欧/镑换多少美元；USD/JPY、USD/CNY 为 1 美元换多少
FX_PAIR_SPECS = (("EUR/USD", "欧元兑美元", "EUR", True), ("GBP/USD", "英镑兑美元", "GBP", True),
                 ("USD/JPY", "美元兑日元", "JPY", False), ("USD/CNY", "美元兑人民币", "CNY", False))
def _usable(value) -> bool:
    """汇率必须有限且严格大于 0；0 / inf / nan 一律当缺失。"""
    return value is not None and math.isfinite(value) and value > 0
def _usd_quotes() -> list[dict]:
    """新浪外汇：[3]=昨收，[8]=最新价，最后一个字段=日期。change_pct 为美元相对该货币当日涨跌（正 = 美元走强）。"""
    url = "https://hq.sinajs.cn/list=" + ",".join(spec[1] for spec in USD_FX_SPECS)
    sina = _sina_fields(_pkg_attr("_market_get", _market_get)(url, {"Referer": "https://finance.sina.com.cn/"}))
    out = []
    for code, symbol, name, unit, invert in USD_FX_SPECS:
        fields = sina.get(symbol) or []
        price = _number(fields[8] if len(fields) > 8 else None) or _number(fields[1] if len(fields) > 1 else None)
        prev = _number(fields[3] if len(fields) > 3 else None)
        if not _usable(price): continue
        if invert:
            price, prev = 1 / price, (1 / prev if prev else None)
        out.append({"code": code, "name": name, "unit": unit, "rate": round(price, 4 if price < 100 else 2),
                    "change_pct": _pct(price, prev),
                    "date": fields[-1] if fields and re.match(r"\d{4}-\d\d-\d\d$", fields[-1]) else None})
    return out
def _fx_cny(usd: list[dict]) -> list[dict]:
    """X/CNY = USDCNY / USDX；涨跌 = (1+USDCNY%)/(1+USDX%) − 1（正 = 外币升值）。"""
    base = {row["code"]: row for row in usd}
    cny_row = base.get("CNY") or {}
    usdcny, cny_chg = _number(cny_row.get("rate")), _number(cny_row.get("change_pct"))
    if not _usable(usdcny): return []
    cny_factor = 1 + cny_chg / 100 if cny_chg is not None and math.isfinite(cny_chg) else 0.0
    out = []
    for code, name, per in FX_CNY_SPECS:
        row = base.get(code) or {}
        rate = _number(row.get("rate"))
        if code == "USD":
            cny_rate, chg = usdcny, cny_chg
        elif not _usable(rate):
            continue
        else:
            cny_rate, chg = usdcny / rate * per, None
            x_chg = _number(row.get("change_pct"))
            denom = 1 + x_chg / 100 if x_chg is not None and math.isfinite(x_chg) else 0.0
            if cny_factor and denom:
                chg = (cny_factor / denom - 1) * 100
        out.append({"code": code, "name": name, "per": per,
                    "rate": round(cny_rate, 4 if per == 1 else 2),
                    "change_pct": round(chg, 2) if chg is not None else None})
    return out
def _fx_pairs(usd: list[dict]) -> list[dict]:
    base = {row["code"]: row for row in usd}
    out = []
    for pair, name, code, invert in FX_PAIR_SPECS:
        row = base.get(code) or {}
        rate, chg = _number(row.get("rate")), _number(row.get("change_pct"))
        if not _usable(rate): continue
        if invert:
            pair_rate = 1 / rate
            factor = 1 + chg / 100 if chg is not None and math.isfinite(chg) else 0.0
            pair_chg = (1 / factor - 1) * 100 if factor else None
        else:
            pair_rate, pair_chg = rate, chg
        out.append({"pair": pair, "name": name,
                    "rate": round(pair_rate, 4 if pair_rate < 100 else 2),
                    "change_pct": round(pair_chg, 2) if pair_chg is not None else None})
    return out
def fx(now: datetime | None = None) -> dict | None:
    now = now or datetime.now(timezone.utc)
    out: dict = {}
    try:
        start = (now - timedelta(days=9)).strftime("%Y-%m-%d")
        doc = json.loads(_pkg_attr("get", get)(f"https://api.frankfurter.dev/v1/{start}..?from=USD"))
        days = sorted(doc["rates"])
        first, last = doc["rates"][days[0]], doc["rates"][days[-1]]
        # 每 1 美元能换多少本币；本币兑美元变化 = first/last - 1（正 = 本币升值）
        cny_rates = {}
        if "CNY" in last:
            cny_rates = {"USD": round(last["CNY"], 4)}
            cny_rates.update({currency: round(last["CNY"] / last[currency], 4)
                              for currency in ("EUR", "HKD", "GBP") if last.get(currency)})
            if last.get("JPY"):
                cny_rates["JPY100"] = round(last["CNY"] / last["JPY"] * 100, 4)
        out.update({"from": days[0], "to": days[-1], "rate": last, "cny_rates": cny_rates,
                    "change": {k: round((first[k] / last[k] - 1) * 100, 2) for k in last if k in first}})
    except Exception as exc:
        _log(f"  fx: frankfurter失败 {type(exc).__name__}")
    try:
        usd = _pkg_attr("_usd_quotes", _usd_quotes)()
        if usd:
            out.update(usd=usd, cny=_pkg_attr("_fx_cny", _fx_cny)(usd),
                       pairs=_pkg_attr("_fx_pairs", _fx_pairs)(usd),
                       asof=now.replace(microsecond=0).isoformat().replace("+00:00", "Z"))
    except Exception as exc:
        _log(f"  fx: 新浪外汇失败 {type(exc).__name__}")
    return out or None
