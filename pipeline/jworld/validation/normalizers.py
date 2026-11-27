"""确定性前处理：解析小工具、severity 判定、股指口径标注、标题形状清洗。

这里的函数一律不调用 LLM，也不 import 其它业务模块（stories / edition / layers /
data_notes），是整个 validation 包的最底层：schema、rules、gate 都从这里取料。
"""

from __future__ import annotations

import re


# 契约里的类型判断：bool 是 int 的子类，别让它混进数字字段
def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# ---------------------------------------------------------------- severity（语义化紧急程度）
# 契约：urgent 只给真正的突发高危；cat ∈ conflict/disaster/economy 且 imp ≥ 8 才有资格，每版 0-3 件。
# 按类别分流各用各的词表（不再跨类共享一个大正则）：「核」只认完整短语，东京核心区 / 核心PCE / 核实 / 审核都不算
_URGENT_BY_CAT = {
    "conflict": re.compile(
        r"核武器|核弹|核打击|核威胁|核试验|核泄漏|核设施|核危机|核威慑|拥核"
        r"|空袭|轰炸|导弹|大规模袭击|大规模冲突|入侵|开战|宣战|遇袭|恐袭|爆炸|人质|屠杀|政变|戒严|宵禁"
        r"|\b(?:nuclear (?:weapons?|strikes?|threats?|tests?|attacks?)|airstrikes?|air strikes?|missiles?|bombing|"
        r"invasion|invaded?|declares? war|terror(?:ist)? attacks?|explosions?|hostages?|massacre|coup|martial law|curfew)\b",
        re.I,
    ),
    "disaster": re.compile(
        r"红色预警|紧急状态|死亡|遇难|身亡|丧生|死伤|失联|地震|强震|海啸|台风|飓风|特大洪水|洪水|洪灾|火山喷发|火山|野火|山火|坠机|坠毁|沉船|坍塌"
        r"|\b(?:red alert|state of emergency|killed|death toll|dead|missing|tsunami|(?:major )?earthquake|typhoon|hurricane|"
        r"catastrophic flood(?:ing)?|volcanic eruption|wildfires?|plane crash|crashed|shipwreck|capsized|collapsed?)\b",
        re.I,
    ),
    "economy": re.compile(
        r"熔断|崩盘|闪崩|主权违约|债务违约|金融危机|货币危机|银行挤兑|流动性危机"
        r"|\b(?:circuit breakers?|sovereign default|debt default|financial crisis|currency crisis|bank run|"
        r"liquidity crisis|market crash|meltdown)\b",
        re.I,
    ),
}
# 经济类另认「单日幅度 ≥5% 的剧烈涨跌」，限市场语境，排除 CPI/GDP 之类宏观同比增速
_URGENT_MOVE = re.compile(r"(暴跌|暴涨|重挫|大跌|大涨|飙升|跳水|崩跌|下挫|下跌|上涨|跌|涨)(?:幅)?\s*(?:超过|超|逾|达)?\s*(\d+(?:\.\d+)?)\s*[%％]")
_URGENT_MARKET_CTX = re.compile(r"股|指数|大盘|汇率|货币|币|债|原油|油价|金价|期货|市值")
_URGENT_MACRO_CTX = re.compile(r"CPI|PPI|GDP|PMI|PCE|通胀|物价|价格指数|同比|环比|增速|增长率|失业率|房价|租金", re.I)
_URGENT_MOVE_MIN = 5.0


def _extreme_move(text: str) -> bool:
    for clause in re.split(r"[，,。；;！？!?\n]", text):
        if _URGENT_MACRO_CTX.search(clause) or not _URGENT_MARKET_CTX.search(clause):
            continue
        for match in _URGENT_MOVE.finditer(clause):
            if float(match.group(2)) >= _URGENT_MOVE_MIN:
                return True
    return False


def urgent_eligible(story: dict) -> bool:
    """是否具备 urgent 资格：高危类别 + imp≥8 + 该类别自己的突发高危信号。"""
    cat = story.get("cat")
    if cat not in _URGENT_BY_CAT:
        return False
    try:
        if int(story.get("imp") or 0) < 8:
            return False
    except (TypeError, ValueError):
        return False
    text = f"{story.get('title') or ''} {story.get('brief') or ''}"
    if _URGENT_BY_CAT[cat].search(text):
        return True
    return cat == "economy" and _extreme_move(text)


def severity_of(story: dict) -> str:
    try:
        imp = int(story.get("imp") or 0)
    except (TypeError, ValueError):
        imp = 0
    if urgent_eligible(story):
        return "urgent"
    return "major" if imp >= 7 else "normal"


def apply_severity(stories: list[dict]) -> None:
    """就地标注 severity；urgent 每版封顶 3 件（按重要性保留），其余降 major。"""
    for story in stories:
        story["severity"] = severity_of(story)
    urgent = sorted(
        (s for s in stories if s["severity"] == "urgent"),
        key=lambda s: -float((s.get("scores") or {}).get("importance") or (s.get("imp") or 0) * 10),
    )
    for story in urgent[3:]:
        story["severity"] = "major"


# ---------------------------------------------------------------- 股指口径（全站以北京时间为准）
# 本版主要股指的叫法 → indices.id；只认 INDEX_IDS 里有确定性事实的几只
_INDEX_ALIAS = (
    ("ndx", r"纳斯达克综合指数|纳斯达克指数|纳斯达克(?!\s*100)|纳指(?!\s*100)"),
    ("spx", r"标普500指数|标普500|标普指数|标普(?!全球)"),
    ("dji", r"道琼斯工业平均指数|道琼斯指数|道琼斯|道指"),
    ("sse", r"上证指数|上证综指|沪指"),
    ("hsi", r"恒生指数|恒指(?!科技)"),
    ("n225", r"日经225指数|日经225|日经指数|日经"),
    ("dax", r"德国DAX指数|德国DAX|DAX指数"),
)
_IDX_RE = re.compile("|".join(f"(?P<{i}>{pat})" for i, pat in _INDEX_ALIAS))
_MOVE_RE = re.compile(r"^(?P<gap>[^，,。；;、]{0,6}?)(?P<dir>大涨|大跌|暴涨|暴跌|飙升|飙涨|重挫|上涨|下跌|收涨|收跌|涨|跌)(?:幅)?\s*(?P<pct>\d+(?:\.\d+)?)?\s*(?P<unit>[%％])?")
# 句子里已有时间口径：北京时间、盘中/收盘、具体日期、前一日等
_BASIS_MARK = re.compile(r"北京时间|盘中|收盘|盘初|早盘|尾盘|午盘|开盘|一度|\d{1,2}月\d{1,2}日|\d{1,2}日|昨[日天晚夜]?|前一?[日天交]|隔夜|此前|上周|上一交易日|当时")
# 整句有效的日期类限定（「11月24日美股开盘，…道指跌0.20%」「上周五…已进入熊市」）；盘中 / 一度这类只在同一分句里才算
_DATE_MARK = re.compile(r"北京时间|\d{1,2}月\d{1,2}日|上周[一二三四五六日末]?|周[一二三四五六日]|昨[日天晚夜]|前一?[日天]|前一交易日|上一交易日|此前|隔夜")


def _clause_of(sent: str, m: re.Match) -> str:
    """匹配所在的分句（逗号 / 顿号 / 分号之间）：口径限定要写在同一分句里才算数。"""
    start = max(sent.rfind(c, 0, m.start()) for c in "，,；;、") + 1
    ends = [i for i in (sent.find(c, m.end()) for c in "，,；;、。") if i >= 0]
    return sent[start: min(ends) if ends else len(sent)]


def _pct_close(hit: dict, cp: float) -> bool:
    """文字里的幅度与事实一致（允许按文字的小数位四舍五入：写「跌2%」对 -2.02 也算一致）。"""
    tol = 0.5 * 10 ** -hit["digits"] + 0.011
    return abs(hit["pct"] * hit["sign"] - cp) <= tol


def index_view(index_facts) -> dict:
    """index_facts → {id: {name, change_pct, basis}}；basis 是「北京时间11月25日05:00收盘」。"""
    out = {}
    for row in index_facts or []:
        if isinstance(row, dict) and row.get("id"):
            out[str(row["id"])] = {"name": row.get("name") or row["id"], "change_pct": row.get("change_pct"),
                                   "basis": row.get("basis") or ""}
    return out


def _index_moves(sent: str):
    """句子里每处「指数 + 涨/跌（+幅度）」：id、带符号的幅度、是否已有时间口径、插入点。"""
    for m in _IDX_RE.finditer(sent):
        ident = m.lastgroup
        move = _MOVE_RE.match(sent[m.end():])
        if not move:
            continue
        word = move.group("dir")
        sign = -1 if "跌" in word or word == "重挫" else 1
        pct = float(move.group("pct")) if move.group("pct") and move.group("unit") else None
        clause_start = max(sent.rfind(c, 0, m.start()) for c in "，,。；;、") + 1
        clause = sent[clause_start: m.end() + move.end()]
        # 调用方可能传整段文字：日期类限定只看本句
        s0 = max(sent.rfind(c, 0, m.start()) for c in "。！？；!?;\n") + 1
        ends = [i for i in (sent.find(c, m.end()) for c in "。！？；!?;\n") if i >= 0]
        dated = bool(_BASIS_MARK.search(clause) or _DATE_MARK.search(sent[s0: min(ends) if ends else len(sent)]))
        yield {"id": ident, "sign": sign, "pct": pct, "dated": dated, "digits": len((move.group("pct") or "").partition(".")[2]),
               "at": m.end(), "text": sent[m.start(): m.end() + move.end()]}


def annotate_index_basis(text: str, index_facts) -> tuple[str, int]:
    """确定性补口径：「纳指跌2.02%」且幅度与本版行情一致、没写时间 → 「纳指（北京时间11月25日01:06盘中）跌2.02%」。
    对不上的数字不动（交给闸门检查 9）。返回 (新文字, 补了几处)。"""
    view = index_view(index_facts) if isinstance(index_facts, list) else (index_facts or {})
    if not text or not view:
        return text, 0
    inserts, seen = [], set()   # 同一句里同一口径只标第一处（「道指（…）涨、纳指跌、标普跌」）
    for hit in _index_moves(text):
        fact = view.get(hit["id"])
        if not fact or hit["dated"] or hit["pct"] is None or not fact.get("basis") or not _is_num(fact.get("change_pct")):
            continue
        sent_no = len(re.findall(r"[。！？；!?;\n]", text[:hit["at"]]))
        if (sent_no, fact["basis"]) in seen:
            continue
        if _pct_close(hit, float(fact["change_pct"])):
            seen.add((sent_no, fact["basis"]))
            inserts.append((hit["at"], f"（{fact['basis']}）"))
    for at, tag in sorted(inserts, reverse=True):
        text = text[:at] + tag + text[at:]
    return text, len(inserts)


# 指数点位误加百分号（「美元指数跌0.49%至103.82%」）：指数名后同一句里（可跨逗号）「至 / 报 / 收于…」紧跟的数字是点位，
# 点位 ≥ 50 才认定（涨跌幅、国债收益率都远小于 50，不会误伤），确定性去掉多余的 %
_INDEX_NAMES = (r"美元指数|上证指数|上证综指|沪指|深证成指|深成指|创业板指|科创50|沪深300|标普500|标普|"
                r"纳斯达克(?:综合指数|100指数|100)?|纳指|道琼斯(?:工业)?(?:指数)?|道指|恒生指数|恒指|恒生科技指数|"
                r"日经225|日经指数|日经|韩国综合指数|KOSPI|德国DAX|DAX|富时100|法国CAC40|CAC40|欧洲斯托克50")
_INDEX_PCT = re.compile(
    rf"((?:{_INDEX_NAMES})[^。；;！？!?\n]{{0,24}}?(?:至|报|收于|收报|收在|升至|涨至|跌至|回落至|站上|跌破|失守|逼近)\s*)"
    r"(\d{1,6}(?:,\d{3})*(?:\.\d+)?)\s*[%％]")


def fix_index_percent(text: str) -> tuple[str, int]:
    """返回 (清洗后的文字, 修掉几处)。"""
    count = 0

    def repl(m: re.Match) -> str:
        nonlocal count
        try:
            value = float(m.group(2).replace(",", ""))
        except ValueError:
            return m.group(0)
        if value < 50:
            return m.group(0)
        count += 1
        return m.group(1) + m.group(2)

    return _INDEX_PCT.sub(repl, text), count


# ---------------------------------------------------------------- 主线 note 的报道钟点
# 卡片上的 [北京时间 MM-DD HH:MM] 是最新一篇报道的发布时间，不是事件时刻；模型照抄进 note 后
# 同一事件各版写出不同钟点（英伟达停供 17:42 / 20:04，FCC 批准 04:16 / 11:03），读者无从核实。
# 只去掉这种戳记形状的钟点（「MM-DD HH:MM」与分句开头的「HH:MM 」），保留日期；
# 「12月10日03:00决议」「北京时间11月26日05:00收盘」这类事实口径不是戳记形状，不动。
_STAMP_MD_HM = re.compile(r"(?<!\d)(\d{1,2})-(\d{1,2})\s+\d{1,2}:\d{2}(?!\d)\s*")
_STAMP_LEAD_HM = re.compile(r"(^|[；;。，,])(\s*)\d{1,2}:\d{2}\s+(?=[^\d\s])")


def strip_report_clock(text: str) -> tuple[str, int]:
    """返回 (去掉报道钟点后的文字, 去掉几处)。"""
    count = 0

    def md(m: re.Match) -> str:
        nonlocal count
        count += 1
        return f"{int(m.group(1))}月{int(m.group(2))}日"

    def lead(m: re.Match) -> str:
        nonlocal count
        count += 1
        return m.group(1)

    out = _STAMP_LEAD_HM.sub(lead, _STAMP_MD_HM.sub(md, text))
    return out, count


# ---------------------------------------------------------------- 两市成交额数字对齐确定性事实
# 卡片缓存命中时 brief/why 不重写，会带着旧轮次（如 15:00 收盘初值 1.99 万亿/放量 6732 亿）的数字；
# 当日量能事实是唯一真相：「两市成交 X 万亿/亿」「较上一交易日放量/缩量 N 亿」不符就按事实改写。
# 前面紧挨「前一/上一交易日/昨/前日/上日」的是上一交易日的成交额，不动。
_TURN_TOTAL = re.compile(r"(两市(?:总)?成交(?:额)?(?:为|达|约|共)?\s*)(\d[\d,]*(?:\.\d+)?)\s*(万亿|亿)")
_TURN_DELTA = re.compile(r"(放量|缩量)\s*(\d[\d,]*(?:\.\d+)?)\s*亿")
_TURN_PREV = ("前一", "上一交易日", "昨", "前日", "上日", "此前")


def sync_turnover_figures(text: str, vol: dict | None) -> tuple[str, int]:
    """返回 (成交额数字对齐事实后的文字, 改了几处)；量能事实缺失或非收盘可比状态不动。"""
    if not isinstance(vol, dict) or vol.get("state") not in ("up", "down", "flat") or not _is_num(vol.get("turnover_bn")):
        return text, 0
    total, delta, count = float(vol["turnover_bn"]), vol.get("delta_bn"), 0

    def prev_day(m: re.Match) -> bool:
        return any(w in text[max(0, m.start() - 8):m.start()] for w in _TURN_PREV)

    def fix_total(m: re.Match) -> str:
        nonlocal count
        value, unit = float(m.group(2).replace(",", "")), m.group(3)
        want = f"{total / 10000:.2f}" if unit == "万亿" else f"{total:.0f}"
        if prev_day(m) or round(value, 2 if unit == "万亿" else 0) == float(want):
            return m.group(0)
        count += 1
        return f"{m.group(1)}{want}{unit}"

    def fix_delta(m: re.Match) -> str:
        nonlocal count
        word = "放量" if vol["state"] == "up" else "缩量" if vol["state"] == "down" else None
        if word != m.group(1) or not _is_num(delta) or abs(float(m.group(2).replace(",", "")) - abs(delta)) < 1:
            return m.group(0)   # 方向不符交给规则 1 处理；数字在四舍五入内不动
        count += 1
        return f"{word}{abs(delta):.0f}亿"

    text = _TURN_TOTAL.sub(fix_total, text)
    text = _TURN_DELTA.sub(fix_delta, text)
    return text, count


# ---------------------------------------------------------------- 涨跌家数对齐数据层
# 政策要点 / 卡片文字常照抄快讯里的家数（「超5300只个股上涨」），与同页涨跌图（5025 家）打架；
# 数据层 ashare.breadth 是唯一真相。只改全市场量级（≥1000 只）的说法，板块内几十只不动；
# 「超/逾 N」N 不超过实数、「近/约 N」差距 3% 内算对，其余改成实数。
_BREADTH_PHRASE = re.compile(
    r"(?:(?P<q1>超|逾|超过|近|约|接近)\s*)?(?P<n1>\d[\d,]*)\s*(?P<u1>只|家)(?:个股|股票|A股)?\s*(?P<v1>上涨|收涨|飘红|下跌|收跌|飘绿)"
    r"|(?P<v2>上涨|收涨|下跌|收跌)(?:个股|股票|家数)?(?:数)?(?:达|为)?\s*(?:(?P<q2>超|逾|超过|近|约|接近)\s*)?(?P<n2>\d[\d,]*)\s*(?P<u2>只|家)")
_UP_WORDS = {"上涨", "收涨", "飘红"}


def sync_breadth_figures(text: str, breadth: dict | None) -> tuple[str, int]:
    """返回 (涨跌家数对齐数据层后的文字, 改了几处)。"""
    if not isinstance(breadth, dict):
        return text, 0
    up, down, count = breadth.get("up"), breadth.get("down"), 0

    def repl(m: re.Match) -> str:
        nonlocal count
        verb, q = m.group("v1") or m.group("v2"), m.group("q1") or m.group("q2")
        value = float((m.group("n1") or m.group("n2")).replace(",", ""))
        real = up if verb in _UP_WORDS else down
        if not _is_num(real) or value < 1000 or any(w in text[max(0, m.start() - 8):m.start()] for w in _TURN_PREV):
            return m.group(0)
        if (q in ("超", "逾", "超过") and value <= real) or (q in ("近", "约", "接近") and abs(value - real) <= real * 0.03) \
                or (not q and value == real):
            return m.group(0)
        count += 1
        unit = m.group("u1") or m.group("u2")
        return f"{int(real)}{unit}个股{verb}" if m.group("v1") else f"{verb}个股{int(real)}{unit}"

    return _BREADTH_PHRASE.sub(repl, text), count


# 往期回顾与本期 note 对同一量（「N 万名工人」「N 艘船」）给出不同数字时，同页两个数打架（金属业 170 万 vs 370 万）：
# 以本期为准，删掉往期里那一分句。量的键 = 数量级单位 + 量词后的名词前两字；% 与没有名词的数字不比。
_QTY = re.compile(r"(?<![\d.:：A-Za-z\-])(\d+(?:\.\d+)?)(?![\d.:：%％])\s*(万|亿)?(?:多|余)?(?:名|位|艘|架|颗|座|家|只|个|起|例)?([\u4e00-\u9fff]{2})")
_QTY_SCALE = {"万": 1e4, "亿": 1e8}
_QTY_SKIP = re.compile(r"^(?:年|月|日|时|点|倍|成|岁|分|秒|周|天|小时|个月)")


def _quantities(text: str) -> dict[str, set[float]]:
    out: dict[str, set[float]] = {}
    text = re.sub(r"\d{1,2}[:：]\d{2}", " ", strip_report_clock(str(text or ""))[0])   # 钟点不是数量
    for m in _QTY.finditer(text):
        noun = m.group(3)
        if _QTY_SKIP.match(noun):
            continue
        out.setdefault(noun, set()).add(round(float(m.group(1)) * _QTY_SCALE.get(m.group(2) or "", 1), 2))
    return out


def drop_conflicting_clauses(note: str, current: str) -> str:
    """去掉与 current 对同一量给出不同数字的分句；全删光返回空串。"""
    ref = _quantities(current)
    if not ref:
        return note
    clauses = re.split(r"(?<=[；;。])", str(note or ""))
    keep = [c for c in clauses if not any(k in ref and not (vals & ref[k]) for k, vals in _quantities(c).items())]
    return "".join(keep).strip().rstrip("；;") if len(keep) != len(clauses) else note


# ---------------------------------------------------------------- 标题形状
_TITLE_TIME_LEAD = re.compile(
    r"^\s*(?:\(?北京时间\)?\s*)?\d{1,2}月\d{1,2}日(?:\d{1,2}:\d{2})?(?:盘中|收盘|开盘|早盘|尾盘)?[，,：:\s]*"
    r"|^\s*(?:昨日|今日|当天|上周[一二三四五六日末]?|此前|据报道)[，,：:\s]*"
)
_TITLE_TIME_ONLY = re.compile(
    r"^\s*(?:\(?北京时间\)?\s*)?\d{1,2}月\d{1,2}日(?:\d{1,2}:\d{2})?(?:盘中|收盘|开盘|早盘|尾盘)?[，,：:\s]*$"
)
_TITLE_TRAIL = re.compile(r"[，,、；;：:。！？!?\s]+$")


def _strip_title_lead(text: str) -> str:
    """反复剥离句首时间 / 口径 / 报道腔前缀（只剥前缀，不动事件主体）。"""
    out = str(text or "")
    while True:
        new = _TITLE_TIME_LEAD.sub("", out, count=1)
        if new == out:
            return out.strip()
        out = new


def _fallback_title(brief: str) -> str:
    """标题兜底：从 brief 里取第一个有实质事件语义的分句，绝不把北京时间口径截成标题。"""
    text = str(brief or "").strip()
    for raw in re.split(r"(?<=[。！？!?；;])|[\n\r]+", text):
        clause = _strip_title_lead(raw).strip()
        if not clause or _TITLE_TIME_ONLY.match(clause + "，"):
            continue
        # 纯时间 / 纯口径分句跳过；第一个带事件主体的分句才作标题胚子
        filler = _TITLE_TIME_LEAD.sub("", clause).strip()
        if not filler or _TITLE_TIME_ONLY.match(filler + "，"):
            continue
        # 先按逗号 / 顿号 / 冒号 / 分号切开，取第一个不是纯时间的短句
        parts = [p.strip() for p in re.split(r"[，,、；;：:]", filler) if p.strip()]
        picked = ""
        for part in parts:
            part = _strip_title_lead(part).strip()
            if part and not _TITLE_TIME_ONLY.match(part + "，"):
                picked = part
                break
        if not picked:
            continue
        chars = list(picked)
        if len(chars) > 20:
            # 优先在 8–20 字之间的空格或轻标点处收尾；断不出完整短语才硬截 20 字
            cut = 0
            for i in range(min(20, len(chars)), 7, -1):
                if chars[i - 1] in " \t/·—-":
                    cut = i - 1
                    break
            picked = "".join(chars[:cut or 20])
        picked = _TITLE_TRAIL.sub("", picked).strip()
        if picked == "要闻" and str(brief or "").strip() == "今日要闻":
            return "今日要闻"
        if picked:
            return picked
    return "今日要闻"


def _title_needs_repair(title: str) -> bool:
    """异常标题：只是时间口径，或以逗号 / 顿号 / 冒号 / 分号收尾。"""
    text = str(title or "").strip()
    return not text or bool(_TITLE_TIME_ONLY.match(text)) or bool(re.search(r"[，,、；;：:]$", text))


def _repair_title_text(title: str, brief: str = "") -> str:
    """确定性清洗标题形状；剥完只剩时间口径时走 brief 语义兜底。"""
    text = _TITLE_TRAIL.sub("", str(title or "").strip()).strip()
    if not text or _TITLE_TIME_ONLY.match(text):
        text = _fallback_title(brief)
    return text or "今日要闻"
