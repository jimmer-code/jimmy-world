"""语义事实闸门的确定性检查规则表。

每条规则是纯函数 ``(句子, 事实视图) -> [(check_id, detail)]``，不读写外部状态、不调用 LLM。
输出顺序由 ``RULES`` 的顺序决定，与拆分前的单体检查完全一致：``scope="same_day"`` 的规则只对
「当日盘面」类断言成立，标题所属事件本身是旧闻时，调用方（gate）会把 ``SAME_DAY_CHECKS``
作为 ``skip`` 传进来。同一形状（命中模式 → 逐条豁免 → 生成 detail）的规则交给 ``_regex_rule``
工厂生成；需要跨分句或跨事实维度判断的（汇率、油价、股指、天然气、数字溯源）自己写。
"""

from __future__ import annotations

import bisect
import functools
import re
from dataclasses import dataclass
from datetime import date
from typing import Callable

from .normalizers import _DATE_MARK, _clause_of, _index_moves, _is_num, _pct_close

# ---------------------------------------------------------------- 闸门常量
GATE_META_RE = re.compile(r"材料未提供|行情快照|暂无可用|不在当日[^。；，]{0,12}范围内|根据(?:提供的)?材料")
_EN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z\-']{2,}")
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")
_VOL_CTX = re.compile(r"成交|两市|A股|沪深|沪指|上证|创业板|大盘|量能|盘面|成交额")
_VOL_CLAIM = re.compile(r"放量|缩量|成交放大|成交萎缩|量能放大|量能萎缩")
_TEAM_WORD = re.compile(r"国家队|中央汇金|汇金|平准基金|护盘资金")
_TEAM_ACT = re.compile(r"进场|入场|托底|护盘|买入|增持|出手|救市|上班")
_PAST_MARK = re.compile(r"(?<![较比])(?:上周|上个?月|昨[日天]|(?<![目前当提之日])前[日天]|此前|去年)")   # 明确指向过去的句子不算当日断言；避开「较/比+往期」对比与「目前天」
_CN_DATE_RE = re.compile(r"(?<!\d)(?:(?P<year>\d{4})\s*年\s*)?(?P<month>\d{1,2})\s*月(?:(?P<day>\d{1,2})\s*日)?")
_HISTORICAL_BASIS_MARK = re.compile(r"结算|收官|上日|隔夜|月度|当月|全月")
_NON_PAST_DATE_TAIL = re.compile(r"^\s*(?:合约|期货|交割|到期|起|开始|生效|施行|以来|至今)")
_INV_SCOPE = re.compile(r"美债|国债|债券|收益率|利率|曲线|近端|远端|长端|短端|期限|中美|利差")
_INVERTED = re.compile(r"倒挂")
# 「英镑0.7625」「欧元报 0.9121」：币名后（不接「兑」「区」）直接跟报价；接 %、元、人民币等计价单位的不算
_FX_LABELS, _FX_BARE_PAIRS = {"欧元兑美元": "EUR/USD", "英镑兑美元": "GBP/USD"}, {"欧元": "EUR/USD", "英镑": "GBP/USD"}
_FX_BARE = re.compile(
    r"(欧元|英镑)(?!兑|区)(?:汇率)?\s*(?:报|为|在|至|到|跌至|升至|涨至|=|：|:)?\s*"
    r"(\d+\.\d+)(?![\d.]|\s*(?:[%％]|元|人民币|日元|港元|韩元|港币))")
_DIR_DOWN_WORD = re.compile(r"跌|下跌|贬值|走弱|回落|重挫|走低")
_DIR_UP_WORD = re.compile(r"涨|上涨|升值|走强|反弹|走高|升")
# 6. 油价方向：同一分句里断言涨 / 跌，与当期布伦特（缺则 WTI）方向相反即违规
_OIL_WORD = re.compile(r"油价|原油|布油|布伦特|WTI|美油", re.I)
_OIL_DOWN = re.compile(r"跌|回落|走低|下挫|跳水|下行|走弱")
_OIL_UP = re.compile(r"涨|走高|反弹|攀升|飙升|上行|走强")
_OIL_HYPO = re.compile(r"若|如果|一旦|或将|可能|恐将|料将|预计|有望|担忧|风险")
_OIL_CURRENT_MARK = re.compile(r"今日|今天|盘中|目前|当前|现在|北京时间")
_OIL_CLAUSE_RE = re.compile(r"[^，,、；;。：:]+")
_OIL_MIN_PCT = 0.3   # 小于这个幅度视为横盘，不判方向


def _prior_day(month: int, day: int, year: int | None, ref: date) -> bool:
    try:
        exact = date(year if year is not None else ref.year, month, day)
        if year is not None: return exact < ref
        if exact == ref: return False
        past, future = (exact, exact.replace(year=exact.year + 1)) if exact < ref else (exact.replace(year=exact.year - 1), exact)
        return (ref - past).days <= (future - ref).days
    except ValueError: return False

def _clause_has_prior_date(clause: str, ref: date | None) -> bool:
    month_basis = bool(_HISTORICAL_BASIS_MARK.search(clause))
    for match in _CN_DATE_RE.finditer(clause):
        if _NON_PAST_DATE_TAIL.match(clause[match.end():]) or (match.start() and clause[match.start() - 1] in "较比"): continue
        year = int(match.group("year")) if match.group("year") else None
        month, day = int(match.group("month")), int(match.group("day")) if match.group("day") else None
        if day is not None:
            if (ref is not None and _prior_day(month, day, year, ref)) or (ref is None and month_basis): return True
        elif month_basis and 1 <= month <= 12 and (
            ref is None or ((year, month) < (ref.year, ref.month) if year is not None
                            else (0 < (d := (month - ref.month) % 12) and 12 - d <= d))):
            return True
    return False

def _oil_clauses_with_basis(sent: str, ref: date | None = None):
    """油价分句连同口径标记；仅早于本版日期的历史日期或结算口径向后生效，遇到今日盘中口径即结束。"""
    inherited = False
    for match in _OIL_CLAUSE_RE.finditer(sent or ""):
        clause = match.group(0)
        current = bool(_OIL_CURRENT_MARK.search(clause))
        marked = bool(_PAST_MARK.search(clause) or _HISTORICAL_BASIS_MARK.search(clause) or _clause_has_prior_date(clause, ref))
        yield clause, marked or (inherited and not current)
        inherited = False if current else (True if marked else inherited)


# 8. 市值单日增减 / 9. 连跌入熊：必须交代盘中还是收盘
_CAP_DAY = re.compile(
    r"市值[^。；;，,]{0,12}?(?:(?:单日|一天|当日|一日|当天)[^。；;，,]{0,8}?)?"
    r"(?:增加|增长|暴增|大增|飙升|蒸发|缩水|减少|跌去|增)[^。；;，,]{0,8}?(?:万亿|千亿|百亿|\d{3,}(?:\.\d+)?亿)")
_CAP_BASIS = re.compile(r"盘中|一度|峰值|最高|收盘|盘初|早盘|尾盘")
_STREAK = re.compile(r"(?:[二三四五六七八九十两]|\d{1,2})连(?:跌|涨|阴|阳)|(?:进入|步入|陷入|跌入|入|转)熊(?:市)?|(?:进入|步入|入|转)牛(?:市)?")
_STREAK_BASIS = re.compile(r"盘中|一度|收盘|盘初|早盘|尾盘|开盘|此前|曾|一度|\d{1,2}月\d{1,2}日|\d{1,2}日|势将|或将|恐将|逼近|濒临|终结|结束|止住")
# 12. 读者禁词：只拦明确标题党 / AI 套话；「重磅炸弹」这类原词与物理语境的「炸裂」放过
_WORDING_RE = re.compile(
    r"重磅(?!\s*(?:炸弹|弹头|炮弹))|炸裂|引爆(?:市场|全球)|史诗级|震动全球|掀翻市场|"
    r"引发(?:市场)?广泛关注|引发市场高度关注|值得高度关注|令人瞩目|堪称历史性")
_WORDING_LITERAL_RE = re.compile(r"(?:管道|锅炉|轮胎|水管|血管|玻璃|冰面|岩石|山体|电缆|气球)[^。；，]{0,4}炸裂")
# 14. 相对时间换个版次就失效：前后 12 字内写了具体日期才放过；「较昨日」是数据对比口径，不算
_RELATIVE_TIME = re.compile(r"(?<![较比])(?:明[天日]|昨[日天]|前一天|下周(?!期)|下个月|约两周|不到两周|本周[一二三四五六日天])")
_ABS_DATE = re.compile(r"\d{1,2}\s*月\s*\d{1,2}\s*日|\d{4}\s*年\s*\d{1,2}\s*月")
# 数字溯源：千分位逗号、% 与亿 / 万量级都按同一入口解析
_GROUND_NUM_RE = re.compile(
    r"(?<![\d.])(?P<num>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(?![\d.])"
    r"(?P<mag>\s*(?:万亿|千亿|百亿|亿|万))?(?P<pct>\s*[%％])?"
    r"(?P<curr>\s*(?:美元|人民币|欧元|英镑|日元|港元|港币|元))?")
_GROUND_MAG_SCALE = {"万": 1e4, "亿": 1e8, "百亿": 1e10, "千亿": 1e11, "万亿": 1e12}
# 正文里允许残留的拉丁词：机构/指数/公司/币种/单位等专有名词与通行缩写
_EN_ALLOW = frozenset("""
ai etf etfs gdp cpi ppi pmi ipo ceo cfo coo cto fed fomc sec nato opec un eu uk us usa imf wto who
nasa noaa usgs faa fda opec+ eu3 dxy spx ndx dji vix brent wti henry hub lng lpg qe qt usd eur jpy gbp
cny cnh krw hkd twd aud cad chf brl inr rub mxn btc eth sol nft defi web3 bitcoin ethereum stablecoin
meme app api gpu cpu ev suv nvidia amd intel tsmc asml arm qualcomm tesla spacex starlink openai
chatgpt deepseek anthropic claude gemini copilot google alphabet meta facebook instagram whatsapp
microsoft apple amazon netflix iphone ipad macbook android tiktok shein temu byd nio xpeng huawei xiaomi
tencent alibaba baidu boeing airbus pfizer moderna biontech davos brexit covid mers sars rna dna mrna
hiv aids h5n1 yoy mom qoq mmbtu polymarket kalshi sep bps effr
""".split())

# ---------------------------------------------------------------- 否定作用域
_NEG_TAIL = re.compile(r"(?:未|没|无|不|否认|并非|尚未|别)[^。；，]{0,8}$")
_INV_NEG_TAIL = re.compile(r"(?:未|没|无|不|否认|并非|尚未|别|走出|结束|修复|终结)[^。；，]{0,6}$")
_CLAUSE_BREAK = re.compile(r"[。；;，,！？!?：:\n]")
_CAUSAL_NEG = re.compile(r"(?:不是|并非)(?:因为|由于)")
_ADV_PRED_NEG = re.compile(r"(?:并没有|并未|从未|未曾|绝未|没有)(?:如|像|按|照)[^。；，]{0,12}的[^。；，]{0,4}$")


def _negated(sentence: str, match: re.Match, tail: re.Pattern = _NEG_TAIL) -> bool:
    """分句 / 谓语作用域内的否定才算否定谓语：只在本分句内、且优先看最后一个「的」之后的部分。

    定语里的否定（「不是汇金的国家队进场」「不看好股市的国家队护盘」）修饰的是定语，
    因果否定（「不是因为收益率倒挂才降息」）否定的是因果链，都不能豁免后面的谓语断言；
    但主句谓语否定 + 比喻状语（「国家队并没有如传言所说的那样进场」）仍正确识别为否定。
    """
    prefix = sentence[: match.start()]
    clause = prefix[max((m.end() for m in _CLAUSE_BREAK.finditer(prefix)), default=0):]
    scope = clause[clause.rfind("的") + 1:]
    hit = tail.search(scope)
    if hit and not _CAUSAL_NEG.match(scope, hit.start()):
        return True
    return bool(_ADV_PRED_NEG.search(clause))


# ---------------------------------------------------------------- 通用规则工厂
def _regex_rule(
    ident: str,
    scope: str,
    pattern: re.Pattern,
    detail: Callable[[re.Match, dict], str],
    *,
    guard: Callable[[str, dict], bool] | None = None,
    exempt: Callable[[str, re.Match, dict], bool] | None = None,
) -> Callable[[str, dict], list[tuple[str, str]]]:
    """「扫描模式 → 逐条豁免 → 第一条命中即报」形状的规则。

    guard 决定整句是否参与检查；exempt 命中即跳过该处（否定、口径已写明、物理语境等）；
    detail 用具体命中生成给人看的说明。一句只报一次，与拆分前一致。
    """

    def check(sent: str, facts: dict) -> list[tuple[str, str]]:
        if guard is not None and not guard(sent, facts):
            return []
        for match in pattern.finditer(sent or ""):
            if exempt is None or not exempt(sent, match, facts):
                return [(ident, detail(match, facts))]
        return []

    check.__name__ = f"_check_{ident}"
    return check


# ---------------------------------------------------------------- 单条规则
def _volume_fits(match: re.Match, facts: dict) -> bool:
    """「放量」要求 state=up、「缩量」要求 state=down；unknown / flat 都不许下判断。"""
    return facts["volume"] == ("up" if "放" in match.group(0) else "down")

def _volume_past_clause(sent: str, match: re.Match, facts: dict) -> bool:
    clause = _clause_of(sent, match)
    return bool(_PAST_MARK.search(clause) or _clause_has_prior_date(clause, facts.get("ref_date") if isinstance(facts.get("ref_date"), date) else None))

_check_volume = _regex_rule(
    "volume", "same_day", _VOL_CLAIM,
    lambda m, f: f"「{m.group(0)}」与两市量能事实不符（state={f['volume']}）",
    guard=lambda s, f: f.get("volume") is not None and bool(_VOL_CTX.search(s)),
    exempt=lambda s, m, f: _negated(s, m) or _volume_fits(m, f) or _volume_past_clause(s, m, f))
_check_team = _regex_rule(
    "team", "same_day", _TEAM_ACT,
    lambda m, f: f"国家队当日「{m.group(0)}」断言与事实不符（state={f['team']}）",
    guard=lambda s, f: f.get("team") in ("off", "unknown")
    and bool(_TEAM_WORD.search(s)) and not _PAST_MARK.search(s),
    exempt=lambda s, m, f: _negated(s, m))
_check_inversion = _regex_rule(
    "inversion", "always", _INVERTED,
    lambda m, f: f"倒挂断言与美债曲线不符（near_inverted={f.get('near_inverted')}）",
    guard=lambda s, f: f.get("near_inverted") is not True and bool(_INV_SCOPE.search(s)),
    exempt=lambda s, m, f: _negated(s, m, _INV_NEG_TAIL))


def _check_fx(sent: str, facts: dict) -> list[tuple[str, str]]:
    """4. 欧元/英镑兑美元方向与报价；4b. 省略「兑美元」的倒数报价。"""
    out: list[tuple[str, str]] = []
    fx = facts.get("fx") or {}
    for label, pair in _FX_LABELS.items():
        pos, fact = sent.find(label), fx.get(pair)
        if pos < 0 or not fact:
            continue
        win, rate, cp = sent[pos: pos + 30], fact.get("rate"), fact.get("change_pct")
        if _is_num(cp) and abs(cp) >= 0.05:
            down, up = _DIR_DOWN_WORD.search(win), _DIR_UP_WORD.search(win)
            if (down and not _negated(win, down) and cp > 0) or (up and not _negated(win, up) and cp < 0):
                out.append(("fx", f"「{label}」方向与事实相反（change_pct={cp}）"))
        quote = re.search(r"(?:至|到|报|为|在|=|：|:)\s*(\d+\.\d+|\d+)", win)
        if quote and _is_num(rate) and rate:
            value = float(quote.group(1))
            if (rate > 1) != (value > 1) or abs(value - rate) / abs(rate) > 0.2:
                out.append(("fx", f"「{label}」报价 {value} 与实际 {rate} 不符"))
    # 4b. 「英镑0.7625」「欧元报0.9121」是 fx.usd 的倒数报价；人民币计价（…元）不算
    for match in _FX_BARE.finditer(sent):
        rate = (fx.get(_FX_BARE_PAIRS[match.group(1)]) or {}).get("rate")
        if not _is_num(rate) or not rate:
            continue
        value = float(match.group(2))
        if (rate > 1) != (value > 1) or abs(value - rate) / abs(rate) > 0.2:
            out.append(("fx", f"「{match.group(0).strip()}」像是倒数报价，与{match.group(1)}兑美元实际 {rate} 不符"))
    return out


def _check_natgas(sent: str, facts: dict) -> list[tuple[str, str]]:
    """5. 「欧洲天然气」不得配 Henry Hub 价格/涨跌/单位。"""
    if "欧洲天然气" not in sent:
        return []
    hit = bool(re.search(r"百万英热|mmbtu", sent, re.I))
    natgas = facts.get("natgas") or {}
    price, cp = natgas.get("price"), natgas.get("change_pct")
    for match in _NUM_RE.finditer(sent):
        value = float(match.group(0))
        hit = hit or (_is_num(price) and abs(value - price) <= max(0.02, abs(price) * 0.01)) \
            or (_is_num(cp) and abs(value - cp) <= 0.05)
    return [("natgas", "「欧洲天然气」误用美国 Henry Hub 价格/涨跌/单位")] if hit else []


def _check_oil(sent: str, facts: dict) -> list[tuple[str, str]]:
    """6. 油价涨跌方向 vs 当期布伦特 / WTI（主线 note 沿用上一版旧方向时会撞上）。"""
    oil = facts.get("oil")
    if not oil or abs(oil["change_pct"]) < _OIL_MIN_PCT:
        return []
    ref = facts.get("ref_date") if isinstance(facts.get("ref_date"), date) else None
    for clause, historical_basis in _oil_clauses_with_basis(sent, ref):
        hit = _OIL_WORD.search(clause)
        if historical_basis or not hit or _OIL_HYPO.search(clause):
            continue
        tail = clause[hit.start():]
        down, up = _OIL_DOWN.search(tail), _OIL_UP.search(tail)
        word = down or up
        if bool(down) == bool(up) or _negated(tail, word):   # 没断言方向 / 涨跌互现 / 否定
            continue
        if (down and oil["change_pct"] > 0) or (up and oil["change_pct"] < 0):
            return [("oil", f"油价「{word.group(0)}」与当期{oil['name']} {oil['change_pct']:+.2f}% 方向相反")]
    return []


def _check_index_basis(sent: str, facts: dict) -> list[tuple[str, str]]:
    """7. 股指涨跌口径：涨跌幅对不上本版行情又没写时间（多是沿用旧版次的数字）。"""
    out: list[tuple[str, str]] = []
    for hit in _index_moves(sent):
        fact = (facts.get("indices") or {}).get(hit["id"])
        if not fact or hit["dated"] or not _is_num(fact.get("change_pct")):
            continue
        cp = float(fact["change_pct"])
        basis = f"{fact['name']} {cp:+.2f}%，{fact.get('basis') or '口径未知'}"
        if hit["pct"] is not None and not _pct_close(hit, cp):
            out.append(("index_basis", f"「{hit['text']}」与本版行情（{basis}）不符，"
                                       "沿用旧数字必须写明北京时间交易日与盘中/收盘，否则改成本版数字"))
        elif hit["pct"] is None and abs(cp) >= 1 and hit["sign"] * cp < 0:
            out.append(("index_basis", f"「{hit['text']}」方向与本版行情（{basis}）相反"))
    return out


def _basis_written(basis: re.Pattern) -> Callable[[str, re.Match, dict], bool]:
    """同一分句或整句写明时间口径（盘中/收盘/北京时间/具体日期）才算交代清楚。"""
    return lambda s, m, f: bool(basis.search(_clause_of(s, m)) or _DATE_MARK.search(s))


_check_cap_basis = _regex_rule(
    "cap_basis", "always", _CAP_DAY,
    lambda m, f: f"「{m.group(0)}」没交代是盘中峰值还是收盘：写成「盘中一度…」或「收盘…」，分不清就删掉这一说法",
    exempt=_basis_written(_CAP_BASIS))

_check_streak_basis = _regex_rule(
    "streak_basis", "always", _STREAK,
    lambda m, f: f"「{m.group(0)}」没有时间限定：补上「盘中一度」「收盘」「此前」等口径，分不清就删掉这一说法",
    exempt=_basis_written(_STREAK_BASIS))

_check_meta = _regex_rule("meta", "always", GATE_META_RE, lambda m, f: f"穿帮词「{m.group(0)}」")


def _english_allowed(word: str) -> bool:
    """契约只拦非专有名词：允许表、短全大写缩写、首字母大写的专有名词都放过。"""
    return word.lower() in _EN_ALLOW or word[0].isupper() or (len(word) <= 6 and word.isupper())


_check_english = _regex_rule(
    "english", "always", _EN_TOKEN_RE, lambda m, f: f"残留英文「{m.group(0)}」",
    exempt=lambda s, m, f: _english_allowed(m.group(0)))


def _literal_blast(sent: str, match: re.Match) -> bool:
    """物理语境的「炸裂」不按修辞禁词处理（输水管道炸裂、血管炸裂）。"""
    return match.group(0) == "炸裂" and bool(
        _WORDING_LITERAL_RE.search(sent[max(0, match.start() - 8): match.end()]))


_check_wording = _regex_rule(
    "wording", "always", _WORDING_RE, lambda m, f: f"标题党或 AI 套话「{m.group(0)}」",
    exempt=lambda s, m, f: _literal_blast(s, m))

_check_relative_time = _regex_rule(
    "relative_time", "always", _RELATIVE_TIME,
    lambda m, f: f"相对时间「{m.group(0)}」换个版次就失效：改成具体北京日期（如「12月2日」），推不出准确日期就删掉这一说法",
    exempt=lambda s, m, f: bool(_ABS_DATE.search(s[max(0, m.start() - 12): m.end() + 12])))


# ---------------------------------------------------------------- 数字溯源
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
    """返回 (原文, 数值, 小数位, 量级倍率)；selective 只保留高特异性数值。"""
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
        out.append((text[match.start():match.end()].strip(), float(num.replace(",", "")),
                    len(num.partition(".")[2]), _GROUND_MAG_SCALE.get(mag, 1.0) if mag else 1.0))
    return out


def build_grounding_index(corpus: str) -> tuple[float, ...]:
    """把语料一次解析成「真实量级」升序查找表（原值 × 万/亿/万亿），供反复溯源复用。"""
    return tuple(sorted({v * scale for _, v, _, scale in _grounding_mentions(corpus, selective=False)}))


@functools.lru_cache(maxsize=16)
def _corpus_index(corpus: str) -> tuple[float, ...]:
    """同一份 grounding_corpus 在一次闸门里被反复核对：解析结果按语料字符串缓存（事实视图不动）。"""
    return build_grounding_index(corpus)


def _ungrounded(text: str, index: tuple[float, ...]) -> list[tuple[str, str]]:
    """在升序量级表里按目标小数位四舍五入容差二分查找，避免 2.5万亿 误匹配 2.5%。"""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw, value, decimals, scale in _grounding_mentions(text, selective=True):
        if raw in seen:
            continue
        target = value * scale
        tol = 0.5 * 10 ** -decimals * scale + 1e-9 * max(1.0, abs(target))
        pos = bisect.bisect_left(index, target - tol)
        if pos < len(index) and index[pos] <= target + tol:
            continue
        seen.add(raw)
        out.append(("grounding", f"数字「{raw}」未在当期事件或已核实事实中出现"))
    return out


def find_ungrounded_figures(text: str, corpus: str) -> list[tuple[str, str]]:
    """找出 text 里 corpus 无法支撑的高特异性数字，返回闸门风格的 (check, detail)。"""
    return _ungrounded(text or "", _corpus_index(corpus or ""))


def _check_grounding(sent: str, facts: dict) -> list[tuple[str, str]]:
    """仅当调用方注入 grounding_index / grounding_corpus 时启用；缺语料保持旧行为。"""
    index = facts.get("grounding_index")
    if index is None:
        corpus = facts.get("grounding_corpus")
        if not isinstance(corpus, str) or not corpus.strip():
            return []
        index = _corpus_index(corpus)
    return _ungrounded(sent, index)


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
RULES: tuple[Rule, ...] = tuple(Rule(ident, scope, check) for ident, scope, check in (
    ("volume", "same_day", _check_volume), ("team", "same_day", _check_team),
    ("inversion", "always", _check_inversion), ("fx", "always", _check_fx),
    ("natgas", "always", _check_natgas), ("oil", "same_day", _check_oil),
    ("index_basis", "always", _check_index_basis), ("cap_basis", "always", _check_cap_basis),
    ("streak_basis", "always", _check_streak_basis), ("meta", "always", _check_meta),
    ("english", "always", _check_english), ("wording", "always", _check_wording),
    ("grounding", "always", _check_grounding), ("relative_time", "always", _check_relative_time),
))

# 「当日盘面」类检查：标题所属事件本身是旧闻（正文写上周 / 此前，或发布早于当期交易日）时不对标题套用
SAME_DAY_CHECKS = frozenset(rule.id for rule in RULES if rule.scope == "same_day")


# ---------------------------------------------------------------- 对外入口
def _check_sentence(sent: str, facts: dict, skip: frozenset = frozenset()) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for rule in RULES:
        if rule.scope == "same_day" and rule.id in skip:
            continue
        out.extend(rule.check(sent, facts))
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
    return "".join(s for s in re.split(r"(?<=[。！？；!?;])|\n+", text or "")
                   if s.strip() and not _check_sentence(s, facts, skip)).strip()
