"""语义事实闸门（见 docs/data-contract.md 同名小节）。

对给人看的文字做确定性事实检查，命中先局部重写、仍命中则删句降级，
并计数 stats.gate_violations / gate_fixed。除可选的重写客户端外不调用 LLM。
"""

from __future__ import annotations

import json
import sys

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
from .rules import SAME_DAY_CHECKS, _PAST_MARK, _drop_violating_sentences, find_violations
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


def fact_view(data: dict | None) -> dict:
    """闸门/提示词共用的事实视图：derived_facts 优先，缺失时从原始数据层推导。"""
    data = data or {}
    facts = data.get("derived_facts") if isinstance(data.get("derived_facts"), dict) else {}
    view: dict = {"volume": None, "team": None, "near_inverted": None, "fx": {}, "natgas": None, "lines": []}

    def add_line(value) -> None:
        if isinstance(value, dict) and isinstance(value.get("text"), str) and value["text"]:
            view["lines"].append(value["text"])

    for key in ("ashare_volume_trend", "ashare_national_team", "us_yield_curve"):
        add_line(facts.get(key))
    add_line(facts.get("fed_rates"))
    for row in facts.get("fx_facts") or []:
        add_line(row)
    for row in facts.get("commodity_facts") or []:
        add_line(row)
    for row in facts.get("macro_releases") or []:
        add_line(row)
    for row in facts.get("index_facts") or []:
        add_line(row)
    view["indices"] = index_view(facts.get("index_facts"))

    # 量能：derived → ashare.turnover_delta_bn 推导 → ashare 缺层时 None（跳过检查）
    ash = data.get("ashare") if isinstance(data.get("ashare"), dict) else {}
    view["breadth"] = ash.get("breadth") if ash.get("session") == "closed" else None   # 盘中家数随时在变，只对收盘
    vol = facts.get("ashare_volume_trend")
    if isinstance(vol, dict):
        view["volume"] = vol.get("state") or "unknown"
        view["volume_fact"] = vol
    elif data.get("ashare") is not None:
        view["volume"] = "unknown"
        ashare = data.get("ashare") or {}
        delta = ashare.get("turnover_delta_bn")
        prev = ashare.get("prev_turnover_bn")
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
        raw = (data.get("ashare") or {}).get("national_team")
        view["team"] = (raw.get("level") if isinstance(raw, dict) else None) or "unknown"

    # 美债曲线近端倒挂：derived → yields.US.curve 推导；都没有为 None（跳过检查）
    curve_fact = facts.get("us_yield_curve")
    if isinstance(curve_fact, dict) and curve_fact.get("near_inverted") is not None:
        view["near_inverted"] = bool(curve_fact.get("near_inverted"))
    else:
        us = (data.get("yields") or {}).get("US") or {}
        curve = us.get("curve") or []
        if curve:
            levels = {str(label): value for label, _, value in curve if _is_num(value)}
            short = None
            for label, tenor, value in curve:
                if _is_num(tenor) and tenor <= 1 and _is_num(value):
                    if short is None or tenor < short[0]:
                        short = (tenor, value)
            view["near_inverted"] = bool(
                (short and _is_num(levels.get("2Y")) and short[1] > levels["2Y"])
                or (_is_num(levels.get("2Y")) and _is_num(levels.get("10Y")) and levels["2Y"] > levels["10Y"])
            )

    # 汇率对：derived fx_facts → fx.pairs → fx.usd 反推（EUR/USD = 1/usd_EUR）
    for row in facts.get("fx_facts") or []:
        if isinstance(row, dict) and row.get("pair"):
            view["fx"][str(row["pair"])] = {"rate": row.get("rate"), "change_pct": row.get("change_pct")}
    if not view["fx"]:
        for row in ((data.get("fx") or {}).get("pairs") or []):
            if isinstance(row, dict) and row.get("pair"):
                view["fx"][str(row["pair"])] = {"rate": row.get("rate"), "change_pct": row.get("change_pct")}
    if not view["fx"]:
        for row in ((data.get("fx") or {}).get("usd") or []):
            if isinstance(row, dict) and row.get("code") in ("EUR", "GBP") and _is_num(row.get("rate")) and row["rate"]:
                cp = row.get("change_pct")
                inv = ((1 / (1 + cp / 100)) - 1) * 100 if _is_num(cp) else None
                view["fx"][f"{row['code']}/USD"] = {"rate": 1.0 / float(row["rate"]), "change_pct": inv}

    # 美国 Henry Hub 天然气：derived commodity_facts → markets.commodities
    rows = facts.get("commodity_facts") if isinstance(facts.get("commodity_facts"), list) else []
    if not rows:
        rows = (data.get("markets") or {}).get("commodities") or []
    for row in rows:
        if isinstance(row, dict) and row.get("id") == "natgas":
            view["natgas"] = {"price": row.get("price"), "change_pct": row.get("change_pct")}
            break
    # 原油方向：布伦特优先，没有用 WTI；都没有为 None（跳过检查）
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


def _story_is_past(story: dict, doc: dict) -> bool:
    """事件本身是旧闻：正文带明确过去时间标记，或最新报道早于当期交易日（北京时间）/ 距本版超 24 小时。"""
    if _PAST_MARK.search(str(story.get("brief") or "")):
        return True
    pub = _parse_dt(story.get("published_at"))
    if pub is None:
        return False
    data = doc.get("data") if isinstance(doc.get("data"), dict) else {}
    ashare = data.get("ashare") if isinstance(data.get("ashare"), dict) else {}
    trade_date = str(ashare.get("trade_date") or "")[:10]
    if trade_date and pub.astimezone(_BJ).date().isoformat() < trade_date:
        return True
    generated = _parse_dt(doc.get("generated"))
    return bool(generated and (generated - pub).total_seconds() > 24 * 3600)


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
        skip = SAME_DAY_CHECKS if is_title and _story_is_past(obj, doc) else frozenset()
        context = str(obj.get("brief") or "") if is_title else ""
        field_facts = facts
        if grounding_on and ((obj is doc and field == "headline") or (field == "note" and id(obj) in thread_ids)):
            field_facts = {**facts, "grounding_corpus": grounding_corpus}
        if is_title and _title_needs_repair(text):
            repaired = _repair_title_text(text, context)
            if repaired != text:
                text = repaired
                obj[field] = repaired
                report["found"] += 1
                report["fixed"] += 1
        text, n_pct = fix_index_percent(text)
        if field == "note" and id(obj) in thread_ids:
            text, n_clock = strip_report_clock(text)
            n_pct += n_clock
        text, n_turn = sync_turnover_figures(text, facts.get("volume_fact"))
        text, n_breadth = sync_breadth_figures(text, facts.get("breadth"))
        n_pct += n_turn + n_breadth
        if field != "title":   # 标题有字数上限、本就不该罗列百分比，不补口径
            text, n_basis = annotate_index_basis(text, facts.get("indices"))
            n_pct += n_basis
        if n_pct:
            obj[field] = text
            report["found"] += n_pct
            report["fixed"] += n_pct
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
        if fixed_text is not None and fixed_text.strip() and not (is_title and _title_needs_repair(fixed_text)) and not find_violations(fixed_text, field_facts, skip):   # 空串不算修好
            obj[field] = fixed_text
            report["fixed"] += len(problems)
            report["rewrites"] += 1
            continue
        cleaned = _drop_violating_sentences(text, field_facts, skip)
        report["drops"] += 1
        report["fixed"] += len(problems)
        if cleaned:
            obj[field] = cleaned
        elif field in ("market_reaction", "watch_next", "why"):
            obj[field] = ""
        elif field == "brief":
            obj[field] = str(obj.get("title") or "").strip() or "见标题"
        elif field == "title":
            obj[field] = _fallback_title(str(obj.get("brief") or ""))
        elif field == "reason":
            obj[field] = ""
            bad_links.add(id(obj))
        else:
            obj[field] = ""
        if find_violations(obj.get(field) or "", field_facts, skip):
            report["residual"] += len(find_violations(obj[field], field_facts, skip))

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
