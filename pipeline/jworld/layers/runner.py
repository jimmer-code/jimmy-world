"""数据层编排：并发抓取、缓存、回退、跨层校正与事实派生。"""
from __future__ import annotations
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable, NamedTuple
from .ashare import ashare
from .base import _log, _number, _pkg_attr
from .cache import (
    _layer_cache_dir,
    _layer_cache_read,
    _layer_cache_write,
    _normalize_previous,
    _valid_previous,
)
from .calendar import calendar
from .chokepoints import chokepoints
from .facts import compute_derived_facts
from .fed_hawk_dove import fed_hawk_dove
from .fed_rates import fed_rates
from .fx import fx
from .hazards import disasters, quakes
from .markets import markets
from .us_macro import us_macro
from .yields import yields
class LayerSpec(NamedTuple):
    name: str
    fetch: Callable
    kind: str
LAYERS = [
    LayerSpec("quakes", quakes, "list"),
    LayerSpec("disasters", disasters, "list"),
    LayerSpec("chokepoints", chokepoints, "list"),
    LayerSpec("yields", yields, "dict"),
    LayerSpec("fx", fx, "dict"),
    LayerSpec("markets", markets, "dict"),
    LayerSpec("ashare", ashare, "dict"),
    LayerSpec("calendar", calendar, "dict"),
    LayerSpec("fed_rates", fed_rates, "dict"),
    LayerSpec("fed_hawk_dove", fed_hawk_dove, "dict"),
    LayerSpec("us_macro", us_macro, "dict"),
]
def _sync_sse_single_source(out: dict) -> None:
    """上证单一真相：ashare 与 markets 同交易日时，强制用 ashare 覆盖 markets 的 price/change_pct。"""
    ashare, markets = out.get("ashare"), out.get("markets")
    if not isinstance(ashare, dict) or not isinstance(markets, dict): return
    ash = next((x for x in (ashare.get("indices") or []) if isinstance(x, dict) and x.get("id") == "sse"), None)
    if not ash or _number(ash.get("price")) is None: return
    sse = next((x for x in (markets.get("indices") or []) if isinstance(x, dict) and x.get("id") == "sse"), None)
    if not sse: return
    same_session_pair = ashare.get("session") == "prev_close" and sse.get("session") == "close"
    if ashare.get("trade_date") != sse.get("trade_date") and not same_session_pair: return
    price, change = round(_number(ash["price"]), 2), ash.get("change_pct")
    sse["price"], sse["change_pct"] = price, change
    chn = next((x for x in (markets.get("world") or []) if isinstance(x, dict) and x.get("iso") == "CHN"), None)
    if chn is not None:
        chn["price"], chn["change_pct"] = price, change
POST_FETCH_HOOKS = (_sync_sse_single_source,)
def _run_layer(spec, prev_data: dict | None, cache_root, now: datetime, log: bool) -> tuple[str, object]:
    """单个数据层：缓存 → 抓取 → 失败回退上一版。所有异常在这一层内消化。"""
    name, func, _kind = spec
    started = time.time()
    previous = _normalize_previous(name, (prev_data or {}).get(name))
    if cache_root is not None:
        hit = _layer_cache_read(cache_root, name, now)
        if hit is not None:
            data, age_h = hit
            if log:
                note = "，今日收盘快照" if name == "ashare" else ""
                _log(f"  layers: {name} 命中缓存（距上次 {age_h:.1f}h{note}）")
            return name, data
    try:
        if name == "ashare" and func is _pkg_attr("ashare", ashare):
            value = func(prev_ashare=previous)
        elif name == "markets" and func is _pkg_attr("markets", markets):
            value = func(prev_markets=previous)
        else:
            value = func()
        if value is None and _valid_previous(name, previous):
            if log:
                _log(f"  layers: {name} 返回空，已回退上一版（{time.time() - started:.1f}s）")
            return name, previous
        _layer_cache_write(cache_root, name, value, now)
        if log:
            size = len(value) if isinstance(value, (list, dict)) else 0
            _log(f"  layers: {name} ok {size} 项（{time.time() - started:.1f}s）")
        return name, value
    except Exception as exc:
        fallback = previous if _valid_previous(name, previous) else None
        if log:
            suffix = "，已回退上一版" if fallback is not None else ""
            _log(f"  layers: {name} 失败 {type(exc).__name__}: {exc}{suffix}（{time.time() - started:.1f}s）")
        return name, fallback
def fetch_layers(log: bool = True, prev_data: dict | None = None,
                 now: datetime | None = None, cache_dir=None) -> dict:
    """并发抓各项；失败或返回空时按策略回退上一版有效缓存，否则置 None。
    低频层（yields/chokepoints/ashare）先查磁盘 TTL 缓存，命中就直接复用，
    避免每 3 小时一轮的高频抓取撞限流。输出键序与 LAYERS 完全一致。
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    cache_root = _layer_cache_dir(cache_dir)
    specs = list(_pkg_attr("LAYERS", LAYERS))
    run = lambda spec: _run_layer(spec, prev_data, cache_root, now, log)
    if len(specs) > 1:
        with ThreadPoolExecutor(max_workers=min(6, len(specs))) as pool:
            results = list(pool.map(run, specs))
    else:
        results = [run(spec) for spec in specs]
    out = dict(results)
    for hook in _pkg_attr("POST_FETCH_HOOKS", POST_FETCH_HOOKS):
        hook(out)
    # 确定性事实层：对最终落地的数据（含回退/缓存值）统一算一次，下游直接用
    out["derived_facts"] = _pkg_attr("compute_derived_facts", compute_derived_facts)(out)
    return out
