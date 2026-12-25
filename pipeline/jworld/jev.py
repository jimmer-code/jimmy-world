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
        "2 = routine single-company or single-bank equity offering, filing, or niche sector item with limited systemic spillover",
        "3 = notable A-share/HK sector move, domestic regulatory/industry policy, or regional macro signal",
        "4 = major China macro/geopolitical shock (e.g. US-China trade truce extension or tariff escalation, US AI chip legislation/export controls), PBOC/CSRC/State Council policy, Fed/US yield shift, or key commodity supply shock",
        "5 = systemic shock repricing China equities, RMB, Chinese/US rates, or core Chinese tech/energy/supply chains across the market",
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
    base = max(0.0, min(84.0, (raw - 1.2) / 3.20 * 84.0)) * mg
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
    base = max(0.0, min(100.0, (raw - 1.2) / 2.90 * 100.0)) * materiality_gate(ma)
    if china_relevance >= 0.60 and ma >= 2.6 and ci >= 2.6:
        base += 8.0 * ((china_relevance - 0.60) / 0.40)
    return round(max(0.0, min(100.0, base)), 1)


ARTICLE_TYPE_CRITERIA = {
    "single_hard_news": "single concrete hard-news event, policy enactment, geopolitical move, or major market shock",
    "multi_topic_digest": "roundup, pre-market briefing, or multi-item digest combining multiple unrelated items (e.g. 美股盘前, 早报, 要闻汇总)",
    "commentary_opinion": "opinion piece, editorial, media commentary, or retrospective analysis commenting on an already-known event (e.g. 媒体：XX实为新瓶装旧酒)",
    "routine_admin_or_corp": "routine corporate financing completion, single-company filing, single-ETF/single-fund turnover or inflow flash, or periodic administrative statistic readout with limited systemic impact",
    "pr_or_noise": "ceremonial state-media promotion, sports, celebrity, or trivial local item",
}
_RELATION_CRITERIA = {
    "duplicate_or_subset": "Report A and Report B describe the same specific news event, or one report is a subset, update, or recap of the same concrete event.",
    "distinct_related": "Report A and Report B are distinct news events that merely share a broad topic, country, company, or ongoing theme.",
    "unrelated": "Report A and Report B cover unrelated events.",
}
_GROUNDING_CRITERIA = {
    "faithful": "Core event, key actors, and direction match the source headlines/excerpts (extra details or figures from full articles are expected and acceptable).",
    "minor_extrapolation": "Core event matches the sources, with mild background interpretation or contextual framing.",
    "hallucinated_or_wrong": "Contradicts the source headlines, swaps countries/entities/officials, or fabricates a major unstated deal, policy, or reversal.",
}
_DELTA_CRITERIA = {
    "material_development": "The current story reports a concrete new action, decision, figure, escalation, or reversal beyond the previous edition.",
    "same_unchanged": "The current story essentially repeats the same facts or state already covered in the previous edition.",
}
_PHOTO_CRITERIA = {
    "editorial_photo": "A clean, real editorial news photograph suitable as a story thumbnail.",
    "logo_or_banner": "A corporate logo, graphic banner, text-heavy card, screenshot, or promotional poster.",
    "broken_or_cluttered": "A corrupt, blank, blurry, heavily watermarked, or visually cluttered unusable image.",
}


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

    def _key(self, state: str | list | dict, questions: dict) -> Path:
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

    def decide(self, state: str | list | dict, questions: dict, tag: str = "") -> dict:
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
    def _choice(value) -> tuple[str | None, dict[str, float], float]:
        """解析 Jev choice 原语 → (choice_key, normalized_probs_dict, confidence)。"""
        if isinstance(value, str):
            key = value.strip()
            return (key, {key: 1.0}, 1.0) if key else (None, {}, 0.0)
        if not isinstance(value, dict):
            return None, {}, 0.0
        raw_choice = value.get("choice")
        choice_key = raw_choice.strip() if isinstance(raw_choice, str) and raw_choice.strip() else None
        raw_probs = value.get("probabilities") or value.get("probs") or value.get("distribution")
        probs: dict[str, float] = {}
        if isinstance(raw_probs, dict):
            for k, v in raw_probs.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0:
                    probs[str(k)] = float(v)
            total = sum(probs.values())
            if total > 0:
                probs = {k: round(v / total, 4) for k, v in probs.items()}
            else:
                probs = {}
        if choice_key is None and probs:
            choice_key = max(probs, key=probs.get)
        elif choice_key is not None and not probs:
            probs = {choice_key: 1.0}
        raw_conf = value.get("confidence")
        if isinstance(raw_conf, (int, float)) and not isinstance(raw_conf, bool) and math.isfinite(raw_conf):
            conf = max(0.0, min(1.0, float(raw_conf) / 100.0 if raw_conf > 1.0 else float(raw_conf)))
        elif choice_key is not None and probs:
            conf = probs.get(choice_key, max(probs.values()))
        else:
            conf = 1.0 if choice_key else 0.0
        return choice_key, probs, round(conf, 4)

    @staticmethod
    def _score4(value, default: float = 2.5) -> float:
        """Jev score 原语（4 档 0..3）→ 1.0..4.0 连续期望值。"""
        if isinstance(value, dict):
            raw = value.get("score")
            if raw is None:
                raw = value.get("position")
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                return round(1.0 + max(0.0, min(3.0, float(raw))), 2)
            value = value.get("value", value.get("choice"))
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            num = float(value)
            return round(1.0 + num, 2) if 0.0 <= num <= 3.0 else round(max(1.0, min(4.0, num)), 2)
        return default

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
            {"same_event": {
                "type": "noul",
                "instructions": (
                    "Do Report A and Report B describe the exact same specific news event "
                    "(same concrete incident, decision, or announcement), rather than two separate "
                    "events that merely share a broad topic, country, or company?"),
                "criteria": {
                    "true": "Same concrete incident, decision, filing, or announcement.",
                    "false": "Two separate events that only share a broad theme, country, or entity.",
                },
            }},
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

    def adjudicate_relation(self, rep_a: str, rep_b: str) -> dict:
        """子集感知的语义关系判定：duplicate_or_subset / distinct_related / unrelated。"""
        result = self.decide(
            f"Report A: {rep_a[:450]}\nReport B: {rep_b[:450]}",
            {"relation": {
                "type": "choice",
                "instructions": (
                    "Classify the relationship between Report A and Report B. Treat one report that is "
                    "a subset, follow-up recap, or narrower angle of the exact same concrete event as duplicate_or_subset."),
                "criteria": _RELATION_CRITERIA,
            }},
            "relation",
        )
        if not result:
            return {"relation": "unrelated", "probs": {}, "p_dup": 0.0}
        if "relation" in result:
            rel, probs, _ = self._choice(result["relation"])
            rel = rel if rel in _RELATION_CRITERIA else "unrelated"
            p_dup = probs.get("duplicate_or_subset", 1.0 if rel == "duplicate_or_subset" else 0.0)
            return {"relation": rel, "probs": probs, "p_dup": round(max(0.0, min(1.0, p_dup)), 4)}
        for key in ("same_event", "noul", "merge", "is_same"):
            if key in result:
                p_dup = round(self._prob(result[key], 0.0), 4)
                return {
                    "relation": "duplicate_or_subset" if p_dup >= 0.5 else "unrelated",
                    "probs": {"duplicate_or_subset": p_dup, "unrelated": round(1.0 - p_dup, 4)},
                    "p_dup": p_dup,
                }
        return {"relation": "unrelated", "probs": {}, "p_dup": 0.0}

    def adjudicate_relations(self, pairs: list[tuple[int, int, str, str]]) -> dict[tuple[int, int], dict]:
        """并发执行子集感知语义关系判定。"""
        if not pairs or not self.available():
            return {}
        out: dict[tuple[int, int], dict] = {}
        with ThreadPoolExecutor(max_workers=max(1, config.JEV_CONCURRENCY)) as pool:
            futures = {pool.submit(self.adjudicate_relation, rep_a, rep_b): (a, b) for a, b, rep_a, rep_b in pairs}
            for future in as_completed(futures):
                try:
                    out[futures[future]] = future.result()
                except Exception:
                    out[futures[future]] = {"relation": "unrelated", "probs": {}, "p_dup": 0.0}
        return out

    @staticmethod
    def _label(importance_score: float) -> str:
        if importance_score >= 9.7:  # 新量程下仅近乎全维度拉满的系统性冲击
            return "critical"
        return "high" if importance_score >= 7.0 else "medium" if importance_score >= 5.0 else "low"

    @staticmethod
    def _assemble(dims: dict, real: float, moving: float, china_rel: float,
                  article_type: str = "single_hard_news", article_type_conf: float = 0.0,
                  article_type_probs: dict[str, float] | None = None, confidence: float = 0.0) -> dict:
        imp_score = round(3.0 + weighted_importance(dims, china_relevance=china_rel) / 100.0 * 7.0, 2)
        return {
            "is_real_news": real, "market_moving": moving, "china_relevance": china_rel, **dims,
            "importance": JevClient._label(imp_score), "importance_score": imp_score,
            "article_type": article_type, "article_type_conf": article_type_conf,
            "article_type_probs": dict(article_type_probs) if article_type_probs else {},
            "confidence": confidence,
        }

    def score_clusters(self, clusters, items) -> list[dict]:
        """一次 decide() 并行评估 4 个世界维度 + 中国投资者原子分 + is_real_news / china_relevance / article_type。"""
        questions = {
            "is_real_news": {
                "type": "noul",
                "instructions": (
                    "Is this a genuine hard news event (geopolitics, policy, macro economy, financial market, "
                    "major tech/science, disaster) rather than opinion/commentary, sports, celebrity, PR, or trivial local crime? "
                    "Treat ceremonial or promotional state-media roundups lacking a concrete new decision, date, figure, "
                    "or named action as PR rather than genuine hard news."),
                "criteria": {
                    "true": "Concrete hard-news event with new facts, decisions, figures, or market impact.",
                    "false": "Opinion/commentary, multi-topic digest, ceremonial state-media promotion, sports, celebrity, PR, or trivial local item.",
                },
            },
            "china_relevance": {
                "type": "noul",
                "instructions": (
                    "Is this event directly relevant to China, Chinese markets/A-shares, Chinese policy, or major Chinese companies?"),
                "criteria": {
                    "true": "Directly affects China, A-shares/HK stocks, RMB, Chinese policy, or major Chinese firms/supply chains.",
                    "false": "No direct or material tie to China, its markets, policy, or major Chinese firms.",
                },
            },
            "article_type": {
                "type": "choice",
                "instructions": _BLIND_INSTRUCTION + " Classify the primary editorial type of this cluster.",
                "criteria": ARTICLE_TYPE_CRITERIA,
            },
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
            atype, aprobs, aconf = self._choice(result.get("article_type"))
            if atype not in ARTICLE_TYPE_CRITERIA:
                atype, aprobs, aconf = "single_hard_news", {}, 0.0
            score_confs = [
                max(0.0, min(1.0, float(raw["confidence"]) / 100.0 if raw["confidence"] > 1.0 else float(raw["confidence"])))
                for dim in (*SCORE_DIMS, CHINA_INVESTOR_DIM)
                if isinstance((raw := result.get(dim)), dict)
                and isinstance(raw.get("confidence"), (int, float))
                and not isinstance(raw.get("confidence"), bool)
            ]
            mean_conf = round(sum(score_confs) / len(score_confs), 4) if score_confs else 0.0
            return index, self._assemble(
                dims, self._prob(result.get("is_real_news"), 0.5),
                self._prob(result.get("market_moving"), (dims["market_impact"] - 1) / 4),
                self._prob(result.get("china_relevance"), 0.2),
                article_type=atype, article_type_conf=aconf,
                article_type_probs=aprobs, confidence=mean_conf)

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
        """A 比 B 更具实质重要性的对称概率 pA + 0.5*pTie ∈ [0, 1]；无 key / 失败返回 0.5。"""
        if not self.available():
            return 0.5
        result = self.decide(
            f"Event A: {text_a[:400]}\nEvent B: {text_b[:400]}",
            {"more_important": {
                "type": "choice",
                "instructions": (
                    "Which event is itself more substantively important for global affairs or financial markets? "
                    "Prioritize landed concrete actions (sanctions in force, military strikes, signed deals, "
                    "enacted policy, major market dislocations) over pure verbal responses, rhetoric, warnings, "
                    "or speculation. Choose A if Event A is more important, B if Event B is more important, "
                    "or tie if roughly equal." + lens_suffix(lens=lens)),
                "criteria": {
                    "A": "Event A is clearly more substantively important than Event B.",
                    "B": "Event B is clearly more substantively important than Event A.",
                    "tie": "Event A and Event B are roughly comparable in substantive importance.",
                },
            }},
            "pair",
        )
        if "more_important" in result:
            choice, probs, _ = self._choice(result["more_important"])
            if probs:
                norm = {k.strip().lower(): v for k, v in probs.items()}
                p_a = norm.get("a", 0.0)
                p_tie = norm.get("tie", 0.0)
                if "a" in norm or "b" in norm or "tie" in norm:
                    return round(max(0.0, min(1.0, p_a + 0.5 * p_tie)), 4)
            if choice:
                low = choice.strip().lower()
                if low == "a":
                    return 1.0
                if low == "b":
                    return 0.0
                if low == "tie":
                    return 0.5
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
                            span: float = 12.0, lens: str | None = None) -> list[float]:
        """对头部 Top 15 候选做轻量成对比较，返回每个候选的有界校准偏移 [-span, +span]。

        candidates 里每项是带 "text" 键的 dict 或直接是文本。每对交换 A/B 位置各测一次消除位置偏差；
        胜率经 Beta(2,2) 平滑后映射到偏移量。无 key 返回全 0。
        """
        n = min(len(candidates), 15)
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

    # ---------------------------------------------------------------- 下游共享审计/增量/图片筛查
    def audit_story(self, source_block: str, card: dict) -> dict:
        """单次并发 decide() 审计成卡质量：事实支撑度、接地等级、单事件标题洁净度、编辑价值。"""
        if not self.available():
            return {}
        card_text = (
            f"Title: {card.get('title', '')}\n"
            f"Brief: {card.get('brief', '')}\n"
            f"Why: {card.get('why', '')}\n"
            f"Market reaction: {card.get('market_reaction', '')}\n"
            f"Watch next: {card.get('watch_next', '')}"
        )
        state = f"Card:\n{card_text[:1000]}\n\nSources:\n{source_block[:2400]}"
        questions = {
            "facts_supported": {
                "type": "noul",
                "instructions": (
                    "Note that Sources are headlines/excerpts while the writer also read full articles. "
                    "Are the card's core event, key actors, and direction consistent with the Sources, "
                    "without contradicting them, swapping actors/countries, or fabricating an unrelated major outcome?"
                ),
                "criteria": {
                    "true": "Core event, actors, and direction align with the Sources (additional figures/details from full articles are fine).",
                    "false": "Contradicts the Sources, swaps countries/officials/entities, or fabricates a major unstated action or outcome.",
                },
            },
            "grounding_grade": {
                "type": "choice",
                "instructions": "Grade how faithfully the card adheres to the Sources.",
                "criteria": _GROUNDING_CRITERIA,
            },
            "clean_single_event_title": {
                "type": "noul",
                "instructions": "Is the card title cleanly focused on a single concrete news event without roundup framing or clickbait?",
                "criteria": {
                    "true": "Crisp, factual headline describing one specific event.",
                    "false": "Multi-topic mashup, vague commentary/digest label, or sensationalized phrasing.",
                },
            },
            "editorial_value": {
                "type": "score",
                "instructions": "Rate the reader-facing clarity and editorial value of this story card.",
                "criteria": [
                    "1 = unusable, confusing, or trivial noise",
                    "2 = thin or redundant summary with weak reader takeaway",
                    "3 = clear, accurate, useful briefing item",
                    "4 = crisp, high-signal, well-grounded news card",
                ],
            },
        }
        result = self.decide(state, questions, "audit")
        if not result:
            return {}
        grade, grade_probs, _ = self._choice(result.get("grounding_grade"))
        grade = grade if grade in _GROUNDING_CRITERIA else "minor_extrapolation"
        return {
            "facts_supported": round(self._prob(result.get("facts_supported"), 0.5), 4),
            "grounding_grade": grade,
            "grounding_probs": grade_probs,
            "clean_title": round(self._prob(result.get("clean_single_event_title"), 0.5), 4),
            "editorial_value": self._score4(result.get("editorial_value"), 2.5),
        }

    def audit_stories(self, jobs: list[tuple[int, str, dict]]) -> dict[int, dict]:
        """并发审计多张故事卡。"""
        if not jobs or not self.available():
            return {}
        out: dict[int, dict] = {}
        with ThreadPoolExecutor(max_workers=max(1, config.JEV_CONCURRENCY)) as pool:
            futures = {pool.submit(self.audit_story, src, card): sid for sid, src, card in jobs}
            for future in as_completed(futures):
                try:
                    res = future.result()
                except Exception:
                    res = {}
                if res:
                    out[futures[future]] = res
        return out

    def adjudicate_delta(self, prev_text: str, curr_text: str) -> dict:
        """跨版次增量判定：material_development vs same_unchanged。"""
        if not self.available():
            return {}
        result = self.decide(
            f"Previous edition:\n{prev_text[:600]}\n\nCurrent edition:\n{curr_text[:600]}",
            {"edition_delta": {
                "type": "choice",
                "instructions": "Does the current edition report a material new development compared with the previous edition?",
                "criteria": _DELTA_CRITERIA,
            }},
            "delta",
        )
        if not result:
            return {}
        delta, probs, _ = self._choice(result.get("edition_delta"))
        delta = delta if delta in _DELTA_CRITERIA else "same_unchanged"
        p_dev = probs.get("material_development", 1.0 if delta == "material_development" else 0.0)
        return {"delta": delta, "p_dev": round(max(0.0, min(1.0, p_dev)), 4), "probs": probs}

    def adjudicate_deltas(self, jobs: list[tuple[int, str, str]]) -> dict[int, dict]:
        """并发执行跨版次增量判定。"""
        if not jobs or not self.available():
            return {}
        out: dict[int, dict] = {}
        with ThreadPoolExecutor(max_workers=max(1, config.JEV_CONCURRENCY)) as pool:
            futures = {pool.submit(self.adjudicate_delta, prev, curr): sid for sid, prev, curr in jobs}
            for future in as_completed(futures):
                try:
                    res = future.result()
                except Exception:
                    res = {}
                if res:
                    out[futures[future]] = res
        return out

    def screen_image(self, jpeg_b64: str, caption: str = "") -> dict:
        """多模态缩略图质量筛查：editorial_photo / logo_or_banner / broken_or_cluttered。"""
        if not self.available() or not jpeg_b64:
            return {}
        state = [
            {"type": "text", "text": f"Candidate news thumbnail. {caption}"[:240]},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{jpeg_b64}"}},
        ]
        result = self.decide(
            state,
            {"photo_quality": {
                "type": "choice",
                "instructions": "Classify whether this candidate image is a clean editorial news photo suitable for a story card thumbnail.",
                "criteria": _PHOTO_CRITERIA,
            }},
            "image",
        )
        if not result:
            return {}
        quality, probs, conf = self._choice(result.get("photo_quality"))
        quality = quality if quality in _PHOTO_CRITERIA else "broken_or_cluttered"
        return {"quality": quality, "probs": probs, "confidence": conf}


_default = JevClient()
available = _default.available
decide = _default.decide
adjudicate_merge = _default.adjudicate_merge
score_clusters = _default.score_clusters
compare_pair = _default.compare_pair
calibrate_top_pairs = _default.calibrate_top_pairs
