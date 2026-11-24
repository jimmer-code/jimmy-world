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

_IMPORTANCE_CRITERIA = [
    "low: minor local, routine, sports, entertainment, or fluff item",
    "medium: notable regional, sector, or company development",
    "high: major geopolitical, macroeconomic, policy, or market-moving event",
    "critical: systemic shock, major war escalation, central bank surprise, or top global headline",
]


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

    def score_clusters(self, clusters, items) -> list[dict]:
        questions = {
            "is_real_news": {
                "type": "noul",
                "instructions": (
                    "Is this a genuine hard news event (geopolitics, policy, macro economy, financial market, "
                    "major tech/science, disaster) rather than opinion/commentary, sports, celebrity, PR, or trivial local crime?"
                ),
            },
            "importance": {
                "type": "score",
                "instructions": "Rate the global geopolitical, macroeconomic, or financial market importance of this news cluster.",
                "criteria": _IMPORTANCE_CRITERIA,
            },
            "market_moving": {
                "type": "noul",
                "instructions": "Does this event directly impact financial markets, stocks, bonds, currencies, commodities, or major tech/A-share sectors?",
            },
            "china_relevance": {
                "type": "noul",
                "instructions": "Is this event directly relevant to China, Chinese markets/A-shares, Chinese policy, or major Chinese companies?",
            },
        }

        def one(index, cluster):
            ids = cluster.get("ids", [])[:6]
            lines = []
            for i in ids:
                it = items[i]
                src = it.get("source", "")
                title = it.get("title", "")
                summary = str(it.get("summary") or "")[:120]
                lines.append(f"[{src}] {title}" + (f" — {summary}" if summary else ""))
            text = "\n".join(lines)[:1200]
            result = self.decide(text, questions, f"score-{index}") if self.available() else {}
            if not result:
                return index, None
            imp_label, imp_score = self._importance(result.get("importance"))
            return index, {
                "is_real_news": self._prob(result.get("is_real_news"), 0.5),
                "market_moving": self._prob(result.get("market_moving"), 0.2),
                "china_relevance": self._prob(result.get("china_relevance"), 0.2),
                "importance": imp_label,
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
                sources = cluster.get("sources_n", 0)
                fresh = max(0.0, 1.0 - float(cluster.get("min_hours_ago", 24)) / 24.0)
                score = min(1.0, 0.28 + min(sources, 5) * 0.12 + fresh * 0.30)
                imp_label = "high" if score >= 0.72 else "medium"
                out[i] = {
                    "is_real_news": score,
                    "market_moving": min(1.0, score * 0.65),
                    "china_relevance": 0.75 if cluster.get("is_china_hint") else 0.15,
                    "importance": imp_label,
                    "importance_score": round(4.5 + score * 4.5, 2),
                }
        return out


_default = JevClient()
available = _default.available
decide = _default.decide
adjudicate_merge = _default.adjudicate_merge
score_clusters = _default.score_clusters
