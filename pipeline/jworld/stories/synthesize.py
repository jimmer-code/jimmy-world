"""D 步：数据摘要、上一版上下文、关联/主线/大标题、A 股要点回写与深度字段补写。"""

from __future__ import annotations

import concurrent.futures as cf
import json
import re
from typing import Iterable, Sequence

from .. import cluster as local_cluster
from .. import config
from ..llm import LLMClient, LLMError
from ..validate import fact_view
from .context import _is_num, _log
from .prompts import SYS_D, SYS_FILL, _FILL_FIELDS
from .rank import _BJ, _by_rank, _parse_iso, norm_text, published_age_hours


SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def data_summary(layers: dict) -> dict:
    """给 D 步看的世界数据（短）。"""
    out: dict = {}
    chokes = layers.get("chokepoints") or []
    if chokes:
        moved = sorted(chokes, key=lambda c: -abs(c["week"] - c["base"]) / max(c["base"], 1))[:5]
        out["chokepoints"] = [
            f"{c['name_zh']}近7天日均{c['week']}艘，前4周{c['base']}艘，截至{c.get('asof')}，滞后{c.get('lag_days', 0)}天" for c in moved
        ]
    yields_ = layers.get("yields") or {}
    if yields_:
        out["yields"] = {
            code: {"date": data.get("date"), "curve": {label: value for label, _, value in (data.get("curve") or [])}}
            for code, data in yields_.items()
        }
    fx_ = layers.get("fx")
    if fx_:
        # 只给当日 pairs（国际惯例报价）与 cny（人民币视角），和前端表格同维度；
        # 不给 fx.usd 原始倒数（GBP 0.7625 之类）和 ECB 一周涨跌，免得被抄成「英镑0.7625」
        out["fx"] = {"asof": fx_.get("asof"), "pairs": fx_.get("pairs") or [], "cny": fx_.get("cny") or []}
    markets_ = layers.get("markets")
    if markets_:
        out["markets"] = {
            "asof": markets_.get("asof"),
            "commodities": [{"id": x.get("id"), "price": x.get("price"), "change_pct": x.get("change_pct")} for x in (markets_.get("commodities") or [])],
            "indices": [{"id": x.get("id"), "price": x.get("price"), "change_pct": x.get("change_pct")} for x in (markets_.get("indices") or [])],
            "crypto": markets_.get("crypto"), "dxy": markets_.get("dxy"),
        }
    if layers.get("ashare") is not None:
        out["ashare"] = layers.get("ashare")
    if layers.get("calendar") is not None:
        out["calendar"] = layers.get("calendar")
    fed_rates = layers.get("fed_rates")
    if isinstance(fed_rates, dict):
        meeting = fed_rates.get("next_meeting") or {}
        consensus = meeting.get("consensus") or {}
        scenarios = meeting.get("scenarios") or {}
        out["fed_rates"] = {
            "source": fed_rates.get("source_label"),
            "current": fed_rates.get("current"),
            "next_meeting": {
                "date": meeting.get("date"), "time_bj": meeting.get("time_bj"), "has_sep": meeting.get("has_sep"),
                "consensus": consensus,
                "hawkish": scenarios.get("hawkish"), "dovish": scenarios.get("dovish"),
            },
            "meetings": fed_rates.get("meetings") or [],
            "last_decision": fed_rates.get("last_decision"),
        }
    fact_lines = fact_view(layers).get("lines") or []
    if fact_lines:
        out["derived_facts"] = fact_lines
    quakes_ = layers.get("quakes") or []
    if quakes_:
        out["quakes"] = [
            f"M{q['mag']} {q.get('place_zh') or q['place']}" for q in quakes_[:5]
        ]
    return out


def deep_fields_empty(card: dict) -> bool:
    """深度卡残次：market_reaction 与 watch_next 都为空（契约检查 7 会把它降回 brief）。"""
    return not norm_text(str(card.get("market_reaction") or "")) and not norm_text(str(card.get("watch_next") or ""))


def _market_context(layers: dict | None) -> str:
    """C 步与深度补写共用的行情上下文：数据摘要 + 确定性事实行。"""
    if not layers:
        return ""
    out = "\n\n当天市场和数据（只能据此写 market_reaction）：\n" + json.dumps(data_summary(layers), ensure_ascii=False)
    fact_lines = fact_view(layers).get("lines") or []
    if fact_lines:
        out += "\n\n确定性事实（已核实，写行情只能据此；state=unknown 的项禁止断言）：\n" + "\n".join(f"- {t}" for t in fact_lines)
    return out


def fill_deep_fields(client, entries: Sequence[tuple[int, str]], layers: dict | None, tag: str = "C-fill") -> dict[int, dict]:
    """深度字段定向补写：entries = [(事件编号, 事件块)]，每条单独一次调用。
    返回 {编号: {字段: 非空文字}}；失败或仍为空的编号不出现。"""
    def one(sid: int, block: str) -> tuple[int, dict]:
        try:
            doc = client.chat_json(SYS_FILL, block + _market_context(layers), f"{tag}-{sid}")
        except Exception as exc:   # 补写是尽力而为，失败不阻断主流程
            _log(f"  stories: 事件 {sid} 深度字段补写失败（{exc}）")
            return sid, {}
        for card in (doc.get("cards") if isinstance(doc, dict) else None) or []:
            if isinstance(card, dict) and _is_num(card.get("id")) and int(card["id"]) == sid:
                return sid, {k: v for k in _FILL_FIELDS if (v := norm_text(str(card.get(k) or "")))}
        return sid, {}

    if not entries:
        return {}
    out: dict[int, dict] = {}
    with cf.ThreadPoolExecutor(max_workers=max(1, int(getattr(client, "concurrency", 1) or 1))) as pool:
        for sid, fields in pool.map(lambda e: one(*e), entries):
            if fields.get("market_reaction") or fields.get("watch_next"):
                out[sid] = fields
    _log(f"  stories: 深度字段定向补写 {len(entries)} 件，补齐 {len(out)} 件")
    return out


def _apply_fill(card: dict, fields: dict) -> None:
    for key in ("market_reaction", "watch_next"):
        if fields.get(key) and not norm_text(str(card.get(key) or "")):
            card[key] = fields[key]
    if fields.get("why") and not norm_text(str(card.get("why") or "")):
        card["why"] = fields["why"]


def previous_context(prev: dict | None, max_stories: int = 60) -> dict:
    if not prev:
        return {"threads": [], "stories": []}
    return {
        "threads": [
            {"id": t.get("id"), "name": t.get("name"), "note": t.get("note")}
            for t in prev.get("threads", [])[:8]
        ],
        "stories": [
            {"id": s.get("id"), "title": s.get("title")}
            for s in prev.get("stories", [])[:max_stories]
        ],
    }


def filter_links(links: Iterable[dict], ids: set[int], limit: int = 35) -> list[dict]:
    out, seen = [], set()
    for link in links:
        if not isinstance(link, dict):
            continue
        a, b = link.get("a"), link.get("b")
        if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
            continue
        a, b = int(a), int(b)
        if a == b or a not in ids or b not in ids:
            continue
        key = tuple(sorted((a, b)))
        if key in seen:
            continue
        kind = str(link.get("kind") or "").strip()
        if kind not in config.LINK_KINDS:
            kind = "same_thread"
        reason = norm_text(str(link.get("reason") or ""))[:30]
        if not reason:
            continue
        seen.add(key)
        out.append({"a": a, "b": b, "reason": reason, "kind": kind})
        if len(out) >= limit:
            break
    return out


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return slug[:40]


def normalize_threads(
    raw_threads: Iterable[dict], story_ids: set[int], prev_threads: Sequence[dict]
) -> list[dict]:
    prev_by_id = {t.get("id"): t for t in prev_threads}
    out, used = [], set()
    for thread in raw_threads:
        if not isinstance(thread, dict):
            continue
        name = norm_text(str(thread.get("name") or ""))[:8]
        if not name:
            continue
        thread_id = slugify(str(thread.get("id") or ""))
        if not thread_id:
            # 没给 id 时，用上一版同名的 id，否则退回稳定序号
            for prev in prev_threads:
                if prev.get("name") == name and prev.get("id"):
                    thread_id = prev["id"]
                    break
        if not thread_id:
            thread_id = f"thread-{len(out) + 1}"
        base, suffix = thread_id, 2
        while thread_id in used:
            thread_id = f"{base}-{suffix}"
            suffix += 1
        used.add(thread_id)
        ids = sorted(
            {
                int(i)
                for i in thread.get("ids", [])
                if isinstance(i, (int, float)) and int(i) in story_ids
            }
        )
        if not ids:
            continue
        out.append(
            {
                "id": thread_id,
                "name": name,
                "note": norm_text(str(thread.get("note") or "")),
                "story_ids": ids,
                "history": [],
                "continued": thread_id in prev_by_id,
            }
        )
        if len(out) >= 6:
            break
    return out


def fit_headline(text: str, low: int = 40, high: int = 80) -> str:
    """超过 80 字时在标点处收尾，不把句子拦腰截断。"""
    text = norm_text(text)
    if len(text) <= high:
        return text
    cut = text[:high]
    for separator in ("；", "。", "！", "？", "，", "、", " "):
        position = cut.rfind(separator)
        if low <= position <= high:
            return cut[:position].strip("，、； ")
    return cut


def ensure_headline(client: LLMClient, headline: str, stories: Sequence[dict]) -> str:
    headline = norm_text(headline)
    if 40 <= len(headline) <= 80:
        return headline
    titles = "；".join(s["title"] for s in sorted(stories, key=lambda s: -s.get("imp", 0))[:6])
    try:
        doc = client.chat_json(
            "你是中文编辑。把给定的一句话改写成 40-80 个汉字的本期世界与市场总述，"
            "具体、直白、信息密度高，不要标题党。只输出 JSON：{\"headline\":\"\"}",
            f"原标题：{headline}\n今天的大事：{titles}",
            "D-headline",
        )
        text = norm_text(str(doc.get("headline") or ""))
        if text:
            headline = text
    except LLMError as exc:
        _log(f"  stories: 改写 headline 失败（{exc}）")
    headline = fit_headline(headline)
    _log(f"  stories: headline {len(headline)} 字")
    return headline


def _bj_stamp(value) -> str:
    when = _parse_iso(value)
    return f"[北京时间 {when.astimezone(_BJ):%m-%d %H:%M}]" if when else "[时间未知]"


def _provisional_status(story: dict, prev: dict | None) -> str:
    """D 步之前还没有 prev 映射（它由 D 步产出）：按标题二元组与上一版是否高度重合给临时状态。"""
    if story.get("status"):
        return {"new": "[新]", "developing": "[有进展]", "ongoing": "[延续上版]"}.get(story["status"], "[新]")
    title = str(story.get("title") or "")
    for old in (prev or {}).get("stories") or []:
        if isinstance(old, dict) and local_cluster._bigram_jaccard(title, str(old.get("title") or "")) >= 0.5:
            return "[延续上版]"
    return "[新]"


def _d_line(story: dict, rank: int, prev: dict | None, generated: str | None) -> str:
    """D 步每条事件：[#排名/五件大事候选] [北京时间] [新鲜度] [状态] 编号. 标题｜简介｜地点。"""
    tags = [f"[#{rank}/五件大事候选]" if rank <= 5 and not story.get("_superseded") else f"[#{rank}]",
            _bj_stamp(story.get("published_at"))]
    age = published_age_hours(story, generated) if generated else None
    if age is not None:
        tags.append("[旧闻>24h]" if age > 24 else "[24h内]")
    tags.append(_provisional_status(story, prev))
    if story.get("_superseded"):
        tags.append("[已被反转]")
    return f"{story['id']}. {' '.join(tags)} {story['title']}｜{str(story.get('brief') or '')[:120]}｜{story.get('place', '')}"


def step_d(
    client: LLMClient,
    stories: Sequence[dict],
    layers: dict,
    prev: dict | None,
    edition: str | None = None,
    ashare_clues: Sequence[str] = (),
    generated: str | None = None,
) -> dict:
    lines = "\n".join(_d_line(s, rank, prev, generated) for rank, s in enumerate(_by_rank(stories), 1))
    context = previous_context(prev)
    edition_type = config.edition_kind(edition)
    edition_hint = (
        "这是早报（am）：重点概括隔夜全球大事与美欧市场动态，并点出今天白天与 A 股需要关注的焦点。"
        if edition_type == "am" else
        "这是晚报（pm）：重点概括今日 A 股收盘主线、政策资金动向与日间全球新变化，并点出今晚美股（财报/数据/美联储）的核心看点。"
    )
    clues_block = (
        "\n\n今日 A 股与国内财经快讯线索（供提炼 ashare_policies 和 data_notes.ashare）：\n"
        + "\n".join(f"- {c}" for c in ashare_clues[:20])
        if ashare_clues else ""
    )
    payload = (
        f"版次：{edition_type}。{edition_hint}\n\n"
        + lines
        + "\n\n数据：\n"
        + json.dumps(data_summary(layers), ensure_ascii=False)
        + clues_block
        + "\n\n上一版主线：\n"
        + json.dumps(context["threads"], ensure_ascii=False)
        + "\n\n上一版事件标题：\n"
        + json.dumps(context["stories"], ensure_ascii=False)
    )
    return client.chat_json(SYS_D, payload, "D")


def write_ashare_policies(layers: dict, raw_policies) -> None:
    """把总编提炼的 A 股政策要点写回 layers["ashare"]["policy_highlights"]。"""
    if isinstance(layers.get("ashare"), dict) and isinstance(raw_policies, list):
        cleaned_policies = []
        for row in raw_policies:
            if not isinstance(row, dict):
                continue
            p_title = norm_text(str(row.get("title") or ""))[:32]
            p_impact = norm_text(str(row.get("impact") or ""))[:80]
            if p_title:
                cleaned_policies.append({"title": p_title, "impact": p_impact})
        if cleaned_policies:
            layers["ashare"]["policy_highlights"] = cleaned_policies[:4]
