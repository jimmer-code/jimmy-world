"""OpenRouter Decisions API (TypeSafe Jev) 客户端：并发、磁盘缓存、失败平滑降级。"""
from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import config
from .kit import log

# 4 个正交慢变量维度，各 5 档（Jev score 原语 0..4 → 映射到 1.0..5.0）
SCORE_DIMS = ("impact", "materiality", "durability", "market_impact")
CHINA_INVESTOR_DIM = "china_investor_impact"
_DIM_CRITERIA = {
    "impact": [
        "1 = local triviality: routine minor item with no wider consequence",
        "2 = notable regional, sector, or single-company development",
        "3 = significant national policy, major company or industry event",
        "4 = major geopolitical, macroeconomic, or market event affecting multiple countries",
        "5 = global systemic shock; reshapes great-power relations or an entire industry landscape",
    ],
    "materiality": [
        "1 = rumor, speculation, a verbal response to media reports, or a ceremonial/promotional state-media roundup with no concrete new decision, date, figure, or named action",
        "2 = statements, warnings, proposals, rhetoric only, or commemorative/state-media chorus coverage still lacking a concrete new decision, date, figure, or named action",
        "3 = preliminary policy, earnings release, draft agreement, or scheduled concrete move",
        "4 = formally effective sanctions, military strikes, key personnel change, or sharp market dislocation",
        "5 = landed major outcome, historic rupture, or major financial shock already in effect",
    ],
    "durability": [
        "1 = one-day noise that will be forgotten immediately",
        "2 = fades within days",
        "3 = stays relevant for weeks",
        "4 = sets a precedent or shifts policy/markets for months",
        "5 = breaks a multi-year precedent or has long-term irreversible consequences",
    ],
    "market_impact": [
        "1 = no visible market transmission",
        "2 = niche or single-company market move",
        "3 = sector-level or single-market repricing",
        "4 = cross-asset regional repricing or a hit to Chinese supply chains",
        "5 = sharp repricing across global equities/bonds/FX/commodities or China's core industry chains",
    ],
    CHINA_INVESTOR_DIM: [
        "1 = no plausible transmission to A-shares, HK stocks, RMB, or China-relevant commodities/macro",
        "2 = minor single-company or niche sector relevance for Chinese investors",
        "3 = notable A-share/HK sector move, domestic regulatory/industry policy, or regional macro signal",
        "4 = major A-share/HK index or capital-flow driver, PBOC/CSRC/State Council policy, Fed/US yield shift, or key commodity supply shock",
        "5 = systemic shock repricing China equities, RMB, Chinese/US rates, or core Chinese supply chains",
    ],
}
_DIM_INSTRUCTIONS = {
    "impact": "Rate ONLY the scale of real-world impact and consequences of this event, independent of how widely it is reported.",
    "materiality": (
        "Rate ONLY the degree of substantive action already taken: is this a landed concrete action/decision, "
        "or merely talk? Verbal responses to media reports, rhetoric, warnings and speculation score low; "
        "ceremonial or promotional state-media roundups lacking a concrete new decision, date, figure, or named action "
        "must score only 1-2; sanctions in force, strikes, signed deals, enacted policy, and major market dislocations score high."
    ),
    "durability": "Rate ONLY the persistence and precedent-setting nature of this event: how long will it still matter?",
    "market_impact": (
        "Rate ONLY the financial-market and China transmission: does it reprice global equities, bonds, FX, "
        "commodities, or Chinese core supply chains / A-share sectors?"
    ),
    CHINA_INVESTOR_DIM: (
        "Rate ONLY the transmission to assets and macro variables relevant to an investor in mainland China: "
        "A-shares, Hong Kong stocks, the RMB, Chinese/US rates, capital flows, and China-relevant commodities."
    ),
}
_BLIND_INSTRUCTION = (
    "Publication and outlet names are intentionally omitted. Rate the event itself from the text, "
    "not the reputation, reach, or authority of any media brand."
)
# 「对中国读者的重要性」视角（JW_JEV_LENS=china）：加在 impact / durability 维与成对校准上
_CHINA_LENS = (
    "Judge from the standpoint of a general reader in mainland China: consequences for China's economy, markets, "
    "policy, livelihoods, or foreign relations weigh as much as global consequences. A landed major national policy "
    "of China (State Council, PBOC, CSRC, NDRC, Politburo) is a national-level event of a major economy, not a regional item."
)
# 「中国投资者」视角（JW_JEV_LENS=investor，正式站与灰度运行脚本开启）：再加到 market_impact 维，且核心影响轴向市场传导倾斜
_INVESTOR_LENS = (
    "Judge from the standpoint of an investor in mainland China holding A-shares, Hong Kong stocks, RMB assets and "
    "commodities: what matters is how far and how long the event moves China's equity indices and sectors, the RMB, "
    "Chinese and US interest rates, capital flows, or commodity prices. Large A-share/Hong Kong index moves, PBOC/CSRC/"
    "State Council market or monetary policy, Fed and US yield shifts, and supply shocks to commodities China imports "
    "rank high; events with no plausible price transmission to these assets rank low, however symbolic. A repricing "
    "confined to another country's own currency, bonds or stocks (e.g. a cabinet change in another economy) also "
    "ranks low unless it clearly spills over into the assets above."
)
_LENS_TEXT = {"china": _CHINA_LENS, "investor": _INVESTOR_LENS}


def _lens(lens: str | None = None) -> str:
    return lens if lens is not None else config.JEV_LENS


def china_lens(lens: str | None = None) -> bool:
    """china / investor 视角都放宽涉华加成。"""
    return _lens(lens) in _LENS_TEXT


def lens_suffix(dim: str | None = None, lens: str | None = None) -> str:
    """当前视角追加到打分提示词的立场说明；dim=None 表示成对校准。"""
    active = _lens(lens)
    text = _LENS_TEXT.get(active)
    dims = ("impact", "durability", "market_impact") if active == "investor" else ("impact", "durability")
    return " " + text if text and (dim is None or dim in dims) else ""


def materiality_gate(materiality: float) -> float:
    """实质性门控：materiality < 2.6（口头回应/传闻/表态）按比例打折。"""
    if materiality >= 2.6:
        return 1.0
    if materiality <= 1.8:
        return 0.72
    return 0.72 + (materiality - 1.8) / 0.8 * 0.28


def weighted_importance(dims: dict, china_relevance: float = 0.0, lens: str | None = None) -> float:
    """4 维 1..5 → 0-100 慢变量重要性（含实质性门控与温和涉华加成），保留 1 位小数。

    market_impact 不当必考项：核心影响轴取事件影响与市场影响的较大值，仅两者都高时给小幅奖励，
    市场分低不倒扣非财经大事。Jev 5 档概率期望实测集中在 1.2..4.35，按 [1.2, 4.35] 拉伸到 0..100。
    涉华加成仅给实质事件：默认 china_relevance ≥ 0.70 时最多 +4；china / investor 视角放宽到 ≥ 0.60、最多 +8。
    investor 视角下事件影响高于市场影响时，普通事件核心轴只取两者均值；impact ≥ 3.8 且 materiality ≥ 3.5
    的重大落地事件保留 max(impact, market)。涉华加成给有市场传导的事件，也给高实质重大涉华政治/外交事件。
    """
    event_impact = float(dims.get("impact", 3.0))
    impact = event_impact
    materiality = float(dims.get("materiality", 3.0))
    durability = float(dims.get("durability", 3.0))
    market = float(dims.get("market_impact", dims.get("market", 3.0)))
    major_landed = event_impact >= 3.8 and materiality >= 3.5
    if _lens(lens) == "investor" and impact > market and not major_landed:
        impact = (impact + market) / 2
    eff_impact = max(1.0, min(5.0, max(impact, market) + 0.08 * max(0.0, min(impact, market) - 2.5)))
    raw = 0.45 * eff_impact + 0.30 * durability + 0.25 * materiality
    base = max(0.0, min(100.0, (raw - 1.2) / 3.15 * 100.0)) * materiality_gate(materiality)
    if china_lens(lens):
        # investor 视角：市场传导或高实质重大涉华政治/外交事件可加成；低影响国内小事仍受市场门槛约束
        major_china_event = china_relevance >= 0.70 and materiality >= 3.2 and event_impact >= 3.6
        investor_gate = market >= 2.5 or major_china_event
        if china_relevance >= 0.60 and materiality >= 2.6 and (_lens(lens) != "investor" or investor_gate):
            base += 8.0 * ((china_relevance - 0.60) / 0.40)
    elif china_relevance >= 0.70 and materiality >= 3.0:
        base += 4.0 * ((china_relevance - 0.70) / 0.30)
    return round(max(0.0, min(100.0, base)), 1)


def world_importance(dims: dict, *, sources_unique=2, intl_sources=1, single_bloc=False) -> float:
    """世界大事视角的确定性 0-100 分：高覆盖国际共识加分，单一官方阵营减分。"""
    im = float(dims.get("impact", 3.0))
    ma = float(dims.get("materiality", 3.0))
    du = float(dims.get("durability", 3.0))
    mk = float(dims.get("market_impact", dims.get("market", 3.0)))
    eff_im = max(im, min(mk, im + 0.4))
    eff_du = min(du, eff_im + 0.6)
    eff_ma = min(ma, eff_im + 0.6)
    raw = 0.55 * eff_im + 0.25 * eff_du + 0.20 * eff_ma
    floor = 0.88 if sources_unique >= 4 else 0.78
    mg = 1.0 if ma >= 2.4 else (floor if ma <= 1.8 else floor + (ma - 1.8) / 0.6 * (1.0 - floor))
    base = max(0.0, min(84.0, (raw - 1.2) / 3.50 * 84.0)) * mg
    src_bonus = 4.2 * math.log2(max(1, min(sources_unique, 24)) / 2.0) if sources_unique >= 2 else -10.0
    intl_bonus = 2.2 * math.log2(max(1, min(intl_sources, 16))) if intl_sources >= 2 else (-5.0 if intl_sources == 0 else 0.0)
    bloc_pen = -12.0 if single_bloc else 0.0
    return round(max(0.0, min(100.0, base + src_bonus + intl_bonus + bloc_pen)), 1)


def china_importance(dims: dict, china_relevance=0.0) -> float:
    """中国视角的确定性 0-100 分：以 china_investor_impact 为核心轴。"""
    ci = float(dims.get(CHINA_INVESTOR_DIM, dims.get("market_impact", dims.get("market", 3.0))))
    mk = float(dims.get("market_impact", dims.get("market", 3.0)))
    ma = float(dims.get("materiality", 3.0))
    du = float(dims.get("durability", 3.0))
    eff = max(1.0, min(5.0, ci + 0.08 * max(0.0, min(ci, mk) - 2.5)))
    inv_du = min(du, ci + 0.5)
    raw = 0.54 * eff + 0.21 * inv_du + 0.25 * ma
    base = max(0.0, min(100.0, (raw - 1.2) / 3.15 * 100.0)) * materiality_gate(ma)
    if china_relevance >= 0.60 and ma >= 2.6 and ci >= 2.6:
        base += 8.0 * ((china_relevance - 0.60) / 0.40)
    return round(max(0.0, min(100.0, base)), 1)


class JevClient:
    def __init__(self, *, api_key: str | None = None, base_url: str | None = None,
                 model: str | None = None, cache_dir: str | Path | None = None):
        self._explicit_key = api_key
        self.base_url = base_url or config.JEV_BASE_URL
        self.model = model or config.JEV_MODEL
        self.cache_dir = Path(cache_dir or config.JEV_CACHE_DIR)
        self.calls = self.cache_hits = self.failures = 0
        self._lock = threading.Lock()

    @property
    def api_key(self) -> str:
        raw = self._explicit_key if self._explicit_key is not None else os.environ.get(config.OPENROUTER_API_KEY_ENV, "")
        return (raw or "").strip()

    def available(self) -> bool:
        return bool(self.api_key)

    def _key(self, state: str, questions: dict) -> Path:
        digest = hashlib.sha256(json.dumps(
            {"model": self.model, "state": state, "questions": questions},
            ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        return self.cache_dir / f"{digest}.json"

    @staticmethod
    def _parse(payload) -> dict:
        if isinstance(payload, str):
            body = payload.strip().removeprefix("```json").removesuffix("```").strip()
            try:
                return JevClient._parse(json.loads(body))
            except (ValueError, json.JSONDecodeError):
                return {}
        if isinstance(payload, list):
            return JevClient._parse(payload[0]) if payload else {}
        if not isinstance(payload, dict):
            return {}
        for key in ("answers", "result", "decision", "answer", "output", "data", "decisions"):
            if key not in payload:
                continue
            value = payload[key]
            if isinstance(value, dict):
                return value
            if isinstance(value, list) and value:
                return JevClient._parse(value[0])
            if isinstance(value, str):
                try:
                    return JevClient._parse(json.loads(value))
                except ValueError:
                    pass
        return payload

    def decide(self, state: str, questions: dict, tag: str = "") -> dict:
        path = self._key(state, questions)
        if path.exists():
            try:
                cached = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(cached, dict) and cached:
                    with self._lock:
                        self.cache_hits += 1
                    return cached
            except (OSError, ValueError):
                pass
        key = self.api_key
        if not key:
            return {}
        body = json.dumps({"model": self.model, "state": state, "questions": questions}, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.base_url, method="POST", data=body,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                     "HTTP-Referer": "https://world.acity.me", "X-Title": "jimmy-world"},
        )
        last_err = None
        for attempt in range(3):
            with self._lock:
                self.calls += 1
            try:
                with urllib.request.urlopen(request, timeout=config.JEV_TIMEOUT) as response:
                    result = self._parse(json.loads(response.read().decode("utf-8")))
                if result:
                    try:
                        self.cache_dir.mkdir(parents=True, exist_ok=True)
                        tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
                        tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
                        tmp.replace(path)
                    except OSError:
                        pass
                return result
            except urllib.error.HTTPError as exc:
                last_err = f"HTTP {exc.code}"
                if exc.code != 429 and exc.code < 500:
                    break
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
            if attempt < 2:
                time.sleep(0.5 * (attempt + 1))
        with self._lock:
            self.failures += 1
        if tag:
            log(f"  [jev] {tag} 失败（{last_err}），降级处理")
        return {}

    @staticmethod
    def _prob(value, default: float = 0.5) -> float:
        if isinstance(value, dict):
            for key in ("noul", "probability", "prob", "value", "score"):
                if key in value:
                    value = value[key]
                    break
        if isinstance(value, bool):
            return 1.0 if value else 0.0
        try:
            num = float(value)
        except (TypeError, ValueError):
            return default
        return num / 100.0 if num > 1.0 else max(0.0, min(1.0, num))

    @staticmethod
    def _importance(value) -> tuple[str, float]:
        """将 Jev score 原语（0..3）或文本档位转为 (label, 0..10 连续分)。"""
        labels = ("low", "medium", "high", "critical")
        if isinstance(value, dict):
            raw_score = value.get("score")
            if raw_score is None:
                raw_score = value.get("position")
            if isinstance(raw_score, (int, float)):
                clamped = max(0.0, min(3.0, float(raw_score)))
                return labels[min(3, int(round(clamped)))], round(3.0 + clamped * (7.0 / 3.0), 2)
            if isinstance(value.get("choice"), str):
                value = value["choice"]
        if isinstance(value, str) and value.strip().lower() in ("low", "medium", "high", "critical"):
            low = value.strip().lower()
            return low, {"low": 4.0, "medium": 6.0, "high": 8.0, "critical": 9.8}[low]
        if isinstance(value, (int, float)):
            clamped = max(0.0, min(3.0, float(value)))
            return labels[min(3, int(round(clamped)))], round(3.0 + clamped * (7.0 / 3.0), 2)
        return "medium", 6.0

    @staticmethod
    def _score5(value) -> float | None:
        """Jev score 原语（5 档 0..4）→ 1.0..5.0 连续期望值（2 位小数）。解析不了返回 None。"""
        if isinstance(value, dict):
            raw = value.get("score")
            if raw is None:
                raw = value.get("position")
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                return round(1.0 + max(0.0, min(4.0, float(raw))), 2)
            if isinstance(value.get("choice"), str):
                value = value["choice"]
            elif isinstance(value.get("value"), (int, float)):
                value = value["value"]
        if isinstance(value, str):
            low = value.strip().lower()
            mapping = {"1": 1.0, "2": 2.0, "3": 3.0, "4": 4.0, "5": 5.0, "trivial": 1.0, "minor": 1.8,
                       "low": 1.8, "moderate": 3.0, "medium": 3.0, "major": 4.0, "high": 4.0, "critical": 5.0}
            if low in mapping:
                return mapping[low]
            try:
                value = float(low)
            except ValueError:
                return None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            num = float(value)
            return round(1.0 + num, 2) if 0.0 <= num <= 4.0 else round(max(1.0, min(5.0, num)), 2)
        return None

    def adjudicate_merge(self, rep_a: str, rep_b: str) -> float:
        result = self.decide(
            f"Report A: {rep_a[:450]}\nReport B: {rep_b[:450]}",
            {"same_event": {"type": "noul", "instructions": (
                "Do Report A and Report B describe the exact same specific news event "
                "(same concrete incident, decision, or announcement), rather than two separate "
                "events that merely share a broad topic, country, or company?")}},
            "merge",
        )
        for key in ("same_event", "noul", "merge", "is_same"):
            if key in result:
                return self._prob(result[key], 0.0)
        return 0.0

    def adjudicate_merges(self, pairs: list[tuple[int, int, str, str]]) -> dict[tuple[int, int], float]:
        """并发仲裁灰区簇对。"""
        if not pairs or not self.available():
            return {}
        out: dict[tuple[int, int], float] = {}
        with ThreadPoolExecutor(max_workers=max(1, config.JEV_CONCURRENCY)) as pool:
            futures = {pool.submit(self.adjudicate_merge, rep_a, rep_b): (a, b) for a, b, rep_a, rep_b in pairs}
            for future in as_completed(futures):
                try:
                    out[futures[future]] = future.result()
                except Exception:
                    out[futures[future]] = 0.0
        return out

    @staticmethod
    def _label(importance_score: float) -> str:
        if importance_score >= 9.7:  # 新量程下仅近乎全维度拉满的系统性冲击
            return "critical"
        return "high" if importance_score >= 7.0 else "medium" if importance_score >= 5.0 else "low"

    @staticmethod
    def _assemble(dims: dict, real: float, moving: float, china_rel: float) -> dict:
        imp_score = round(3.0 + weighted_importance(dims, china_relevance=china_rel) / 100.0 * 7.0, 2)
        return {"is_real_news": real, "market_moving": moving, "china_relevance": china_rel, **dims,
                "importance": JevClient._label(imp_score), "importance_score": imp_score}

    def score_clusters(self, clusters, items) -> list[dict]:
        """一次 decide() 并行评估 4 个世界维度 + 中国投资者原子分 + is_real_news / china_relevance。"""
        questions = {
            "is_real_news": {"type": "noul", "instructions": (
                "Is this a genuine hard news event (geopolitics, policy, macro economy, financial market, "
                "major tech/science, disaster) rather than opinion/commentary, sports, celebrity, PR, or trivial local crime? "
                "Treat ceremonial or promotional state-media roundups lacking a concrete new decision, date, figure, "
                "or named action as PR rather than genuine hard news.")},
            "china_relevance": {"type": "noul", "instructions": (
                "Is this event directly relevant to China, Chinese markets/A-shares, Chinese policy, or major Chinese companies?")},
        }
        unlensed = config.JEV_LENS in ("", "global", "dual")
        for dim in SCORE_DIMS:
            questions[dim] = {
                "type": "score",
                "instructions": _BLIND_INSTRUCTION + " " + _DIM_INSTRUCTIONS[dim] + ("" if unlensed else lens_suffix(dim)),
                "criteria": _DIM_CRITERIA[dim],
            }
        questions[CHINA_INVESTOR_DIM] = {
            "type": "score",
            "instructions": _BLIND_INSTRUCTION + " " + _DIM_INSTRUCTIONS[CHINA_INVESTOR_DIM] + " " + _INVESTOR_LENS,
            "criteria": _DIM_CRITERIA[CHINA_INVESTOR_DIM],
        }

        def one(index, cluster):
            lines = []
            for i in cluster.get("ids", [])[:6]:
                it, summary = items[i], str(items[i].get("summary") or "")[:120]
                lines.append(f"{it.get('title', '')}" + (f" — {summary}" if summary else ""))
            result = self.decide("\n".join(lines)[:1200], questions, f"score-{index}") if self.available() else {}
            if not result:
                return index, None
            parsed = {dim: self._score5(result.get(dim)) for dim in (*SCORE_DIMS, CHINA_INVESTOR_DIM)}
            base_parsed = {dim: parsed[dim] for dim in SCORE_DIMS}
            if all(v is None for v in base_parsed.values()) and result.get("importance") is not None:
                # 旧版单维 importance 响应（含旧缓存）：折算成 1..5 填充 4 维
                _, imp10 = self._importance(result["importance"])
                dims = {dim: round(1.0 + (imp10 - 3.0) / 7.0 * 4.0, 2) for dim in SCORE_DIMS}
            else:
                present = [v for v in base_parsed.values() if v is not None]
                fill = round(sum(present) / len(present), 2) if present else 3.0
                dims = {dim: (base_parsed[dim] if base_parsed[dim] is not None else fill) for dim in SCORE_DIMS}
            dims[CHINA_INVESTOR_DIM] = parsed[CHINA_INVESTOR_DIM] if parsed[CHINA_INVESTOR_DIM] is not None else dims["market_impact"]
            return index, self._assemble(
                dims, self._prob(result.get("is_real_news"), 0.5),
                self._prob(result.get("market_moving"), (dims["market_impact"] - 1) / 4),
                self._prob(result.get("china_relevance"), 0.2))

        out: list[dict | None] = [None] * len(clusters)
        if self.available() and clusters:
            with ThreadPoolExecutor(max_workers=max(1, config.JEV_CONCURRENCY)) as pool:
                futures = [pool.submit(one, i, c) for i, c in enumerate(clusters)]
                for future in as_completed(futures):
                    try:
                        i, value = future.result()
                        out[i] = value
                    except Exception:
                        pass
        for i, cluster in enumerate(clusters):
            if out[i] is None:
                # 无 key / 单次失败：启发式降级，仍产出完整 4 维数值
                sources = cluster.get("sources_n", 0)
                real = min(1.0, 0.28 + min(sources, 5) * 0.12
                           + max(0.0, 1.0 - float(cluster.get("min_hours_ago", 24)) / 24.0) * 0.30)
                level = 1.0 + real * 3.2
                dims = {
                    "impact": round(level, 2),
                    "materiality": round(min(5.0, 1.6 + min(sources, 5) * 0.55 + (0.3 if cluster.get("has_zh") else 0.0)), 2),
                    "durability": round(min(5.0, level * 0.85 + (0.4 if sources >= 3 else 0.0)), 2),
                    "market_impact": round(min(5.0, level * 0.8 + (0.6 if cluster.get("is_china_hint") else 0.0)), 2),
                }
                dims[CHINA_INVESTOR_DIM] = dims["market_impact"]
                out[i] = self._assemble(dims, real, min(1.0, (dims["market_impact"] - 1) / 4),
                                        0.75 if cluster.get("is_china_hint") else 0.15)
        return out

    # ---------------------------------------------------------------- 成对校准
    def compare_pair(self, text_a: str, text_b: str, *, lens: str | None = None) -> float:
        """A 比 B 更具实质重要性的概率 0..1；无 key / 失败返回 0.5。"""
        if not self.available():
            return 0.5
        result = self.decide(
            f"Event A: {text_a[:400]}\nEvent B: {text_b[:400]}",
            {"a_more_important": {"type": "noul", "instructions": (
                "Which event is itself more substantively important for global affairs or financial markets? "
                "Prioritize landed concrete actions (sanctions in force, military strikes, signed deals, "
                "enacted policy, major market dislocations) over pure verbal responses, rhetoric, warnings, "
                "or speculation. Answer true if Event A is the more substantively important one." + lens_suffix(lens=lens))}},
            "pair",
        )
        for key in ("a_more_important", "noul", "answer", "decision"):
            if key not in result:
                continue
            value = result[key]
            if isinstance(value, dict) and isinstance(value.get("choice"), str):
                choice = value["choice"].strip().upper()
                if choice.startswith("A"):
                    return 1.0
                if choice.startswith("B"):
                    return 0.0
            return self._prob(value, 0.5)
        return 0.5

    def calibrate_top_pairs(self, candidates, *, max_pairs: int = config.JEV_PAIR_CAP,
                            span: float = 6.0, lens: str | None = None) -> list[float]:
        """对头部候选做轻量成对比较，返回每个候选的有界校准偏移 [-span, +span]。

        candidates 里每项是带 "text" 键的 dict 或直接是文本。每对交换 A/B 位置各测一次消除位置偏差；
        胜率经 Beta(2,2) 平滑后映射到偏移量。无 key 返回全 0。
        """
        n = min(len(candidates), 10)
        offsets = [0.0] * len(candidates)
        if n < 2 or not self.available():
            return offsets
        texts = [(c.get("text") if isinstance(c, dict) else str(c)) or "" for c in candidates[:n]]
        pairs = ([(i, i + 1) for i in range(n - 1)] + [(i, i + 2) for i in range(n - 2)])[: max(0, max_pairs)]
        wins, games = [0.0] * n, [0] * n
        with ThreadPoolExecutor(max_workers=max(1, config.JEV_CONCURRENCY)) as pool:
            futures = {pool.submit(self._compare_pair_debiased, texts[i], texts[j], lens=lens): (i, j) for i, j in pairs}
            for future in as_completed(futures):
                i, j = futures[future]
                try:
                    p_i = future.result()
                except Exception:
                    p_i = 0.5
                wins[i] += p_i
                wins[j] += 1.0 - p_i
                games[i] += 1
                games[j] += 1
        for i in range(n):
            if games[i]:
                win_rate = (wins[i] + 1.0) / (games[i] + 2.0)  # Beta 先验平滑
                offsets[i] = round(max(-span, min(span, (win_rate - 0.5) * 2 * span)), 2)
        return offsets

    def _compare_pair_debiased(self, text_i: str, text_j: str, *, lens: str | None = None) -> float:
        """同一对交换 A/B 位置各测一次，返回 i 胜的去偏概率。"""
        if lens is None:
            return (self.compare_pair(text_i, text_j) + (1.0 - self.compare_pair(text_j, text_i))) / 2.0
        return (self.compare_pair(text_i, text_j, lens=lens) + (1.0 - self.compare_pair(text_j, text_i, lens=lens))) / 2.0


_default = JevClient()
available = _default.available
decide = _default.decide
adjudicate_merge = _default.adjudicate_merge
score_clusters = _default.score_clusters
compare_pair = _default.compare_pair
calibrate_top_pairs = _default.calibrate_top_pairs
