"""低频数据层磁盘缓存。"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import config
from .base import _parse_when
from .chokepoints import CHOKEPOINT_ZH

# 低频数据层磁盘 TTL 缓存：yields/chokepoints/us_macro 按秒过期；ashare 只复用当日收盘快照。
# markets/fx/quakes/disasters/calendar 每轮实时抓，不进缓存。
LAYER_CACHE_TTL_S = {"yields": 4 * 3600, "chokepoints": 6 * 3600, "us_macro": 6 * 3600}
_LAYER_CACHEABLE = frozenset(LAYER_CACHE_TTL_S) | {"ashare"}


def _layer_cache_dir(cache_dir=None) -> Path | None:
    """显式传目录优先；否则读 JW_LAYER_CACHE（""/0/off 关闭）；
    pytest 下未显式开启时默认禁用，避免污染 mock 单测。"""
    if cache_dir is not None:
        raw = str(cache_dir).strip()
        return Path(raw) if raw and raw.lower() not in ("0", "off") else None
    env = os.environ.get("JW_LAYER_CACHE")
    if env is not None:
        raw = env.strip()
        return Path(raw) if raw and raw.lower() not in ("0", "off") else None
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    return config.PIPELINE_DIR / ".cache" / "layers"


# 「已收盘」不等于「已定稿」：panel 国家队/成交额在 15:05–15:40 才写收盘终值，
# 经聚宽对账的全市场家数（breadth.source=panel，含平盘）傍晚才出。
ASHARE_SETTLED_BJ = "15:40"


def _ashare_cache_fresh(data, now: datetime) -> bool:
    """只复用「今天（北京时间）已收盘且已定稿」的快照；盘中/开盘前/跨日/收盘初值都重抓。"""
    if not isinstance(data, dict) or not data.get("indices"):
        return False
    today_bj = now.astimezone(config.BEIJING).date().isoformat()
    if data.get("session") != "closed" or data.get("trade_date") != today_bj:
        return False
    asof = _parse_when(data.get("asof"))
    if asof is None or asof.astimezone(config.BEIJING).strftime("%H:%M") < ASHARE_SETTLED_BJ:
        return False
    return (data.get("breadth") or {}).get("source") == "panel"


def _layer_cache_read(cache_dir: Path, name: str, now: datetime):
    """返回 (data, age_hours) 或 None；任何异常都静默回退实时抓取。"""
    if name not in _LAYER_CACHEABLE:
        return None
    try:
        doc = json.loads((Path(cache_dir) / f"{name}.json").read_text())
        data = doc.get("data")
        saved = _parse_when(doc.get("saved_at"))
        if not data or saved is None:
            return None
        age = max(0.0, (now - saved).total_seconds())
        if name == "ashare":
            if not _ashare_cache_fresh(data, now):
                return None
        elif age > LAYER_CACHE_TTL_S[name]:
            return None
        return data, age / 3600
    except Exception:
        return None


def _layer_cache_write(cache_dir: Path | None, name: str, data, now: datetime) -> None:
    if cache_dir is None or name not in _LAYER_CACHEABLE or not data:
        return
    try:
        d = Path(cache_dir)
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{name}.json"
        tmp = d / f"{name}.tmp"
        stamp = now.replace(microsecond=0).isoformat()
        tmp.write_text(json.dumps({"saved_at": stamp, "data": data}, ensure_ascii=False))
        os.replace(tmp, path)
    except Exception:
        pass


def _valid_previous(name: str, value) -> bool:
    if not value:
        return False
    if name not in {"quakes", "disasters", "calendar", "fed_rates"}:
        return True
    stamp = value.get("asof") if isinstance(value, dict) else None
    if not stamp and isinstance(value, list) and value:
        stamp = value[0].get("time") if isinstance(value[0], dict) else None
    dt = _parse_when(stamp)
    return bool(dt and datetime.now(timezone.utc) - dt <= timedelta(hours=24))


def _normalize_previous(name: str, value):
    """回退旧版数据时补齐新契约必填字段（如旧版 chokepoints 缺 name_zh）。"""
    if name == "chokepoints" and isinstance(value, list):
        out = []
        for item in value:
            if not isinstance(item, dict) or not item.get("name"):
                continue
            row = dict(item)
            row["name_zh"] = row.get("name_zh") or CHOKEPOINT_ZH.get(row["name"], row["name"])
            out.append(row)
        return out or None
    return value
