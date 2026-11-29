"""美联储利率预期与 FOMC 会议数据层。"""
from __future__ import annotations
import json
import math
import re
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from html import unescape
from zoneinfo import ZoneInfo
from .base import _log, _number, _pkg_attr, get
from .fed_dotplot import latest_sep_url, parse_dot_plot
ET = ZoneInfo('America/New_York')
BJ = timezone(timedelta(hours=8))
NYFED_URL = 'https://markets.newyorkfed.org/api/rates/unsecured/effr/last/5.json'
FOMC_URL = 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm'
POLY_URL = 'https://gamma-api.polymarket.com/events?active=true&closed=false&limit=50&tag_slug=fed-rates'
POLY_DASHBOARD = 'https://polymarket.com/zh/dashboards/fed-rates'
KALSHI_OPEN_URL = 'https://api.elections.kalshi.com/trade-api/v2/events?series_ticker=KXFEDDECISION&status=open&with_nested_markets=true'
KALSHI_SETTLED_URL = 'https://api.elections.kalshi.com/trade-api/v2/events?series_ticker=KXFEDDECISION&status=settled&with_nested_markets=true&limit=5'
OUTCOME_SPECS = (('cut_50p', -50, '降息 ≥50bp'), ('cut_25', -25, '降息 25bp'), ('hold', 0, '维持不变'), ('hike_25', 25, '加息 25bp'), ('hike_50p', 50, '加息 ≥50bp'))
BP_BY_KEY = {key: bp for key, bp, _ in OUTCOME_SPECS}
LABEL_BY_KEY = {key: label for key, _, label in OUTCOME_SPECS}
POLY_OUTCOMES = {'50+ bps decrease': 'cut_50p', '25 bps decrease': 'cut_25', 'no change': 'hold', '25 bps increase': 'hike_25', '50+ bps increase': 'hike_50p'}
KALSHI_OUTCOMES = {('Cut', '>25'): 'cut_50p', ('Cut', '25'): 'cut_25', ('Hike', '0'): 'hold', ('Hike', '25'): 'hike_25', ('Hike', '>25'): 'hike_50p'}
MONTHS = {name: index for index, name in enumerate(('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'), 1)}
MONTHS.update({name[:3]: index for name, index in list(MONTHS.items())})
KALSHI_MONTHS = {'JAN': 1, 'FEB': 2, 'MAR': 3, 'APR': 4, 'MAY': 5, 'JUN': 6, 'JUL': 7, 'AUG': 8, 'SEP': 9, 'OCT': 10, 'NOV': 11, 'DEC': 12}
HAWK_LABEL = {-50: '降息 25bp 或不降息', -25: '维持不变或加息', 0: '意外加息', 25: '加息 ≥50bp', 50: None}
DOVISH_LABEL = {50: '加息 25bp 或维持不变', 25: '维持不变或降息', 0: '意外降息', -25: '降息 ≥50bp', -50: None}
def _loads(raw):
    if isinstance(raw, (dict, list)): return raw
    if raw is None: return None
    text = raw.decode('utf-8-sig', 'replace') if isinstance(raw, bytes) else str(raw)
    return json.loads(text)
def _parse_dt(value) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
def _iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')
def _bj(dt: datetime) -> str:
    return dt.astimezone(BJ).strftime('%Y-%m-%d %H:%M')
def _meeting_obj(day, release: datetime, has_sep: bool) -> dict:
    return {'id': day.isoformat()[:7], 'date': day.isoformat(), 'release_at': _iso_z(release), 'time_bj': _bj(release), 'has_sep': bool(has_sep)}
def _release_meeting(day) -> dict:
    release = datetime(day.year, day.month, day.day, 14, 0, tzinfo=ET)
    return _meeting_obj(day, release, False)
def parse_nyfed_effr(raw) -> dict | None:
    try:
        doc = _loads(raw)
    except Exception:
        return None
    rows = (doc or {}).get('refRates') if isinstance(doc, dict) else None
    for row in rows or []:
        if not isinstance(row, dict) or str(row.get('type', '')).upper() != 'EFFR': continue
        low, high, effr = (_number(row.get(k)) for k in ('targetRateFrom', 'targetRateTo', 'percentRate'))
        if low is None or high is None: continue
        return {'low': round(low, 2), 'high': round(high, 2), 'effr': round(effr, 2) if effr is not None else None, 'asof': str(row.get('effectiveDate') or '')[:10] or None, 'source': 'nyfed'}
    return None
def _strip_tags(fragment: str) -> str:
    return re.sub('\\s+', ' ', re.sub('<[^>]+>', '', unescape(fragment))).strip()
def parse_fomc_calendar(html: bytes | str) -> list[dict]:
    text = html.decode('utf-8-sig', 'replace') if isinstance(html, bytes) else str(html or '')
    meetings: dict[tuple[str, str], dict] = {}
    panels = re.split('<div class="panel panel-default">', text)
    pair_re = re.compile('fomc-meeting__month[^>]*>\\s*<strong>(.*?)</strong>.*?fomc-meeting__date[^>]*>(.*?)</div>', re.S)
    for panel in panels[1:]:
        head = re.search('(20\\d{2})\\s+FOMC\\s+Meetings', _strip_tags(panel[:1200]), re.I)
        if not head: continue
        year = int(head.group(1))
        for month_html, date_html in pair_re.findall(panel):
            month_text = _strip_tags(month_html).lower()
            date_text = _strip_tags(date_html)
            if 'notation' in date_text.lower() or 'unscheduled' in date_text.lower(): continue
            has_sep = '*' in date_text
            nums = [int(x) for x in re.findall('\\d{1,2}', re.sub('\\*', '', date_text))]
            if not nums: continue
            start_day, end_day = (nums[0], nums[-1])
            parts = [p.strip() for p in month_text.split('/') if p.strip()]
            if not parts or parts[0] not in MONTHS: continue
            start_month = MONTHS[parts[0]]
            month = start_month
            if end_day < start_day:
                if len(parts) > 1 and parts[1] in MONTHS:
                    month = MONTHS[parts[1]]
                else:
                    month += 1
            end_year = year + (1 if month > 12 or (end_day < start_day and month < start_month) else 0)
            month = (month - 1) % 12 + 1
            try:
                day = datetime(end_year, month, end_day).date()
            except ValueError:
                continue
            release = datetime(end_year, month, end_day, 14, 0, tzinfo=ET)
            item = _meeting_obj(day, release, has_sep)
            meetings[item['date'], item['release_at']] = item
    return sorted(meetings.values(), key=lambda x: x['release_at'])
def _price_list(value) -> list:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return value if isinstance(value, list) else []
def _poly_prob(market: dict):
    prices = _price_list(market.get('outcomePrices'))
    return _number(prices[0]) if prices else None
def _norm_probs(raw: dict) -> dict | None:
    """5 个互斥结果归一成和恰为 100.0 的百分比：最大余数法（汉密尔顿），以 0.1 个百分点
    （1000 个十分位）为单位分配；余数并列按 OUTCOME_SPECS 固定顺序，确定性且对原始权重单调。"""
    keys = list(BP_BY_KEY)
    if any(key not in raw or raw[key] is None for key in keys): return None
    weights = [max(0.0, w) if math.isfinite(w := _number(raw[key]) or 0.0) else 0.0 for key in keys]
    total = sum(weights)
    if total <= 0: return None
    quotas = [Fraction(w) * 1000 / Fraction(total) for w in weights]
    tenths = [int(quota) for quota in quotas]
    order = sorted(range(len(keys)), key=lambda i: (-(quotas[i] - tenths[i]), i))
    for i in order[: 1000 - sum(tenths)]:
        tenths[i] += 1
    return {key: tenths[i] / 10 for i, key in enumerate(keys)}
def _match_meeting(day, meetings: list[dict], max_days: int=7) -> dict | None:
    if not day or not meetings: return None
    exact = next((m for m in meetings if m.get('date') == day.isoformat()), None)
    if exact: return exact
    try:
        scored = [(abs((datetime.fromisoformat(m['date']).date() - day).days), m) for m in meetings]
    except (KeyError, ValueError):
        return None
    scored = [x for x in scored if x[0] <= max_days]
    return min(scored, key=lambda x: (x[0], x[1]['date']))[1] if scored else None
def parse_polymarket_fed(raw, meetings: list[dict] | None=None) -> list[dict]:
    try:
        doc = _loads(raw)
    except Exception:
        return []
    events = doc if isinstance(doc, list) else (doc or {}).get('events', [])
    out = []
    for ev in events if isinstance(events, list) else []:
        if not isinstance(ev, dict): continue
        title = str(ev.get('title') or '')
        if not re.match('^Fed\\s+[Dd]ecision\\s+in\\s+[A-Za-z]+', title): continue
        raw_prob, delta = ({}, {})
        for market in ev.get('markets') or []:
            if not isinstance(market, dict): continue
            key = POLY_OUTCOMES.get(str(market.get('groupItemTitle') or '').strip().lower())
            if not key: continue
            prob = _poly_prob(market)
            move = _number(market.get('oneDayPriceChange'))
            raw_prob[key] = prob
            delta[key] = round(move * 100, 1) if move is not None else 0.0
        probs = _norm_probs(raw_prob)
        end = _parse_dt(ev.get('endDate'))
        if not probs or end is None: continue
        day = end.astimezone(ET).date()
        hit = _match_meeting(day, meetings or [])
        meeting = hit or _release_meeting(day)
        volume = _number(ev.get('volume'))
        out.append({**meeting, 'source': 'polymarket', 'prob': probs, 'delta': delta, 'volume_usd': int(round(volume)) if volume is not None else None, 'url': f"https://polymarket.com/event/{ev.get('slug')}" if ev.get('slug') else None})
    return sorted({x['id'] + x['date']: x for x in out}.values(), key=lambda x: x['release_at'])
def _kalshi_price(market: dict):
    bid, ask = (_number(market.get('yes_bid_dollars')), _number(market.get('yes_ask_dollars')))
    if bid is not None and ask is not None: return (bid + ask) / 2
    return _number(market.get('last_price_dollars'))
def _kalshi_release(ev: dict) -> datetime | None:
    direct = _parse_dt(ev.get('strike_date'))
    if direct: return direct
    close = next((_parse_dt(m.get('close_time')) for m in ev.get('markets') or [] if isinstance(m, dict) and _parse_dt(m.get('close_time'))), None)
    return close + timedelta(minutes=1) if close else None
def _kalshi_event_date(ev: dict, release: datetime | None):
    if release: return release.astimezone(ET).date()
    ticker = str(ev.get('event_ticker') or '')
    m = re.search('-(\\d{2})([A-Z]{3})$', ticker)
    sub = re.search('On\\s+[A-Za-z]+\\s+(\\d{1,2}),\\s+(\\d{4})', str(ev.get('sub_title') or ''))
    if m and m.group(2) in KALSHI_MONTHS:
        year = 2000 + int(m.group(1))
        month = KALSHI_MONTHS[m.group(2)]
        day = int(sub.group(1)) if sub and int(sub.group(2)) == year else 1
        try:
            return datetime(year, month, day).date()
        except ValueError:
            return None
    return None
def parse_kalshi_open(raw, meetings: list[dict] | None=None) -> list[dict]:
    try:
        doc = _loads(raw)
    except Exception:
        return []
    out = []
    for ev in (doc or {}).get('events') or []:
        if not isinstance(ev, dict): continue
        raw_prob, delta, previous = ({}, {}, {})
        for market in ev.get('markets') or []:
            if not isinstance(market, dict): continue
            strike = market.get('custom_strike') if isinstance(market.get('custom_strike'), dict) else {}
            key = next((v for (side, amount), v in KALSHI_OUTCOMES.items() if str(strike.get(side)) == amount), None)
            if not key: continue
            cur = _kalshi_price(market)
            prev = _number(market.get('previous_price_dollars'))
            raw_prob[key] = cur
            previous[key] = prev
            delta[key] = round((cur - prev) * 100, 1) if cur is not None and prev is not None else 0.0
        probs = _norm_probs(raw_prob)
        release = _kalshi_release(ev)
        day = _kalshi_event_date(ev, release)
        if not probs or day is None: continue
        hit = _match_meeting(day, meetings or [])
        if hit:
            meeting = dict(hit)
        elif release:
            meeting = _meeting_obj(day, release.astimezone(timezone.utc), False)
        else:
            meeting = _release_meeting(day)
        out.append({**meeting, 'source': 'kalshi', 'prob': probs, 'delta': delta, 'volume_usd': None, 'url': None})
    return sorted({x['id'] + x['date']: x for x in out}.values(), key=lambda x: x['release_at'])
def parse_kalshi_settled(raw) -> dict | None:
    try:
        doc = _loads(raw)
    except Exception:
        return None
    candidates = []
    for ev in (doc or {}).get('events') or []:
        if not isinstance(ev, dict): continue
        rows = {}
        for market in ev.get('markets') or []:
            if not isinstance(market, dict): continue
            strike = market.get('custom_strike') if isinstance(market.get('custom_strike'), dict) else {}
            key = next((v for (side, amount), v in KALSHI_OUTCOMES.items() if str(strike.get(side)) == amount), None)
            if key:
                rows[key] = market
        actual_key = next((key for key, row in rows.items() if str(row.get('result')).lower() == 'yes'), None)
        if not actual_key: continue
        prev = {key: _number(row.get('previous_price_dollars')) or 0.0 for key, row in rows.items()}
        has_prev = max(prev.values(), default=0.0) > 0
        expected_key = max(BP_BY_KEY, key=lambda key: prev.get(key, 0.0)) if has_prev else None
        release = _kalshi_release(ev)
        day = _kalshi_event_date(ev, release)
        if release is None or day is None: continue
        actual_bp = BP_BY_KEY[actual_key]
        expected_bp = BP_BY_KEY[expected_key] if expected_key else None
        surprise = ('hawkish' if actual_bp > expected_bp else 'dovish' if actual_bp < expected_bp else 'inline') if expected_bp is not None else None
        surprise_zh = {'hawkish': '高于预期（偏鹰）', 'dovish': '低于预期（偏鸽）', 'inline': '符合预期'}.get(surprise)
        candidates.append((release, {'id': day.isoformat()[:7], 'date': day.isoformat(), 'time_bj': _bj(release), 'actual_key': actual_key, 'actual_bp': actual_bp, 'actual_label': LABEL_BY_KEY[actual_key], 'expected_key': expected_key, 'expected_bp': expected_bp, 'expected_label': LABEL_BY_KEY.get(expected_key), 'expected_prob': round(prev.get(expected_key, 0.0) * 100, 1) if expected_key else None, 'surprise': surprise, 'surprise_zh': surprise_zh, 'source': 'kalshi'}))
    return max(candidates, key=lambda x: x[0])[1] if candidates else None
def _range_for(current: dict | None, bp: int):
    low, high = (_number((current or {}).get('low')), _number((current or {}).get('high')))
    if low is None or high is None: return None
    return [round(low + bp / 100, 2), round(high + bp / 100, 2)]
def _outcome_rows(ev: dict, current: dict | None) -> list[dict]:
    return [{'key': key, 'bp': bp, 'label': label, 'prob': round(_number((ev.get('prob') or {}).get(key)) or 0.0, 1), 'delta_1d': round(_number((ev.get('delta') or {}).get(key)) or 0.0, 1), 'range': _range_for(current, bp)} for key, bp, label in OUTCOME_SPECS]
def _consensus(outcomes: list[dict], current: dict | None) -> dict | None:
    if not outcomes: return None
    row = max(outcomes, key=lambda x: (x['prob'], -abs(x['bp'])))
    target = row.get('range')
    return {'key': row['key'], 'bp': row['bp'], 'label': row['label'], 'prob': row['prob'], 'delta_1d': row.get('delta_1d', 0.0), 'target_low': target[0] if target else None, 'target_high': target[1] if target else None}
def _range_text(rng) -> str:
    return f'{rng[0]:.2f}%–{rng[1]:.2f}%' if rng else ''
def _scenario_note(kind: str, edge_bp: int, rng) -> str | None:
    if not rng: return None
    if edge_bp == 50: return f'升至 {rng[0]:.2f}% 以上'
    if edge_bp == -50: return f'降至 {rng[1]:.2f}% 以下'
    base = _range_text(rng)
    if edge_bp == 0: return f"维持 {base} 或{('更高' if kind == 'hawkish' else '更低')}"
    return f"利率 {base} 或{('更高' if kind == 'hawkish' else '更低')}"
def _scenarios(outcomes: list[dict], consensus_bp: int, current: dict | None) -> dict:
    out = {}
    for kind, cmp_fn, labels in (('hawkish', lambda bp: bp > consensus_bp, HAWK_LABEL), ('dovish', lambda bp: bp < consensus_bp, DOVISH_LABEL)):
        rows = [row for row in outcomes if cmp_fn(row['bp'])]
        prob = round(sum((row['prob'] for row in rows)), 1)
        label = labels.get(consensus_bp)
        edge = None
        if rows and label is not None:
            edge_bp = min((r['bp'] for r in rows), default=consensus_bp) if kind == 'hawkish' else max((r['bp'] for r in rows), default=consensus_bp)
            edge = _scenario_note(kind, edge_bp, _range_for(current, edge_bp))
        out[kind] = {'prob': prob if label is not None else 0.0, 'label': label, 'target_note': edge}
    return out
def _pick_event(group: dict, preferred: str) -> dict | None:
    return group.get(preferred) or group.get('polymarket') or group.get('kalshi')
def _attach_event(ev: dict, meetings: list[dict], groups: dict) -> None:
    day = datetime.fromisoformat(ev['date']).date()
    hit = _match_meeting(day, meetings)
    if hit:
        meeting = hit
    else:
        release = _parse_dt(ev.get('release_at'))
        meeting = ev if release else _release_meeting(day)
        meetings.append({k: meeting[k] for k in ('id', 'date', 'release_at', 'time_bj', 'has_sep')})
        meetings.sort(key=lambda x: x['release_at'])
    key = meeting['id']
    groups.setdefault(key, {'meeting': meeting})[ev['source']] = {**ev, **{k: meeting[k] for k in ('id', 'date', 'release_at', 'time_bj', 'has_sep')}}
def build_fed_rates(nyfed=None, fomc_html=None, polymarket=None, kalshi_open=None, kalshi_settled=None, sep_html=None, sep_date: str | None=None, sep_url: str | None=None, now: datetime | None=None) -> dict | None:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    current = parse_nyfed_effr(nyfed) if nyfed is not None else None
    fomc_all = parse_fomc_calendar(fomc_html or '')
    fomc = [m for m in fomc_all if (_parse_dt(m['release_at']) or now) > now]
    kalshi_events = parse_kalshi_open(kalshi_open, fomc) if kalshi_open is not None else []
    poly_events = parse_polymarket_fed(polymarket, fomc) if polymarket is not None else []
    meetings = list(fomc)
    groups: dict[str, dict] = {}
    for ev in kalshi_events + poly_events:
        if (_parse_dt(ev.get('release_at')) or now) <= now: continue
        _attach_event(ev, meetings, groups)
    ordered = sorted(groups.values(), key=lambda g: g['meeting']['release_at'])
    ordered = [g for g in ordered if g.get('polymarket') or g.get('kalshi')][:4]
    if not ordered: return None
    source = 'polymarket' if ordered[0].get('polymarket') else 'kalshi'
    def build_full(group: dict) -> dict | None:
        ev = _pick_event(group, source)
        if not ev: return None
        outcomes = _outcome_rows(ev, current)
        cons = _consensus(outcomes, current)
        if not cons: return None
        kalshi_cons = None
        if source == 'polymarket' and group.get('kalshi'):
            k_rows = _outcome_rows(group['kalshi'], current)
            k_cons = _consensus(k_rows, current)
            if k_cons:
                kalshi_cons = {'key': k_cons['key'], 'label': k_cons['label'], 'prob': k_cons['prob']}
        return {**{k: ev[k] for k in ('id', 'date', 'release_at', 'time_bj', 'has_sep')}, 'volume_usd': ev.get('volume_usd') if ev.get('source') == 'polymarket' else None, 'url': ev.get('url') if ev.get('source') == 'polymarket' else None, 'outcomes': outcomes, 'consensus': cons, 'scenarios': _scenarios(outcomes, cons['bp'], current), 'kalshi_consensus': kalshi_cons}
    def brief_row(group: dict) -> dict | None:
        ev = _pick_event(group, source)
        if not ev: return None
        outcomes = _outcome_rows(ev, current)
        cons = _consensus(outcomes, current)
        if not cons: return None
        sums = {'hike': sum((r['prob'] for r in outcomes if r['bp'] > 0)), 'hold': sum((r['prob'] for r in outcomes if r['bp'] == 0)), 'cut': sum((r['prob'] for r in outcomes if r['bp'] < 0))}
        return {**{k: ev[k] for k in ('id', 'date', 'release_at', 'time_bj', 'has_sep')}, 'consensus_key': cons['key'], 'consensus_label': cons['label'], 'consensus_prob': cons['prob'], 'hike_prob': round(sums['hike'], 1), 'hold_prob': round(sums['hold'], 1), 'cut_prob': round(sums['cut'], 1), 'delta_1d': cons.get('delta_1d', 0.0)}
    next_meeting = build_full(ordered[0])
    rows = [row for row in (brief_row(g) for g in ordered) if row]
    if not next_meeting or not rows: return None
    dot_plot = parse_dot_plot(sep_html, meeting_date=sep_date, url=sep_url) if sep_html is not None else None
    return {'asof': _iso_z(now), 'source': source, 'source_label': 'Polymarket' if source == 'polymarket' else 'Kalshi', 'dashboard_url': POLY_DASHBOARD, 'current': current, 'next_meeting': next_meeting, 'meetings': rows[:4], 'last_decision': parse_kalshi_settled(kalshi_settled) if kalshi_settled is not None else None, 'dot_plot': dot_plot}
def fed_rates(now: datetime | None=None) -> dict | None:
    raw = {'nyfed': None, 'fomc_html': None, 'polymarket': None, 'kalshi_open': None, 'kalshi_settled': None}
    urls = {'nyfed': NYFED_URL, 'fomc_html': FOMC_URL, 'polymarket': POLY_URL, 'kalshi_open': KALSHI_OPEN_URL, 'kalshi_settled': KALSHI_SETTLED_URL}
    for name, url in urls.items():
        try:
            raw[name] = _pkg_attr('get', get)(url)
        except Exception as exc:
            _log(f'  fed_rates: {name} 失败 {type(exc).__name__}')
    sep_html, sep_date, sep_url = (None, None, None)
    if raw['fomc_html']:
        found = latest_sep_url(raw['fomc_html'])
        if found:
            sep_date, sep_url = found
            try:
                sep_html = _pkg_attr('get', get)(sep_url)
            except Exception as exc:
                _log(f'  fed_rates: sep_dotplot 失败 {type(exc).__name__}')
    try:
        return build_fed_rates(**raw, sep_html=sep_html, sep_date=sep_date, sep_url=sep_url, now=now)
    except Exception as exc:
        _log(f'  fed_rates: 组装失败 {type(exc).__name__}: {exc}')
        return None
