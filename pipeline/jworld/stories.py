"""A/B/C/D 四步：标题归并 → 全局挑选 → 中文卡片 → 关联与主线。"""

from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import math
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Sequence

from . import config
from .geo import Geo, is_china
from .llm import LLMClient, LLMError
from .edition import apply_first_seen, apply_story_status
from .validate import apply_severity, fact_view
from .data_notes import build_data_notes
from . import cluster as local_cluster
from . import jev as jev_mod
from .jev import JevClient

CJK = re.compile(r"[\u4e00-\u9fff]")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")

# 权威一手信源：预排序加成，防止刚爆发的 1-2 源重磅实质新闻被截死
_AUTHORITY_SOURCES = (
    "reuters", "bloomberg", "associated press", "ap news", "apnews", " ft ", "financial times",
    "bbc", "guardian", "nyt", "new york times", "wsj", "wall street journal", "economist",
    "cnbc", "afp", "nikkei", "财联社", "华尔街见闻", "新华社", "新华", "澎湃", "央视", "人民日报",
)


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _seconds(started: float) -> str:
    return f"{time.time() - started:.1f}s"


def norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def char_set(text: str | None) -> set[str]:
    text = text or ""
    chars = set(CJK.findall(text))
    if not chars:
        chars = set(re.findall(r"[0-9a-z]", text.lower()))
    return chars


def jaccard(a: str | None, b: str | None) -> float:
    left, right = char_set(a), char_set(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _imp(value, default: int = 5) -> int:
    try:
        return max(1, min(10, int(round(float(value)))))
    except (TypeError, ValueError):
        return default


def imp_from_importance(importance: float) -> int:
    """0-100 慢变量重要性 → 1-10 整数（四舍五入，严格单调，向后兼容旧 imp 字段）。"""
    try:
        return max(1, min(10, int(float(importance) / 10 + 0.5)))
    except (TypeError, ValueError):
        return 5


def _is_num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _importance_of(story: dict) -> float:
    """慢变量重要性；无 scores 的旧数据退回 imp*10。"""
    scores = story.get("scores")
    if isinstance(scores, dict) and _is_num(scores.get("importance")):
        return float(scores["importance"])
    return float(story.get("imp") or 0) * 10.0


def _uncapped_importance_of(story: dict) -> float:
    """单源封顶前的真实重要性；缺该内部字段时退回当前 importance。"""
    raw = story.get("_uncapped_importance")
    if _is_num(raw):
        return float(raw)
    return _importance_of(story)


def _heat_of(story: dict) -> float:
    scores = story.get("scores")
    if isinstance(scores, dict) and _is_num(scores.get("heat")):
        return float(scores["heat"])
    return _importance_of(story)


_HEAT_HALF_LIFE = {"developing": 36.0, "new": 24.0, "ongoing": 14.0}


def compute_heat(sources_unique, n, status, age_hours) -> float:
    """快变量热度 0-100：独立媒体数（对数缩放）+ 报道篇数（轻权重）× 状态感知指数衰减。"""
    half_life = _HEAT_HALF_LIFE.get(status, 24.0)
    decay = 0.5 ** (max(0.0, float(age_hours)) / half_life)
    volume = min(
        1.0,
        0.8 * (math.log1p(min(max(0, int(sources_unique or 0)), 30)) / math.log1p(12))
        + 0.2 * (math.log1p(min(max(0, int(n or 0)), 60)) / math.log1p(40)),
    )
    return round(min(100.0, 100.0 * volume * decay), 1)


def _media_key(name: str) -> str:
    name = re.sub(r"\s*[（(](?:中文|英文|EN|CN)[）)]\s*$", "", str(name or ""), flags=re.I).strip()
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", name).lower() or name.lower()


def _is_authority(item: dict) -> bool:
    name = f" {str(item.get('source') or '').lower()} "
    return any(key in name for key in _AUTHORITY_SOURCES)


def _parse_iso(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def published_age_hours(story: dict, generated: str | datetime | None) -> float | None:
    """最新一篇报道（published_at）距本版生成时刻的小时数；缺时间为 None。"""
    pub = _parse_iso(story.get("published_at"))
    gen = generated if isinstance(generated, datetime) else _parse_iso(generated)
    if pub is None or gen is None:
        return None
    return max(0.0, (gen - pub).total_seconds() / 3600)


def _published_factor(age_h: float | None) -> float:
    """真实发布年龄衰减：最新报道已超 24h / 36h 的事件，即使本版 status=new 也要让位给新鲜大事。"""
    if age_h is None:
        return 1.0
    return 0.6 if age_h > 36 else (0.8 if age_h > 24 else 1.0)


def apply_staleness_decay(stories: list[dict], generated: str) -> None:
    """旧闻衰减 + heat：
    ① 真实发布年龄（published_at）超 24h / 36h 打折 importance，与 status 无关；
    ② ongoing 且距 first_seen 超龄时打折；两者取较强的一个，不叠乘。
    幂等：每件事每种衰减只打一次（build 在 D 步前后各调用一次）。同时计算 heat 并重导 imp。"""
    gen_dt = _parse_iso(generated) or datetime.now(timezone.utc)
    for story in stories:
        scores = story.get("scores")
        if not isinstance(scores, dict):
            continue
        first_dt = _parse_iso(story.get("first_seen"))
        age_h = max(0.0, (gen_dt - first_dt).total_seconds() / 3600) if first_dt else 0.0
        applied = float(story.get("_decay_applied") or 1.0)
        target = _published_factor(published_age_hours(story, gen_dt))
        if story.get("status") == "ongoing":
            target = min(target, 0.80 if age_h > 36 else (0.88 if age_h > 16 else 1.0))
        if target < applied:
            scores["importance"] = round(max(0.0, float(scores.get("importance", 0)) * target / applied), 1)
            story["_decay_applied"] = target
        cluster_age = story.get("_min_hours_ago")
        fresh_age = min(age_h, float(cluster_age)) if _is_num(cluster_age) else age_h
        scores["heat"] = compute_heat(
            story.get("sources_unique") or story.get("n") or 1,
            story.get("n") or 1,
            story.get("status"),
            fresh_age,
        )
        if _is_num(scores.get("importance")):
            story["imp"] = imp_from_importance(scores["importance"])


# ---------------------------------------------------------------- prompts
SYS_A = """你是国际新闻编辑，为一个给中国家庭看的「今日世界」网站整理新闻。
给你一批带编号的新闻标题（多语种，英文为主）。把讲同一件事的标题合并成一个「事件」。
只保留对普通人理解今天世界有意义的事：战争冲突、外交、选举与政局、重大经济与市场、科技与AI、灾害事故、重大社会事件、科学突破。
去掉：体育比分、娱乐八卦、明星、地方小事（某地交通事故、个别案件）、评论软文、广告、图片集锦、一周回顾、重复的直播贴、纯个股涨跌。
输出 JSON：
{"events":[{"e":"一句中文概括（30字内，说清谁做了什么）","ids":[标题编号],"imp":1到10的整数,"where":"最主要发生地，中文「城市，国家」"}]}
要求：ids 只能用给你的编号；同一件事的不同报道必须放进同一组；每组至少一个编号；不要漏掉重要新闻。带[评论]或明显旧闻回顾的材料不能单独当作今天突发事件。"""

SYS_B = """你是「今日世界」网站的总编辑。下面是今天全球的候选事件（候选编号 + 概括 + 重要性 + 地点）。
任务：
1) 跨批次合并同一件事：同一事件在不同候选里重复出现（换个说法、不同城市、同一方的最新进展）必须合进一组。宁可合并，不要重复。
   但只是同属一个话题的不同事件不要硬并（例如两起不同的停电/事故/袭击，各自成组）。
2) 选出今天最值得看的 24-36 件事。标准：对世界有影响、对普通中国家庭有意义（物价、油价、汇率、出行、科技产品、安全）、信息量足。
3) 各大洲要均衡：亚洲、欧洲、中东、非洲、美洲、大洋洲，候选里有的地区至少留 3 件。
4) 每件给最终重要性 imp（1-10 整数）。
5) 不要选体育比分、娱乐八卦、地方小事、软文、纯个股行情、图片集锦、一周回顾、单一来源的重大传闻和纯评论。
输出 JSON：{"stories":[{"ids":[候选编号],"imp":8}]}
ids 只能用给你的候选编号；同一候选编号只能出现在一组里；按重要性从高到低排。"""

SYS_C = """你为「今日世界」撰写事件卡片，面向所有关心全球局势与金融市场的读者，用直白、准确、有深度的简体中文。
每个事件给你若干原始标题、摘要或正文片段，同时提供当天市场行情快照。只根据给的材料写，材料里没有的事实不要编；不确定的细节就略过。地点填写事件实际发生地，不要把媒体或评论员所在地当成事件地点。

时间线与事实纪律（必须逐条遵守）：
- 每条素材标注了北京时间发布时间；标注[旧闻]或[时间未知]的素材只能当背景，绝不能用来解释当日行情、收盘或涨跌，也不要用「今日/当天」描述它。
- 写行情相关内容（放量缩量、国家队进场、曲线倒挂、汇率涨跌、商品价格）只能引用「确定性事实」与数据原文；没有数据支撑的断言一律不写。确定性事实给出的 text 是已核实的标准表述，优先照抄它的措辞；state=unknown 的项禁止断言（不得写放量/缩量、国家队当日进场、近端倒挂）。
- 禁止出现「材料未提供」「行情快照」「暂无可用」「根据（提供的）材料」「不在当日范围内」等元语言；market_reaction 没有真实市场反应就写空串""。
- 所有时间一律以北京时间为准。股指与市值涨跌必须带时间口径：确定性事实里每个指数都注明了「北京时间M月D日HH:MM盘中 / 收盘」，引用时照写（如「纳指（北京时间11月25日01:06盘中）跌2.02%」「北京时间11月24日05:00收盘涨6.51%」）；盘中数据不得写成「收盘」。`ndx` 是纳斯达克综合指数，引用时统一称「纳斯达克」或「纳指」，严禁把同一涨跌幅写成「纳斯达克100」。不同交易日的涨跌（例如前一日收盘大涨与当日盘中下跌）严禁合写成「同日」「当天」，要分开交代先后。
- 禁止照抄原报道里模糊的相对星期或日期（如「最早于周二」「本周一」「昨日」「明天」），一律结合素材发布时间改写为明确日期（如「11月24日」或「美东时间11月24日」），避免跨日版次读起来过时或歧义。
- 个股市值的增减（如「市值单日增加近1万亿美元」）必须说清是盘中峰值还是收盘（「盘中一度增加…」「收盘较前日增加…」）；材料分不清就不写这个数字。
- 同一主线出现早盘 / 盘中 / 收盘或前后两日的反转（如「势将八连跌」与「终结八连跌」），每张卡的 brief 首句必须带明确时间限定（盘初、盘中、收盘、此前、次日等），不能让两张卡看起来互相矛盾。
- 标题与 brief 首句的核心主体必须一致（例如母公司与子公司不要标题写一方、正文只写另一方；需要交代隶属关系时先对齐同一主体简称或一并点明）。
- 全文用简体中文：不要把英文术语留在正文里（如 plurilateral→诸边、selloff→抛售）；机构名、指数名、币种代码可用通行写法。
- 地点、配额、飞地归属、产量这类容易张冠李戴的事实严格忠于多源材料的原表述，不要自行换算或推测。

写这些字段：
- title：中文标题，18 字以内，直接说清核心事件，不要标题党，不要引号
- brief：2-3 句讲清核心事实、时间节点与关键主体；不要写「据报道」「外媒称」，直接陈述事实
- why：为什么重要（1-2 句）：点出背后的博弈逻辑、政策/产业链或宏观影响，禁止写「值得关注」「影响有限」等空话
- market_reaction：标记为[深度]的事件填写（普通快讯留空串""）——结合材料和当天市场数据写出具体股/债/汇/大宗或板块反应；只有事件确实没有直接金融市场反应时才留空串""，严禁硬扯或写「未见明显行情反应」
- watch_next：标记为[深度]的事件必填、禁止留空（普通快讯留空串""）——写出具体的后续观察节点或催化：时间点、会议、投票、数据发布、谈判期限或博弈信号
- cat：conflict(冲突战争) politics(政治外交) economy(经济市场) tech(科技AI) disaster(灾害事故) society(社会民生) science(科学健康)
- place：中文「城市，国家」；country：中文国名
- iso3：国家三字代码，必须从下面这份真实列表里选，不要自造：
__ISO_LIST__
- lat/lng：该事件主要发生地的经纬度（小数，东经为正、西经为负）
输出 JSON：{"cards":[{"id":事件编号,"title":"","brief":"","why":"","market_reaction":"","watch_next":"","cat":"","place":"","country":"","iso3":"","lat":0,"lng":0}]}
每件事一张卡，id 必须与输入的事件编号一一对应，一张都不要漏。"""

SYS_D = """你是「今日世界」的总编辑。给你本版的事件卡片（排名、北京时间、状态、标题、简介、地点）、当天市场与宏观数据、A 股/国内快讯线索，以及上一版的主线和事件标题。
每条事件开头标注了 [#排名]（#1-#5 带「五件大事候选」）、[北京时间 MM-DD HH:MM]（最新一篇报道的发布时间；[时间未知] 表示没有发布时间）、[24h内]/[旧闻>24h]、[新]/[延续上版]，被后续走势反转的旧走势另标 [已被反转]。
做这几件事：
1) links：15-30 对真正相关的事件（因果、同一条主线、市场传导、一方回应另一方）。只连真有关系的，不要因为同属经济就连。
   kind 只能取 cause（因果）/same_thread（同一条线）/market（市场传导）/response（回应反制）；reason 一句中文说明怎么连（24 字内）；两端编号必须不同。
2) headline：40-75 字，本期世界与市场的一句话总述，具体、直白、信息密度高（点到两三件核心大事或市场主线），不要空话套话。
   headline 必须围绕近期核心大事（优先排名靠前、标 [24h内] 的事件）与「确定性事实」里的行情；严禁把 [旧闻>24h]、[时间未知] 或 [已被反转] 的事件、旧走势写进整版大标题。
3) threads：本期最主要的 3-6 条主线。id 用稳定的英文小写 slug（例如 us-iran、russia-ukraine、ai-chips）；如果是上一版已有的主线，必须沿用上一版的 id；name 中文 8 字内；ids 是相关事件编号；note 一句话说这条线走到哪了。
   note 叙述演进必须严格按各事件标注的北京时间先后：先发生的在前、最新进展在后，不得把较早的走势当成最新状态；引用具体事件时沿用对应卡片标题的主体简称，不要擅自换用另一称呼。
   不要把无关事件硬塞进不匹配的主线（例如纯油价、纯美债新闻不要塞进 ai-chips 这类具体事件主线，个案判例、单一科技进展也不要塞进宏观政策主线）。
   主线宁缺毋滥：找不到合适主线的事件不进任何主线，不要为了凑数把不同主题的事件合并成一条大杂烩主线。
   当主线相比上一版发生拆分、或行情/叙事方向大反转（如早报大跌→晚报大涨）：若原主线拆分后不再代表同一叙事，启用新 id；若沿用旧 id，note 必须明确写出转折衔接（如「较早报跌势逆转」）。
4) prev：把本版和上一版讲同一件事的卡片对上，输出 [{"id":本版编号,"prev":上一版编号}]；没有对应就不写。
5) ashare_policies：如果提供了 A 股数据或国内政策/财经快讯，提炼 2-4 条当日最影响 A 股的政策、监管、资金或行业催化要点：[{"title":"18字内标题","impact":"一句话点明对盘面或板块的影响"}]；没有则返回空数组 []。
   只写线索与确定性事实里有的内容；不得编造期货夜盘、股指期货或个股的具体点位与涨跌数字，不得断言确定性事实未支持的放量/缩量、国家队当日进场。
6) 所有文案只写简体中文：禁止出现「材料未提供」「行情快照」「暂无可用」「根据材料」等元语言；不得残留未翻译的英文术语。
7) 时间口径（headline、threads.note、ashare_policies 都适用）：所有时间一律以北京时间为准。写股指涨跌照抄确定性事实括号里的口径（「北京时间M月D日HH:MM盘中 / 收盘」），不同交易日的涨跌不得写成同一天；`ndx` 是纳斯达克综合指数，统一称「纳斯达克」或「纳指」，严禁写成「纳斯达克100」；
   市值增减要写明「盘中一度」还是「收盘」；「N连跌」「入熊」这类判断若卡片里有盘中反转（早盘终结、尾盘再现），必须带上限定（如「盘中一度终结八连跌、尾盘再入熊」），不能只写光秃秃的「八连跌入熊」；
   指数点位不加百分号（「美元指数跌0.49%至103.82」）。
输出 JSON：
{"headline":"","links":[{"a":1,"b":2,"kind":"cause","reason":""}],
 "threads":[{"id":"","name":"","ids":[],"note":""}],
 "prev":[{"id":1,"prev":3}],
 "ashare_policies":[{"title":"","impact":""}]}"""


# ---------------------------------------------------------------- A
def _cluster_key(item: dict) -> set[str]:
    text = f"{item.get('title', '')} {item.get('summary', '')}".lower()
    text = re.sub(r"https?://\S+|[^\w\u4e00-\u9fff]+", " ", text)
    words = {w for w in text.split() if len(w) >= 2}
    words.update(CJK.findall(text))
    return words


def _precluster_items(items: Sequence[dict]) -> list[tuple[int, dict]]:
    """按标题实体和关键词把相近报道排在相邻位置，保持原编号不变。"""
    remaining = list(enumerate(items))
    result: list[tuple[int, dict]] = []
    while remaining:
        seed = remaining.pop(0)
        result.append(seed)
        seed_words = _cluster_key(seed[1])
        scored = []
        for pos, (_, item) in enumerate(remaining):
            words = _cluster_key(item)
            score = len(seed_words & words) / max(len(seed_words | words), 1)
            if score >= 0.18:
                scored.append((score, pos))
        chosen = {pos for _, pos in sorted(scored, reverse=True)[:8]}
        result.extend(remaining[pos] for pos in sorted(chosen))
        remaining = [row for pos, row in enumerate(remaining) if pos not in chosen]
    return result


_SUPERSEDED_FACTOR = 0.6         # 被反转旧簇的 importance 折扣
_SUPERSEDED_RANK_PENALTY = 25.0  # 被反转旧簇的预选综合分扣减
_STALE_HOURS = 24.0  # 早于本版交易日收盘前 24h 的报道只当背景，不得解释当日行情
_BJ = timezone(timedelta(hours=8))


def _item_marker(item: dict) -> str:
    ago = item.get("hours_ago")
    if isinstance(ago, (int, float)):
        freshness = "[旧闻] " if ago >= _STALE_HOURS else f"[{ago:.0f}h前] "
    else:
        freshness = "[时间未知] "
    return freshness + ("[评论] " if item.get("is_opinion") else "")


def _item_time_label(item: dict) -> str:
    """C 步素材的北京时间标注：[旧闻·11-23 08:12] / [11-24 21:05] / [时间未知]。"""
    when = _parse_iso(item.get("time"))
    if when is None:
        return "[时间未知]"
    ago = item.get("hours_ago")
    tag = "旧闻·" if isinstance(ago, (int, float)) and ago >= _STALE_HOURS else ""
    return f"[{tag}北京时间{when.astimezone(_BJ):%m-%d %H:%M}]"


def step_a(client: LLMClient, items: Sequence[dict]) -> list[dict]:
    numbered = _precluster_items(items)
    batches = [
        numbered[i : i + config.BATCH_A] for i in range(0, len(numbered), config.BATCH_A)
    ]

    def render(part: Sequence) -> str:
        lines = []
        for index, item in part:
            summary = (item.get("summary") or "")[:120]
            lines.append(f"{index}. {_item_marker(item)}[{item.get('source', '')}] {item['title']}" + (f" :: {summary}" if summary else ""))
        return "\n".join(lines)

    def run(batch: list, tag: str) -> list[dict]:
        return client.chat_json_split(
            SYS_A, batch, render, tag, extract=lambda doc: doc.get("events", [])
        )

    results: list[dict] = []
    with cf.ThreadPoolExecutor(max_workers=client.concurrency) as pool:
        futures = [pool.submit(run, batch, f"A-{i}") for i, batch in enumerate(batches)]
        for future in futures:
            results.extend(future.result())

    out = []
    for event in results:
        if not isinstance(event, dict):
            continue
        text = norm_text(str(event.get("e") or ""))
        if not text:
            continue
        ids = sorted(
            {
                int(i)
                for i in event.get("ids", [])
                if isinstance(i, (int, float)) and 0 <= int(i) < len(items)
            }
        )
        if not ids:
            continue
        out.append(
            {
                "e": text,
                "ids": ids,
                "imp": _imp(event.get("imp")),
                "where": norm_text(str(event.get("where") or "")),
            }
        )
    return out


# ---------------------------------------------------------------- B
def _merge_shared(groups: list[dict]) -> list[dict]:
    """共享候选编号的组并成一组（防止模型把同一候选放进多组）。"""
    merged = True
    while merged:
        merged = False
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                if set(groups[i]["cands"]) & set(groups[j]["cands"]):
                    groups[i]["cands"] = sorted(set(groups[i]["cands"]) | set(groups[j]["cands"]))
                    groups[i]["imp"] = max(groups[i]["imp"], groups[j]["imp"])
                    groups.pop(j)
                    merged = True
                    break
            if merged:
                break
    return groups


def _text_dedupe(groups: list[dict], text_of, threshold: float = 0.6) -> list[dict]:
    """标题字符 Jaccard 超过阈值的两组，并进重要性高的那组。"""
    out: list[dict] = []
    for group in sorted(groups, key=lambda g: -g["imp"]):
        text = text_of(group)
        for kept in out:
            if jaccard(text, text_of(kept)) > threshold:
                kept.setdefault("merged_texts", []).append(text)
                kept["cands"] = sorted(set(kept["cands"]) | set(group["cands"]))
                kept["imp"] = max(kept["imp"], group["imp"])
                break
        else:
            out.append({**group, "text": text})
    return out


def _group_text(group: dict, cands: Sequence[dict]) -> str:
    return max((cands[c]["e"] for c in group["cands"]), key=len, default="")


def _candidate_region(cands: Sequence[dict], group: dict, geo: Geo) -> str | None:
    texts = " ".join(cands[c]["where"] + " " + cands[c]["e"] for c in group["cands"])
    return geo.region_for_text(texts)


def _balance_regions(
    groups: list[dict], cands: Sequence[dict], geo: Geo, log: bool = True
) -> list[dict]:
    """每个地区至少 3 件（候选里有的话），总数不超过 55。"""
    def region_of(group):
        return _candidate_region(cands, group, geo)

    picked = {c for g in groups for c in g["cands"]}
    by_region: dict[str, list[int]] = {}
    for index, cand in enumerate(cands):
        region = geo.region_for_text(cand["where"] + " " + cand["e"])
        if region:
            by_region.setdefault(region, []).append(index)

    for region, pool in by_region.items():
        count = sum(1 for g in groups if region_of(g) == region)
        if count >= 3:
            continue
        need = 3 - count
        available = [i for i in sorted(pool, key=lambda i: -cands[i]["imp"]) if i not in picked]
        for index in available[:need]:
            groups.append({"cands": [index], "imp": cands[index]["imp"]})
            picked.add(index)
        if log:
            _log(f"  stories: region {region} 只有 {count} 件，补了 {min(need, len(available))} 件")

    def trim(groups: list[dict]) -> list[dict]:
        while len(groups) > config.STORY_MAX:
            counts: dict[str, int] = {}
            for group in groups:
                region = region_of(group) or "global"
                counts[region] = counts.get(region, 0) + 1
            removable = [
                (group["imp"], position)
                for position, group in enumerate(groups)
                if counts[region_of(group) or "global"] > 3 and group["imp"] < 10
            ]
            if not removable:
                break
            groups.pop(min(removable)[1])
        return groups

    return trim(groups)


def step_b(client: LLMClient, geo: Geo, cands: Sequence[dict]) -> list[dict]:
    ranked = sorted(
        range(len(cands)),
        key=lambda i: -(cands[i]["imp"] * 10 + min(len(cands[i].get("ids", [])), 10) * 3),
    )[: config.CANDIDATE_CAP]
    kept = ranked
    if len(cands) > config.CANDIDATE_CAP:
        _log(f"  stories: 候选 {len(cands)} 条，按重要性截断到 {len(kept)} 条")
    lines = "\n".join(
        f"{pos}. ({cands[index]['imp']}) {cands[index]['e']} @ {cands[index]['where']}"
        for pos, index in enumerate(kept)
    )
    raw_groups: list[dict] = []
    try:
        doc = client.chat_json(SYS_B, lines, "B")
        for group in doc.get("stories", []):
            if not isinstance(group, dict):
                continue
            ids = sorted(
                {
                    kept[int(pos)]
                    for pos in group.get("ids", [])
                    if isinstance(pos, (int, float)) and 0 <= int(pos) < len(kept)
                }
            )
            if ids:
                raw_groups.append({"cands": ids, "imp": _imp(group.get("imp"))})
    except LLMError as exc:
        _log(f"  stories: B 步失败，退回按重要性取前 50（{exc}）")

    if not raw_groups:  # 兜底：按重要性各成一组
        raw_groups = [{"cands": [index], "imp": cands[index]["imp"]} for index in kept[:50]]

    groups = _merge_shared(raw_groups)
    groups = _text_dedupe(groups, lambda g: _group_text(g, cands))
    groups = sorted(groups, key=lambda g: -g["imp"])[: config.STORY_MAX]
    groups = _balance_regions(groups, cands, geo)
    _log(f"  stories: B 步选出 {len(groups)} 组")
    return groups


# ---------------------------------------------------------------- C
def _iso_list(geo: Geo) -> str:
    return "、".join(f"{c['zh']}={c['iso']}" for c in geo.countries.values())


def _count_bucket(n: int) -> str:
    """报道篇数桶：量级明显跃升时卡片指纹变化、缓存自然 miss 重写。"""
    if n <= 1:
        return "1"
    if n <= 3:
        return "2-3"
    if n <= 7:
        return "4-7"
    if n <= 15:
        return "8-15"
    return "16+"


def normalize_card(card: dict, geo: Geo, plan: str) -> dict | None:
    """把模型卡片收拾干净：iso3 必须真实，坐标不合规就换质心。"""
    if not isinstance(card, dict):
        return None
    title = norm_text(str(card.get("title") or ""))[:24]
    if not title:
        return None
    place = norm_text(str(card.get("place") or ""))
    country_text = norm_text(str(card.get("country") or ""))
    iso3 = str(card.get("iso3") or "").strip().upper()
    if not geo.has(iso3):
        iso3 = geo.iso_for_text(f"{country_text} {place} {title}") or ""

    lat, lng = card.get("lat"), card.get("lng")
    try:
        lat, lng = float(lat), float(lng)
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise ValueError
    except (TypeError, ValueError):
        lat = lng = None

    if not iso3 and lat is not None and lng is not None:
        iso3 = geo.country_at(lat, lng) or ""
    if not iso3:
        iso3 = geo.iso_for_text(plan) or ""
    if not iso3:
        _log(f"  stories: 卡片「{title}」找不到国家，跳过")
        return None

    known = geo.known_point(place)
    if known:
        lat, lng = known
    elif lat is None or lng is None:
        lat, lng = geo.centroid(iso3)
    lat, lng, changed = geo.fix_point(iso3, lat, lng)
    if changed:
        _log(f"  stories: 「{title}」坐标不在 {iso3} 范围内，改用该国质心 ({lat}, {lng})")

    country = geo.name_for(iso3)
    cat = str(card.get("cat") or "").strip().lower()
    if cat not in config.CATS:
        cat = "society"
    brief = norm_text(str(card.get("brief") or ""))
    why = norm_text(str(card.get("why") or ""))
    if not brief:
        brief = plan
    if not why or any(phrase in why for phrase in ("主要影响当地和周边地区", "暂时看不出和我们的直接关系", "暂无直接关系")):
        why = ""

    return {
        "title": title,
        "brief": brief,
        "why": why,
        "cat": cat,
        "imp": _imp(card.get("imp")),
        "place": place or country,
        "country": country,
        "iso3": iso3,
        "lat": round(lat, 2),
        "lng": round(lng, 2),
        "region": geo.region_for(iso3),
        "thread": None,
        "is_china": is_china(iso3, title, brief),
        "market_reaction": norm_text(str(card.get("market_reaction") or "")),
        "watch_next": norm_text(str(card.get("watch_next") or "")),
    }


SYS_C_DEEP = """

本批全部是[深度]事件：每张卡的 watch_next 必须写出具体的后续观察节点或催化（时间点、会议、投票、数据发布、谈判期限），禁止留空；
market_reaction 只在事件确实没有直接金融市场反应时才允许留空串""。"""

SYS_FILL = """你为「今日世界」的深度要闻补写缺失字段。给你事件卡片（标题、简介）、原始素材，以及当天市场数据和确定性行情事实。
只根据给的材料写，不编造事实；所有时间以北京时间为准，股指涨跌照抄确定性事实括号里的口径（盘中 / 收盘），不同交易日的涨跌不得写成同一天。
- watch_next：必填，禁止留空——接下来盯什么具体时间点、会议、投票、数据发布、谈判期限或博弈信号（1-2 句）
- market_reaction：结合确定性行情事实写出具体股/债/汇/大宗或板块反应；事件确实与金融市场无直接关联时写空串""，严禁硬扯
- why：原卡片 why 为空时补 1-2 句为什么重要，否则写空串""
禁止元语言（「材料未提供」「行情快照」「根据材料」等），只写简体中文。
输出 JSON：{"cards":[{"id":事件编号,"market_reaction":"","watch_next":"","why":""}]}"""

_FILL_FIELDS = ("market_reaction", "watch_next", "why")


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


def step_c(
    client: LLMClient,
    geo: Geo,
    cands: Sequence[dict],
    items: Sequence[dict],
    groups: Sequence[dict],
    layers: dict | None = None,
    deep_ids: set[int] | None = None,
) -> list[dict]:
    system = SYS_C.replace("__ISO_LIST__", _iso_list(geo))

    # 事件级卡片缓存：同一事件（模型+tier+头部源指纹+篇数桶）直接复用卡片，
    # 只把没命中的送给 LLM。client 没开磁盘缓存（如单测 mock）时整体不启用。
    use_card_cache = bool(getattr(client, "use_cache", False))
    card_dir = Path(config.CARD_CACHE_DIR)

    def is_deep(sid: int) -> bool:
        return deep_ids is None or sid in deep_ids

    def _card_key(sid: int) -> str:
        group = groups[sid]
        tier = "deep" if (deep_ids is None or sid in deep_ids) else "brief"
        source_ids = sorted({i for c in group["cands"] for i in cands[c]["ids"]})
        markers = sorted(str(items[i].get("url") or items[i].get("title") or "") for i in source_ids)
        raw = "\x00".join(
            [str(getattr(client, "model", "") or ""), tier, _count_bucket(len(source_ids))]
            + markers[:6]
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _card_ttl(sid: int) -> float:
        deep = deep_ids is None or sid in deep_ids
        return config.CARD_CACHE_DEEP_TTL_HOURS if deep else config.CARD_CACHE_TTL_HOURS

    def _read_card(sid: int) -> dict | None:
        if not use_card_cache:
            return None
        try:
            path = card_dir / f"{_card_key(sid)}.json"
            if not path.exists() or time.time() - path.stat().st_mtime > _card_ttl(sid) * 3600:
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
            card = data.get("card") if isinstance(data, dict) else None
            if not isinstance(card, dict) or (is_deep(sid) and deep_fields_empty(card)):
                return None   # 残次深度卡视为 miss，重新生成
            return dict(card)
        except (OSError, ValueError):
            return None

    def _write_card(sid: int, card: dict) -> None:
        if not use_card_cache or (is_deep(sid) and deep_fields_empty(card)):
            return   # 空壳深度卡绝不落盘，免得污染 6 小时缓存
        try:
            card_dir.mkdir(parents=True, exist_ok=True)
            path = card_dir / f"{_card_key(sid)}.json"
            tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
            tmp.write_text(
                json.dumps({"card": card, "ts": time.time()}, ensure_ascii=False), encoding="utf-8"
            )
            tmp.replace(path)
        except OSError:
            pass  # 缓存写失败不影响主流程

    def render(chunk: list[int]) -> str:
        parts = []
        for sid in chunk:
            group = groups[sid]
            plan = _group_text(group, cands)
            is_deep = deep_ids is None or sid in deep_ids
            cap = 700 if is_deep else 220
            source_ids = sorted({i for c in group["cands"] for i in cands[c]["ids"]})
            lines = [
                f"  - {_item_time_label(items[i])} [{items[i].get('source', '')}] {items[i]['title']} :: {(items[i].get('summary') or '')[:cap]}"
                for i in source_ids[:8]
            ]
            label = "[深度]" if is_deep else "[快讯]"
            parts.append(f"事件 {sid} {label}（参考概括：{plan}）\n" + "\n".join(lines))
        return "\n\n".join(parts)

    def _render_c_payload(chunk: list[int]) -> str:
        """首次、拆半、单条重试统一走这里：素材 + 数据摘要 + 确定性事实，一样都不少。"""
        return render(chunk) + _market_context(layers)

    def run(chunk: list[int], tag: str, deep: bool) -> dict[int, dict]:
        sys_prompt = system + (SYS_C_DEEP if deep else "")
        try:
            doc = client.chat_json(sys_prompt, _render_c_payload(chunk), tag)
            cards = {c["id"]: c for c in doc.get("cards", []) if isinstance(c, dict) and isinstance(c.get("id"), (int, float))}
            missing = [sid for sid in chunk if sid not in cards]
            if missing:
                _log(f"  stories: {tag} 缺少事件 {missing}，拆半重跑")
                if len(missing) == 1:
                    try:
                        retry = client.chat_json(sys_prompt, _render_c_payload(missing), tag + "-retry")
                        cards.update({c["id"]: c for c in retry.get("cards", []) if isinstance(c, dict) and c.get("id") == missing[0]})
                    except LLMError:
                        pass
                else:
                    # A response with zero or several omitted ids is commonly
                    # caused by an oversized prompt. Re-run the missing ids
                    # as their own smaller batch, including when all ids were
                    # omitted in the first response.
                    mid = max(1, len(missing) // 2)
                    cards.update(run(missing[:mid], tag + "-missing-a", deep))
                    cards.update(run(missing[mid:], tag + "-missing-b", deep))
            return cards
        except LLMError as exc:
            if len(chunk) <= 1:
                _log(f"  stories: {tag} 放弃事件 {chunk}（{exc}）")
                return {}
            mid = len(chunk) // 2
            return {**run(chunk[:mid], tag + "a", deep), **run(chunk[mid:], tag + "b", deep)}

    raw_cards: dict[int, dict] = {}
    todo: list[int] = []
    for sid in range(len(groups)):
        hit = _read_card(sid)
        if hit is None:
            todo.append(sid)
        else:
            hit["id"] = sid  # 指纹是内容级的，sid 可能换过，绑回当前编号
            raw_cards[sid] = hit
    cache_hits = len(raw_cards)

    # 深度与快讯分批：深度批更小、提示词更严，不再靠行内 [深度]/[快讯] 混在一批里区分
    deep_todo = [sid for sid in todo if is_deep(sid)]
    brief_todo = [sid for sid in todo if not is_deep(sid)]
    deep_size = max(1, config.BATCH_C_DEEP)
    jobs = [(deep_todo[i : i + deep_size], f"C-deep-{i // deep_size}", True) for i in range(0, len(deep_todo), deep_size)]
    jobs += [(brief_todo[i : i + config.BATCH_C], f"C-{i // config.BATCH_C}", False)
             for i in range(0, len(brief_todo), config.BATCH_C)]
    with cf.ThreadPoolExecutor(max_workers=client.concurrency) as pool:
        futures = [pool.submit(run, chunk, tag, deep) for chunk, tag, deep in jobs]
        for future in futures:
            raw_cards.update(future.result())

    # 深度卡返回空壳（market_reaction 与 watch_next 都空）→ 单条定向补写一次
    hollow = [sid for sid in deep_todo if sid in raw_cards and deep_fields_empty(raw_cards[sid])]
    if hollow:
        def fill_block(sid: int) -> str:
            card = raw_cards[sid]
            return (render([sid]) + f"\n当前卡片：标题「{norm_text(str(card.get('title') or ''))}」；"
                    f"简介：{norm_text(str(card.get('brief') or ''))}；why：{norm_text(str(card.get('why') or ''))}")

        for sid, fields in fill_deep_fields(client, [(sid, fill_block(sid)) for sid in hollow], layers).items():
            _apply_fill(raw_cards[sid], fields)

    for sid in todo:
        if sid in raw_cards:
            _write_card(sid, raw_cards[sid])

    stories = []
    for sid, group in enumerate(groups):
        card = raw_cards.get(sid)
        if not card:
            _log(f"  stories: 事件 {sid} 没有卡片，跳过")
            continue
        card.setdefault("imp", group["imp"])
        story = normalize_card(card, geo, _group_text(group, cands))
        if not story:
            continue
        source_ids = sorted({i for c in group["cands"] for i in cands[c]["ids"]})
        story["n"] = len(source_ids)
        story["sources"] = _sources(source_ids, items)
        story["published_at"] = _published_at(source_ids, items)
        story["sources_unique"] = len({_media_key(items[i].get("source")) for i in source_ids})
        best = max(
            (cands[c] for c in group["cands"]),
            key=lambda c: float((c.get("scores") or {}).get("importance", (c.get("imp") or 0) * 10)),
        )
        if isinstance(best.get("scores"), dict):
            story["scores"] = dict(best["scores"])
        else:
            story["scores"] = {
                "importance": float((best.get("imp") or 5) * 10),
                "impact": 3.0, "materiality": 3.0, "durability": 3.0, "market": 3.0,
            }
        age = [
            float(cands[c]["cluster"]["min_hours_ago"])
            for c in group["cands"]
            if isinstance(cands[c].get("cluster"), dict) and _is_num(cands[c]["cluster"].get("min_hours_ago"))
        ]
        if age:
            story["_min_hours_ago"] = min(age)
        if any(cands[c].get("superseded") for c in group["cands"]):
            story["_superseded"] = True   # 被后续反转走势取代的旧簇：不进 top、不进大标题
        raw_imp = float(story["scores"].get("importance", 0))
        all_opinion = bool(source_ids) and all(items[i].get("is_opinion") for i in source_ids)
        story["_uncapped_importance"] = raw_imp
        story["_all_opinion"] = all_opinion
        if story["sources_unique"] <= 1:
            cap = 45.0 if all_opinion else 56.0
            story["scores"]["importance"] = min(raw_imp, cap)
        story["imp"] = imp_from_importance(story["scores"]["importance"])
        story["tier"] = "deep" if deep_ids is None or sid in deep_ids else "brief"
        if story["tier"] == "brief":
            story["market_reaction"] = ""
            story["watch_next"] = ""
        stories.append(story)
    _log(f"  stories: C 步卡片 {len(stories)} 件（缓存命中 {cache_hits}，新生成 {len(todo)}）")
    return stories


def _published_at(source_ids: Iterable[int], items: Sequence[dict]) -> str | None:
    """归并素材里最新一篇的真实发布时间（UTC ISO `YYYY-MM-DDTHH:MM:SSZ`），没有则 None。"""
    stamps = [
        _parse_iso(items[i].get("time"))
        for i in source_ids
        if items[i].get("time")
    ]
    stamps = [dt for dt in stamps if dt is not None]
    if not stamps:
        return None
    return max(stamps).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _cap_source_list(sources: Iterable[dict], limit: int = 8) -> list[dict]:
    """来源列表去重截断：每家独立媒体先取 1 条（中文源排前），不足 limit 再补同媒体第 2 条。"""
    per_media: dict[str, list[dict]] = {}
    seen: set[str] = set()
    for source in sorted(sources, key=lambda s: not bool(s.get("zh"))):
        key = source.get("url") or source.get("title")
        if not key or key in seen:
            continue
        seen.add(key)
        per_media.setdefault(_media_key(source.get("name")), []).append(source)
    out = [entries[0] for entries in per_media.values()]
    if len(out) < limit:
        out.extend(entries[1] for entries in per_media.values() if len(entries) > 1)
    out.sort(key=lambda s: not s["zh"])  # 中文源排前面
    return out[:limit]


def _sources(source_ids: Iterable[int], items: Sequence[dict], limit: int = 8) -> list[dict]:
    entries = []
    for index in sorted(source_ids, key=lambda i: not bool(items[i].get("zh"))):
        item = items[index]
        name = re.sub(
            r"\s*[（(](?:中文|英文|EN|CN)[）)]\s*$", "", str(item.get("source", "")), flags=re.I
        ).strip()
        entries.append(
            {
                "name": name,
                # 契约：sources[].title 保留原文标题（world-feed 提供 title_en）
                "title": str(item.get("title_en") or item["title"]),
                "url": item.get("url", ""),
                "zh": bool(item.get("zh")),
            }
        )
    return _cap_source_list(entries, limit)


# ---------------------------------------------------------------- 合并
def merge_story(a: dict, b: dict) -> dict:
    """两件重复的事件合成一件（保留未封顶重要性高者的标题、简介与四维评分；合并后若变为多源则自动解除单源封顶）。"""
    ka = (_uncapped_importance_of(a), _importance_of(a))
    kb = (_uncapped_importance_of(b), _importance_of(b))
    keep, drop = (a, b) if ka >= kb else (b, a)
    merged = dict(keep)
    if isinstance(keep.get("scores"), dict):
        merged["scores"] = dict(keep["scores"])
    merged["n"] = int(a.get("n", 0)) + int(b.get("n", 0))
    if not norm_text(str(merged.get("brief") or "")) and norm_text(str(drop.get("brief") or "")):
        merged["brief"] = drop["brief"]
    pool = _cap_source_list(list(a.get("sources", [])) + list(b.get("sources", [])), limit=10**6)
    merged["sources"] = pool[:8]
    merged["sources_unique"] = len({_media_key(s.get("name")) for s in pool})
    raw_imp = _uncapped_importance_of(keep)
    all_opinion = bool(a.get("_all_opinion")) and bool(b.get("_all_opinion"))
    merged["_uncapped_importance"] = raw_imp
    merged["_all_opinion"] = all_opinion
    if isinstance(merged.get("scores"), dict):
        if merged["sources_unique"] <= 1:
            cap = 45.0 if all_opinion else 56.0
            merged["scores"]["importance"] = round(min(raw_imp, cap), 1)
        else:
            merged["scores"]["importance"] = round(raw_imp, 1)
        merged["imp"] = imp_from_importance(merged["scores"]["importance"])
    else:
        merged["imp"] = max(a.get("imp", 0), b.get("imp", 0))
    ages = [x for x in (a.get("_min_hours_ago"), b.get("_min_hours_ago")) if _is_num(x)]
    if ages:
        merged["_min_hours_ago"] = min(ages)
    stamps = [x for x in (a.get("published_at"), b.get("published_at")) if x]
    merged["published_at"] = max(stamps) if stamps else None
    merged["is_china"] = bool(a.get("is_china") or b.get("is_china"))
    # 深度字段保真：任一方是 deep 或有非空 market_reaction / watch_next / why，不被另一方的空串冲掉
    for key in ("market_reaction", "watch_next", "why"):
        if not norm_text(str(merged.get(key) or "")):
            merged[key] = norm_text(str(drop.get(key) or "")) or merged.get(key) or ""
    if "deep" in (a.get("tier"), b.get("tier")):
        merged["tier"] = "deep"
    # 两边都被反转才算被反转；任一方是最新走势就保留
    if not (a.get("_superseded") and b.get("_superseded")):
        merged.pop("_superseded", None)
    return merged


def _dedupe_rep(story: dict) -> str:
    return f"{story.get('title', '')} :: {str(story.get('brief') or '')[:160]}"


def _core_grams(text: str) -> set[str]:
    """核心实体近似：中文二元组 + 拉丁词（小写）。"""
    text = str(text or "").lower()
    latin = {w for w in re.findall(r"[a-z][a-z0-9]+", text) if len(w) >= 3}
    chars = "".join(CJK.findall(text))
    return latin | {chars[i : i + 2] for i in range(max(0, len(chars) - 1))}


def slot_overlap(a: dict, b: dict) -> float:
    """同槽事件的核心实体重叠：标题二元组的重叠系数（|A∩B|/min）与 标题+简介 二元组 Jaccard 取大。"""
    ta, tb = _core_grams(a.get("title")), _core_grams(b.get("title"))
    title_cover = len(ta & tb) / min(len(ta), len(tb)) if ta and tb else 0.0
    fa = _core_grams(f"{a.get('title', '')} {str(a.get('brief') or '')[:160]}")
    fb = _core_grams(f"{b.get('title', '')} {str(b.get('brief') or '')[:160]}")
    full = len(fa & fb) / len(fa | fb) if fa and fb else 0.0
    return max(title_cover, full * 2)


_SLOT_HIGH_OVERLAP = 0.5      # 同槽高重合：Jev 合并阈值放宽到 0.62
_SLOT_FALLBACK_OVERLAP = 0.6  # 无 Jev 时同槽确定性兜底合并（要求标题与正文都高度重合）


def _same_slot(a: dict, b: dict) -> bool:
    return bool(a.get("iso3")) and a.get("iso3") == b.get("iso3") and a.get("cat") == b.get("cat")


def dedupe_stories(
    stories: list[dict], threshold: float = 0.6, jev: JevClient | None = None
) -> list[dict]:
    """标题字面重合高的先合并；Jev 可用时再对相似候选对做语义仲裁（>=0.72 合并，同槽高重合 >=0.62）；
    Jev 不可用时对同槽（同 iso3 + 同 cat）且核心实体高度重合的事件确定性兜底合并。"""
    out: list[dict] = []
    for story in sorted(stories, key=lambda s: (-_uncapped_importance_of(s), -_importance_of(s))):
        for position, kept in enumerate(out):
            if jaccard(story.get("title"), kept.get("title")) > threshold:
                out[position] = merge_story(kept, story)
                _log(f"  stories: 合并重复事件「{out[position].get('title')}」←「{story.get('title')}」")
                break
        else:
            out.append(story)
    if len(out) < 2:
        return out
    use_jev = jev is not None and jev.available()

    pairs: list[tuple[bool, float, int, int, float]] = []
    for i in range(len(out)):
        for j in range(i + 1, len(out)):
            a, b = out[i], out[j]
            jac = jaccard(a.get("title"), b.get("title"))
            same_slot = _same_slot(a, b)
            if jac >= 0.22 or same_slot:
                overlap = slot_overlap(a, b) if same_slot else 0.0
                pairs.append((same_slot, jac + (0.3 if same_slot else 0.0) + overlap, i, j, overlap))
    pairs.sort(key=lambda row: (not row[0], -row[1]))   # 同槽优先进仲裁队列
    pairs = pairs[: config.JEV_DEDUP_CAP]
    probs: dict = {}
    if use_jev:
        probs = jev.adjudicate_merges([(i, j, _dedupe_rep(out[i]), _dedupe_rep(out[j])) for _, _, i, j, _ in pairs])
    alive = [True] * len(out)
    for same_slot, _, i, j, overlap in pairs:
        if not (alive[i] and alive[j]):
            continue
        if use_jev:
            need = 0.62 if same_slot and overlap >= _SLOT_HIGH_OVERLAP else 0.72
            prob = probs.get((i, j), 0.0)
            if prob < need:
                continue
            why = f"{prob:.2f}"
        else:
            if not (same_slot and overlap >= _SLOT_FALLBACK_OVERLAP):
                continue
            why = f"同槽兜底 重合{overlap:.2f}"
        ki = (_uncapped_importance_of(out[i]), _importance_of(out[i]))
        kj = (_uncapped_importance_of(out[j]), _importance_of(out[j]))
        keep_i, drop_i = (i, j) if ki >= kj else (j, i)
        _log(f"  stories: 语义合并「{out[keep_i].get('title')}」←「{out[drop_i].get('title')}」（{why}）")
        out[keep_i] = merge_story(out[keep_i], out[drop_i])
        alive[drop_i] = False
    return [story for story, ok in zip(out, alive) if ok]


# ---------------------------------------------------------------- D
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
    fact_lines = fact_view(layers).get("lines") or []
    if fact_lines:
        out["derived_facts"] = fact_lines
    quakes_ = layers.get("quakes") or []
    if quakes_:
        out["quakes"] = [
            f"M{q['mag']} {q.get('place_zh') or q['place']}" for q in quakes_[:5]
        ]
    return out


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


def _is_multi_source(story: dict) -> bool:
    """多独立媒体报道才算多源：提供 sources_unique（正整数）时严格要求 >=2，
    同一家媒体连发多条不算；仅旧数据缺该字段时退回归并篇数 n>=2。"""
    sources_unique = story.get("sources_unique")
    if _is_num(sources_unique) and sources_unique > 0:
        return sources_unique >= 2
    return (story.get("n") or 0) >= 2


def pick_top(stories: Sequence[dict], n: int = 5) -> list[int]:
    """今日大事：严格按 scores.importance（无则退回 imp）从高到低取 n 件。

    硬约束：① 优先多源（sources_unique>=2，缺该字段时退回 n>=2，单源仅在全版不足时补位）；
    ② 同一 thread 最多占 1 席（pinned=True 优先）。落盘顺序按 importance 单调不增。
    """
    pool = sorted(stories, key=lambda s: (-_importance_of(s), -_heat_of(s), s.get("id", 0)))
    chosen: list[dict] = []
    chosen_ids: set[int] = set()
    used_threads: set[str] = set()

    def take(cand: dict) -> bool:
        thread = cand.get("thread")
        if thread and thread in used_threads:
            return False
        chosen.append(cand)
        chosen_ids.add(id(cand))
        if thread:
            used_threads.add(thread)
        return True

    for story in pool:  # pinned 优先，仍占主线席位
        if len(chosen) >= n:
            break
        if story.get("pinned"):
            take(story)
    for story in pool:
        if len(chosen) >= n:
            break
        if id(story) in chosen_ids or not _is_multi_source(story) or story.get("_superseded"):
            continue
        take(story)
    for story in pool:  # 全版多源不足时单源补位（被反转的旧走势不补位）
        if len(chosen) >= n:
            break
        if id(story) not in chosen_ids and not story.get("_superseded"):
            take(story)
    return [s["id"] for s in sorted(chosen, key=lambda s: -_importance_of(s))]


def pick_hot(stories: Sequence[dict], n: int = 5) -> list[int]:
    """热议榜：按 scores.heat 降序取 n 件，多源优先、同 thread 最多 2 席。"""
    pool = sorted(stories, key=lambda s: (-_heat_of(s), -_importance_of(s), s.get("id", 0)))
    chosen: list[dict] = []
    chosen_ids: set[int] = set()
    threads: dict[str, int] = {}

    def take(cand: dict) -> bool:
        thread = cand.get("thread")
        if thread and threads.get(thread, 0) >= 2:
            return False
        chosen.append(cand)
        chosen_ids.add(id(cand))
        if thread:
            threads[thread] = threads.get(thread, 0) + 1
        return True

    for story in pool:
        if len(chosen) >= n:
            break
        if _is_multi_source(story):
            take(story)
    for story in pool:
        if len(chosen) >= n:
            break
        if id(story) not in chosen_ids:
            take(story)
    return [s["id"] for s in sorted(chosen, key=lambda s: -_heat_of(s))]


def _reindex_stories(
    stories: list[dict], links: list[dict], threads: list[dict], prev_map: dict[int, int]
) -> tuple[list[dict], list[dict], dict[int, int]]:
    """最终版面：按 scores.importance 降序重排并重发 id，同步映射 links/threads/prev_map。"""
    stories.sort(key=lambda s: (-_importance_of(s), -_heat_of(s)))
    old_to_new = {s["id"]: i for i, s in enumerate(stories)}
    for new_id, story in enumerate(stories):
        story["id"] = new_id
    new_links = [
        {**link, "a": old_to_new[link["a"]], "b": old_to_new[link["b"]]}
        for link in links
        if link.get("a") in old_to_new and link.get("b") in old_to_new
    ]
    for thread in threads:
        thread["story_ids"] = sorted(
            old_to_new[i] for i in thread.get("story_ids", []) if i in old_to_new
        )
    new_prev = {old_to_new[k]: v for k, v in prev_map.items() if k in old_to_new}
    return new_links, threads, new_prev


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


def _by_rank(stories: Sequence[dict]) -> list[dict]:
    return sorted(stories, key=lambda s: (-_importance_of(s), -_heat_of(s), s.get("id", 0)))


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


# ---------------------------------------------------------------- quakes
def translate_quake_places(client: LLMClient, quakes: Sequence[dict]) -> list[dict]:
    """USGS 的英文地名翻成中文，一次小调用。"""
    if not quakes:
        return list(quakes)
    places = sorted({q.get("place") or "" for q in quakes if q.get("place")})
    try:
        doc = client.chat_json(
            "把地震的英文地名翻成自然的中文说法（如「南桑威奇群岛附近」「巴布亚新几内亚芬什港西南 30 公里」）。"
            "只输出 JSON：{\"places\":{\"英文原名\":\"中文\"}}",
            json.dumps(places, ensure_ascii=False),
            "quake-zh",
        )
        mapping = doc.get("places") or {}
    except LLMError as exc:
        _log(f"  layers: 地震地名翻译失败（{exc}）")
        mapping = {}
    out = []
    for quake in quakes:
        item = dict(quake)
        item["place_zh"] = mapping.get(item.get("place")) or None
        out.append(item)
    return out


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


def _enrich_deep_items(items: Sequence[dict], cands: Sequence[dict], groups: Sequence[dict], deep_ids: set[int]) -> None:
    """为深度事件补抓短正文，失败时保留 RSS 摘要。"""
    from .news import fetch_article_snippet

    jobs: list[tuple[dict, str]] = []
    seen: set[str] = set()
    for sid in deep_ids:
        if sid >= len(groups):
            continue
        source_ids = sorted({i for c in groups[sid]["cands"] for i in cands[c]["ids"]})
        for index in source_ids[:4]:
            item = items[index]
            url = str(item.get("url") or "").strip()
            if url and url not in seen and len(str(item.get("summary") or "")) < 240:
                seen.add(url)
                jobs.append((item, url))
    if not jobs:
        return
    with cf.ThreadPoolExecutor(max_workers=min(8, len(jobs))) as pool:
        futures = {pool.submit(fetch_article_snippet, url, 1200, 8.0): item for item, url in jobs}
        for future, item in ((future, item) for future, item in futures.items()):
            try:
                text = future.result()
            except Exception:
                text = ""
            if text and len(text) > len(str(item.get("summary") or "")):
                item["summary"] = text


# ---------------------------------------------------------------- 总流程
def build(
    client: LLMClient,
    geo: Geo,
    items: Sequence[dict],
    layers: dict,
    prev: dict | None,
    edition: str,
    generated: str,
) -> dict:
    """跑 A-D，返回 {stories, links, threads, headline, top, data_notes, stats}。"""
    timings: dict[str, float] = {}

    started = time.time()
    clustered = local_cluster.cluster_items(items)
    clusters = clustered["clusters"]
    # 方向相反且跨转折点的簇对不进入 Jev 合并（「反弹前暴跌」≠「反弹后大涨」）
    gray_pairs = [p for p in clustered["gray_pairs"] if not p.get("direction_conflict")]
    jev = JevClient()
    if jev.available() and gray_pairs:
        merge_jobs = [
            (
                pair["a"],
                pair["b"],
                _text_for_item(items[clusters[pair["a"]]["rep_idx"]]),
                _text_for_item(items[clusters[pair["b"]]["rep_idx"]]),
            )
            for pair in gray_pairs[: config.JEV_MERGE_CAP]
        ]
        merge_probs = jev.adjudicate_merges(merge_jobs)
        for pair in gray_pairs[: config.JEV_MERGE_CAP]:
            a_idx, b_idx = pair["a"], pair["b"]
            if clusters[a_idx].get("_merged") or clusters[b_idx].get("_merged"):
                continue
            if merge_probs.get((a_idx, b_idx), 0.0) >= 0.65:
                a, b = clusters[a_idx], clusters[b_idx]
                a["ids"] = sorted(set(a["ids"]) | set(b["ids"]))
                a["n"] = len(a["ids"])
                a["sources_n"] = len({items[i].get("source") for i in a["ids"] if items[i].get("source")})
                a["has_zh"] = a.get("has_zh") or b.get("has_zh")
                a["is_china_hint"] = a.get("is_china_hint") or b.get("is_china_hint")
                b["_merged"] = True
    clusters = [c for c in clusters if not c.get("_merged")]
    # 预排序：多源覆盖 + 中文信源 + 涉华 + 权威一手信源 + 新鲜度，再把前 260 簇交给 Jev 打分
    def _pre_rank(cluster: dict) -> tuple:
        authority = min(2.0, 0.7 * sum(1 for i in cluster.get("ids", []) if _is_authority(items[i])))
        fresh = max(0.0, 1.0 - float(cluster.get("min_hours_ago", 24)) / 24.0)
        return (
            -(cluster.get("sources_n", 1) * 3
              + (1.5 if cluster.get("has_zh") else 0)
              + (1.0 if cluster.get("is_china_hint") else 0)
              + authority
              + fresh * 2.0),
            float(cluster.get("min_hours_ago", 24)),
            -cluster.get("n", 1),
        )

    clusters.sort(key=_pre_rank)
    score_pool = clusters[: config.JEV_SCORE_POOL]
    scores = jev.score_clusters(score_pool, items)
    cands = []
    for index, cluster in enumerate(score_pool):
        score = scores[index] if index < len(scores) else {}
        is_real = float(score.get("is_real_news", 0.5))
        china_rel = float(score.get("china_relevance", 0.2))
        dims = {
            "impact": float(score.get("impact", 3.0)),
            "materiality": float(score.get("materiality", 3.0)),
            "durability": float(score.get("durability", 3.0)),
            "market_impact": float(score.get("market_impact", score.get("market", 3.0))),
        }
        # 剔除单源低质量非新闻（软文/八卦/琐碎地方新闻）
        if is_real < 0.35 and cluster.get("sources_n", 1) <= 1 and len(score_pool) > config.STORY_MAX:
            continue
        importance = jev_mod.weighted_importance(dims, china_relevance=china_rel)
        superseded = bool(cluster.get("superseded"))
        if superseded:   # 同主题方向相反、已被更新走势反转的旧簇：大幅降权，禁止进 top
            importance = round(importance * _SUPERSEDED_FACTOR, 1)
        fresh_bonus = max(0.0, 1.0 - float(cluster.get("min_hours_ago", 24)) / 24.0)
        rank_score = (
            importance
            + min(cluster.get("sources_n", 1), 8) * 2.5
            + is_real * 6.0
            + china_rel * 3.0
            + fresh_bonus * 4.0
            - (10.0 if cluster.get("sources_n", 1) <= 1 else 0.0)
            - (_SUPERSEDED_RANK_PENALTY if superseded else 0.0)
        )
        cands.append({
            "e": items[cluster["rep_idx"]].get("title", ""),
            "ids": cluster["ids"],
            "imp": imp_from_importance(importance),
            "rank_score": round(rank_score, 2),
            "where": items[cluster["rep_idx"]].get("region", "global"),
            "region": cluster.get("region_hint", "global"),
            "sources_unique": int(cluster.get("sources_n", 1)),
            "scores": {
                "importance": importance,
                "impact": dims["impact"],
                "materiality": dims["materiality"],
                "durability": dims["durability"],
                "market": dims["market_impact"],
            },
            "cluster": cluster,
            "superseded": superseded,
        })
    timings["cluster"] = time.time() - started
    _log(
        f"  stories: 本地聚类 {len(clustered['clusters'])} 组→合并后 {len(clusters)} 组→入围 {len(cands)} 组，"
        f"Jev 调用 {jev.calls} 次（缓存 {jev.cache_hits}）（{_seconds(started)}）"
    )
    if not cands:
        raise RuntimeError("本地聚类没有产出任何候选事件")

    # Top 10 候选做 Jev 成对校准，校准偏移直接加到 importance（clamp 到 [0,100]）
    cands.sort(key=lambda c: -c["scores"]["importance"])
    offsets = jev.calibrate_top_pairs(
        [{"text": _text_for_item(items[c["cluster"]["rep_idx"]])} for c in cands[:10]]
    )
    for cand, offset in zip(cands, offsets):
        if offset:
            cand["scores"]["importance"] = round(
                max(0.0, min(100.0, cand["scores"]["importance"] + offset)), 1
            )
            cand["rank_score"] = round(cand["rank_score"] + offset, 2)
            cand["imp"] = imp_from_importance(cand["scores"]["importance"])
    if any(offsets):
        _log(f"  stories: 成对校准偏移 {offsets[:10]}")

    # 精选 24-36 条：先按综合分排，同时保证各主要大洲至少留 2 件有质量的候选
    cands.sort(key=lambda row: (-row["rank_score"], -len(row["ids"])))
    selected_idx: list[int] = list(range(min(config.STORY_MAX, len(cands))))
    selected_set = set(selected_idx)
    for region in ("asia", "europe", "mideast", "africa", "americas", "oceania"):
        have = sum(1 for i in selected_idx if cands[i].get("region") == region)
        if have >= 2:
            continue
        pool_r = [i for i in range(len(cands)) if i not in selected_set and cands[i].get("region") == region and cands[i]["imp"] >= 6]
        for idx_r in pool_r[: 2 - have]:
            if len(selected_idx) >= config.STORY_MAX:
                # 换掉当前选中里数量最多地区的末尾项
                reg_counts: dict[str, int] = {}
                for i in selected_idx:
                    r = cands[i].get("region") or "global"
                    reg_counts[r] = reg_counts.get(r, 0) + 1
                drop_pos = next(
                    (pos for pos in range(len(selected_idx) - 1, -1, -1)
                     if reg_counts.get(cands[selected_idx[pos]].get("region") or "global", 0) > 3),
                    None,
                )
                if drop_pos is not None:
                    selected_set.discard(selected_idx.pop(drop_pos))
            if len(selected_idx) < config.STORY_MAX:
                selected_idx.append(idx_r)
                selected_set.add(idx_r)

    selected_idx.sort(key=lambda i: (-cands[i]["rank_score"], -len(cands[i]["ids"])))
    cands = [cands[i] for i in selected_idx]
    groups = [{"cands": [i], "imp": cands[i]["imp"]} for i in range(len(cands))]

    started = time.time()
    # deep 深度要闻：多源优先的 importance 前 DEEP_STORIES 名，保证 top 事件一定是 deep
    deep_order = sorted(range(len(groups)), key=lambda i: -cands[i]["scores"]["importance"])
    multi_deep = [
        i for i in deep_order
        if cands[i].get("sources_unique", 0) >= 2 or len(cands[i].get("ids", [])) >= 2
    ]
    ranked_deep = (multi_deep + [i for i in deep_order if i not in set(multi_deep)])[: config.DEEP_STORIES]
    _enrich_deep_items(items, cands, groups, set(ranked_deep))
    stories = step_c(client, geo, cands, items, groups, layers=layers, deep_ids=set(ranked_deep))
    timings["C"] = time.time() - started

    stories = dedupe_stories(stories, jev=jev)
    for story in stories:
        story["first_seen"] = generated
    # D 步之前先按真实发布年龄衰减并重排，排名与 headline 候选才反映新鲜度（衰减幂等，D 后不会重复打折）
    apply_staleness_decay(stories, generated)
    stories = sorted(stories, key=lambda s: (-_importance_of(s), -_heat_of(s)))
    for index, story in enumerate(stories):
        story["id"] = index
    _log(f"  stories: 去重后 {len(stories)} 件")
    if len(stories) < config.STORY_MIN:
        _log(f"  stories: 警告：只有 {len(stories)} 件，少于 {config.STORY_MIN}")

    ashare_clues = [
        f"[{it.get('source', '')}] {it.get('title', '')}"
        for it in items
        if it.get("topic") == "ashare" or (it.get("zh") and any(w in str(it.get("title") or "") for w in ("A股", "央行", "证监会", "沪深", "科创", "政策", "降息", "降准", "财政", "发改委", "两市")))
    ][:20]

    started = time.time()
    meta = step_d(client, stories, layers, prev, edition=edition, ashare_clues=ashare_clues, generated=generated)
    timings["D"] = time.time() - started

    # 将总编提炼的 A 股政策要点写回 layers["ashare"]["policy_highlights"]
    raw_policies = meta.get("ashare_policies")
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

    ids = {s["id"] for s in stories}
    links = filter_links(meta.get("links", []), ids)
    threads = normalize_threads(meta.get("threads", []), ids, (prev or {}).get("threads", []))
    for story in stories:
        story["thread"] = next(
            (t["id"] for t in threads if story["id"] in t["story_ids"]), None
        )

    # data_notes 100% 确定性生成（不经 LLM），口径与前端表格一致
    data_notes = build_data_notes(layers, config.edition_kind(edition), now=_parse_iso(generated))

    prev_map = {
        int(row["id"]): int(row["prev"])
        for row in meta.get("prev", [])
        if isinstance(row, dict)
        and isinstance(row.get("id"), (int, float))
        and isinstance(row.get("prev"), (int, float))
        and int(row["id"]) in ids
    }
    apply_first_seen(stories, prev, prev_map, generated)
    apply_story_status(stories, prev, prev_map)
    # 隔日 ongoing 旧闻温和衰减 importance + 计算 heat + 重导 imp，然后统一重排重发 id
    apply_staleness_decay(stories, generated)
    links, threads, prev_map = _reindex_stories(stories, links, threads, prev_map)

    # 最终 deep 席位：多源优先的 importance 前 DEEP_STORIES 名
    final_order = sorted(stories, key=lambda s: -_importance_of(s))
    multi = [s for s in final_order if _is_multi_source(s)]
    deep_final = {s["id"] for s in (multi + [s for s in final_order if not _is_multi_source(s)])[: config.DEEP_STORIES]}
    for story in stories:
        tier = "deep" if story["id"] in deep_final else "brief"
        if tier == "brief" and story.get("tier") == "deep":
            story["market_reaction"] = ""
            story["watch_next"] = ""
        story["tier"] = tier

    top = pick_top(stories)
    hot = pick_hot(stories)
    for story in stories:  # 兜底：进 top 的事件一定是 deep
        if story["id"] in top and story["tier"] != "deep":
            story["tier"] = "deep"
    # 重排后新晋 deep / top、但卡片是按 brief 写的（两个深度字段都空）→ 定向补写，不留空壳等闸门降级
    hollow = [s for s in stories if s.get("tier") == "deep" and deep_fields_empty(s)]
    if hollow:
        filled = fill_deep_fields(client, [(s["id"], _story_block(s)) for s in hollow], layers, tag="D-fill")
        for story in hollow:
            _apply_fill(story, filled.get(story["id"], {}))
    apply_severity(stories)  # 语义化紧急程度，与 imp 解耦，urgent 每版封顶 3 件
    headline = ensure_headline(client, str(meta.get("headline") or ""), stories)
    _log(
        f"  stories: D 步关联 {len(links)} 条、主线 {len(threads)} 条、"
        f"对上上一版 {len(prev_map)} 件（{_seconds(started)}）"
    )

    for story in stories:
        for key in ("_min_hours_ago", "_superseded", "_decay_applied", "_uncapped_importance", "_all_opinion"):
            story.pop(key, None)

    return {
        "stories": stories,
        "links": links,
        "threads": threads,
        "headline": headline,
        "top": top,
        "hot": hot,
        "data_notes": data_notes,
        "prev_map": prev_map,
        "candidates": len(cands),
        "timings": timings,
        "clusters": len(clustered["clusters"]),
        "jev_calls": jev.calls,
        "deep_stories": sum(1 for story in stories if story.get("tier") == "deep"),
    }


def _story_block(story: dict) -> str:
    """已成型 story 的深度补写素材：标题、简介、地点、发布时间与原文标题。"""
    lines = [f"  - [{src.get('name', '')}] {src.get('title', '')}" for src in (story.get("sources") or [])[:6]
             if isinstance(src, dict)]
    return (f"事件 {story['id']} [深度]（{_bj_stamp(story.get('published_at'))}）\n"
            f"当前卡片：标题「{story.get('title', '')}」；简介：{story.get('brief', '')}；why：{story.get('why', '')}；"
            f"地点：{story.get('place', '')}\n原始报道标题：\n" + "\n".join(lines))


def _text_for_item(item: dict) -> str:
    return f"{item.get('title', '')} {str(item.get('summary') or '')[:160]}"
