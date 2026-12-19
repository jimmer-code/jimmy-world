"""A 股复盘数据层。"""
from __future__ import annotations
import json
import re
from datetime import datetime, timedelta, timezone
from .. import config
from .base import (_dedupe_sectors, _eastmoney_rows, _eastmoney_total, _log, _market_get,
                   _normal_pct, _number, _pkg_attr, _sina_fields, get)
_SINA_INDEX_SPECS = (("s_sh000001", "sse", "上证指数"), ("s_sz399001", "szse", "深证成指"),
                     ("s_sz399006", "chinext", "创业板指"), ("s_sh000688", "star50", "科创50"),
                     ("s_sh000300", "csi300", "沪深300"))
_SINA_INDEX_URL = "https://hq.sinajs.cn/list=sh000001,s_sh000001,s_sz399001,s_sz399006,s_sh000688,s_sh000300"
_SINA_SECTOR_URL = "https://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php"
_EAST_SECTOR_BASE = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&np=1&fltt=2&invt=2"
                     "&fid=f3&fs=m:90+t:2&fields=f3,f12,f14,f128,f136&ut=b2884a393a59ad64002292a3e90d46a5")
_EAST_BREADTH_URL = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=20&po=1&np=1&fltt=2"
                     "&invt=2&fs=i:1.000002,i:0.399107&fields=f12,f14,f104,f105,f106"
                     "&ut=b2884a393a59ad64002292a3e90d46a5")
_ZT_POOL_URL = ("https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989"
                "&dpt=wz.ztzt&Pageindex=0&pagesize=1&sort=fbt:asc&date={ymd}")
_DT_POOL_URL = ("https://push2ex.eastmoney.com/getTopicDTPool?ut=7eea3edcaed734bea9cbfc24409ed989"
                "&dpt=wz.ztzt&Pageindex=0&pagesize=1&sort=fund:asc&date={ymd}")
_XGB_URL = ("https://flash-api.xuangubao.cn/api/market_indicator/line?"
            "fields=rise_count,fall_count,flat_count,limit_up_count,limit_down_count")
_EAST_HEADERS = {"Referer": "https://quote.eastmoney.com/"}
_SINA_NON_INDUSTRY = frozenset({"次新股", "ST板块", "B股", "AB股"})   # 新浪行业表里的股票分类桶，不是行业


def _loads(raw, encoding: str = "utf-8") -> dict:
    return json.loads(raw.decode(encoding, "replace") if isinstance(raw, bytes) else str(raw))


def _sina_index(fields: list[str], name: str, ident: str, region: str) -> dict | None:
    """新浪 s_* 指数：第二列现价、第四列涨跌幅、第六列成交额（万元）。"""
    price = _number(fields[1]) if len(fields) > 1 else None
    if price is None or price <= 0: return None
    change = _normal_pct(fields[3] if len(fields) > 3 else None)
    if change is None and len(fields) > 2:
        change = _normal_pct(fields[2])
    amount = _number(fields[5] if len(fields) > 5 else None)
    return {"id": ident, "name": name, "price": round(price, 2), "change_pct": change,
            "amount_bn": round(amount / 10000, 2) if amount is not None else None, "region": region}


def _sina_sector_rows(raw: bytes | str) -> list[dict]:
    """解析新浪行业板块：var S_Finance_bankuai_sinaindustry = {...}。"""
    text = raw.decode("gbk", "replace") if isinstance(raw, bytes) else str(raw)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start: return []
    out = []
    for val in json.loads(text[start:end + 1]).values():
        parts = str(val).split(",")
        if len(parts) < 6 or not parts[1].strip() or parts[1].strip() in _SINA_NON_INDUSTRY \
                or _number(parts[5]) is None: continue
        lead_pct = _number(parts[9]) if len(parts) > 9 else None
        out.append({"name": parts[1].strip(), "change_pct": round(_number(parts[5]), 2),
                    "lead_stock": parts[12].strip() if len(parts) > 12 else "",
                    "lead_pct": round(lead_pct, 2) if lead_pct is not None else None})
    return out


def _xuangubao_breadth(raw: bytes | str) -> dict | None:
    """解析选股宝单次分时涨跌家数接口，取最新快照。"""
    doc = _loads(raw)
    rows = doc.get("data") if isinstance(doc, dict) else None
    last = rows[-1] if isinstance(rows, list) and rows and isinstance(rows[-1], dict) else None
    up, down = (int(last.get("rise_count") or 0), int(last.get("fall_count") or 0)) if last else (0, 0)
    if up == 0 and down == 0: return None
    flat = last.get("flat_count")
    return {"up": up, "down": down, "flat": int(flat) if flat is not None else None,
            "limit_up": int(last.get("limit_up_count") or 0), "limit_down": int(last.get("limit_down_count") or 0)}


def _eastmoney_sector_rows(raw: bytes | str) -> list[dict]:
    out = []
    for row in _eastmoney_rows(raw):
        name = row.get("f14") or row.get("name")
        if not name: continue
        lead = row.get("f136") if "f136" in row else (row.get("f129") if "f129" in row else row.get("lead_pct"))
        out.append({"name": str(name), "change_pct": _normal_pct(row.get("f3") if "f3" in row else row.get("change_pct")),
                    "lead_stock": row.get("f128") or row.get("lead_stock") or row.get("f20") or "",
                    "lead_pct": _normal_pct(lead), "code": row.get("f12") or ""})
    return out


def _breadth(raw: bytes | str) -> dict | None:
    rows = _eastmoney_rows(raw)
    total = _eastmoney_total(raw)
    if total is not None and total > len(rows): return None
    counts = dict.fromkeys(("up", "down", "flat", "limit_up", "limit_down"), 0)
    for row in rows:
        pct = _number(row.get("f3"))
        if pct is None: continue
        counts["up" if pct > 0 else "down" if pct < 0 else "flat"] += 1
        if pct >= 9.5:
            counts["limit_up"] += 1
        elif pct <= -9.5:
            counts["limit_down"] += 1
    return counts if rows and (counts["up"] or counts["down"]) else None


# panel.kangupiao.cn：成交额、国家队（ETF 护盘）与收盘后 panel 全市场复核数据
def _panel_json(path: str) -> dict | None:
    """拉 panel.kangupiao.cn 的 JSON；超时或失败一律返回 None 优雅回退。"""
    try:
        doc = _loads(_pkg_attr("get", get)(f"{config.PANEL_BASE_URL}/{path}", timeout=config.PANEL_TIMEOUT))
        return doc if isinstance(doc, dict) else None
    except Exception as exc:
        _log(f"  ashare: panel {path} 失败 {type(exc).__name__}")
        return None


def _panel_national_team(live: dict | None) -> dict | None:
    """nt/live.json → ashare.national_team；live 整体不可用为 null。"""
    if not isinstance(live, dict) or not live.get("date"): return None
    confirm = live.get("confirm")
    if isinstance(confirm, dict):
        net_n = _number(confirm.get("netN"))
        confirm = {"d": confirm.get("d"), "net": _number(confirm.get("net")),
                   "netN": int(net_n) if net_n is not None else None}
    return {"date": str(live.get("date")), "session": live.get("session"), "p": _number(live.get("p")),
            "level": live.get("level"), "title": live.get("title"), "confirm": confirm if isinstance(confirm, dict) else None,
            "source": "panel.kangupiao.cn"}


def _panel_prev_mkt(live: dict) -> float | None:
    """上一交易日两市成交额：优先 live.prev_mkt，缺了从 nt/history.json 里确定性取最后一天。"""
    prev = _number(live.get("prev_mkt"))
    if prev is not None: return prev
    date = str(live.get("date") or "")
    days = (_pkg_attr("_panel_json", _panel_json)("nt/history.json") or {}).get("days")
    earlier = [row for row in (days if isinstance(days, list) else []) if isinstance(row, dict) and str(row.get("d") or "") < date]
    return _number(max(earlier, key=lambda row: str(row.get("d") or "")).get("mkt")) if earlier else None


def _panel_breadth(panel: dict) -> dict | None:
    """panel.json breadth 数组最后一个元素 → 经聚宽对账验证的全市场家数。"""
    breadth = panel.get("breadth")

    def last(key):
        arr = breadth.get(key) if isinstance(breadth, dict) else None
        value = _number(arr[-1]) if isinstance(arr, list) and arr else None
        return int(value) if value is not None else None

    up, down = last("up"), last("dn")
    if up is None and down is None: return None
    return {"up": up, "down": down, "flat": last("flat"),
            "limit_up": last("lu"), "limit_down": last("ld"), "source": "panel"}


def _panel_industry(panel: dict) -> tuple[list[dict], list[dict]] | None:
    """panel.json 申万二级行业 → (leaders, laggards)；无个股字段，lead 一律 null。"""
    rows = (panel.get("industry") or {}).get("rows")
    parsed = [{"name": str(row.get("name") or "").strip(), "change_pct": round(_number(row.get("r1")) * 100, 2),
               "lead_stock": None, "lead_pct": None}
              for row in rows if isinstance(row, dict) and str(row.get("name") or "").strip()
              and _number(row.get("r1")) is not None] if isinstance(rows, list) else []
    if not parsed: return None
    return (sorted(parsed, key=lambda row: -row["change_pct"])[:5],
            sorted(parsed, key=lambda row: row["change_pct"])[:5])


def _east_laggard_fill(laggards: list[dict]) -> None:
    """东财板块路径补真实领跌股：fs=b:{板块} 升序第一只跌股，跌不动才填。"""
    for row in laggards:
        code = str(row.get("code") or "").strip()
        if not code: continue
        try:
            url = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=0&np=1&fltt=2"
                   f"&invt=2&fid=f3&fs=b:{code}&fields=f3,f12,f14&ut=b2884a393a59ad64002292a3e90d46a5")
            for stock in _eastmoney_rows(_pkg_attr("_market_get", _market_get)(url, _EAST_HEADERS)):
                name, pct = str(stock.get("f14") or "").strip(), _normal_pct(stock.get("f3"))
                if name and pct is not None and pct <= 0:
                    row["lead_stock"], row["lead_pct"] = name, pct
                    break
        except Exception as exc:
            _log(f"  ashare: 东财领跌股 {code} 失败 {type(exc).__name__}")


def _sina_indices(market_get, bj: datetime, today_str: str, pre_open: bool) -> tuple[list[dict], str, str]:
    """新浪指数 → (indices, trade_date, session)；新浪整体不可用就抛异常。"""
    fields = _sina_fields(market_get(_SINA_INDEX_URL, {"Referer": "https://finance.sina.com.cn/"}))
    sh_full = fields.get("sh000001") or []
    trade_date = today_str
    session = "prev_close" if pre_open else "intraday" if (bj.hour, bj.minute) < (15, 0) else "closed"
    if len(sh_full) > 30 and re.match(r"^\d{4}-\d{2}-\d{2}$", sh_full[30].strip()):
        trade_date = sh_full[30].strip()
        if trade_date < today_str:
            session = "prev_close"
        elif not pre_open and len(sh_full) > 31 and sh_full[31].strip() >= "15:00:00":
            session = "closed"
    if pre_open and trade_date >= today_str:
        # 盘前冷启动且数据源已翻到今日日期：回退到上一个工作日，避免错配昨收 panel / live
        day = bj.date() - timedelta(days=1)
        while day.weekday() >= 5:
            day -= timedelta(days=1)
        trade_date, session = day.isoformat(), "prev_close"
    indices = [{k: v for k, v in parsed.items() if k != "region"} for symbol, ident, name in _SINA_INDEX_SPECS
               if (parsed := _sina_index(fields.get(symbol, []), name, ident, "asia"))]
    if not indices:
        raise RuntimeError("新浪指数为空")
    return indices, trade_date, session


def _sector_pools(market_get) -> tuple[list[dict], list[dict], str]:
    """行业板块：首选新浪单次全行业接口，失败再退回东方财富（升/降序分抓，避免 pz 截断把涨幅中游当领跌）。"""
    try:
        rows = _sina_sector_rows(market_get(_SINA_SECTOR_URL, {"Referer": "https://finance.sina.com.cn/"}))
        if rows: return rows, rows, "sina"
    except Exception as exc:
        _log(f"  ashare: 新浪行业板块失败 {type(exc).__name__}")
    leaders, laggards, up_total = [], [], None
    try:
        raw_up = market_get(f"{_EAST_SECTOR_BASE}&pz=30&po=1", _EAST_HEADERS)
        leaders, up_total = _eastmoney_sector_rows(raw_up), _eastmoney_total(raw_up)
    except Exception as exc:
        _log(f"  ashare: 东财领涨行业失败 {type(exc).__name__}")
    try:
        # po=0 升序可能把停牌/空涨跌板块排在最前，多抓 50 条滤掉 None 再取前 5
        laggards = _eastmoney_sector_rows(market_get(f"{_EAST_SECTOR_BASE}&pz=50&po=0", _EAST_HEADERS))
    except Exception as exc:
        _log(f"  ashare: 东财领跌行业失败 {type(exc).__name__}")
        if leaders and (up_total is None or up_total <= len(leaders)):
            laggards = leaders
    return leaders, laggards, "east" if leaders or laggards else ""


def _east_index_breadth(raw: bytes | str) -> dict | None:
    """东财指数汇总：上证 A 股(000002) + 深证 A 指(399107) 的 f104/f105/f106 为全市场家数。"""
    seen: dict[str, list[float]] = {}
    for row in _eastmoney_rows(raw):
        if not isinstance(row, dict): continue
        code = str(row.get("f12") or "")
        if code not in ("000002", "399107"): continue
        vals = [_number(row.get(key)) for key in ("f104", "f105", "f106")]
        if any(v is None or v < 0 for v in vals): continue
        seen[code] = vals
    if len(seen) != 2: return None
    up, down, flat = (int(sum(v[i] for v in seen.values())) for i in range(3))
    if up + down <= 0: return None
    return {"up": up, "down": down, "flat": flat, "limit_up": None, "limit_down": None}


def _pool_count(market_get, url: str) -> int | None:
    """东财涨停/跌停池 data.tc；单池失败仅该类计数缺失。"""
    try:
        doc = _loads(market_get(url, _EAST_HEADERS))
        data = doc.get("data") if isinstance(doc, dict) else None
        tc = _number(data.get("tc")) if isinstance(data, dict) else None
        return int(tc) if tc is not None and tc >= 0 else None
    except Exception as exc:
        _log(f"  ashare: 东财涨跌停池失败 {type(exc).__name__}")
        return None


def _realtime_breadth(market_get, trade_date: str = "") -> dict | None:
    """全市场涨跌家数与涨跌停：首选选股宝单次接口，失败再退回东财指数汇总 + 涨跌停池。"""
    try:
        breadth = _xuangubao_breadth(market_get(_XGB_URL, {"Referer": "https://xuangubao.cn/"}))
        if breadth is not None: return breadth
    except Exception as exc:
        _log(f"  ashare: 选股宝涨跌家数失败 {type(exc).__name__}")
    try:
        breadth = _east_index_breadth(market_get(_EAST_BREADTH_URL, _EAST_HEADERS))
    except Exception as exc:
        _log(f"  ashare: 东财指数涨跌家数失败 {type(exc).__name__}")
        return None
    if breadth is None: return None
    ymd = str(trade_date or "").replace("-", "")
    breadth["limit_up"] = _pool_count(market_get, _ZT_POOL_URL.format(ymd=ymd))
    breadth["limit_down"] = _pool_count(market_get, _DT_POOL_URL.format(ymd=ymd))
    return breadth


def ashare(now: datetime | None = None, prev_ashare: dict | None = None) -> dict | None:
    now = now or datetime.now(timezone.utc)
    market_get, panel_json = _pkg_attr("_market_get", _market_get), _pkg_attr("_panel_json", _panel_json)
    bj = now.astimezone(timezone(timedelta(hours=8)))
    today_str = bj.date().isoformat()
    pre_open = (bj.hour, bj.minute) < (9, 30)
    # 09:30 开盘前数据源常已翻到今天并把成交额、涨跌家数清零：上一版有完整昨收就直接沿用
    if (pre_open and isinstance(prev_ashare, dict) and prev_ashare.get("indices")
            and str(prev_ashare.get("trade_date") or "") and str(prev_ashare.get("trade_date") or "") < today_str
            and (prev_ashare.get("turnover_bn") is not None or prev_ashare.get("breadth") is not None)):
        reused = dict(prev_ashare)
        reused.update(asof=now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
                      session="prev_close", policy_highlights=[])
        live = panel_json("nt/live.json")
        if live is not None:
            reused["national_team"] = _panel_national_team(live)
        return reused
    try:
        indices, trade_date, session = _sina_indices(market_get, bj, today_str, pre_open)
    except Exception as exc:
        _log(f"  ashare: 新浪失败 {type(exc).__name__}")
        return None
    # —— panel.kangupiao.cn：两市成交额与国家队判断 ——
    turnover = sum((x.get("amount_bn") or 0) for x in indices[:2]) or None
    turnover_source, prev_turnover = "realtime", None
    live = panel_json("nt/live.json")
    national_team = _panel_national_team(live)
    if isinstance(live, dict) and str(live.get("date") or "") == trade_date:
        mkt = _number(live.get("mkt"))
        # 收盘后两路同口径累计：panel 首个快照常漏集合竞价末段，累计量取较大者更完整
        if mkt is not None and not (session == "closed" and turnover is not None and turnover > mkt):
            turnover, turnover_source = mkt, "panel"
        prev_turnover = _panel_prev_mkt(live)
    if prev_turnover is None and prev_ashare and str(prev_ashare.get("trade_date") or "") != trade_date:
        prev_turnover = _number(prev_ashare.get("turnover_bn"))
    # 展示口径守恒：先把两端统一到两位小数，差值再用同一对数字算出
    turnover = round(turnover, 2) if turnover is not None else None
    prev_turnover = round(prev_turnover, 2) if prev_turnover is not None else None
    delta = round(turnover - prev_turnover, 2) if turnover is not None and prev_turnover is not None else None
    leaders_pool, laggards_pool, sector_source = _sector_pools(market_get)
    leaders = [{k: v for k, v in row.items() if k != "code"} for row in
               _dedupe_sectors(sorted((r for r in leaders_pool if r.get("change_pct") is not None),
                                      key=lambda row: row["change_pct"], reverse=True), 5)] if leaders_pool else []
    laggards = _dedupe_sectors(sorted((r for r in laggards_pool if r.get("change_pct") is not None),
                                      key=lambda row: row["change_pct"]), 5) if laggards_pool else []
    # 领跌行业不得标上涨股：板块接口只给领涨股，不是真实领跌股，先一律置空
    for row in laggards:
        row["lead_stock"], row["lead_pct"] = None, None
    if sector_source == "east":
        _east_laggard_fill(laggards)
    for row in laggards:
        row.pop("code", None)
    breadth = _realtime_breadth(market_get, trade_date)
    if breadth is not None:
        breadth["source"] = "realtime"
    # —— panel.json：数据与今日一致时接管经聚宽对账验证的 breadth 与申万二级行业 ——
    panel = panel_json("panel.json")
    if isinstance(panel, dict) and str(panel.get("asof") or "") == trade_date:
        breadth = _panel_breadth(panel) or breadth
        leaders, laggards = _panel_industry(panel) or (leaders, laggards)
    return {"asof": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "trade_date": trade_date, "session": session, "indices": indices,
            "turnover_bn": turnover, "prev_turnover_bn": prev_turnover, "turnover_delta_bn": delta,
            "turnover_source": turnover_source, "breadth": breadth, "national_team": national_team,
            "leaders": leaders, "laggards": laggards, "policy_highlights": []}
