"""语义事实闸门的确定性检查规则表。

每条规则是纯函数 ``(句子, 事实视图) -> [(check_id, detail)]``，不读写外部状态、
不调用 LLM。输出顺序由 ``RULES`` 的顺序决定，与拆分前的单体检查完全一致。

``scope="same_day"`` 的规则只对「当日盘面」类断言成立：标题所属事件本身是旧闻时，
调用方（gate）会把 ``SAME_DAY_CHECKS`` 作为 ``skip`` 传进来。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .normalizers import (
    _DATE_MARK,
    _clause_of,
    _index_moves,
    _is_num,
    _pct_close,
)

# ---------------------------------------------------------------- 闸门常量
GATE_META_RE = re.compile(r"材料未提供|行情快照|暂无可用|不在当日[^。；，]{0,12}范围内|根据(?:提供的)?材料")
_EN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z\-']{2,}")
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
_VOL_CTX = re.compile(r"成交|两市|A股|沪深|沪指|上证|创业板|大盘|量能|盘面|成交额")
_VOL_CLAIM = re.compile(r"放量|缩量|成交放大|成交萎缩|量能放大|量能萎缩")
_TEAM_WORD = re.compile(r"国家队|中央汇金|汇金|平准基金|护盘资金")
_PAST_MARK = re.compile(r"上周|上个?月|昨[日天]|前[日天]|此前|去年")   # 明确指向过去的句子不算当日断言
_TEAM_ACT = re.compile(r"进场|入场|托底|护盘|买入|增持|出手|救市|上班")
_INV_SCOPE = re.compile(r"美债|国债|债券|收益率|利率|曲线|近端|远端|长端|短端|期限|中美|利差")
_FX_LABELS = {"欧元兑美元": "EUR/USD", "英镑兑美元": "GBP/USD"}
_FX_BARE_PAIRS = {"欧元": "EUR/USD", "英镑": "GBP/USD"}
# 「英镑0.7625」「欧元报 0.9121」「英镑汇率为0.76」：币名后（不接「兑」「区」）直接跟报价；
# 后面接 %、元、人民币、美元以外的计价单位都不算（「1欧元合7.30元」「欧元涨0.5%」）
_FX_BARE = re.compile(
    r"(欧元|英镑)(?!兑|区)(?:汇率)?\s*(?:报|为|在|至|到|跌至|升至|涨至|=|：|:)?\s*"
    r"(\d+\.\d+)(?![\d.]|\s*(?:[%％]|元|人民币|日元|港元|韩元|港币))")
_DIR_DOWN_WORD = re.compile(r"跌|下跌|贬值|走弱|回落|重挫|走低")
_DIR_UP_WORD = re.compile(r"涨|上涨|升值|走强|反弹|走高|升")
_NEG_TAIL = re.compile(r"(?:未|没|无|不|否认|并非|尚未|别)[^。；，]{0,8}$")
# 8. 油价方向：在同一分句里断言涨 / 跌，与当期布伦特（缺则 WTI）方向相反即违规
_OIL_WORD = re.compile(r"油价|原油|布油|布伦特|WTI|美油", re.I)
_OIL_DOWN = re.compile(r"跌|回落|走低|下挫|跳水|下行|走弱")
_OIL_UP = re.compile(r"涨|走高|反弹|攀升|飙升|上行|走强")
_OIL_HYPO = re.compile(r"若|如果|一旦|或将|可能|恐将|料将|预计|有望|担忧|风险")
_OIL_MIN_PCT = 0.3   # 小于这个幅度视为横盘，不判方向
# 10. 市值单日增减 / 11. 连跌入熊：必须交代盘中还是收盘
_CAP_DAY = re.compile(
    r"市值[^。；;，,]{0,12}?(?:(?:单日|一天|当日|一日|当天)[^。；;，,]{0,8}?)?"
    r"(?:增加|增长|暴增|大增|飙升|蒸发|缩水|减少|跌去|增)[^。；;，,]{0,8}?(?:万亿|千亿|百亿|\d{3,}(?:\.\d+)?亿)"
)
_CAP_BASIS = re.compile(r"盘中|一度|峰值|最高|收盘|盘初|早盘|尾盘")
_STREAK = re.compile(r"(?:[二三四五六七八九十两]|\d{1,2})连(?:跌|涨|阴|阳)|(?:进入|步入|陷入|跌入|入|转)熊(?:市)?|(?:进入|步入|入|转)牛(?:市)?")
_STREAK_BASIS = re.compile(r"盘中|一度|收盘|盘初|早盘|尾盘|开盘|此前|曾|一度|\d{1,2}月\d{1,2}日|\d{1,2}日|势将|或将|恐将|逼近|濒临|终结|结束|止住")

# 12. 读者禁词：只拦明确标题党 / AI 套话；「重磅炸弹」「历史性协议」等原词不放过
_WORDING_RE = re.compile(
    r"重磅(?!\s*(?:炸弹|弹头|炮弹))|炸裂|引爆(?:市场|全球)|史诗级|震动全球|掀翻市场|"
    r"引发(?:市场)?广泛关注|引发市场高度关注|值得高度关注|令人瞩目|堪称历史性"
)
_WORDING_LITERAL_RE = re.compile(r"(?:管道|锅炉|轮胎|水管|血管|玻璃|冰面|岩石|山体|电缆|气球)[^。；，]{0,4}炸裂")

# 数字溯源：抽取高特异性数值时用；千分位逗号、% 与亿 / 万量级都按同一入口解析
_GROUND_NUM_RE = re.compile(
    r"(?<![\d.])(?P<num>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(?![\d.])"
    r"(?P<mag>\s*(?:万亿|千亿|百亿|亿|万))?(?P<pct>\s*[%％])?"
    r"(?P<curr>\s*(?:美元|人民币|欧元|英镑|日元|港元|港币|元))?"
)
_GROUND_MAG_SCALE = {"万": 0.0001, "亿": 1.0, "百亿": 100.0, "千亿": 1000.0, "万亿": 10000.0}

# 正文里允许残留的拉丁词：机构/指数/公司/币种/单位等专有名词与通行缩写
_EN_ALLOW = {
    "ai", "etf", "etfs", "gdp", "cpi", "ppi", "pmi", "ipo", "ceo", "cfo", "coo", "cto",
    "fed", "fomc", "sec", "nato", "opec", "un", "eu", "uk", "us", "usa", "imf", "wto", "who",
    "nasa", "noaa", "usgs", "faa", "fda", "opec+", "eu3", "dxy", "spx", "ndx", "dji", "vix",
    "brent", "wti", "henry", "hub", "lng", "lpg", "qe", "qt", "usd", "eur", "jpy", "gbp",
    "cny", "cnh", "krw", "hkd", "twd", "aud", "cad", "chf", "brl", "inr", "rub", "mxn",
    "btc", "eth", "sol", "nft", "defi", "web3", "bitcoin", "ethereum", "stablecoin", "meme",
    "app", "api", "gpu", "cpu", "ev", "suv", "nvidia", "amd", "intel", "tsmc", "asml", "arm",
    "qualcomm", "tesla", "spacex", "starlink", "openai", "chatgpt", "deepseek", "anthropic",
    "claude", "gemini", "copilot", "google", "alphabet", "meta", "facebook", "instagram",
    "whatsapp", "microsoft", "apple", "amazon", "netflix", "iphone", "ipad", "macbook",
    "android", "tiktok", "shein", "temu", "byd", "nio", "xpeng", "huawei", "xiaomi",
    "tencent", "alibaba", "baidu", "boeing", "airbus", "pfizer", "moderna", "biontech",
    "davos", "brexit", "covid", "mers", "sars", "rna", "dna", "mrna", "hiv", "aids", "h5n1",
    "yoy", "mom", "qoq", "mmbtu", "henry hub", "polymarket", "kalshi", "sep", "bps", "effr",
}


def _negated(sentence: str, match: re.Match) -> bool:
    return bool(_NEG_TAIL.search(sentence[: match.start()]))


# ---------------------------------------------------------------- 单条规则
def _check_volume(sent: str, facts: dict) -> list[tuple[str, str]]:
    """1. 放量/缩量断言 vs 量能事实（unknown 一律禁止）。"""
    out: list[tuple[str, str]] = []
    if _VOL_CTX.search(sent) and facts.get("volume") is not None:
        state = facts["volume"]
        for match in _VOL_CLAIM.finditer(sent):
            if _negated(sent, match):
                continue
            word = match.group(0)
            wants_up = "放" in word
            if state == "unknown" or (wants_up and state != "up") or (not wants_up and state != "down"):
                out.append(("volume", f"「{word}」与两市量能事实不符（state={state}）"))
                break
    return out


def _check_team(sent: str, facts: dict) -> list[tuple[str, str]]:
    """2. 国家队当日进场断言（off/unknown 禁止）。"""
    out: list[tuple[str, str]] = []
    if _TEAM_WORD.search(sent) and facts.get("team") in ("off", "unknown") and not _PAST_MARK.search(sent):
        for match in _TEAM_ACT.finditer(sent):
            if _negated(sent, match):
                continue
            out.append(("team", f"国家队当日「{match.group(0)}」断言与事实不符（state={facts['team']}）"))
            break
    return out


def _check_inversion(sent: str, facts: dict) -> list[tuple[str, str]]:
    """3. 「（近端）倒挂」断言 vs us_yield_curve.near_inverted。"""
    out: list[tuple[str, str]] = []
    if "倒挂" in sent and _INV_SCOPE.search(sent) \
            and not re.search(r"(?:未|无|没有|不|不再|走出|结束|修复)[^。；，]{0,6}倒挂", sent):
        if facts.get("near_inverted") is not True:
            out.append(("inversion", f"倒挂断言与美债曲线不符（near_inverted={facts.get('near_inverted')}）"))
    return out


def _check_fx(sent: str, facts: dict) -> list[tuple[str, str]]:
    """4. 欧元/英镑兑美元方向与报价；4b. 省略「兑美元」的倒数报价。"""
    out: list[tuple[str, str]] = []
    for label, pair in _FX_LABELS.items():
        pos = sent.find(label)
        if pos < 0:
            continue
        fact = facts.get("fx", {}).get(pair)
        if not fact:
            continue
        win = sent[pos: pos + 30]
        rate, cp = fact.get("rate"), fact.get("change_pct")
        if _is_num(cp) and abs(cp) >= 0.05:
            down = _DIR_DOWN_WORD.search(win)
            up = _DIR_UP_WORD.search(win)
            if down and not _negated(win, down) and cp > 0:
                out.append(("fx", f"「{label}」方向与事实相反（change_pct={cp}）"))
            elif up and not _negated(win, up) and cp < 0:
                out.append(("fx", f"「{label}」方向与事实相反（change_pct={cp}）"))
        quote = re.search(r"(?:至|到|报|为|在|=|：|:)\s*(\d+\.\d+|\d+)", win)
        if quote and _is_num(rate) and rate:
            value = float(quote.group(1))
            if (rate > 1) != (value > 1) or abs(value - rate) / abs(rate) > 0.2:
                out.append(("fx", f"「{label}」报价 {value} 与实际 {rate} 不符"))
    # 4b. 省略「兑美元」的倒数报价（「英镑0.7625」「欧元报0.9121」= fx.usd 的 1 美元换多少）；人民币计价（…元）不算
    for match in _FX_BARE.finditer(sent):
        fact = facts.get("fx", {}).get(_FX_BARE_PAIRS[match.group(1)])
        rate = (fact or {}).get("rate")
        if not _is_num(rate) or not rate:
            continue
        value = float(match.group(2))
        if (rate > 1) != (value > 1) or abs(value - rate) / abs(rate) > 0.2:
            out.append(("fx", f"「{match.group(0).strip()}」像是倒数报价，与{match.group(1)}兑美元实际 {rate} 不符"))
    return out


def _check_natgas(sent: str, facts: dict) -> list[tuple[str, str]]:
    """5. 「欧洲天然气」不得配 Henry Hub 价格/涨跌/单位。"""
    out: list[tuple[str, str]] = []
    if "欧洲天然气" in sent:
        hit = bool(re.search(r"百万英热|mmbtu", sent, re.I))
        natgas = facts.get("natgas")
        if natgas:
            for match in _NUM_RE.finditer(sent):
                value = float(match.group(0))
                if _is_num(natgas.get("price")) and abs(value - natgas["price"]) <= max(0.02, abs(natgas["price"]) * 0.01):
                    hit = True
                if _is_num(natgas.get("change_pct")) and abs(value - natgas["change_pct"]) <= 0.05:
                    hit = True
        if hit:
            out.append(("natgas", "「欧洲天然气」误用美国 Henry Hub 价格/涨跌/单位"))
    return out


def _check_oil(sent: str, facts: dict) -> list[tuple[str, str]]:
    """6. 油价涨跌方向 vs 当期布伦特 / WTI（主线 note 沿用上一版旧方向时会撞上）。"""
    out: list[tuple[str, str]] = []
    oil = facts.get("oil")
    if oil and abs(oil["change_pct"]) >= _OIL_MIN_PCT and not _PAST_MARK.search(sent):
        for clause in re.split(r"[，,、；;。：:]", sent):
            hit = _OIL_WORD.search(clause)
            if not hit or _OIL_HYPO.search(clause):
                continue
            tail = clause[hit.start():]
            down, up = _OIL_DOWN.search(tail), _OIL_UP.search(tail)
            if bool(down) == bool(up):
                continue   # 没断言方向，或「涨跌互现」之类两头都有
            word = down or up
            if _negated(tail, word):
                continue
            if (down and oil["change_pct"] > 0) or (up and oil["change_pct"] < 0):
                out.append(("oil", f"油价「{word.group(0)}」与当期{oil['name']} {oil['change_pct']:+.2f}% 方向相反"))
                break
    return out


def _check_index_basis(sent: str, facts: dict) -> list[tuple[str, str]]:
    """7. 股指涨跌口径：涨跌幅对不上本版行情又没写时间（多是沿用旧版次的数字）。"""
    out: list[tuple[str, str]] = []
    for hit in _index_moves(sent):
        fact = (facts.get("indices") or {}).get(hit["id"])
        if not fact or hit["dated"] or not _is_num(fact.get("change_pct")):
            continue
        cp = float(fact["change_pct"])
        if hit["pct"] is not None and not _pct_close(hit, cp):
            out.append(("index_basis", f"「{hit['text']}」与本版行情（{fact['name']} {cp:+.2f}%，{fact.get('basis') or '口径未知'}）不符，"
                                       "沿用旧数字必须写明北京时间交易日与盘中/收盘，否则改成本版数字"))
        elif hit["pct"] is None and abs(cp) >= 1 and hit["sign"] * cp < 0:
            out.append(("index_basis", f"「{hit['text']}」方向与本版行情（{fact['name']} {cp:+.2f}%）相反"))
    return out


def _check_cap_basis(sent: str, facts: dict) -> list[tuple[str, str]]:
    """8. 市值单日增减：必须分清盘中峰值与收盘（同日指数大跌时「单日增加近万亿」会误导）。"""
    out: list[tuple[str, str]] = []
    cap = _CAP_DAY.search(sent)
    if cap and not (_CAP_BASIS.search(_clause_of(sent, cap)) or _DATE_MARK.search(sent)):
        out.append(("cap_basis", f"「{cap.group(0)}」没交代是盘中峰值还是收盘：写成「盘中一度…」或「收盘…」，分不清就删掉这一说法"))
    return out


def _check_streak_basis(sent: str, facts: dict) -> list[tuple[str, str]]:
    """9. 连跌 / 入熊这类判断：须带时间限定（盘中一度 / 收盘 / 此前），同一天常有反转。"""
    out: list[tuple[str, str]] = []
    streak = _STREAK.search(sent)
    if streak and not (_STREAK_BASIS.search(_clause_of(sent, streak)) or _DATE_MARK.search(sent)):
        out.append(("streak_basis", f"「{streak.group(0)}」没有时间限定：补上「盘中一度」「收盘」「此前」等口径，分不清就删掉这一说法"))
    return out


def _check_meta(sent: str, facts: dict) -> list[tuple[str, str]]:
    """10. 穿帮词。"""
    out: list[tuple[str, str]] = []
    meta = GATE_META_RE.search(sent)
    if meta:
        out.append(("meta", f"穿帮词「{meta.group(0)}」"))
    return out


def _check_english(sent: str, facts: dict) -> list[tuple[str, str]]:
    """11. 非专有名词残留英文。"""
    out: list[tuple[str, str]] = []
    for match in _EN_TOKEN_RE.finditer(sent):
        word = match.group(0)
        if word.lower() in _EN_ALLOW or (len(word) <= 6 and word.isupper()) or word[0].isupper():
            continue   # 契约只拦非专有名词：首字母大写的按专有名词放过（Workday、Anthropic、Netanyahu）
        out.append(("english", f"残留英文「{word}」"))
    return out



def _check_wording(sent: str, facts: dict) -> list[tuple[str, str]]:
    """12. 标题党 / AI 腔禁词；物理语境的「炸裂」不按修辞禁词处理。"""
    out: list[tuple[str, str]] = []
    for match in _WORDING_RE.finditer(sent):
        word = match.group(0)
        if word == "炸裂" and _WORDING_LITERAL_RE.search(sent[max(0, match.start() - 8):match.end()]):
            continue
        out.append(("wording", f"标题党或 AI 套话「{word}」"))
        break
    return out


def _grounding_exempt(text: str, match: re.Match) -> bool:
    """年份、北京时间日期/时分、期限与「N连跌」不是需要溯源的财经数值。"""
    start, end = match.span("num")
    num = match.group("num")
    decorated = any((match.group("mag"), match.group("pct"), match.group("curr")))
    tail = text[end:end + 8]
    if not decorated:
        if re.match(r"\s*(?:年|月|日|时|分|秒)", tail) or re.match(r"\s*连[跌涨阴阳]", tail):
            return True
        if start and text[start - 1] in ":：月":
            return True
        if end < len(text) and text[end] in ":：":
            return True
        if "." not in num and 1900 <= int(num.replace(",", "")) <= 2099:
            if end >= len(text) or text[end] not in "人点例起艘架名辆吨户间倍":
                return True
    prefix = text[max(0, start - 2):start]
    if (start and text[start - 1].isascii() and text[start - 1].isalpha()) or re.search(r"[A-Za-z][-_]$", prefix):
        return True   # GPT-4.5、DeepSeek-V3.2 这类型号版本号不是财经数值
    return bool(end < len(text) and text[end].isascii() and text[end].isalpha())


def _grounding_mentions(text: str, selective: bool) -> list[tuple[str, float, int, float]]:
    """返回 (原文, 数值, 小数位, 亿级换算倍率)；selective 只保留高特异性数值。"""
    out: list[tuple[str, float, int, float]] = []
    for match in _GROUND_NUM_RE.finditer(text or ""):
        if _grounding_exempt(text or "", match):
            continue
        num = match.group("num")
        mag = (match.group("mag") or "").strip()
        digits = num.replace(",", "").replace(".", "").lstrip("0")
        specific = bool(match.group("pct") or "." in num or mag or match.group("curr") or len(digits) >= 3)
        if selective and not specific:
            continue
        decimals = len(num.partition(".")[2])
        scale = _GROUND_MAG_SCALE.get(mag, 1.0) if mag else 1.0
        raw = text[match.start():match.end()].strip()
        out.append((raw, float(num.replace(",", "")), decimals, scale))
    return out


def _grounding_supported(mention: tuple[str, float, int, float], corpus: list[tuple[str, float, int, float]]) -> bool:
    """按目标数字的小数位给四舍五入容差；带亿 / 万量级时同时试原值与亿级换算值。"""
    _, value, decimals, scale = mention
    tolerance = 0.5 * (10 ** -decimals)
    targets = [(value, tolerance)]
    if scale != 1.0:
        targets.append((value * scale, tolerance * scale))
    corpus_values = {round(cvalue, 12) for _, cvalue, _, _ in corpus}
    corpus_values.update(round(cvalue * cscale, 12) for _, cvalue, _, cscale in corpus if cscale != 1.0)
    return any(abs(target - cvalue) <= tol + 1e-9 for target, tol in targets for cvalue in corpus_values)


def find_ungrounded_figures(text: str, corpus: str) -> list[tuple[str, str]]:
    """找出 text 里 corpus 无法支撑的高特异性数字，返回闸门风格的 (check, detail)。"""
    corpus_mentions = _grounding_mentions(corpus, selective=False)
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for mention in _grounding_mentions(text, selective=True):
        raw = mention[0]
        if raw in seen or _grounding_supported(mention, corpus_mentions):
            continue
        seen.add(raw)
        out.append(("grounding", f"数字「{raw}」未在当期事件或已核实事实中出现"))
    return out


def _check_grounding(sent: str, facts: dict) -> list[tuple[str, str]]:
    """仅当调用方注入 grounding_corpus 时启用；缺语料保持旧行为。"""
    corpus = facts.get("grounding_corpus")
    if not isinstance(corpus, str) or not corpus.strip():
        return []
    return find_ungrounded_figures(sent, corpus)


# ---------------------------------------------------------------- 规则表
@dataclass(frozen=True)
class Rule:
    """一条确定性检查：id 即违规 check 名，scope 决定是否受「当日盘面」豁免。"""

    id: str
    scope: str
    check: Callable[[str, dict], list[tuple[str, str]]]

    def __post_init__(self) -> None:
        if self.scope not in ("always", "same_day"):
            raise ValueError(f"未知 scope：{self.scope!r}（只能是 always / same_day）")


# 顺序即输出顺序，与拆分前的单体 _check_sentence 完全一致
RULES: tuple[Rule, ...] = (
    Rule("volume", "same_day", _check_volume),
    Rule("team", "same_day", _check_team),
    Rule("inversion", "always", _check_inversion),
    Rule("fx", "always", _check_fx),
    Rule("natgas", "always", _check_natgas),
    Rule("oil", "same_day", _check_oil),
    Rule("index_basis", "always", _check_index_basis),
    Rule("cap_basis", "always", _check_cap_basis),
    Rule("streak_basis", "always", _check_streak_basis),
    Rule("meta", "always", _check_meta),
    Rule("english", "always", _check_english),
)

# RULES 的组成与顺序是冻结的兼容契约；新增禁词规则在检查流水线末尾追加执行
WORDING_RULE = Rule("wording", "always", _check_wording)
ENFORCED_RULES = (*RULES, WORDING_RULE)

# 「当日盘面」类检查：标题所属事件本身是旧闻（正文写上周 / 此前，或发布早于当期交易日）时不对标题套用
SAME_DAY_CHECKS = frozenset(rule.id for rule in RULES if rule.scope == "same_day")


# ---------------------------------------------------------------- 对外入口
def _check_sentence(sent: str, facts: dict, skip: frozenset = frozenset()) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for rule in ENFORCED_RULES:
        if rule.scope == "same_day" and rule.id in skip:
            continue
        out.extend(rule.check(sent, facts))
    out.extend(_check_grounding(sent, facts))
    return out


def find_violations(text: str, facts: dict, skip: frozenset = frozenset()) -> list[tuple[str, str]]:
    """对一段文字跑全部确定性检查，返回 [(check, detail)]；skip 为本段豁免的检查名。"""
    out: list[tuple[str, str]] = []
    for sent in _split_sentences(text):
        out.extend(_check_sentence(sent, facts, skip))
    return out


def _split_sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[。！？；!?;])|\n+", text or "") if s.strip()]


def _drop_violating_sentences(text: str, facts: dict, skip: frozenset = frozenset()) -> str:
    kept = [s for s in re.split(r"(?<=[。！？；!?;])|\n+", text or "")
            if s.strip() and not _check_sentence(s, facts, skip)]
    return "".join(kept).strip()
