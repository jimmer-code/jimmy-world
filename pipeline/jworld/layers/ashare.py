"""A 股复盘数据层。"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

from .. import config
from .base import (
    _dedupe_sectors,
    _eastmoney_rows,
    _eastmoney_total,
    _log,
    _market_get,
    _normal_pct,
    _number,
    _pkg_attr,
    _sina_fields,
    get,
)

def _sina_index(fields: list[str], name: str, ident: str, region: str) -> dict | None:
    """Parse the compact s_* index format used by hq.sinajs.cn."""
    if len(fields) < 2:
        return None
    price = _number(fields[1])
    if price is None or price <= 0:
        return None
    change = _normal_pct(fields[3] if len(fields) > 3 else None)
    if change is None and len(fields) > 2:
        change = _normal_pct(fields[2])
    # Sina's s_* feeds expose amount as the sixth field in 万元.
    amount = _number(fields[5] if len(fields) > 5 else None)
    if amount is not None:
        amount = round(amount / 10000, 2)
    return {"id": ident, "name": name, "price": round(price, 2),
            "change_pct": change, "amount_bn": amount, "region": region}


def _sina_sector_rows(raw: bytes | str) -> list[dict]:
    """解析新浪行业板块：var S_Finance_bankuai_sinaindustry = {...}。"""
    text = raw.decode("gbk", "replace") if isinstance(raw, bytes) else str(raw)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return []
    doc = json.loads(text[start : end + 1])
    out = []
    for val in doc.values():
        parts = str(val).split(",")
        if len(parts) < 6:
            continue
        name = parts[1].strip()
        pct = _number(parts[5])
        if not name or pct is None:
            continue
        lead_pct = _number(parts[9]) if len(parts) > 9 else None
        lead_stock = parts[12].strip() if len(parts) > 12 else ""
        out.append({
            "name": name,
            "change_pct": round(pct, 2),
            "lead_stock": lead_stock,
            "lead_pct": round(lead_pct, 2) if lead_pct is not None else None,
        })
    return out


def _xuangubao_breadth(raw: bytes | str) -> dict | None:
    """解析选股宝单次分时涨跌家数接口，取最新快照。"""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    doc = json.loads(text)
    rows = doc.get("data") if isinstance(doc, dict) else None
    if not isinstance(rows, list) or not rows:
        return None
    last = rows[-1]
    if not isinstance(last, dict):
        return None
    up = int(last.get("rise_count") or 0)
    down = int(last.get("fall_count") or 0)
    if up == 0 and down == 0:
        return None
    return {
        "up": up,
        "down": down,
        "flat": int(last["flat_count"]) if last.get("flat_count") is not None else None,
        "limit_up": int(last.get("limit_up_count") or 0),
        "limit_down": int(last.get("limit_down_count") or 0),
    }


def _eastmoney_sector_rows(raw: bytes | str) -> list[dict]:
    rows = _eastmoney_rows(raw)
    out = []
    for row in rows:
        name = row.get("f14") or row.get("name")
        if not name:
            continue
        out.append({
            "name": str(name),
            "change_pct": _normal_pct(row.get("f3") if "f3" in row else row.get("change_pct")),
            "lead_stock": row.get("f128") or row.get("lead_stock") or row.get("f20") or "",
            "lead_pct": _normal_pct(row.get("f136") if "f136" in row else (row.get("f129") if "f129" in row else row.get("lead_pct"))),
            "code": row.get("f12") or "",
        })
    return out


def _breadth(raw: bytes | str) -> dict | None:
    rows = _eastmoney_rows(raw)
    if not rows:
        return None
    up = down = flat = limit_up = limit_down = 0
    for row in rows:
        pct = _number(row.get("f3"))
        if pct is None:
            continue
        if pct > 0:
            up += 1
        elif pct < 0:
            down += 1
        else:
            flat += 1
        if pct >= 9.5:
            limit_up += 1
        elif pct <= -9.5:
            limit_down += 1
    if up == 0 and down == 0:
        return None
    return {"up": up, "down": down, "flat": flat, "limit_up": limit_up, "limit_down": limit_down}


# ------------------------------------------------------------------
# panel.kangupiao.cn：成交额、国家队（ETF 护盘）与收盘后 panel 全市场复核数据
def _panel_json(path: str) -> dict | None:
    """拉 panel.kangupiao.cn 的 JSON；超时或失败一律返回 None 优雅回退。"""
    try:
        raw = _pkg_attr("get", get)(f"{config.PANEL_BASE_URL}/{path}", timeout=config.PANEL_TIMEOUT)
        doc = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else str(raw))
        return doc if isinstance(doc, dict) else None
    except Exception as exc:
        _log(f"  ashare: panel {path} 失败 {type(exc).__name__}")
        return None


def _panel_national_team(live: dict | None) -> dict | None:
    """nt/live.json → ashare.national_team；live 整体不可用为 null。"""
    if not isinstance(live, dict) or not live.get("date"):
        return None
    confirm = live.get("confirm")
    if isinstance(confirm, dict):
        net_n = _number(confirm.get("netN"))
        confirm = {"d": confirm.get("d"), "net": _number(confirm.get("net")),
                   "netN": int(net_n) if net_n is not None else None}
    else:
        confirm = None
    return {"date": str(live.get("date")), "session": live.get("session"),
            "p": _number(live.get("p")), "level": live.get("level"),
            "title": live.get("title"), "confirm": confirm,
            "source": "panel.kangupiao.cn"}


def _panel_prev_mkt(live: dict) -> float | None:
    """上一交易日两市成交额：优先 live.prev_mkt；缺了从 nt/history.json 的
    days[] 里取 d < live.date 的最后一天的 mkt，确定性算出。"""
    prev = _number(live.get("prev_mkt"))
    if prev is not None:
        return prev
    date = str(live.get("date") or "")
    history = _pkg_attr("_panel_json", _panel_json)("nt/history.json")
    days = (history or {}).get("days")
    if not isinstance(days, list):
        return None
    earlier = [row for row in days if isinstance(row, dict) and str(row.get("d") or "") < date]
    earlier.sort(key=lambda row: str(row.get("d") or ""))
    return _number(earlier[-1].get("mkt")) if earlier else None


def _panel_breadth(panel: dict) -> dict | None:
    """panel.json breadth 数组最后一个元素 → 经聚宽对账验证的全市场家数。"""
    breadth = panel.get("breadth")
    if not isinstance(breadth, dict):
        return None

    def last(key):
        arr = breadth.get(key)
        value = _number(arr[-1]) if isinstance(arr, list) and arr else None
        return int(value) if value is not None else None

    up, down = last("up"), last("dn")
    if up is None and down is None:
        return None
    return {"up": up, "down": down, "flat": last("flat"),
            "limit_up": last("lu"), "limit_down": last("ld"), "source": "panel"}


def _panel_industry(panel: dict) -> tuple[list[dict], list[dict]] | None:
    """panel.json 申万二级行业 → (leaders, laggards)；无个股字段，lead 一律 null。"""
    industry = panel.get("industry")
    rows = (industry or {}).get("rows")
    if not isinstance(rows, list):
        return None
    parsed = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        r1 = _number(row.get("r1"))
        if not name or r1 is None:
            continue
        parsed.append({"name": name, "change_pct": round(r1 * 100, 2),
                       "lead_stock": None, "lead_pct": None})
    if not parsed:
        return None
    leaders = sorted(parsed, key=lambda row: -row["change_pct"])[:5]
    laggards = sorted(parsed, key=lambda row: row["change_pct"])[:5]
    return leaders, laggards


def _east_laggard_fill(laggards: list[dict]) -> None:
    """东财板块路径补真实领跌股：fs=b:{板块} 升序第一只跌股，跌不动才填。"""
    for row in laggards:
        code = str(row.get("code") or "").strip()
        if not code:
            continue
        try:
            url = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=5&po=0&np=1&fltt=2"
                   f"&invt=2&fid=f3&fs=b:{code}&fields=f3,f12,f14&ut=b2884a393a59ad64002292a3e90d46a5")
            for stock in _eastmoney_rows(_pkg_attr("_market_get", _market_get)(url, {"Referer": "https://quote.eastmoney.com/"})):
                name = str(stock.get("f14") or "").strip()
                pct = _normal_pct(stock.get("f3"))
                if name and pct is not None and pct <= 0:
                    row["lead_stock"], row["lead_pct"] = name, pct
                    break
        except Exception as exc:
            _log(f"  ashare: 东财领跌股 {code} 失败 {type(exc).__name__}")


def ashare(now: datetime | None = None, prev_ashare: dict | None = None) -> dict | None:
    now = now or datetime.now(timezone.utc)
    market_get = _pkg_attr("_market_get", _market_get)
    panel_json = _pkg_attr("_panel_json", _panel_json)
    bj = now.astimezone(timezone(timedelta(hours=8)))
    today_str = bj.date().isoformat()
    pre_open = (bj.hour, bj.minute) < (9, 30)
    trade_date = today_str
    session = "prev_close" if pre_open else "intraday" if (bj.hour, bj.minute) < (15, 0) else "closed"

    # 09:30 开盘前新浪/东财常已把日期翻到今天并把成交额、涨跌家数清零：
    # 上一版已有上一交易日完整收盘快照时直接沿用（仅刷新 asof 与国家队状态），不拿空盘前覆盖昨收
    if (
        pre_open
        and isinstance(prev_ashare, dict)
        and prev_ashare.get("indices")
        and str(prev_ashare.get("trade_date") or "")
        and str(prev_ashare.get("trade_date") or "") < today_str
        and (prev_ashare.get("turnover_bn") is not None or prev_ashare.get("breadth") is not None)
    ):
        reused = dict(prev_ashare)
        reused["asof"] = now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
        reused["session"] = "prev_close"
        reused["policy_highlights"] = []
        live = panel_json("nt/live.json")
        if live is not None:
            reused["national_team"] = _panel_national_team(live)
        return reused

    url = "https://hq.sinajs.cn/list=sh000001,s_sh000001,s_sz399001,s_sz399006,s_sh000688,s_sh000300"
    try:
        raw = market_get(url, {"Referer": "https://finance.sina.com.cn/"})
        fields = _sina_fields(raw)
        sh_full = fields.get("sh000001") or []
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
            trade_date = day.isoformat()
            session = "prev_close"
        specs = [("s_sh000001", "sse", "上证指数"), ("s_sz399001", "szse", "深证成指"),
                 ("s_sz399006", "chinext", "创业板指"), ("s_sh000688", "star50", "科创50"),
                 ("s_sh000300", "csi300", "沪深300")]
        indices = []
        for symbol, ident, name in specs:
            parsed = _sina_index(fields.get(symbol, []), name, ident, "asia")
            if parsed:
                parsed.pop("region", None)
                indices.append(parsed)
        if not indices:
            raise RuntimeError("新浪指数为空")
    except Exception as exc:
        _log(f"  ashare: 新浪失败 {type(exc).__name__}")
        return None

    # —— panel.kangupiao.cn：两市成交额与国家队判断 ——
    turnover = sum((x.get("amount_bn") or 0) for x in indices[:2]) or None
    turnover_source = "realtime"
    prev_turnover = None
    live = panel_json("nt/live.json")
    national_team = _panel_national_team(live)
    if isinstance(live, dict) and str(live.get("date") or "") == trade_date:
        mkt = _number(live.get("mkt"))
        # 收盘后两路是同一口径的累计成交额：panel 收盘后首个快照常漏掉集合竞价末段（15:00 版曾少 92 亿），
        # 新浪指数额在 15:00 后即为终值；累计量只增不减，取较大者即较完整的一路
        if mkt is not None and not (session == "closed" and turnover is not None and turnover > mkt):
            turnover, turnover_source = mkt, "panel"
        prev_turnover = _panel_prev_mkt(live)
    if prev_turnover is None and prev_ashare and str(prev_ashare.get("trade_date") or "") != trade_date:
        prev_turnover = _number(prev_ashare.get("turnover_bn"))
    delta = round(turnover - prev_turnover, 2) if turnover is not None and prev_turnover is not None else None

    leaders, laggards, breadth = [], [], None
    # 行业板块：首选新浪单次全行业接口，失败再退回东方财富（升/降序分抓，避免 pz 截断把涨幅中游当领跌）
    leaders_pool: list[dict] = []
    laggards_pool: list[dict] = []
    sector_source = ""
    try:
        sina_hy_url = "https://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php"
        sina_rows = _sina_sector_rows(market_get(sina_hy_url, {"Referer": "https://finance.sina.com.cn/"}))
        if sina_rows:
            leaders_pool = sina_rows
            laggards_pool = sina_rows
            sector_source = "sina"
    except Exception as exc:
        _log(f"  ashare: 新浪行业板块失败 {type(exc).__name__}")
    if not sector_source:
        east_hdr = {"Referer": "https://quote.eastmoney.com/"}
        east_base = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&np=1&fltt=2&invt=2"
                     "&fid=f3&fs=m:90+t:2&fields=f3,f12,f14,f128,f136&ut=b2884a393a59ad64002292a3e90d46a5")
        up_total: int | None = None
        try:
            raw_up = market_get(f"{east_base}&pz=30&po=1", east_hdr)
            leaders_pool = _eastmoney_sector_rows(raw_up)
            up_total = _eastmoney_total(raw_up)
        except Exception as exc:
            _log(f"  ashare: 东财领涨行业失败 {type(exc).__name__}")
        try:
            # po=0 升序可能把停牌/空涨跌板块排在最前，多抓 50 条滤掉 None 再取前 5
            raw_dn = market_get(f"{east_base}&pz=50&po=0", east_hdr)
            laggards_pool = _eastmoney_sector_rows(raw_dn)
        except Exception as exc:
            _log(f"  ashare: 东财领跌行业失败 {type(exc).__name__}")
            if leaders_pool and (up_total is None or up_total <= len(leaders_pool)):
                laggards_pool = leaders_pool
        if leaders_pool or laggards_pool:
            sector_source = "east"
    if leaders_pool:
        up_sorted = sorted(
            (r for r in leaders_pool if r.get("change_pct") is not None),
            key=lambda row: row["change_pct"],
            reverse=True,
        )
        leaders = [{k: v for k, v in row.items() if k != "code"} for row in _dedupe_sectors(up_sorted, 5)]
    if laggards_pool:
        dn_sorted = sorted(
            (r for r in laggards_pool if r.get("change_pct") is not None),
            key=lambda row: row["change_pct"],
        )
        laggards = _dedupe_sectors(dn_sorted, 5)
        # 领跌行业不得标上涨股：板块接口只给领涨股，不是真实领跌股，先一律置空
        for row in laggards:
            row["lead_stock"], row["lead_pct"] = None, None
        if sector_source == "east":
            _east_laggard_fill(laggards)
        for row in laggards:
            row.pop("code", None)

    # 全市场涨跌家数与涨跌停：首选选股宝单次接口，失败再退回东财
    try:
        xgb_url = "https://flash-api.xuangubao.cn/api/market_indicator/line?fields=rise_count,fall_count,flat_count,limit_up_count,limit_down_count"
        breadth = _xuangubao_breadth(market_get(xgb_url, {"Referer": "https://xuangubao.cn/"}))
    except Exception as exc:
        _log(f"  ashare: 选股宝涨跌家数失败 {type(exc).__name__}")
    if breadth is None:
        try:
            breadth_url = ("https://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=5000&po=1&np=1&fltt=2"
                           "&invt=2&fid=f3&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23&fields=f3&ut=b2884a393a59ad64002292a3e90d46a5")
            breadth = _breadth(market_get(breadth_url, {"Referer": "https://quote.eastmoney.com/"}))
        except Exception as exc:
            _log(f"  ashare: 东财涨跌家数失败 {type(exc).__name__}")
    if breadth is not None:
        breadth["source"] = "realtime"

    # —— panel.json：数据与今日一致时接管经聚宽对账验证的 breadth 与申万二级行业 ——
    panel = panel_json("panel.json")
    if isinstance(panel, dict) and str(panel.get("asof") or "") == trade_date:
        panel_breadth = _panel_breadth(panel)
        if panel_breadth is not None:
            breadth = panel_breadth
        panel_industry = _panel_industry(panel)
        if panel_industry is not None:
            leaders, laggards = panel_industry

    return {"asof": now.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "trade_date": trade_date, "session": session, "indices": indices,
            "turnover_bn": round(turnover, 2) if turnover is not None else None,
            "prev_turnover_bn": prev_turnover, "turnover_delta_bn": delta,
            "turnover_source": turnover_source, "breadth": breadth,
            "national_team": national_team, "leaders": leaders,
            "laggards": laggards, "policy_highlights": []}
