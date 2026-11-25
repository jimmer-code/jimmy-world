"""全球市场、大宗商品与股指数据层。"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .. import config
from .base import _eastmoney_rows, _log, _market_get, _number, _pct, _pkg_attr, _sina_fields, get
from .basis import _EU_HOURS, _EXCHANGE_HOURS, _bj_basis, _exchange_session

# 全球股指统一规格：markets.indices 与 markets.world 共用同一次抓取与解析结果，
# 同一指数在两处 price / change_pct 完全一致（不再出现 DAX 两个数）。
# (ident, 中文名, region, iso3, 地图短名, 东财 secid 候选, 新浪 symbol, 当地时区, 新浪版式, 主指数, world 主指数)
INDEX_SPECS = (
    ("sse", "上证指数", "asia", "CHN", "中", ("1.000001",), "sh000001", "Asia/Shanghai", "sh", True, True),
    ("hsi", "恒生指数", "asia", "HKG", "港", ("100.HSI",), "rt_hkHSI", "Asia/Hong_Kong", "hk", True, True),
    ("spx", "标普500", "americas", "USA", "美", ("100.SPX",), "gb_inx", "America/New_York", "gb", True, True),
    ("n225", "日经225", "asia", "JPN", "日", ("100.N225",), "b_NKY", "Asia/Tokyo", "b", True, True),
    ("kospi", "韩国KOSPI", "asia", "KOR", "韩", ("100.KS11",), "b_KOSPI", "Asia/Seoul", "b", False, True),
    ("twii", "台湾加权", "asia", "TWN", "台", ("100.TWII",), None, "Asia/Taipei", "b", False, True),
    ("sensex", "印度SENSEX", "asia", "IND", "印", ("100.SENSEX",), "b_SENSEX", "Asia/Kolkata", "b", False, True),
    ("asx200", "澳洲标普200", "oceania", "AUS", "澳", ("100.AS51",), "b_AS51", "Australia/Sydney", "b", False, True),
    ("nz50", "新西兰50", "oceania", "NZL", "新西", ("100.NZ50",), None, "Pacific/Auckland", "b", False, True),
    ("sti", "新加坡海峡时报", "asia", "SGP", "新", ("100.STI",), "b_STI", "Asia/Singapore", "b", False, True),
    ("jkse", "印尼综合", "asia", "IDN", "印尼", ("100.JKSE",), "b_JCI", "Asia/Jakarta", "b", False, True),
    ("set", "泰国SET", "asia", "THA", "泰", ("100.SET",), None, "Asia/Bangkok", "b", False, True),
    ("klse", "马来西亚KLCI", "asia", "MYS", "马", ("100.KLSE",), None, "Asia/Kuala_Lumpur", "b", False, True),
    ("psi", "菲律宾综合", "asia", "PHL", "菲", ("100.PSI",), None, "Asia/Manila", "b", False, True),
    ("vnindex", "越南胡志明", "asia", "VNM", "越", ("100.VNINDEX",), None, "Asia/Ho_Chi_Minh", "b", False, True),
    ("kse100", "巴基斯坦KSE100", "asia", "PAK", "巴基", ("100.KSE100",), "b_KSE100", "Asia/Karachi", "b", False, True),
    ("ftse", "英国富时100", "europe", "GBR", "英", ("100.FTSE",), "b_UKX", "Europe/London", "b", False, True),
    ("dax", "德国DAX", "europe", "DEU", "德", ("100.GDAXI",), "b_DAX", "Europe/Berlin", "b", True, True),
    ("cac", "法国CAC40", "europe", "FRA", "法", ("100.FCHI",), "b_CAC", "Europe/Paris", "b", False, True),
    ("mib", "意大利MIB", "europe", "ITA", "意", ("100.MIB",), "b_FTSEMIB", "Europe/Rome", "b", False, True),
    ("ibex", "西班牙IBEX35", "europe", "ESP", "西", ("100.IBEX",), "b_IBEX", "Europe/Madrid", "b", False, True),
    ("aex", "荷兰AEX", "europe", "NLD", "荷", ("100.AEX",), "b_AEX", "Europe/Amsterdam", "b", False, True),
    ("ssmi", "瑞士SMI", "europe", "CHE", "瑞士", ("100.SSMI",), None, "Europe/Zurich", "b", False, True),
    ("bfx", "比利时BFX", "europe", "BEL", "比", ("100.BFX",), "b_BEL20", "Europe/Brussels", "b", False, True),
    ("atx", "奥地利ATX", "europe", "AUT", "奥", ("100.ATX",), None, "Europe/Vienna", "b", False, True),
    ("omxspi", "瑞典OMX", "europe", "SWE", "瑞典", ("100.OMXSPI",), None, "Europe/Stockholm", "b", False, True),
    ("osebx", "挪威OSEBX", "europe", "NOR", "挪", ("100.OSEBX",), None, "Europe/Oslo", "b", False, True),
    ("wig", "波兰WIG", "europe", "POL", "波", ("100.WIG",), None, "Europe/Warsaw", "b", False, True),
    ("rts", "俄罗斯RTS", "europe", "RUS", "俄", ("100.RTS",), None, "Europe/Moscow", "b", False, True),
    ("iseq", "爱尔兰ISEQ", "europe", "IRL", "爱", ("100.ISEQ",), None, "Europe/Dublin", "b", False, True),
    ("psi20", "葡萄牙PSI20", "europe", "PRT", "葡", ("100.PSI20",), None, "Europe/Lisbon", "b", False, True),
    ("ase", "希腊雅典综合", "europe", "GRC", "希", ("100.ASE",), None, "Europe/Athens", "b", False, True),
    ("omxc20", "丹麦OMXC20", "europe", "DNK", "丹", ("100.OMXC20",), None, "Europe/Copenhagen", "b", False, True),
    ("hex", "芬兰赫尔辛基", "europe", "FIN", "芬", ("100.HEX",), None, "Europe/Helsinki", "b", False, True),
    ("px", "捷克PX", "europe", "CZE", "捷", ("100.PX",), None, "Europe/Prague", "b", False, True),
    ("tsx", "加拿大标普TSX", "americas", "CAN", "加", ("100.TSX", "100.GSPTSE"), "b_GSPTSE", "America/Toronto", "b", False, True),
    ("bvsp", "巴西BOVESPA", "americas", "BRA", "巴西", ("100.BVSP",), "b_IBOV", "America/Sao_Paulo", "b", False, True),
    ("mxx", "墨西哥BOLSA", "americas", "MEX", "墨", ("100.MXX",), None, "America/Mexico_City", "b", False, True),
    ("merv", "阿根廷MERV", "americas", "ARG", "阿根", ("100.MERV",), None, "America/Argentina/Buenos_Aires", "b", False, True),
    ("ipsa", "智利IPSA", "americas", "CHL", "智", ("100.IPSA",), "b_IPSA", "America/Santiago", "b", False, True),
    ("xu100", "土耳其BIST100", "asia", "TUR", "土", ("100.XU100",), "b_XU100", "Europe/Istanbul", "b", False, True),
    ("ta35", "以色列TA35", "asia", "ISR", "以", ("100.TA35",), "b_TA-35", "Asia/Jerusalem", "b", False, True),
    ("egx30", "埃及EGX30", "africa", "EGY", "埃", ("100.EGX30",), None, "Africa/Cairo", "b", False, True),
    ("tasi", "沙特TASI", "asia", "SAU", "沙特", ("100.TASI",), None, "Asia/Riyadh", "b", False, True),
    # 美国次指数：不占世界地图国家位，挂到 USA 的 extra 数组
    ("ndx", "纳斯达克", "americas", "USA", "美", ("100.IXIC",), "gb_ixic", "America/New_York", "gb", True, False),
    ("dji", "道琼斯", "americas", "USA", "美", ("100.DJIA",), "gb_dji", "America/New_York", "gb", True, False),
)

# markets.indices 的输出顺序（world 顺序与 INDEX_SPECS 表一致）
INDEX_IDS = ("spx", "ndx", "dji", "sse", "hsi", "n225", "dax")

# 大宗商品：新浪 hf_* 版式 [0]=现价 [7]=昨结/昨收，日期字段在中后段
COMMODITY_SPECS = (
    ("brent", "hf_OIL", "布伦特原油", "美元/桶"),
    ("wti", "hf_CL", "WTI原油", "美元/桶"),
    ("gold", "hf_GC", "黄金", "美元/盎司"),
    ("silver", "hf_SI", "白银", "美元/盎司"),
    ("natgas", "hf_NG", "美国天然气 (Henry Hub)", "美元/百万英热"),
    ("copper", "hf_CAD", "伦铜", "美元/吨"),
)

# 东财大宗商品兜底（只在新浪缺失时）：secid → (ident, name, unit, tz)
EAST_COMMODITY_FALLBACK = (
    ("GC00Y", "gold", "黄金", "美元/盎司", "America/New_York"),
    ("CL00Y", "wti", "WTI原油", "美元/桶", "America/New_York"),
)

SINA_MARKET_SYMBOLS = tuple(
    dict.fromkeys(
        [symbol for _, symbol, _, _ in COMMODITY_SPECS]
        + [spec[6] for spec in INDEX_SPECS if spec[6]]
        + ["DINIW"]
    )
)
EAST_MARKET_SECIDS = tuple(
    dict.fromkeys(
        [secid for spec in INDEX_SPECS for secid in spec[5]]
        + [secid for secid, *_ in EAST_COMMODITY_FALLBACK]
    )
)

_USA_EXTRA_IDS = ("ndx", "dji")


def _sina_market_fields() -> dict:
    """一次抓取新浪侧全部行情符号（大宗商品、股指、美元指数）。"""
    url = "https://hq.sinajs.cn/list=" + ",".join(SINA_MARKET_SYMBOLS)
    try:
        return _sina_fields(_pkg_attr("_market_get", _market_get)(url, {"Referer": "https://finance.sina.com.cn/"}))
    except Exception as exc:
        _log(f"  markets: 新浪失败 {type(exc).__name__}")
        return {}


def _east_index_rows() -> dict:
    """一次抓取东财全部指数 secid（主指数 + 全球股指 + 大宗商品兜底）。"""
    secids = ",".join(EAST_MARKET_SECIDS)
    try:
        rows = _eastmoney_rows(_pkg_attr("_market_get", _market_get)(
            f"https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2&fields=f12,f14,f2,f3,f124&secids={secids}",
            {"Referer": "https://quote.eastmoney.com/"}))
        return {str(row.get("f12")): row for row in rows}
    except Exception as exc:
        _log(f"  markets: 东方财富失败 {type(exc).__name__}")
        return {}


def _sina_stamp(fields: list[str]) -> tuple[str | None, datetime | None]:
    """在新浪字段里找 ISO 日期；同行或下一列带 HH:MM[:SS] 时拼成北京时间。"""
    for index, raw in enumerate(fields):
        match = re.search(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}:\d{2}(?::\d{2})?))?", str(raw))
        if not match:
            continue
        day = match.group(1)
        hm = match.group(2)
        if not hm and index + 1 < len(fields):
            nxt = re.match(r"^(\d{1,2}:\d{2}(?::\d{2})?)$", str(fields[index + 1]).strip())
            hm = nxt.group(1) if nxt else None
        if hm:
            try:
                parts = [int(x) for x in hm.split(":")] + [0, 0]
                return day, datetime.fromisoformat(f"{day}T{parts[0]:02d}:{parts[1]:02d}:{parts[2]:02d}").replace(tzinfo=config.BEIJING)
            except ValueError:
                return day, None
        return day, None
    return None, None


def _local_date(stamp: datetime | None, day: str | None, tz: str) -> str | None:
    """北京时间的行情时刻换算成当地交易日；无时间时直接用原始日期。"""
    if stamp is not None:
        try:
            return stamp.astimezone(ZoneInfo(tz)).date().isoformat()
        except (ValueError, KeyError):
            pass
    return day


def _fresh_day(day: str | None, now: datetime) -> bool:
    """新浪兜底指数常带陈旧日期：超过 4 天的一律不用。"""
    if not day:
        return False
    try:
        return now.date() - datetime.strptime(day, "%Y-%m-%d").date() <= timedelta(days=4)
    except ValueError:
        return False


def _sina_quote(spec: tuple, sina: dict, now: datetime) -> dict | None:
    """解析单只指数的新浪行情。非主指数的 b_* 兜底行必须有新鲜日期。"""
    ident, name, region, iso, label, east_ids, symbol, tz, kind, main, primary = spec
    fields = sina.get(symbol.replace("-", "_")) or sina.get(symbol) or [] if symbol else []
    price = change = None
    if kind == "gb":  # gb_*: [1]=现价 [2]=涨跌幅
        price = _number(fields[1] if len(fields) > 1 else None)
        change = _number(fields[2] if len(fields) > 2 else None)
    elif kind == "b":  # b_*: [1]=现价 [3]=涨跌幅
        price = _number(fields[1] if len(fields) > 1 else None)
        change = _number(fields[3] if len(fields) > 3 else None)
    elif kind == "sh":  # sh 全字段: [3]=现价 [2]=昨收
        price = _number(fields[3] if len(fields) > 3 else None)
        change = _pct(price, _number(fields[2] if len(fields) > 2 else None))
    elif kind == "hk":  # rt_hk*: [6]=现价 [8]=涨跌幅
        price = _number(fields[6] if len(fields) > 6 else None)
        change = _number(fields[8] if len(fields) > 8 else None)
    day, stamp = _sina_stamp(fields)
    if price is None or price <= 0:
        return None
    # b_* 全球股指常返回陈旧快照（曾见过两个月前的 DAX）：超过 4 天一律不用，
    # 宁可缺失也不把过期价格当今日行情（东财侧有新鲜 f124 会覆盖补齐）
    if kind == "b" and not _fresh_day(day, now):
        return None
    return {
        "price": round(price, 2),
        "change_pct": round(change, 2) if change is not None else None,
        "time": stamp.replace(microsecond=0).isoformat().replace("+00:00", "Z") if stamp else day,
        "trade_date": _local_date(stamp, day, tz),
    }


def _east_quote(spec: tuple, east: dict) -> dict | None:
    """解析单只指数的东财行情；spec 给多个候选 secid 时取第一个有行情的。"""
    ident, name, region, iso, label, east_ids, symbol, tz, kind, main, primary = spec
    for secid in east_ids:
        row = east.get(secid.split(".", 1)[1])
        if not row:
            continue
        price, change = _number(row.get("f2")), _number(row.get("f3"))
        if price is None or price <= 0:
            continue
        stamp = _number(row.get("f124"))
        dt = datetime.fromtimestamp(stamp, timezone.utc) if stamp else None
        return {
            "price": round(price, 2),
            "change_pct": round(change, 2) if change is not None else None,
            "time": dt.replace(microsecond=0).isoformat().replace("+00:00", "Z") if dt else None,
            "trade_date": dt.astimezone(ZoneInfo(tz)).date().isoformat() if dt else None,
        }
    return None


def _is_preopen_or_weekend(tz: str, now: datetime) -> bool:
    """当前时刻还没到当地开盘，或当地是周末（盘前竞价 / 源重置价不能冒充昨收）。"""
    try:
        local = now.astimezone(ZoneInfo(tz))
    except (ValueError, KeyError):
        return False
    (oh, om), (ch, cm) = _EXCHANGE_HOURS.get(tz, _EU_HOURS if tz.startswith("Europe/") else ((9, 30), (16, 0)))
    hm = (local.hour, local.minute)
    return local.weekday() >= 5 or hm < (oh, om)


def _prev_index_quote(prev_markets: dict | None, ident: str, iso: str) -> dict | None:
    """从上一版 markets.indices / world 找同一标的的有效收盘快照。"""
    if not isinstance(prev_markets, dict):
        return None
    for row in (prev_markets.get("indices") or []):
        if isinstance(row, dict) and row.get("id") == ident and _number(row.get("price")) and row.get("trade_date"):
            return row
    for row in (prev_markets.get("world") or []):
        if not isinstance(row, dict):
            continue
        rows = [row] + list(row.get("extra") or [])
        if row.get("iso") != iso:
            continue
        for q in rows:
            if not isinstance(q, dict) or not q.get("trade_date") or not _number(q.get("price")):
                continue
            if q is row and iso:
                # 主行没有 id；用 iso 找到 spec 对应的代表指数再匹配
                spec = next((x for x in INDEX_SPECS if x[0] == ident), None)
                if spec and spec[3] == iso and spec[10]:
                    return q
            elif q.get("name") and any(x[0] == ident and x[1] == q.get("name") for x in INDEX_SPECS):
                return q
    return None


def _index_quotes(sina: dict, east: dict, now: datetime, prev_markets: dict | None = None) -> dict:
    """新浪先铺底、东财覆盖，得到 ident → 同一份行情（indices 与 world 共用）。"""
    quotes: dict = {}
    for spec in INDEX_SPECS:
        quote = _sina_quote(spec, sina, now)
        if quote:
            quotes[spec[0]] = quote
    for spec in INDEX_SPECS:
        quote = _east_quote(spec, east)
        if quote:
            quotes[spec[0]] = quote
    tz_of = {spec[0]: spec[7] for spec in INDEX_SPECS}
    for ident, quote in quotes.items():
        tz = tz_of[ident]
        spec = next(x for x in INDEX_SPECS if x[0] == ident)
        # 盘前 / 周末源返回当地“今天”的重置价，不是上一交易日收盘；优先复用上一版真实收盘。
        try:
            local_today = now.astimezone(ZoneInfo(tz)).date().isoformat()
        except (ValueError, KeyError):
            local_today = ""
        if quote.get("trade_date") == local_today and _is_preopen_or_weekend(tz, now):
            prev = _prev_index_quote(prev_markets, ident, spec[3])
            _, expected_day = _exchange_session(tz, now, None)
            if prev and prev.get("trade_date") == expected_day and _number(prev.get("price")):
                quote = dict(quote)
                quote["price"] = round(_number(prev["price"]), 2)
                quote["change_pct"] = prev.get("change_pct")
                quote["time"] = prev.get("time") or quote.get("time")
                quote["trade_date"] = prev.get("trade_date")
        quote["session"], quote["trade_date"] = _exchange_session(tz, now, quote.get("trade_date"))
        quote["bj_time"] = _bj_basis(tz, quote["session"], quote["trade_date"], now)
        quotes[ident] = quote
    return quotes


def _world_from_quotes(quotes: dict) -> list[dict]:
    """每个国家一只代表股指；美国把纳指/道指挂到 extra。"""
    out, seen = [], set()
    for spec in INDEX_SPECS:
        ident, name, region, iso, label = spec[0], spec[1], spec[2], spec[3], spec[4]
        if not spec[10] or iso in seen:
            continue
        quote = quotes.get(ident)
        if not quote or quote.get("change_pct") is None:
            continue
        seen.add(iso)
        out.append({"iso": iso, "label": label, "name": name, "price": quote["price"],
                    "change_pct": quote["change_pct"], "time": quote.get("time"),
                    "trade_date": quote.get("trade_date"), "session": quote.get("session"),
                    "bj_time": quote.get("bj_time")})
    usa = next((x for x in out if x["iso"] == "USA"), None)
    if usa is not None:
        extras = []
        for spec in INDEX_SPECS:
            if spec[0] not in _USA_EXTRA_IDS:
                continue
            quote = quotes.get(spec[0])
            if quote and quote.get("change_pct") is not None:
                extras.append({"name": spec[1], "price": quote["price"],
                               "change_pct": quote["change_pct"], "time": quote.get("time"),
                               "trade_date": quote.get("trade_date"), "session": quote.get("session"),
                    "bj_time": quote.get("bj_time")})
        if extras:
            usa["extra"] = extras
    return out


def markets(now: datetime | None = None, prev_markets: dict | None = None) -> dict | None:
    """抓取免费的全球市场晴雨表，单个来源或单个标的失败不影响其它标的。"""
    now = now or datetime.now(timezone.utc)
    sina = _pkg_attr("_sina_market_fields", _sina_market_fields)()
    east = _pkg_attr("_east_index_rows", _east_index_rows)()
    quotes = _pkg_attr("_index_quotes", _index_quotes)(sina, east, now, prev_markets)

    commodities = []
    for ident, symbol, name, unit in COMMODITY_SPECS:
        fields = sina.get(symbol) or []
        price = _number(fields[0] if len(fields) > 0 else None)
        previous = _number(fields[7] if len(fields) > 7 else None)
        if price is None:
            continue
        day, stamp = _sina_stamp(fields)
        commodities.append({"id": ident, "name": name, "price": price,
                            "change_pct": _pct(price, previous), "unit": unit,
                            "trade_date": _local_date(stamp, day, "Asia/Shanghai")})
    # 东财黄金/WTI 只在对应大宗商品缺失时兜底，不覆盖新浪实时报价
    have_commodities = {x["id"] for x in commodities}
    for secid, ident, name, unit, tz in EAST_COMMODITY_FALLBACK:
        if ident in have_commodities:
            continue
        row = east.get(secid)
        price = _number(row.get("f2")) if row else None
        change = _number(row.get("f3")) if row else None
        if price is None:
            continue
        stamp = _number(row.get("f124"))
        dt = datetime.fromtimestamp(stamp, timezone.utc) if stamp else None
        commodities.append({"id": ident, "name": name, "price": round(price, 2),
                            "change_pct": round(change, 2) if change is not None else None,
                            "unit": unit,
                            "trade_date": dt.astimezone(ZoneInfo(tz)).date().isoformat() if dt else None})

    by_id = {spec[0]: spec for spec in INDEX_SPECS}
    indices = []
    for ident in INDEX_IDS:
        spec, quote = by_id[ident], quotes.get(ident)
        if not quote:
            continue
        indices.append({"id": ident, "name": spec[1], "price": quote["price"],
                        "change_pct": quote["change_pct"], "region": spec[2], "iso": spec[3],
                        "trade_date": quote.get("trade_date"), "session": quote.get("session"),
                    "bj_time": quote.get("bj_time")})
    world = _world_from_quotes(quotes)

    dxy_fields = sina.get("DINIW") or []
    dxy_price = _number(dxy_fields[1] if len(dxy_fields) > 1 else None)
    dxy_prev = _number(dxy_fields[3] if len(dxy_fields) > 3 else None)
    dxy = {"name": "美元指数", "price": round(dxy_price, 2), "change_pct": _pct(dxy_price, dxy_prev)} if dxy_price is not None else None
    try:
        btc = json.loads(_pkg_attr("get", get)("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd&include_24hr_change=true").decode("utf-8"))
        row = btc.get("bitcoin") or {}
        btc_price = _number(row.get("usd"))
        btc_chg = _number(row.get("usd_24h_change"))
        crypto = [{"id": "btc", "name": "比特币", "price": round(btc_price, 2), "change_pct": round(btc_chg, 2) if btc_chg is not None else None, "unit": "美元"}] if btc_price is not None else []
    except Exception as exc:
        _log(f"  markets: CoinGecko失败 {type(exc).__name__}")
        crypto = []
    if not commodities and not indices and not crypto and dxy is None and not world:
        return None
    return {"asof": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"), "commodities": commodities, "indices": indices, "crypto": crypto, "dxy": dxy, "world": world}
