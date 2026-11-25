"""数据层共享的网络、解析与格式化工具。"""

from __future__ import annotations

import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131 Safari/537.36"
ARC = "https://services9.arcgis.com/weJ1QsnbMYJlCHdG/arcgis/rest/services"


def _pkg_attr(name: str, fallback):
    pkg = sys.modules.get(__package__)
    return getattr(pkg, name, fallback) if pkg is not None else fallback

def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def get(url: str, timeout: float = 60, headers: dict | None = None) -> bytes:
    req_headers = {"User-Agent": UA}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    return urllib.request.urlopen(req, timeout=timeout).read()


def arcgis(path: str, timeout: float = 90, **params) -> list[dict]:
    params.setdefault("f", "json")
    rows, offset = [], 0
    while True:
        query = urllib.parse.urlencode(
            {**params, "resultOffset": offset, "resultRecordCount": 2000}
        )
        body = json.loads(_pkg_attr("get", get)(f"{ARC}/{path}/FeatureServer/0/query?{query}", timeout=timeout))
        if body.get("error"):
            message = (body["error"] or {}).get("message") or body["error"]
            raise RuntimeError(f"ArcGIS {path}: {message}")
        features = body.get("features", [])
        rows += [feature["attributes"] for feature in features]
        if not body.get("exceededTransferLimit") or not features:
            return rows
        offset += len(features)


def _number(value):
    try:
        cleaned = str(value).replace(",", "").replace("$", "").replace("%", "").strip()
        number = float(cleaned)
        return number if number == number else None
    except (TypeError, ValueError):
        return None


def _pct(price, previous):
    if price is None or previous in (None, 0):
        return None
    return round((price - previous) / previous * 100, 2)


def _normal_pct(value):
    """Eastmoney's fltt=2 is already percentage points, with old API
    variants occasionally returning basis-like values."""
    value = _number(value)
    if value is None:
        return None
    if abs(value) > 100 and abs(value) <= 10000:
        value /= 100
    return round(value, 2)


def _sina_fields(raw: bytes | str) -> dict[str, list[str]]:
    text = raw.decode("gbk", "replace") if isinstance(raw, bytes) else str(raw)
    out = {}
    for symbol, fields in re.findall(r'var hq_str_([A-Za-z0-9_-]+)="([^"]*)"', text):
        out[symbol] = fields.split(",")
    return out


def _market_get_once(url: str, headers: dict) -> bytes:
    get_fn = _pkg_attr("get", get)
    try:
        return get_fn(url, headers=headers)
    except TypeError:
        # 兼容旧测试或调用方注入的 get(url) 函数
        return get_fn(url)


# 东财 push2 主域名对海外机器常回 502，编号镜像可用（2026-11-25 在 instabox 实测）
_PUSH2_MIRRORS = ("82.push2.eastmoney.com", "33.push2.eastmoney.com", "1.push2.eastmoney.com")


def _market_get(url: str, headers: dict) -> bytes:
    once = _pkg_attr("_market_get_once", _market_get_once)
    try:
        return once(url, headers)
    except Exception:
        if "//push2.eastmoney.com/" not in url:
            raise
        last = None
        for host in _PUSH2_MIRRORS:
            try:
                return once(url.replace("//push2.eastmoney.com/", f"//{host}/"), headers)
            except Exception as exc:  # noqa: BLE001
                last = exc
        raise last


def _eastmoney_rows(raw: bytes | str) -> list[dict]:
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    doc = json.loads(text)
    diff = ((doc.get("data") or {}).get("diff") or [])
    return list(diff.values()) if isinstance(diff, dict) else diff


def _eastmoney_total(raw: bytes | str) -> int | None:
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    total = (json.loads(text).get("data") or {}).get("total")
    return int(total) if isinstance(total, (int, float)) else None


_SECTOR_TIER_RE = re.compile(r"(?:[ⅠⅡⅢⅣⅤ]+|(?<=[\u4e00-\u9fff])(?:III|II|IV|I))$")


def _dedupe_sectors(rows: list[dict], limit: int = 5) -> list[dict]:
    """按基础行业名去重（避免东财同行业 Ⅱ/Ⅲ 级并列占坑），只保留带有效涨跌幅的条目。"""
    out: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        if row.get("change_pct") is None:
            continue
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        key = _SECTOR_TIER_RE.sub("", name) or name
        if key in seen:
            continue
        seen.add(key)
        out.append(dict(row))
        if len(out) >= limit:
            break
    return out


def _parse_when(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / (1000 if value > 10_000_000_000 else 1), timezone.utc)
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        try:
            return parsedate_to_datetime(str(value)).astimezone(timezone.utc)
        except Exception:
            return None


def _bj_string(value):
    dt = _pkg_attr("_parse_when", _parse_when)(value)
    return dt.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M") if dt else None
