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
    _PAST_MARK,
    _WORDING_RE,
    _clause_has_prior_date,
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

_FIELD_MAX = {"title": 24}


def _first(*values, default=None):
    for value in values:
        if value is not None and value != "" and value != [] and value != {}:
            return value
    return default


def fact_view(data: dict | None) -> dict:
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

    view["breadth"] = ash.get("breadth") if ash.get("session") == "closed" else None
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

    team = facts.get("ashare_national_team")
    if isinstance(team, dict):
        view["team"] = team.get("state") or "unknown"
    elif data.get("ashare") is not None:
        raw = ash.get("national_team")
        view["team"] = (raw.get("level") if isinstance(raw, dict) else None) or "unknown"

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
    yield doc, "headline"
    if isinstance(doc.get("headline_china"), str):
        yield doc, "headline_china"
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


_BRIEF_TODAY_MARK = re.compile(r"今日|今天")


def _text_has_prior_date(text: str, ref: date) -> bool:
    return any(_clause_has_prior_date(part, ref) for part in re.split(r"[。！？；!?;\n]+", text))


def _story_is_past(story: dict, doc: dict, *, for_brief: bool = False) -> bool:
    title = str(story.get("title") or "")
    brief = str(story.get("brief") or "")
    if for_brief and _BRIEF_TODAY_MARK.search(brief):
        return False
    text = f"{title}\n{brief}"
    if _PAST_MARK.search(title if for_brief else text):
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
    out = re.sub(r"^[\s，,、；;：:。！？!?]+", "", _WORDING_RE.sub("", GATE_META_RE.sub("", text))).strip()
    return re.sub(r"[\s，,、；;：:]+$", "", out)


def _fallback_value(field: str, obj: dict, facts: dict, skip: frozenset) -> str:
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
    text, count = fix_index_percent(text)
    if in_threads:
        text, extra = strip_report_clock(text)
        count += extra
    for sync, arg in ((sync_turnover_figures, facts.get("volume_fact")), (sync_breadth_figures, facts.get("breadth"))):
        text, extra = sync(text, arg)
        count += extra
    if field != "title":
        text, extra = annotate_index_basis(text, facts.get("indices"))
        count += extra
    return text, count


_DIRTY_TITLE_PREFIX_RE = re.compile(r"^(?:美股盘前|早报|晚报|盘前|要闻|快讯|媒体|外媒称?|报道)[：:]\s*")


def _apply_jev_audit(doc: dict, stories: list[dict], facts: dict, client, jev, report: dict) -> int:
    """基于 Jev 的标题卫生与语义事实对齐复核；失败静默降级，返回额外降级 deep 件数。"""
    if not (stories and jev is not None and hasattr(jev, "audit_stories") and jev.available()):
        return 0
    jobs: list[tuple[int, str, dict]] = []
    source_blocks: dict[int, str] = {}
    for story in stories:
        sid = story.get("id")
        lines = [f"[{s.get('name') or ''}] {s.get('title')}" for s in story.get("sources") or []
                 if isinstance(s, dict) and str(s.get("title") or "").strip()][:6]
        if sid is None or not lines:
            continue
        source_blocks[sid] = "\n".join(lines)
        jobs.append((sid, source_blocks[sid], {k: str(story.get(k) or "") for k in ("title", "brief", "why", "market_reaction")}))
    if not jobs:
        return 0
    try:
        audits = jev.audit_stories(jobs)
    except Exception as exc:
        _log(f"  [gate:jev] 审计失败（{type(exc).__name__}: {exc}），跳过")
        return 0
    if not isinstance(audits, dict):
        return 0
    demoted = 0
    for story in stories:
        sid, audit = story.get("id"), audits.get(story.get("id"))
        if not isinstance(audit, dict) or sid not in source_blocks:
            continue
        clean_title = audit.get("clean_title")
        if _is_num(clean_title) and float(clean_title) < 0.35:
            title = str(story.get("title") or "")
            t_skip = SAME_DAY_CHECKS if _story_is_past(story, doc) else frozenset()
            report["found"] += 1
            stripped = _DIRTY_TITLE_PREFIX_RE.sub("", title).strip()
            if stripped and stripped != title and len(stripped) <= _FIELD_MAX["title"] and not find_violations(stripped, facts, t_skip):
                story["title"] = stripped
                report["fixed"] += 1
                _log(f"  [gate:jev] 标题去前缀 #{sid}: {title!r} -> {stripped!r}")
            elif client:
                prob = [("dirty_title", "标题含盘前/汇总/媒体前缀或非单事件表达，请改写为干净的中文事实单事件标题（<=24字）")]
                cand = _gate_rewrite(client, title, prob, facts, "title", str(story.get("brief") or ""))
                cand = cand.strip() if isinstance(cand, str) else ""
                if cand and len(cand) <= _FIELD_MAX["title"] and not find_violations(cand, facts, t_skip):
                    story["title"], report["fixed"], report["rewrites"] = cand, report["fixed"] + 1, report["rewrites"] + 1
                    _log(f"  [gate:jev] 标题改写 #{sid}: {title!r} -> {cand!r}")
        fs, grade = audit.get("facts_supported"), audit.get("grounding_grade")
        probs = audit.get("grounding_probs") if isinstance(audit.get("grounding_probs"), dict) else {}
        p_hallu = probs.get("hallucinated_or_wrong", 0)
        if _is_num(fs) and float(fs) < 0.35 and grade == "hallucinated_or_wrong" and _is_num(p_hallu) and float(p_hallu) >= 0.70:
            report["found"] += 1
            j_facts = {**facts, "lines": [source_blocks[sid], *(facts.get("lines") or [])]}
            b_skip = SAME_DAY_CHECKS if _story_is_past(story, doc, for_brief=True) else frozenset()
            cand = _gate_rewrite(client, str(story.get("brief") or ""),
                                 [("grounding", "摘要与原文标题事实不符或含无依据外推，请仅依据已核实来源改写")],
                                 j_facts, "brief") if client else None
            cand = cand.strip() if isinstance(cand, str) else ""
            if cand and not find_violations(cand, j_facts, b_skip):
                story["brief"], report["fixed"], report["rewrites"] = cand, report["fixed"] + 1, report["rewrites"] + 1
                _log(f"  [gate:jev] 语义幻觉重写 #{sid}")
            else:
                story["market_reaction"], story["watch_next"] = "", ""
                if story.get("tier") == "deep":
                    story["tier"] = "brief"
                    demoted += 1
                report["fixed"], report["drops"] = report["fixed"] + 1, report["drops"] + 1
                _log(f"  [gate:jev] 语义幻觉降级 #{sid}（清空衍生字段并降为 brief）")
    return demoted


def apply_fact_gate(doc: dict, client=None, jev=None) -> dict:
    report = {"found": 0, "fixed": 0, "rewrites": 0, "drops": 0, "residual": 0}
    if not isinstance(doc, dict):
        return report
    facts = fact_view(doc.get("data") if isinstance(doc.get("data"), dict) else {})
    ref_date = _edition_reference_date(doc)
    if ref_date is not None:
        facts["ref_date"] = ref_date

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
        is_brief = field == "brief" and id(obj) in story_ids
        skip = SAME_DAY_CHECKS if (is_title and _story_is_past(obj, doc)) or (is_brief and _story_is_past(obj, doc, for_brief=True)) else frozenset()
        context = str(obj.get("brief") or "") if is_title else ""
        field_facts = facts
        if grounding_on and ((obj is doc and field in ("headline", "headline_china")) or (field == "note" and id(obj) in thread_ids)):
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
            fixed_text = None
        if fixed_text is not None and is_title:
            fixed_text = _repair_title_text(fixed_text, context)
        if fixed_text is not None and fixed_text.strip() and not (is_title and _title_needs_repair(fixed_text)) \
                and not find_violations(fixed_text, field_facts, skip):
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

    if "headline_china" in doc and not str(doc.get("headline_china") or "").strip():
        doc.pop("headline_china", None)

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
    demoted += _apply_jev_audit(doc, stories, facts, client, jev, report)

    stats = doc.setdefault("stats", {})
    if isinstance(stats, dict):
        if demoted or "deep_stories" in stats:
            stats["deep_stories"] = sum(1 for s in stories if s.get("tier") == "deep")
        stats["gate_violations"] = int(report["residual"])
        stats["gate_fixed"] = int(report["fixed"])
    if report["found"]:
        _log(f"  gate: 命中 {report['found']} 处（重写 {report['rewrites']}，删句 {report['drops']}，残留 {report['residual']}）")
    return report
