"""灾难与日程的汉化：地震/GDACS 地名、经济日程与美联储讲话。"""

from __future__ import annotations

import json
from typing import Sequence

from ..llm import LLMClient, LLMError
from .context import _log


def translate_hazards(client: LLMClient, quakes: Sequence[dict], disasters: Sequence[dict]) -> tuple[list[dict], list[dict]]:
    """一次调用翻译地震和 GDACS 灾害，预警等级用固定中文映射。"""
    if not quakes and not disasters:
        return [], []
    quake_places = sorted({q.get("place") for q in quakes if q.get("place")})
    hazard_names = sorted({(d.get("name") or "") for d in disasters if d.get("name")})
    countries = sorted({(d.get("country") or "") for d in disasters if d.get("country")})
    mapping = {}
    if quake_places or hazard_names or countries:
        prompt = {"quakes": quake_places, "disasters": hazard_names, "countries": countries}
        try:
            doc = client.chat_json(
                "把输入中的英文地震地名和灾害名称、国家名翻成自然简体中文。只输出 JSON："
                "{\"quakes\":{英文:中文},\"disasters\":{英文:中文},\"countries\":{英文:中文}}",
                json.dumps(prompt, ensure_ascii=False), "hazards-zh",
            )
            mapping = doc if isinstance(doc, dict) else {}
        except LLMError as exc:
            _log(f"  layers: 灾害翻译失败（{exc}）")
    qout = []
    for quake in quakes:
        item = dict(quake)
        item["place_zh"] = (mapping.get("quakes") or {}).get(item.get("place")) or item.get("place_zh") or None
        qout.append(item)
    dout = []
    levels = {"Red": "红色预警", "Orange": "橙色预警", "Green": "绿色关注"}
    for disaster in disasters:
        item = dict(disaster)
        item["name_zh"] = (mapping.get("disasters") or {}).get(item.get("name")) or item.get("name") or ""
        item["country_zh"] = (mapping.get("countries") or {}).get(item.get("country")) or item.get("country") or ""
        item["level_zh"] = levels.get(item.get("level"), item.get("level") or "")
        dout.append(item)
    return qout, dout


_CALENDAR_TERMS = {
    "unemployment claims": "初请失业金人数",
    "nonfarm payrolls": "非农就业人数",
    "consumer price index": "消费者价格指数",
    "producer price index": "生产者价格指数",
    "gross domestic product": "国内生产总值",
    "retail sales": "零售销售",
    "interest rate decision": "利率决定",
    "fomc": "联邦公开市场委员会会议",
    "speech": "讲话",
    "testimony": "证词陈述",
    "remarks": "讲话",
}


# 日程汉化提示词版本：改提示词或要翻的字段时 +1，缓存键随之变化，不会命中旧版只译标题的英文缓存
_CALENDAR_ZH_VERSION = 2


def _has_cjk(value: str) -> bool:
    return any("\u4e00" <= char <= "\u9fff" for char in value)


def translate_calendar(client: LLMClient, calendar: dict | None) -> dict | None:
    """日程展示字段转中文：经济数据的 title，美联储讲话的 speaker / topic / title；英文原文留在 *_en。"""
    if not isinstance(calendar, dict):
        return calendar
    out = json.loads(json.dumps(calendar, ensure_ascii=False))
    # 每行要翻的字段；以前只取 title_en/title/topic 中第一个非空值，讲话人和议题因此一直是英文
    fields = {"economic": ("title",), "fed_speakers": ("speaker", "topic", "title")}
    english: set[str] = set()
    for section, keys in fields.items():
        for row in out.get(section) or []:
            if not isinstance(row, dict):
                continue
            for key in keys:
                if _has_cjk(str(row.get(key) or "")):
                    continue
                value = str(row.get(f"{key}_en") or row.get(key) or "").strip()
                if value and not _has_cjk(value):
                    english.add(value)
    mapping: dict = {}
    if english and client is not None:
        try:
            response = client.chat_json(
                f"（日程汉化 v{_CALENDAR_ZH_VERSION}）把经济日程、美联储官员讲话的英文翻成简洁自然的简体中文。"
                "人名职务写成「中文通用译名（中文职务）」，例如 Governor Christopher J. Waller → 沃勒（美联储理事），"
                "Vice Chair for Supervision Michelle W. Bowman → 鲍曼（美联储负责监管的副主席），Chair Jerome Powell → 鲍威尔（美联储主席）；"
                "讲话议题意译成一句中文，(via pre-recorded video) 之类的形式说明译成括注如「（视频讲话）」；"
                "不得留英文单词。只输出 JSON：{\"translations\":{\"英文\":\"中文\"}}",
                json.dumps(sorted(english), ensure_ascii=False),
                "calendar-zh",
            )
            mapping = response.get("translations") if isinstance(response, dict) else {}
            mapping = mapping if isinstance(mapping, dict) else {}
        except LLMError:
            mapping = {}

    def fallback(value: str) -> str:
        lowered = value.lower()
        for term, replacement in _CALENDAR_TERMS.items():
            if term in lowered:
                return replacement
        return value

    for section, keys in fields.items():
        for row in out.get(section) or []:
            if not isinstance(row, dict):
                continue
            for key in keys:
                if _has_cjk(str(row.get(key) or "")):
                    continue  # 展示字段已是中文
                original = str(row.get(f"{key}_en") or row.get(key) or "").strip()
                if not original or _has_cjk(original):
                    continue
                row[f"{key}_en"] = original
                zh = str(mapping.get(original) or "").strip()
                # 讲话人译不出来就保留英文人名，不用「讲话」之类的泛词顶替
                row[key] = zh or (original if key == "speaker" else fallback(original))
    return out
