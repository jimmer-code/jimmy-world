"""美联储 SEP 官方点阵图解析（来源 federalreserve.gov/monetarypolicy/fomcprojtabl*.htm）。"""

from __future__ import annotations

import re
from html import unescape

from .base import _number

FED_ORIGIN = "https://www.federalreserve.gov"
_MONTH_ZH = {
    "january": "1月", "february": "2月", "march": "3月", "april": "4月",
    "may": "5月", "june": "6月", "july": "7月", "august": "8月",
    "september": "9月", "october": "10月", "november": "11月", "december": "12月",
}


def _clean(fragment: str) -> str:
    text = unescape(re.sub(r"<[^>]+>", "", fragment)).replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def _table_rows(table_html: str) -> list[list[str]]:
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", table_html, re.S | re.I):
        cells = [_clean(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S | re.I)]
        if cells:
            rows.append(cells)
    return rows


def latest_sep_url(fomc_html: bytes | str) -> tuple[str, str] | None:
    """从 FOMC 日历页提取最新一份官方 SEP 预测表链接 → (YYYY-MM-DD, full_url)。"""
    text = fomc_html.decode("utf-8-sig", "replace") if isinstance(fomc_html, bytes) else str(fomc_html or "")
    hits = re.findall(r'href="([^"]*fomcprojtabl(\d{8})\.htm[^"]*)"', text, re.I)
    if not hits:
        return None
    href, ymd = max(hits, key=lambda item: item[1])
    meeting_date = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
    url = href if href.startswith("http") else FED_ORIGIN + (href if href.startswith("/") else "/" + href)
    return meeting_date, url


def _col_key(raw: str) -> tuple[str, str] | None:
    low = raw.strip().lower()
    if re.fullmatch(r"20\d{2}", low):
        return low, low
    if "longer" in low:
        return "longer_run", "长期"
    return None


def _exact_median(dots: list[list]) -> float | None:
    values: list[float] = []
    for rate, count in sorted(dots, key=lambda item: item[0]):
        values.extend([rate] * int(count))
    if not values:
        return None
    mid = len(values) // 2
    val = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2
    return round(val, 3)


def _parse_prev_medians(tables: list[str]) -> tuple[str | None, dict[str, float]]:
    """从 Table 0 的 Federal funds rate 及其下一行（上期预测）提取各列上期中位数。"""
    for table in tables[:3]:
        rows = _table_rows(table)
        col_keys: list[str] = []
        for row in rows[:3]:
            parsed = [_col_key(c) for c in row]
            if sum(1 for x in parsed if x) >= 3:
                # Table 0 的列头重复 3 遍（Median / Central Tendency / Range），取第一组
                seen: set[str] = set()
                for item in parsed:
                    if not item:
                        continue
                    if item[0] in seen:
                        break
                    seen.add(item[0])
                    col_keys.append(item[0])
                break
        if not col_keys:
            continue
        for idx, row in enumerate(rows):
            if row and "federal funds rate" in row[0].lower() and idx + 1 < len(rows):
                nxt = rows[idx + 1]
                if not nxt or "projection" not in nxt[0].lower():
                    continue
                m = re.match(r"([a-z]+)\s+projection", nxt[0].strip(), re.I)
                prev_label = _MONTH_ZH.get(m.group(1).lower()) if m else None
                prev_map: dict[str, float] = {}
                for pos, key in enumerate(col_keys):
                    if pos + 1 < len(nxt):
                        val = _number(nxt[pos + 1])
                        if val is not None:
                            prev_map[key] = round(val, 2)
                return prev_label, prev_map
    return None, {}


def _meeting_label(meeting_date: str | None) -> str | None:
    if not meeting_date or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", meeting_date):
        return None
    return f"{int(meeting_date[:4])}年{int(meeting_date[5:7])}月"


def parse_dot_plot(sep_html: bytes | str, meeting_date: str | None = None, url: str | None = None) -> dict | None:
    """解析美联储官方 SEP HTML 中的点阵图（Figure 2 数据表 + 上期中位数对照）。"""
    text = sep_html.decode("utf-8-sig", "replace") if isinstance(sep_html, bytes) else str(sep_html or "")
    tables = re.findall(r"<table[^>]*>.*?</table>", text, re.S | re.I)
    dot_rows = None
    for table in tables:
        if "midpoint of target range" in table.lower():
            dot_rows = _table_rows(table)
            break
    if not dot_rows or len(dot_rows) < 2:
        return None

    headers: list[tuple[int, str, str]] = []
    for idx, cell in enumerate(dot_rows[0][1:], 1):
        parsed = _col_key(cell)
        if parsed:
            headers.append((idx, parsed[0], parsed[1]))
    if not headers:
        return None

    by_col: dict[str, list[list]] = {key: [] for _, key, _ in headers}
    for row in dot_rows[1:]:
        rate = _number(row[0])
        if rate is None:
            continue
        for idx, key, _ in headers:
            if idx >= len(row):
                continue
            cnt = _number(row[idx])
            if cnt is not None and int(round(cnt)) > 0:
                by_col[key].append([round(rate, 3), int(round(cnt))])

    prev_label, prev_medians = _parse_prev_medians(tables)
    columns = []
    max_participants = 0
    for _, key, label in headers:
        dots = sorted(by_col[key], key=lambda item: item[0])
        if not dots:
            continue
        total = sum(int(c) for _, c in dots)
        max_participants = max(max_participants, total)
        columns.append({
            "key": key,
            "label": label,
            "median": _exact_median(dots),
            "prev_median": prev_medians.get(key),
            "dots": dots,
        })
    if not columns:
        return None
    return {
        "meeting_date": meeting_date,
        "label": _meeting_label(meeting_date),
        "prev_label": prev_label,
        "url": url,
        "participants": max_participants,
        "columns": columns,
    }
