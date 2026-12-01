"""全球市场、大宗商品与股指数据层。"""
from __future__ import annotations
import json
import re
from datetime import datetime, timedelta, timezone
from typing import NamedTuple
from zoneinfo import ZoneInfo
from .. import config
from .base import _eastmoney_rows, _log, _market_get, _number, _pct, _pkg_attr, _sina_fields, get
from .basis import _bj_basis, _exchange_session, _hours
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
_SPEC_BY_ID = {spec[0]: spec for spec in INDEX_SPECS}
_TZ_BY_ID = {spec[0]: spec[7] for spec in INDEX_SPECS}
# markets.indices 的输出顺序（world 顺序与 INDEX_SPECS 表一致）
INDEX_IDS = ("spx", "ndx", "dji", "sse", "hsi", "n225", "dax")
class CommoditySpec(NamedTuple):
    """大宗商品规格。新浪 hf_* / gds_* 版式：[0]=现价 [6]=北京时间 [7]=昨结/昨收 [12]=日期。"""
    ident: str
    symbol: str
    name: str
    unit: str
    instrument: str  # 期货 | 现货
    venue: str       # 定价交易所 / 合约
# gold_cny 是上海黄金交易所 Au99.99 人民币现货价，给国内读者直观看「多少钱一克」。
COMMODITY_SPECS = (
    CommoditySpec("brent", "hf_OIL", "布伦特原油", "美元/桶", "期货", "ICE"),
    CommoditySpec("wti", "hf_CL", "WTI原油", "美元/桶", "期货", "NYMEX"),
    CommoditySpec("gold", "hf_GC", "黄金", "美元/盎司", "期货", "COMEX"),
    CommoditySpec("gold_cny", "gds_AU9999", "上海黄金", "元/克", "现货", "上金所 Au99.99"),
    CommoditySpec("silver", "hf_SI", "白银", "美元/盎司", "期货", "COMEX"),
    CommoditySpec("natgas", "hf_NG", "美国天然气 (Henry Hub)", "美元/百万英热", "期货", "NYMEX"),
    CommoditySpec("copper", "hf_CAD", "伦铜", "美元/吨", "期货", "LME"),
)
_COMMODITY_BY_ID = {spec.ident: spec for spec in COMMODITY_SPECS}
# 东财大宗商品兜底（只在新浪缺失时）：(secid, ident, 当地时区)；名称、单位与口径取自 COMMODITY_SPECS
EAST_COMMODITY_FALLBACK = (("GC00Y", "gold", "America/New_York"), ("CL00Y", "wti", "America/New_York"))
# 商品 / 美元指数的报价时刻距抓取不超过这个窗口算盘中，更早就是休市前最后一笔
_LIVE_WINDOW = timedelta(minutes=30)
SINA_MARKET_SYMBOLS = tuple(dict.fromkeys(
    [spec.symbol for spec in COMMODITY_SPECS] + [spec[6] for spec in INDEX_SPECS if spec[6]] + ["DINIW"]))
EAST_MARKET_SECIDS = tuple(dict.fromkeys(
    [secid for spec in INDEX_SPECS for secid in spec[5]] + [secid for secid, *_ in EAST_COMMODITY_FALLBACK]))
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
    try:
        rows = _eastmoney_rows(_pkg_attr("_market_get", _market_get)(
            "https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2&fields=f12,f14,f2,f3,f124"
            f"&secids={','.join(EAST_MARKET_SECIDS)}", {"Referer": "https://quote.eastmoney.com/"}))
        return {str(row.get("f12")): row for row in rows}
    except Exception as exc:
        _log(f"  markets: 东方财富失败 {type(exc).__name__}")
        return {}
_HM_RE = re.compile(r"^(\d{1,2}:\d{2}(?::\d{2})?)$")
def _sina_stamp(fields: list[str], time_col: int | None = None) -> tuple[str | None, datetime | None]:
    """在新浪字段里找 ISO 日期，拼上 HH:MM[:SS] 成北京时间。时间先取同列或下一列（股指版式）；
    都没有时再看调用方声明的北京时间列 time_col（hf_* / gds_* 为 [6]、日期在 [12]；DINIW 为 [0]、日期在 [10]）。
    股指 b_* 日期前的独立时间是当地收盘时刻，不能当北京时间，所以不做全列扫描。"""
    texts = [str(raw).strip() for raw in fields]
    for index, raw in enumerate(texts):
        match = re.search(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}:\d{2}(?::\d{2})?))?", raw)
        if not match: continue
        day, hm = match.group(1), match.group(2)
        for col in (index + 1, time_col):
            if not hm and col is not None and col < len(texts) and (found := _HM_RE.match(texts[col])):
                hm = found.group(1)
        if not hm: return day, None
        try:
            parts = [int(x) for x in hm.split(":")] + [0, 0]
            return day, datetime.fromisoformat(f"{day}T{parts[0]:02d}:{parts[1]:02d}:{parts[2]:02d}").replace(tzinfo=config.BEIJING)
        except ValueError:
            return day, None
    return None, None
def _bj_minute(stamp: datetime | None) -> str | None:
    return stamp.astimezone(config.BEIJING).strftime("%Y-%m-%d %H:%M") if stamp else None
def _quote_session(stamp: datetime | None, now: datetime) -> str | None:
    """商品报价口径：报价时刻距抓取 ≤30 分钟算盘中，否则是休市前最后一笔（收盘 / 结算）。"""
    if stamp is None: return None
    return "intraday" if abs(now - stamp) <= _LIVE_WINDOW else "close"
def _commodity(spec: CommoditySpec, price, change_pct, trade_date, stamp, now: datetime, prev_close=None) -> dict:
    return {"id": spec.ident, "name": spec.name, "price": price, "unit": spec.unit, "change_pct": change_pct,
            "trade_date": trade_date, "bj_time": _bj_minute(stamp), "session": _quote_session(stamp, now),
            "prev_close": prev_close, "instrument": spec.instrument, "venue": spec.venue}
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
    try:
        return bool(day) and now.date() - datetime.strptime(day, "%Y-%m-%d").date() <= timedelta(days=4)
    except ValueError:
        return False
def _sina_quote(spec: tuple, sina: dict, now: datetime) -> dict | None:
    """解析单只指数的新浪行情。非主指数的 b_* 兜底行必须有新鲜日期。"""
    _ident, _name, _region, _iso, _label, _east_ids, symbol, tz, kind = spec[:9]
    fields = (sina.get(symbol.replace("-", "_")) or sina.get(symbol) or []) if symbol else []
    pair = {"gb": (1, 2), "b": (1, 3), "hk": (6, 8)}.get(kind)      # (现价, 涨跌幅) 所在列
    if pair:
        price, change = (_number(fields[i] if len(fields) > i else None) for i in pair)
    elif kind == "sh":                                              # sh 全字段: [3]=现价 [2]=昨收
        price = _number(fields[3] if len(fields) > 3 else None)
        change = _pct(price, _number(fields[2] if len(fields) > 2 else None))
    else:
        return None
    if price is None or price <= 0: return None
    day, stamp = _sina_stamp(fields)
    # b_* 全球股指常返回陈旧快照（曾见过两个月前的 DAX）：超过 4 天一律不用
    if kind == "b" and not _fresh_day(day, now): return None
    return {"price": round(price, 2), "change_pct": round(change, 2) if change is not None else None,
            "time": stamp.replace(microsecond=0).isoformat().replace("+00:00", "Z") if stamp else day,
            "trade_date": _local_date(stamp, day, tz)}
def _east_quote(spec: tuple, east: dict) -> dict | None:
    """解析单只指数的东财行情；spec 给多个候选 secid 时取第一个有行情的。"""
    tz = spec[7]
    for secid in spec[5]:
        row = east.get(secid.split(".", 1)[1])
        price = _number(row.get("f2")) if row else None
        if price is None or price <= 0: continue
        change = _number(row.get("f3"))
        stamp = _number(row.get("f124"))
        dt = datetime.fromtimestamp(stamp, timezone.utc) if stamp else None
        return {"price": round(price, 2), "change_pct": round(change, 2) if change is not None else None,
                "time": dt.replace(microsecond=0).isoformat().replace("+00:00", "Z") if dt else None,
                "trade_date": dt.astimezone(ZoneInfo(tz)).date().isoformat() if dt else None}
    return None
def _is_preopen_or_weekend(tz: str, now: datetime) -> bool:
    """当前时刻还没到当地开盘，或当地是周末（盘前竞价 / 源重置价不能冒充昨收）。"""
    try:
        local = now.astimezone(ZoneInfo(tz))
    except (ValueError, KeyError):
        return False
    (oh, om), _ = _hours(tz)
    return local.weekday() >= 5 or (local.hour, local.minute) < (oh, om)
def _prev_index_quote(prev_markets: dict | None, ident: str, iso: str) -> dict | None:
    """从上一版 markets.indices / world 找同一标的的有效收盘快照。"""
    def usable(row) -> bool:
        return isinstance(row, dict) and bool(_number(row.get("price"))) and bool(row.get("trade_date"))

    if not isinstance(prev_markets, dict): return None
    for row in prev_markets.get("indices") or []:
        if usable(row) and row.get("id") == ident: return row
    spec = _SPEC_BY_ID.get(ident)
    for row in prev_markets.get("world") or []:
        if isinstance(row, dict) and row.get("iso") == iso:
            if usable(row) and spec and spec[10]: return row
            for quote in row.get("extra") or []:
                if usable(quote) and spec and quote.get("name") == spec[1]: return quote
    return None
def _index_quotes(sina: dict, east: dict, now: datetime, prev_markets: dict | None = None) -> dict:
    """新浪先铺底、东财覆盖，得到 ident → 同一份行情（indices 与 world 共用）。"""
    quotes = {spec[0]: quote for spec in INDEX_SPECS if (quote := _sina_quote(spec, sina, now))}
    quotes.update({spec[0]: quote for spec in INDEX_SPECS if (quote := _east_quote(spec, east))})
    for ident, quote in quotes.items():
        tz = _TZ_BY_ID[ident]
        # 盘前 / 周末源返回当地“今天”的重置价，不是上一交易日收盘；优先复用上一版真实收盘。
        try:
            local_today = now.astimezone(ZoneInfo(tz)).date().isoformat()
        except (ValueError, KeyError):
            local_today = ""
        if quote.get("trade_date") == local_today and _is_preopen_or_weekend(tz, now):
            prev = _prev_index_quote(prev_markets, ident, _SPEC_BY_ID[ident][3])
            _, expected_day = _exchange_session(tz, now, None)
            if prev and prev.get("trade_date") == expected_day and _number(prev.get("price")):
                quote = {**quote, "price": round(_number(prev["price"]), 2), "change_pct": prev.get("change_pct"),
                         "time": prev.get("time") or quote.get("time"), "trade_date": prev.get("trade_date")}
        quote["session"], quote["trade_date"] = _exchange_session(tz, now, quote.get("trade_date"))
        quote["bj_time"] = _bj_basis(tz, quote["session"], quote["trade_date"], now)
        quotes[ident] = quote
    return quotes
def _quote_fields(quote: dict) -> dict:
    return {"price": quote["price"], "change_pct": quote.get("change_pct"), "time": quote.get("time"),
            "trade_date": quote.get("trade_date"), "session": quote.get("session"), "bj_time": quote.get("bj_time")}
def _world_from_quotes(quotes: dict) -> list[dict]:
    """每个国家一只代表股指；美国把纳指/道指挂到 extra。"""
    out, seen = [], set()
    for spec in INDEX_SPECS:
        quote = quotes.get(spec[0])
        if not spec[10] or spec[3] in seen or not quote or quote.get("change_pct") is None: continue
        seen.add(spec[3])
        out.append({"iso": spec[3], "label": spec[4], "name": spec[1], **_quote_fields(quote)})
    usa = next((x for x in out if x["iso"] == "USA"), None)
    if usa is not None:
        extras = [{"name": spec[1], **_quote_fields(quotes[spec[0]])}
                  for spec in INDEX_SPECS if spec[0] in _USA_EXTRA_IDS and spec[0] in quotes
                  and quotes[spec[0]].get("change_pct") is not None]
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
    for spec in COMMODITY_SPECS:
        fields = sina.get(spec.symbol) or []
        price = _number(fields[0] if fields else None)
        if price is None: continue
        prev = _number(fields[7] if len(fields) > 7 else None)
        day, stamp = _sina_stamp(fields, time_col=6)
        commodities.append(_commodity(spec, price, _pct(price, prev), _local_date(stamp, day, "Asia/Shanghai"), stamp, now,
                                      round(prev, 4) if prev is not None else None))
    # 东财黄金/WTI 只在对应大宗商品缺失时兜底，不覆盖新浪实时报价
    have = {x["id"] for x in commodities}
    for secid, ident, tz in EAST_COMMODITY_FALLBACK:
        row = east.get(secid)
        price = _number(row.get("f2")) if row else None
        if ident in have or price is None: continue
        change, stamp = _number(row.get("f3")), _number(row.get("f124"))
        dt = datetime.fromtimestamp(stamp, timezone.utc) if stamp else None
        commodities.append(_commodity(_COMMODITY_BY_ID[ident], round(price, 2), round(change, 2) if change is not None else None,
                                      dt.astimezone(ZoneInfo(tz)).date().isoformat() if dt else None, dt, now))
    indices = [{"id": ident, "name": _SPEC_BY_ID[ident][1], "region": _SPEC_BY_ID[ident][2],
                "iso": _SPEC_BY_ID[ident][3], "price": quotes[ident]["price"],
                "change_pct": quotes[ident].get("change_pct"), "trade_date": quotes[ident].get("trade_date"),
                "session": quotes[ident].get("session"), "bj_time": quotes[ident].get("bj_time")}
               for ident in INDEX_IDS if ident in quotes]
    world = _world_from_quotes(quotes)
    dxy_fields = sina.get("DINIW") or []
    dxy_price = _number(dxy_fields[1] if len(dxy_fields) > 1 else None)
    dxy_prev = _number(dxy_fields[3] if len(dxy_fields) > 3 else None)
    dxy = ({"name": "美元指数", "price": round(dxy_price, 2), "change_pct": _pct(dxy_price, dxy_prev),
            "bj_time": _bj_minute(_sina_stamp(dxy_fields, time_col=0)[1]),
            "prev_close": round(dxy_prev, 4) if dxy_prev is not None else None, "source": "新浪 DINIW"}
           if dxy_price is not None else None)
    try:
        btc = json.loads(_pkg_attr("get", get)(
            "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd&include_24hr_change=true"
        ).decode("utf-8")).get("bitcoin") or {}
        btc_price, btc_chg = _number(btc.get("usd")), _number(btc.get("usd_24h_change"))
        crypto = ([{"id": "btc", "name": "比特币", "price": round(btc_price, 2),
                    "change_pct": round(btc_chg, 2) if btc_chg is not None else None, "unit": "美元"}]
                  if btc_price is not None else [])
    except Exception as exc:
        _log(f"  markets: CoinGecko失败 {type(exc).__name__}")
        crypto = []
    if not commodities and not indices and not crypto and dxy is None and not world: return None
    return {"asof": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "commodities": commodities, "indices": indices, "crypto": crypto, "dxy": dxy, "world": world}
