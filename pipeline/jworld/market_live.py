"""盘中实时大盘：A 股 / 美股主要指数实时点位与分时，加上国家队实时判断。
只用标准库：tencent 上把这一个文件单独拷到 /opt/world-market-live/ 常驻运行，
原子写 /var/www/world/data/market-live.json（契约见 docs/data-contract.md「实时大盘」）。
行情来自腾讯（qt.gtimg.cn 报价、web.ifzq.gtimg.cn 分时）；国家队直接读同机 panel 的
/var/www/panel/nt/live.json（本机没有这个文件时走 https://panel.kangupiao.cn/nt/live.json）。
全部时间以北京时间为准。
    python3 market_live.py            # 常驻：任一市场开盘中 30 秒一抓，开盘前后 60 秒，其余 5 分钟
    python3 market_live.py --once     # 抓一次写文件就退出
    python3 market_live.py --print    # 抓一次打印到 stdout，不写文件（dry run）
"""
from __future__ import annotations
import argparse
import json
import os
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
SCHEMA = 1
UTC = timezone.utc
BJ = timezone(timedelta(hours=8))
ET = ZoneInfo("America/New_York")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131 Safari/537.36"
QUOTE_URL = "https://qt.gtimg.cn/q={codes}"
CN_MINUTE_URL = "https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={code}"
US_MINUTE_URL = "https://web.ifzq.gtimg.cn/appstock/app/UsMinute/query?code={code}"
NT_FILE = os.environ.get("NT_LIVE_FILE", "/var/www/panel/nt/live.json")
NT_URL = os.environ.get("NT_LIVE_URL", "https://panel.kangupiao.cn/nt/live.json")
# (id, 中文名, 腾讯报价代码, 分时代码)
CN_INDICES = (("sse", "上证指数", "sh000001", "sh000001"), ("szse", "深证成指", "sz399001", "sz399001"),
              ("chinext", "创业板指", "sz399006", "sz399006"), ("star50", "科创50", "sh000688", "sh000688"),
              ("csi300", "沪深300", "sh000300", "sh000300"))
US_INDICES = (("spx", "标普500", "usINX", "us.INX"), ("ndx", "纳斯达克", "usIXIC", "us.IXIC"),
              ("dji", "道琼斯", "usDJI", "us.DJI"))
CN_SPAN = 240          # A 股一天 240 分钟（午休压掉）
US_SPAN = 390          # 美股常规时段 390 分钟
SPARK_STEP = 5         # 分时按 5 分钟抽点（加上最新一点），文件保持在几 KB
SPARK_TTL = 55         # 开盘中分时 55 秒内不重拉
SPARK_TTL_IDLE = 600   # 不在盘中 10 分钟重拉一次（收盘后补齐最后一分钟、跨日换成新一天）
FAST, WARM, IDLE = 30, 60, 300
# 国家队 live.json 原样带过来的字段（口径见 panel AGENTS.md / nt/web/core.js）
NT_KEYS = ("date", "time", "session", "updated", "level", "title", "p", "share", "base", "rel", "idx", "idxPct",
           "idxLow", "spikes", "firstSpike", "mkt", "prev_mkt", "prev_date", "mkt_delta")
NT_SERIES_KEYS = ("t", "amt", "br", "rel", "idx", "spike")
# 各市场时段（当地时区）：pre 盘前竞价、open 连续竞价、lunch 午休（仅 A 股）；09:35 后行情仍是旧日期即休市
_SESSION_SPECS = {
    "cn": {"tz": BJ, "pre": [("09:15", "09:30")], "open": [("09:30", "11:30"), ("13:00", "15:00")],
           "lunch": [("11:30", "13:00")], "guard_all": True},
    "us": {"tz": ET, "pre": [("04:00", "09:30")], "open": [("09:30", "16:00")], "lunch": [], "guard_all": False},
}
_GUARD_AFTER = (9, 35)
def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)
def default_fetch(url: str, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=12) as resp:
        return resp.read()
def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
def bj_str(dt: datetime) -> str:
    return dt.astimezone(BJ).strftime("%Y-%m-%d %H:%M")
def _num(value) -> float | None:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if n == n else None

def _hm(value: str) -> tuple[int, int]:
    return tuple(int(x) for x in value.split(":"))
def _in(hm: tuple[int, int], spans) -> bool:
    return any(_hm(lo) <= hm < _hm(hi) for lo, hi in spans)
def _session(market: str, now: datetime, quote_day: str | None = None) -> str:
    spec = _SESSION_SPECS[market]
    t = now.astimezone(spec["tz"])
    if t.weekday() >= 5: return "closed"
    hm = (t.hour, t.minute)
    if quote_day and quote_day != t.date().isoformat() and hm >= _GUARD_AFTER and (
            spec["guard_all"] or _in(hm, spec["open"])):
        return "closed"     # 开盘 5 分钟后行情还是旧日期：今天休市
    if _in(hm, spec["open"]): return "open"
    if spec["lunch"] and _in(hm, spec["lunch"]): return "lunch"
    return "pre" if _in(hm, spec["pre"]) else "closed"
def cn_session(now: datetime, quote_day: str | None = None) -> str:
    """A 股时段（北京时间）：pre 09:15–09:30 / open / lunch 11:30–13:00 / closed。
    行情日期不是今天（节假日）一律 closed。"""
    return _session("cn", now, quote_day)
def us_session(now: datetime, quote_day: str | None = None) -> str:
    """美股常规时段（美东）：pre 04:00–09:30 / open 09:30–16:00 / closed；行情日期不是美东今天（假日）开盘后仍 closed。"""
    return _session("us", now, quote_day)
def _minute_index(hhmm: str, market: str) -> int | None:
    try:
        mins = int(hhmm[:2]) * 60 + int(hhmm[2:4])
    except (TypeError, ValueError):
        return None
    if market == "cn":
        if 570 <= mins <= 690: return mins - 570
        return 120 + mins - 780 if 780 <= mins <= 900 else None
    mins -= 570
    return mins if 0 <= mins <= US_SPAN else None
def cn_minute_index(hhmm: str) -> int | None:
    """「0935」→ 开盘后第几分钟（0–240，午休压掉）。"""
    return _minute_index(hhmm, "cn")
def us_minute_index(hhmm: str) -> int | None:
    return _minute_index(hhmm, "us")

def parse_quotes(text: str) -> dict[str, list[str]]:
    """腾讯 v_xxx="a~b~c"; → {代码: 字段列表}。"""
    out = {}
    for line in text.split(";"):
        line = line.strip()
        if not line.startswith("v_") or "=" not in line: continue
        key, _, raw = line.partition("=")
        fields = raw.strip().strip('"').split("~")
        if len(fields) > 34:
            out[key[2:]] = fields
    return out
def quote_row(ident: str, name: str, fields: list[str] | None, market: str) -> dict | None:
    """报价字段：[3] 现价 [4] 昨收 [30] 时间 [31] 涨跌 [32] 涨跌幅 [33] 最高 [34] 最低。
    时间 A 股是北京时间「20261124161427」，美股是美东「2026-11-24 13:32:40」，统一换成北京时间。"""
    if not fields: return None
    price, prev = _num(fields[3]), _num(fields[4])
    if price is None or price <= 0: return None
    try:
        stamp = (datetime.strptime(fields[30].strip()[:14], "%Y%m%d%H%M%S").replace(tzinfo=BJ) if market == "cn"
                 else datetime.strptime(fields[30].strip()[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=ET))
    except ValueError:
        stamp = None
    pct = _num(fields[32])
    if pct is None and prev:
        pct = (price / prev - 1) * 100
    change = _num(fields[31])
    return {"id": ident, "name": name, "price": round(price, 2),
            "prev_close": round(prev, 2) if prev else None,
            "change": round(change, 2) if change is not None else None,
            "change_pct": round(pct, 2) if pct is not None else None,
            "high": _num(fields[33]), "low": _num(fields[34]), "time_bj": bj_str(stamp) if stamp else None,
            "_local_day": stamp.astimezone(BJ if market == "cn" else ET).date().isoformat() if stamp else None}
def parse_minutes(doc: dict, code: str, market: str) -> list[list] | None:
    """分时 → [[第几分钟, 价格], …]，按 SPARK_STEP 抽点，保留最后一点。"""
    try:
        rows = doc["data"][code]["data"]["data"]
    except (KeyError, TypeError):
        return None
    pts = []
    for row in rows or []:
        parts = str(row).split()
        idx = _minute_index(parts[0], market) if len(parts) >= 2 else None
        price = _num(parts[1]) if len(parts) >= 2 else None
        if idx is None or price is None or price <= 0: continue
        pts.append([idx, round(price, 2)])
    if not pts: return None
    picked = [p for p in pts if p[0] % SPARK_STEP == 0]
    if not picked or picked[-1][0] != pts[-1][0]:
        picked.append(pts[-1])
    return picked
def nt_view(doc: dict | None) -> dict | None:
    """panel 国家队 live.json → 精简版（分时只留画图要的字段）。"""
    if not isinstance(doc, dict) or not doc.get("date"): return None
    out = {k: doc.get(k) for k in NT_KEYS if k in doc}
    out["series"] = [{k: row.get(k) for k in NT_SERIES_KEYS if k in row}
                     for row in doc.get("series") or [] if isinstance(row, dict) and row.get("t")]
    out["source"] = "panel.kangupiao.cn"
    return out

class LiveState:
    def __init__(self) -> None:
        self.spark: dict[str, tuple[float, list | None]] = {}
def fetch_market(market: str, specs, now: datetime, fetch, state: LiveState, quotes: dict) -> dict:
    pairs = [(row, code) for ident, name, quote, code in specs
             if (row := quote_row(ident, name, quotes.get(quote), market))]
    rows = [row for row, _ in pairs]
    day = next((r["_local_day"] for r in rows if r.get("_local_day")), None)
    session = _session(market, now, day)
    url = CN_MINUTE_URL if market == "cn" else US_MINUTE_URL
    for row, code in pairs:
        cached = state.spark.get(code)
        if not (cached and time.monotonic() - cached[0] < (SPARK_TTL if session == "open" else SPARK_TTL_IDLE)):
            try:
                pts = parse_minutes(json.loads(fetch(url.format(code=code)).decode("utf-8")), code, market)
            except Exception as exc:  # noqa: BLE001
                _log(f"market_live: 分时 {code} 失败 {type(exc).__name__}: {exc}")
                pts = cached[1] if cached else None
            state.spark[code] = (time.monotonic(), pts)
        row["spark"] = state.spark[code][1]
    times = [r["time_bj"] for r in rows if r.get("time_bj")]
    for row in rows:
        row.pop("_local_day", None)
    return {"session": session, "trade_date": day, "quote_time_bj": max(times) if times else None,
            "span": CN_SPAN if market == "cn" else US_SPAN,
            "hours_bj": hours_bj(market, day or now.astimezone(ET).date().isoformat()),
            "close_bj": close_bj(market, day), "indices": rows}
def _et_clock(day: str, hm: tuple[int, int]) -> datetime | None:
    try:
        y, m, d = (int(x) for x in day.split("-"))
        return datetime(y, m, d, hm[0], hm[1], tzinfo=ET)
    except ValueError:
        return None
def close_bj(market: str, day: str | None) -> str | None:
    """该交易日收盘时刻（北京时间「YYYY-MM-DD HH:MM」）：A 股 15:00；美股美东 16:00 → 北京次日 04:00/05:00。"""
    if not day: return None
    if market == "cn": return f"{day} 15:00"
    close = _et_clock(day, (16, 0))
    return bj_str(close) if close else None
def hours_bj(market: str, day: str) -> list[str]:
    """常规交易时段的北京时间起止（分时图横轴用）：A 股固定 09:30–15:00；美股随夏令时 21:30/22:30 – 04:00/05:00。"""
    if market == "cn": return ["09:30", "15:00"]
    return [clock.astimezone(BJ).strftime("%H:%M")
            for clock in (_et_clock(day, (9, 30)), _et_clock(day, (16, 0))) if clock]
def fetch_nt(fetch) -> dict | None:
    try:
        with open(NT_FILE, encoding="utf-8") as fh:
            return nt_view(json.load(fh))
    except (OSError, ValueError):
        pass
    try:
        return nt_view(json.loads(fetch(NT_URL).decode("utf-8")))
    except Exception as exc:  # noqa: BLE001
        _log(f"market_live: 国家队 live.json 失败 {type(exc).__name__}: {exc}")
        return None
def next_sleep(cn: str, us: str) -> int:
    if "open" in (cn, us): return FAST
    return WARM if cn in ("pre", "lunch") or us == "pre" else IDLE
def build(now: datetime | None = None, fetch=default_fetch, state: LiveState | None = None) -> tuple[dict, int]:
    now, state = now or datetime.now(UTC), state or LiveState()
    codes = ",".join(q for *_, q, _ in (*CN_INDICES, *US_INDICES))
    quotes = parse_quotes(fetch(QUOTE_URL.format(codes=codes)).decode("gbk", errors="replace"))
    cn = fetch_market("cn", CN_INDICES, now, fetch, state, quotes)
    us = fetch_market("us", US_INDICES, now, fetch, state, quotes)
    nt = fetch_nt(fetch)
    if nt and nt.get("date") == cn.get("trade_date"):
        cn["turnover_bn"] = _num(nt.get("mkt"))   # 两市成交额（亿元），盘中是截至此刻累计
    return ({"schema": SCHEMA, "asof": iso(now), "asof_bj": bj_str(now), "cn": cn, "us": us, "nt": nt},
            next_sleep(cn["session"], us["session"]))
def write_atomic(path: str, doc: dict) -> None:
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".market-live.", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="盘中实时大盘采集器")
    parser.add_argument("--out", default=os.environ.get("MARKET_LIVE_OUT", "/var/www/world/data/market-live.json"))
    parser.add_argument("--once", action="store_true", help="抓一次写文件就退出")
    parser.add_argument("--print", dest="dry", action="store_true", help="抓一次打印到 stdout，不写文件")
    args, state = parser.parse_args(argv), LiveState()
    while True:
        try:
            doc, sleep = build(state=state)
        except Exception as exc:  # noqa: BLE001
            _log(f"market_live: 本轮失败 {type(exc).__name__}: {exc}")
            if args.once or args.dry: return 1
            time.sleep(60)
            continue
        if args.dry:
            print(json.dumps(doc, ensure_ascii=False, indent=2))
            return 0
        write_atomic(args.out, doc)
        _log(f"market_live: {doc['asof_bj']} A股 {doc['cn']['session']} {len(doc['cn']['indices'])} 只"
             f" 美股 {doc['us']['session']} {len(doc['us']['indices'])} 只"
             f" 国家队 {(doc['nt'] or {}).get('title', '—')} 下次 {sleep}s")
        if args.once: return 0
        time.sleep(sleep)

if __name__ == "__main__":
    sys.exit(main())
