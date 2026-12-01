"""语义事实闸门（见 docs/data-contract.md 同名小节）。

对给人看的文字做确定性事实检查，命中先局部重写、仍命中则删句降级，
并计数 stats.gate_violations / gate_fixed。除可选的重写客户端外不调用 LLM。
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date

from .normalizers import (
    _fallback_title,
    _is_num,
    _repair_title_text,
    _title_needs_repair,
    annotate_index_basis,
    apply_severity,
    fix_index_percent,
    index_view,
    strip_report_clock,
    sync_breadth_figures,
    sync_turnover_figures,
)
from .rules import (
    GATE_META_RE,
    SAME_DAY_CHECKS,
    _CN_DATE_RE,
    _HISTORICAL_BASIS_MARK,
    _PAST_MARK,
    _WORDING_RE,
    _drop_violating_sentences,
    find_violations,
)
from .schema import _BJ, _parse_dt


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


_GATE_SYS = """你是中文事实校对。下面这段给普通读者看的文字里，有被确定性数据证伪或违反写作规范的地方。
按给出的「已核实事实」改写：只允许与事实一致的表述，删不掉的就整句删除。
禁止出现「材料未提供」「行情快照」「暂无可用」「根据材料」等元语言；严禁标题党与 AI 套话（如「重磅」「炸裂」「史诗级」「引发广泛关注」）；具体数字必须能在当期事件或已核实事实中找到出处；
除机构名/指数名/币种/通行缩写外不得残留英文单词；不要新增任何事实。
时间一律以北京时间为准：股指涨跌照抄已核实事实括号里的口径（如「北京时间11月25日01:06盘中」）；不同交易日的涨跌不得写成「同日」「当天」；
市值增减、连跌连涨、入熊这类说法分不清盘中还是收盘时，宁可删掉这一说法，也不要猜。
只输出 JSON：{"text":"改写后的完整文字（可以为空串）"}"""

# 有硬性字数上限的字段：闸门改写不得超过（标题与契约检查一致，>24 字即违规）
_FIELD_MAX = {"title": 24}


def _first(*values, default=None):
    """多级回退取值：跳过 None 与空串/空容器（0 与 False 仍算有值）。"""
    for value in values:
        if value is not None and value != "" and value != [] and value != {}:
            return value
    return default


def fact_view(data: dict | None) -> dict:
    """闸门/提示词共用的事实视图：derived_facts 优先，缺失时从原始数据层推导。"""
    data = data or {}
    facts = data.get("derived_facts") if isinstance(data.get("derived_facts"), dict) else {}
    ash = data.get("ashare") if isinstance(data.get("ashare"), dict) else {}
    view: dict = {"volume": None, "team": None, "near_inverted": None, "fx": {}, "natgas": None, "lines": []}

    for key in ("ashare_volume_trend", "ashare_national_team", "us_yield_curve", "fed_rates"):
        value = facts.get(key)
        if isinstance(value, dict) and isinstance(value.get("text"), str) and value["text"]:
            view["lines"].append(value["text"])
    for key in ("fx_facts", "commodity_facts", "macro_releases", "index_facts"):
        for row in facts.get(key) or []:
            if isinstance(row, dict) and isinstance(row.get("text"), str) and row["text"]:
                view["lines"].append(row["text"])
    view["indices"] = index_view(facts.get("index_facts"))

    # 量能：derived → ashare.turnover_delta_bn 推导 → ashare 缺层时 None（跳过检查）
    view["breadth"] = ash.get("breadth") if ash.get("session") == "closed" else None   # 盘中家数随时在变，只对收盘
    vol = facts.get("ashare_volume_trend")
    if isinstance(vol, dict):
        view["volume"] = vol.get("state") or "unknown"
        view["volume_fact"] = vol
    elif data.get("ashare") is not None:
        view["volume"] = "unknown"
        delta, prev = ash.get("turnover_delta_bn"), ash.get("prev_turnover_bn")
        if _is_num(delta):
            if _is_num(prev) and prev and abs(delta) < abs(prev) * 0.01:
                view["volume"] = "flat"
            else:
                view["volume"] = "up" if delta > 0 else "down"

    # 国家队：derived → ashare.national_team.level；缺层时 None
    team = facts.get("ashare_national_team")
    if isinstance(team, dict):
        view["team"] = team.get("state") or "unknown"
    elif data.get("ashare") is not None:
        raw = ash.get("national_team")
        view["team"] = (raw.get("level") if isinstance(raw, dict) else None) or "unknown"

    # 美债曲线近端倒挂：derived → yields.US.curve 推导；都没有为 None（跳过检查）
    curve_fact = facts.get("us_yield_curve")
    if isinstance(curve_fact, dict) and curve_fact.get("near_inverted") is not None:
        view["near_inverted"] = bool(curve_fact.get("near_inverted"))
    else:
        curve = ((data.get("yields") or {}).get("US") or {}).get("curve") or []
        if curve:
            levels = {str(label): value for label, _, value in curve if _is_num(value)}
            shorts = [(tenor, value) for _, tenor, value in curve if _is_num(tenor) and tenor <= 1 and _is_num(value)]
            view["near_inverted"] = bool(
                (shorts and _is_num(levels.get("2Y")) and min(shorts)[1] > levels["2Y"])
                or (_is_num(levels.get("2Y")) and _is_num(levels.get("10Y")) and levels["2Y"] > levels["10Y"]))

    # 汇率对：derived fx_facts → fx.pairs → fx.usd 反推（EUR/USD = 1/usd_EUR）
    fx_rows = _first(facts.get("fx_facts"), (data.get("fx") or {}).get("pairs"), default=[])
    view["fx"] = {str(row["pair"]): {"rate": row.get("rate"), "change_pct": row.get("change_pct")}
                  for row in fx_rows if isinstance(row, dict) and row.get("pair")}
    if not view["fx"]:
        for row in (data.get("fx") or {}).get("usd") or []:
            if isinstance(row, dict) and row.get("code") in ("EUR", "GBP") and _is_num(row.get("rate")) and row["rate"]:
                cp = row.get("change_pct")
                view["fx"][f"{row['code']}/USD"] = {
                    "rate": 1.0 / float(row["rate"]),
                    "change_pct": ((1 / (1 + cp / 100)) - 1) * 100 if _is_num(cp) else None,
                }

    # 商品：derived commodity_facts → markets.commodities；天然气取 Henry Hub，油价布伦特优先、缺则 WTI
    rows = _first(facts.get("commodity_facts"), (data.get("markets") or {}).get("commodities"), default=[])
    for row in rows:
        if isinstance(row, dict) and row.get("id") == "natgas":
            view["natgas"] = {"price": row.get("price"), "change_pct": row.get("change_pct")}
            break
    view["oil"] = None
    by_id = {row.get("id"): row for row in rows if isinstance(row, dict)}
    for oid in ("brent", "wti"):
        row = by_id.get(oid)
        if row and _is_num(row.get("change_pct")):
            view["oil"] = {"id": oid, "name": row.get("name") or oid, "change_pct": float(row["change_pct"])}
            break
    return view


def _build_grounding_corpus(doc: dict) -> str:
    """拼 headline / threads.note 的溯源语料：当期事件文本 + 确定性事实 + 数据层数值摘要。"""
    parts: list[str] = []
    for story in doc.get("stories") or []:
        if not isinstance(story, dict):
            continue
        for field in ("title", "brief", "why", "market_reaction", "watch_next"):
            value = story.get(field)
            if isinstance(value, str) and value.strip():
                parts.append(value)
    data = doc.get("data") if isinstance(doc.get("data"), dict) else {}
    parts.extend(line for line in fact_view(data).get("lines") or [] if isinstance(line, str) and line.strip())
    for key in ("markets", "fx", "ashare", "yields", "fed_rates", "calendar", "derived_facts"):
        value = data.get(key)
        if not value:
            continue
        try:
            parts.append(json.dumps(value, ensure_ascii=False, default=str))
        except (TypeError, ValueError):
            parts.append(str(value))
    return "\n".join(part for part in parts if part.strip())


def _text_targets(doc: dict):
    """所有给人看的文字字段：(obj, field)。sources[].title 属原文不查。"""
    yield doc, "headline"
    for story in doc.get("stories") or []:
        if not isinstance(story, dict):
            continue
        for field in ("brief", "why", "market_reaction", "watch_next", "title"):
            yield story, field
    for thread in doc.get("threads") or []:
        if isinstance(thread, dict):
            yield thread, "note"
    notes = doc.get("data_notes")
    if isinstance(notes, dict):
        for key, value in notes.items():
            if isinstance(value, str):
                yield notes, key
    for link in doc.get("links") or []:
        if isinstance(link, dict):
            yield link, "reason"
    data = doc.get("data")
    ashare = data.get("ashare") if isinstance(data, dict) else None
    for row in (ashare.get("policy_highlights") if isinstance(ashare, dict) else None) or []:
        if isinstance(row, dict):
            yield row, "title"
            yield row, "impact"


def _gate_rewrite(client, text: str, problems: list[tuple[str, str]], facts: dict, field: str = "",
                  context: str = "") -> str | None:
    user = "已核实事实：\n" + "\n".join(f"- {line}" for line in facts.get("lines") or ["（无）"])
    corpus = facts.get("grounding_corpus")
    if isinstance(corpus, str) and corpus.strip():
        user += "\n\n当期事件与数据原文（数字出处）：\n" + corpus[:6000]
    user += "\n\n违规点：\n" + "\n".join(f"- [{check}] {detail}" for check, detail in problems)
    cap = _FIELD_MAX.get(field)
    if cap:
        user += f"\n\n这是事件标题：改写后仍是一句简短标题，不超过 {cap} 字，不要罗列具体价格和百分比。"
    if context:
        user += ("\n\n该事件的正文（参考原文）：\n" + context
                 + "\n改写后的标题必须忠于正文主旨、与正文意思一致；只修掉违规表述，"
                   "严禁把与本事件无关的「已核实事实」（今日量能、国家队、油价等）塞进标题去改变原事件。")
    user += "\n\n原文：\n" + text
    try:
        doc = client.chat_json(_GATE_SYS, user, "gate-fix")
        value = doc.get("text")
        return value if isinstance(value, str) else None
    except Exception:
        return None


def _edition_reference_date(doc: dict) -> date | None:
    """闸门比较用的北京日期：A 股交易日优先，缺层时退回版次生成日。"""
    data = doc.get("data") if isinstance(doc.get("data"), dict) else {}
    ashare = data.get("ashare") if isinstance(data.get("ashare"), dict) else {}
    raw = str(ashare.get("trade_date") or "")[:10]
    try:
        if raw:
            return date.fromisoformat(raw)
    except ValueError:
        pass
    generated = _parse_dt(doc.get("generated"))
    return generated.astimezone(_BJ).date() if generated else None


def _prior_month(month: int, year: int | None, ref: date) -> bool:
    if not 1 <= month <= 12:
        return False
    if year is not None:
        return (year, month) < (ref.year, ref.month)
    delta = (month - ref.month) % 12
    return bool(delta) and 12 - delta <= delta   # 无年份月份按最近的一次理解，跨年近未来不算旧闻


def _prior_day(month: int, day: int, year: int | None, ref: date) -> bool:
    try:
        exact = date(year if year is not None else ref.year, month, day)
    except ValueError:
        return False
    if year is not None:
        return exact < ref
    if exact == ref:
        return False
    try:
        if exact < ref:
            past, future = exact, exact.replace(year=exact.year + 1)
        else:
            past, future = exact.replace(year=exact.year - 1), exact
    except ValueError:
        return False
    return (ref - past).days <= (future - ref).days


def _text_has_prior_date(text: str, ref: date) -> bool:
    for part in re.split(r"[。！？；!?;\n]+", text):
        month_basis = bool(_HISTORICAL_BASIS_MARK.search(part))
        for match in _CN_DATE_RE.finditer(part):
            year = int(match.group("year")) if match.group("year") else None
            month = int(match.group("month"))
            day = int(match.group("day")) if match.group("day") else None
            if day is not None:
                if _prior_day(month, day, year, ref):
                    return True
            elif month_basis and _prior_month(month, year, ref):
                return True
    return False


def _story_is_past(story: dict, doc: dict) -> bool:
    """事件本身是旧闻：标题/正文带过去时间或早于本版北京日期，或最新报道距本版超 24 小时。"""
    text = f"{story.get('title') or ''}\n{story.get('brief') or ''}"
    if _PAST_MARK.search(text):
        return True
    ref = _edition_reference_date(doc)
    if ref and _text_has_prior_date(text, ref):
        return True
    pub = _parse_dt(story.get("published_at"))
    if pub is None:
        return False
    if ref and pub.astimezone(_BJ).date() < ref:
        return True
    generated = _parse_dt(doc.get("generated"))
    return bool(generated and (generated - pub).total_seconds() > 24 * 3600)


def _strip_cliches(text: str) -> str:
    """剥掉标题党 / 穿帮词这类纯修饰成分（「重磅」「炸裂」「材料未提供」），留给兜底标题用。"""
    out = re.sub(r"^[\s，,、；;：:。！？!?]+", "", _WORDING_RE.sub("", GATE_META_RE.sub("", text))).strip()
    return re.sub(r"[\s，,、；;：:]+$", "", out)


def _fallback_value(field: str, obj: dict, facts: dict, skip: frozenset) -> str:
    """被删空的字段取值：兜底值同样要过一遍确定性检查，保证残留违规收敛到 0。

    brief 退回标题（标题自己也违规就写「见标题」）；title 从 brief 取事件句，先剥标题党修饰，
    仍不合格就退回通用标题「今日要闻」；其它字段直接置空串（reason 空串由调用方删掉该条关联）。
    """
    if field == "brief":
        title = str(obj.get("title") or "").strip()
        return title if title and not find_violations(title, facts, skip) else "见标题"
    if field == "title":
        brief = str(obj.get("brief") or "")
        for candidate in filter(None, (_fallback_title(brief), _strip_cliches(_fallback_title(brief)))):
            if candidate != "见标题" and not find_violations(candidate, facts, skip):
                return candidate
        return "今日要闻"
    return ""


def _normalize_text(text: str, field: str, facts: dict, *, in_threads: bool) -> tuple[str, int]:
    """确定性前处理链：修点位 % / 去报道钟点 / 对齐成交额与家数 / 补股指口径。"""
    text, count = fix_index_percent(text)
    if in_threads:
        text, extra = strip_report_clock(text)
        count += extra
    for sync, arg in ((sync_turnover_figures, facts.get("volume_fact")), (sync_breadth_figures, facts.get("breadth"))):
        text, extra = sync(text, arg)
        count += extra
    if field != "title":   # 标题有字数上限、本就不该罗列百分比，不补口径
        text, extra = annotate_index_basis(text, facts.get("indices"))
        count += extra
    return text, count


def apply_fact_gate(doc: dict, client=None) -> dict:
    """对 doc 就地执行语义事实闸门，返回报告并写 stats.gate_violations/gate_fixed。"""
    report = {"found": 0, "fixed": 0, "rewrites": 0, "drops": 0, "residual": 0}
    if not isinstance(doc, dict):
        return report
    facts = fact_view(doc.get("data") if isinstance(doc.get("data"), dict) else {})

    # severity 合法性先走确定性修复；tier 完整性（契约检查 7）放在文字闸门之后（删句可能清空深度字段）
    stories = [s for s in doc.get("stories") or [] if isinstance(s, dict)]
    story_ids = {id(s) for s in stories}
    if stories and any("severity" in s for s in stories):
        before = [s.get("severity") for s in stories]
        apply_severity(stories)
        for story, old in zip(stories, before):
            if story.get("severity") != old:
                report["found"] += 1
                report["fixed"] += 1

    thread_ids = {id(thread) for thread in doc.get("threads") or [] if isinstance(thread, dict)}
    grounding_corpus = _build_grounding_corpus(doc) if stories else ""
    grounding_on = bool(stories and grounding_corpus.strip())

    bad_links: set[int] = set()
    for obj, field in _text_targets(doc):
        text = obj.get(field)
        if not isinstance(text, str) or not text.strip():
            continue
        is_title = field == "title" and id(obj) in story_ids
        is_story_text = field in ("title", "brief") and id(obj) in story_ids
        skip = SAME_DAY_CHECKS if is_story_text and _story_is_past(obj, doc) else frozenset()
        context = str(obj.get("brief") or "") if is_title else ""
        field_facts = facts
        if grounding_on and ((obj is doc and field == "headline") or (field == "note" and id(obj) in thread_ids)):
            field_facts = {**facts, "grounding_corpus": grounding_corpus}
        if is_title and _title_needs_repair(text):
            repaired = _repair_title_text(text, context)
            if repaired != text:
                text = obj[field] = repaired
                report["found"] += 1
                report["fixed"] += 1
        text, nudged = _normalize_text(text, field, facts, in_threads=field == "note" and id(obj) in thread_ids)
        if nudged:
            obj[field] = text
            report["found"] += nudged
            report["fixed"] += nudged
        problems = find_violations(text, field_facts, skip)
        if not problems:
            continue
        report["found"] += len(problems)
        fixed_text = _gate_rewrite(client, text, problems, field_facts, field, context) if client else None
        if fixed_text and field != "title":
            fixed_text = annotate_index_basis(fixed_text, facts.get("indices"))[0]
        cap = _FIELD_MAX.get(field)
        if cap and fixed_text is not None and len(fixed_text.strip()) > cap:
            fixed_text = None   # 超长的改写不算修好（曾把标题改成 49 字的行情罗列）
        if fixed_text is not None and is_title:
            fixed_text = _repair_title_text(fixed_text, context)
        if fixed_text is not None and fixed_text.strip() and not (is_title and _title_needs_repair(fixed_text)) \
                and not find_violations(fixed_text, field_facts, skip):   # 空串不算修好
            obj[field] = fixed_text
            report["fixed"] += len(problems)
            report["rewrites"] += 1
            continue
        cleaned = _drop_violating_sentences(text, field_facts, skip)
        report["drops"] += 1
        report["fixed"] += len(problems)
        kept = cleaned or _fallback_value(field, obj, field_facts, skip)
        obj[field] = kept
        if field == "reason" and not kept:
            bad_links.add(id(obj))
        report["residual"] += len(find_violations(kept, field_facts, skip))

    if bad_links:
        doc["links"] = [link for link in doc.get("links") or [] if id(link) not in bad_links]
        stats = doc.get("stats")
        if isinstance(stats, dict) and isinstance(stats.get("links"), int):
            stats["links"] = len(doc["links"])

    demoted = 0
    for story in stories:
        if story.get("tier") == "deep" and not story.get("market_reaction") and not story.get("watch_next"):
            story["tier"] = "brief"
            demoted += 1
    report["found"] += demoted
    report["fixed"] += demoted

    stats = doc.setdefault("stats", {})
    if isinstance(stats, dict):
        if demoted or "deep_stories" in stats:   # 统计值与实际 stories 严格一致
            stats["deep_stories"] = sum(1 for s in stories if s.get("tier") == "deep")
        stats["gate_violations"] = int(report["residual"])
        stats["gate_fixed"] = int(report["fixed"])
    if report["found"]:
        _log(f"  gate: 命中 {report['found']} 处（重写 {report['rewrites']}，删句 {report['drops']}，残留 {report['residual']}）")
    return report
