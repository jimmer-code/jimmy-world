"""OpenRouter Decisions API (TypeSafe Jev) 客户端：并发、磁盘缓存、失败平滑降级。"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import config

# 4 个正交慢变量维度，各 5 档（Jev score 原语 0..4 → 映射到 1.0..5.0）
SCORE_DIMS = ("impact", "materiality", "durability", "market_impact")

_DIM_CRITERIA = {
    "impact": [
        "1 = local triviality: routine minor item with no wider consequence",
        "2 = notable regional, sector, or single-company development",
        "3 = significant national policy, major company or industry event",
        "4 = major geopolitical, macroeconomic, or market event affecting multiple countries",
        "5 = global systemic shock; reshapes great-power relations or an entire industry landscape",
    ],
    "materiality": [
        "1 = rumor, speculation, or a verbal response to media reports",
        "2 = statements, warnings, proposals, or rhetoric only",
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
}

_DIM_INSTRUCTIONS = {
    "impact": "Rate ONLY the scale of real-world impact and consequences of this event, independent of how widely it is reported.",
    "materiality": (
        "Rate ONLY the degree of substantive action already taken: is this a landed concrete action/decision, "
        "or merely talk? Verbal responses to media reports, rhetoric, warnings and speculation score low; "
        "sanctions in force, strikes, signed deals, enacted policy, and major market dislocations score high."
    ),
    "durability": "Rate ONLY the persistence and precedent-setting nature of this event: how long will it still matter?",
    "market_impact": (
        "Rate ONLY the financial-market and China transmission: does it reprice global equities, bonds, FX, "
        "commodities, or Chinese core supply chains / A-share sectors?"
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


def lens_suffix(dim: str | None = None) -> str:
    """当前视角追加到打分提示词的立场说明；dim=None 表示成对校准。"""
    text = _LENS_TEXT.get(_lens())
    dims = ("impact", "durability", "market_impact") if _lens() == "investor" else ("impact", "durability")
    return " " + text if text and (dim is None or dim in dims) else ""


# 旧版单维打分标准（兼容旧缓存响应解析）
_IMPORTANCE_CRITERIA = [
    "low: minor local, routine, sports, entertainment, or fluff item",
    "medium: notable regional, sector, or company development",
    "high: major geopolitical, macroeconomic, policy, or market-moving event",
    "critical: systemic shock, major war escalation, central bank surprise, or top global headline",
]


def materiality_gate(materiality: float) -> float:
    """实质性门控：materiality < 2.6（口头回应/传闻/表态）按比例打折。"""
    if materiality >= 2.6:
        return 1.0
    if materiality <= 1.8:
        return 0.72
    return 0.72 + (materiality - 1.8) / 0.8 * 0.28


def weighted_importance(dims: dict, china_relevance: float = 0.0, lens: str | None = None) -> float:
    """4 维 1..5 → 0-100 慢变量重要性（含实质性门控与温和涉华加成），保留 1 位小数。

    market_impact 不当必考项：核心影响轴取事件影响与市场影响的较大值，仅两者
    都高时给小幅奖励，市场分低不倒扣非财经大事。Jev 5 档概率期望实测集中在
    1.2..4.35，按 [1.2, 4.35] 平滑拉伸到 0..100。涉华加成仅给实质事件：
    默认 china_relevance ≥ 0.70 时最多 +4；china / investor 视角放宽到 ≥ 0.60、最多 +8。
    investor 视角下事件影响高于市场影响时，核心轴只取两者均值（无价格传导的大事减半计入），
    且涉华加成只给 market_impact ≥ 2.5 的事件。
    """
    impact = float(dims.get("impact", 3.0))
    materiality = float(dims.get("materiality", 3.0))
    durability = float(dims.get("durability", 3.0))
    market = float(dims.get("market_impact", dims.get("market", 3.0)))
    if _lens(lens) == "investor" and impact > market:
        impact = (impact + market) / 2
    eff_impact = max(
        1.0,
        min(5.0, max(impact, market) + 0.08 * max(0.0, min(impact, market) - 2.5)),
    )
    raw = 0.45 * eff_impact + 0.30 * durability + 0.25 * materiality
    base = max(0.0, min(100.0, (raw - 1.2) / 3.15 * 100.0)) * materiality_gate(materiality)
    if china_lens(lens):
        # investor 视角：立场已写进提示词，涉华加成只给有市场传导的事件，避免无传导的国内小事压过国外市场大事
        if china_relevance >= 0.60 and materiality >= 2.6 and (_lens(lens) != "investor" or market >= 2.5):
            base += 8.0 * ((china_relevance - 0.60) / 0.40)
    elif china_relevance >= 0.70 and materiality >= 3.0:
        base += 4.0 * ((china_relevance - 0.70) / 0.30)
    return round(max(0.0, min(100.0, base)), 1)


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


class JevClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        cache_dir: str | Path | None = None,
    ):
        self._explicit_key = api_key
        self.base_url = base_url or config.JEV_BASE_URL
        self.model = model or config.JEV_MODEL
        self.cache_dir = Path(cache_dir or config.JEV_CACHE_DIR)
        self.calls = 0
        self.cache_hits = 0
        self.failures = 0
        self._lock = threading.Lock()

    @property
    def api_key(self) -> str:
        raw = self._explicit_key if self._explicit_key is not None else os.environ.get(config.OPENROUTER_API_KEY_ENV, "")
        return (raw or "").strip()

    def available(self) -> bool:
        return bool(self.api_key)

    def _key(self, state: str, questions: dict) -> Path:
        digest = hashlib.sha256(
            json.dumps(
                {"model": self.model, "state": state, "questions": questions},
                ensure_ascii=False,
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        return self.cache_dir / f"{digest}.json"

    @staticmethod
    def _parse(payload) -> dict:
        if isinstance(payload, str):
            body = payload.strip().removeprefix("```json").removesuffix("```").strip()
            try:
                return JevClient._parse(json.loads(body))
            except (ValueError, json.JSONDecodeError):
                return {}
        if isinstance(payload, dict):
            for key in ("answers", "result", "decision", "answer", "output", "data", "decisions"):
                if key in payload:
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
        if isinstance(payload, list) and payload:
            return JevClient._parse(payload[0])
        return {}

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
        body = json.dumps(
            {"model": self.model, "state": state, "questions": questions},
            ensure_ascii=False,
        ).encode("utf-8")
        request = urllib.request.Request(
            self.base_url,
            method="POST",
            data=body,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://world.acity.me",
                "X-Title": "jimmy-world",
            },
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
            _log(f"  [jev] {tag} 失败（{last_err}），降级处理")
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
            return num / 100.0 if num > 1.0 else max(0.0, min(1.0, num))
        except (TypeError, ValueError):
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
                label = labels[min(3, int(round(clamped)))]
                return label, round(3.0 + clamped * (7.0 / 3.0), 2)
            if isinstance(value.get("choice"), str):
                value = value["choice"]
        if isinstance(value, str):
            low = value.strip().lower()
            mapping = {"low": 4.0, "medium": 6.0, "high": 8.0, "critical": 9.8}
            if low in mapping:
                return low, mapping[low]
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
            mapping = {
                "1": 1.0, "2": 2.0, "3": 3.0, "4": 4.0, "5": 5.0,
                "trivial": 1.0, "minor": 1.8, "low": 1.8, "moderate": 3.0,
                "medium": 3.0, "major": 4.0, "high": 4.0, "critical": 5.0,
            }
            if low in mapping:
                return mapping[low]
            try:
                value = float(low)
            except ValueError:
                return None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            num = float(value)
            if 0.0 <= num <= 4.0:
                return round(1.0 + num, 2)
            return round(max(1.0, min(5.0, num)), 2)
        return None

    def adjudicate_merge(self, rep_a: str, rep_b: str) -> float:
        result = self.decide(
            f"Report A: {rep_a[:450]}\nReport B: {rep_b[:450]}",
            {
                "same_event": {
                    "type": "noul",
                    "instructions": (
                        "Do Report A and Report B describe the exact same specific news event "
                        "(same concrete incident, decision, or announcement), rather than two separate "
                        "events that merely share a broad topic, country, or company?"
                    ),
                }
            },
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
            futures = {
                pool.submit(self.adjudicate_merge, rep_a, rep_b): (a, b)
                for a, b, rep_a, rep_b in pairs
            }
            for future in as_completed(futures):
                key = futures[future]
                try:
                    out[key] = future.result()
                except Exception:
                    out[key] = 0.0
        return out

    @staticmethod
    def _label(importance_score: float) -> str:
        if importance_score >= 9.7:  # 新量程下仅近乎全维度拉满的系统性冲击
            return "critical"
        if importance_score >= 7.0:
            return "high"
        if importance_score >= 5.0:
            return "medium"
        return "low"

    def score_clusters(self, clusters, items) -> list[dict]:
        """一次 decide() 并行评估 4 个正交慢变量维度 + is_real_news / china_relevance。"""
        questions = {
            "is_real_news": {
                "type": "noul",
                "instructions": (
                    "Is this a genuine hard news event (geopolitics, policy, macro economy, financial market, "
                    "major tech/science, disaster) rather than opinion/commentary, sports, celebrity, PR, or trivial local crime?"
                ),
            },
            "china_relevance": {
                "type": "noul",
                "instructions": "Is this event directly relevant to China, Chinese markets/A-shares, Chinese policy, or major Chinese companies?",
            },
        }
        for dim in SCORE_DIMS:
            questions[dim] = {
                "type": "score",
                "instructions": _BLIND_INSTRUCTION + " " + _DIM_INSTRUCTIONS[dim]
                + lens_suffix(dim),
                "criteria": _DIM_CRITERIA[dim],
            }

        def one(index, cluster):
            ids = cluster.get("ids", [])[:6]
            lines = []
            for i in ids:
                it = items[i]
                title = it.get("title", "")
                summary = str(it.get("summary") or "")[:120]
                lines.append(f"{title}" + (f" — {summary}" if summary else ""))
            text = "\n".join(lines)[:1200]
            result = self.decide(text, questions, f"score-{index}") if self.available() else {}
            if not result:
                return index, None
            parsed = {dim: self._score5(result.get(dim)) for dim in SCORE_DIMS}
            if all(v is None for v in parsed.values()) and result.get("importance") is not None:
                # 旧版单维 importance 响应（含旧缓存）：折算成 1..5 填充 4 维
                _, imp10 = self._importance(result["importance"])
                dims = {dim: round(1.0 + (imp10 - 3.0) / 7.0 * 4.0, 2) for dim in SCORE_DIMS}
            else:
                present = [v for v in parsed.values() if v is not None]
                fill = round(sum(present) / len(present), 2) if present else 3.0
                dims = {dim: (parsed[dim] if parsed[dim] is not None else fill) for dim in SCORE_DIMS}
            china_rel = self._prob(result.get("china_relevance"), 0.2)
            imp100 = weighted_importance(dims, china_relevance=china_rel)
            imp_score = round(3.0 + imp100 / 100.0 * 7.0, 2)
            return index, {
                "is_real_news": self._prob(result.get("is_real_news"), 0.5),
                "market_moving": self._prob(result.get("market_moving"), (dims["market_impact"] - 1) / 4),
                "china_relevance": china_rel,
                **dims,
                "importance": self._label(imp_score),
                "importance_score": imp_score,
            }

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
                fresh = max(0.0, 1.0 - float(cluster.get("min_hours_ago", 24)) / 24.0)
                real = min(1.0, 0.28 + min(sources, 5) * 0.12 + fresh * 0.30)
                level = 1.0 + real * 3.2
                dims = {
                    "impact": round(level, 2),
                    "materiality": round(min(5.0, 1.6 + min(sources, 5) * 0.55 + (0.3 if cluster.get("has_zh") else 0.0)), 2),
                    "durability": round(min(5.0, level * 0.85 + (0.4 if sources >= 3 else 0.0)), 2),
                    "market_impact": round(min(5.0, level * 0.8 + (0.6 if cluster.get("is_china_hint") else 0.0)), 2),
                }
                china_rel = 0.75 if cluster.get("is_china_hint") else 0.15
                imp100 = weighted_importance(dims, china_relevance=china_rel)
                imp_score = round(3.0 + imp100 / 100.0 * 7.0, 2)
                out[i] = {
                    "is_real_news": real,
                    "market_moving": min(1.0, (dims["market_impact"] - 1) / 4),
                    "china_relevance": china_rel,
                    **dims,
                    "importance": self._label(imp_score),
                    "importance_score": imp_score,
                }
        return out

    # ---------------------------------------------------------------- 成对校准
    def compare_pair(self, text_a: str, text_b: str) -> float:
        """A 比 B 更具实质重要性的概率 0..1；无 key / 失败返回 0.5。"""
        if not self.available():
            return 0.5
        result = self.decide(
            f"Event A: {text_a[:400]}\nEvent B: {text_b[:400]}",
            {
                "a_more_important": {
                    "type": "noul",
                    "instructions": (
                        "Which event is itself more substantively important for global affairs or financial markets? "
                        "Prioritize landed concrete actions (sanctions in force, military strikes, signed deals, "
                        "enacted policy, major market dislocations) over pure verbal responses, rhetoric, warnings, "
                        "or speculation. Answer true if Event A is the more substantively important one."
                        + lens_suffix()
                    ),
                }
            },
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

    def calibrate_top_pairs(
        self,
        candidates,
        *,
        max_pairs: int = config.JEV_PAIR_CAP,
        span: float = 6.0,
    ) -> list[float]:
        """对头部候选做轻量成对比较，返回每个候选的有界校准偏移 [-span, +span]。

        candidates 里每项是带 "text" 键的 dict 或直接是文本。每对交换 A/B 位置各测
        一次消除位置偏差；胜率经 Beta(2,2) 平滑后映射到偏移量。无 key 返回全 0。
        """
        n = min(len(candidates), 10)
        offsets = [0.0] * len(candidates)
        if n < 2 or not self.available():
            return offsets
        texts = [
            (c.get("text") if isinstance(c, dict) else str(c)) or ""
            for c in candidates[:n]
        ]
        pairs = [(i, i + 1) for i in range(n - 1)]
        pairs += [(i, i + 2) for i in range(n - 2)]
        pairs = pairs[: max(0, max_pairs)]

        wins = [0.0] * n
        games = [0] * n
        with ThreadPoolExecutor(max_workers=max(1, config.JEV_CONCURRENCY)) as pool:
            futures = {
                pool.submit(self._compare_pair_debiased, texts[i], texts[j]): (i, j)
                for i, j in pairs
            }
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

    def _compare_pair_debiased(self, text_i: str, text_j: str) -> float:
        """同一对交换 A/B 位置各测一次，返回 i 胜的去偏概率。"""
        p_forward = self.compare_pair(text_i, text_j)
        p_backward = self.compare_pair(text_j, text_i)
        return (p_forward + (1.0 - p_backward)) / 2.0


_default = JevClient()
available = _default.available
decide = _default.decide
adjudicate_merge = _default.adjudicate_merge
score_clusters = _default.score_clusters
compare_pair = _default.compare_pair
calibrate_top_pairs = _default.calibrate_top_pairs
