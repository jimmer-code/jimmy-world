"""Magpie 网关上的 OpenAI 兼容客户端：重试、拆批、按 prompt 哈希缓存。"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from . import config


class LLMError(RuntimeError):
    """一次调用在重试后仍然失败。"""


def prompt_key(model: str, system: str, user: str, extra: str = "") -> str:
    raw = "\x00".join([model, system, user, extra]).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:40]


def _strip_json(text: str) -> dict:
    """模型偶尔加 ``` 或前后废话；截取第一个 { 到最后一个 }。"""
    body = (text or "").strip()
    if not body:
        raise ValueError("empty content")
    body = re.sub(r"^```(?:json)?\s*|\s*```$", "", body).strip()
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in content")
    data = json.loads(body[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("JSON root is not an object")
    return data


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


class LLMClient:
    def __init__(
        self,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        cache_dir: str | Path | None = None,
        concurrency: int | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
        backoff: Sequence[int] | None = None,
        temperature: float = 0.3,
        cache: bool = True,
    ):
        self.model = model or config.MODEL
        self.base_url = base_url or config.LLM_BASE_URL
        self.api_key = api_key or config.api_key()
        self.cache_dir = Path(cache_dir or config.CACHE_DIR)
        self.concurrency = int(concurrency or config.LLM_CONCURRENCY)
        self.max_tokens = int(max_tokens or config.MAX_TOKENS)
        self.timeout = float(timeout or config.LLM_TIMEOUT)
        self.backoff = tuple(backoff or config.LLM_BACKOFF)
        self.temperature = temperature
        self.use_cache = cache
        self._sem = threading.BoundedSemaphore(self.concurrency)
        self.stats = {"calls": 0, "cache_hits": 0, "retries": 0, "failures": 0}
        if self.use_cache:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        # 网关是本机内网地址，不能走环境变量里的代理
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    # ---------- 缓存 ----------
    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def _read_cache(self, key: str) -> dict | None:
        if not self.use_cache:
            return None
        path = self._cache_path(key)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def _write_cache(self, key: str, data: dict) -> None:
        if not self.use_cache:
            return
        path = self._cache_path(key)
        tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
        except OSError as exc:  # 缓存写失败不影响主流程
            _log(f"  [llm] 缓存写入失败 {exc}")
            tmp.unlink(missing_ok=True)

    # ---------- 单次调用 ----------
    def _post(self, system: str, user: str) -> str:
        body = json.dumps(
            {
                "model": self.model,
                "temperature": self.temperature,
                "max_tokens": self.max_tokens,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            self.base_url,
            body,
            {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
        )
        with self._sem:
            raw = self._opener.open(req, timeout=self.timeout).read()
        payload = json.loads(raw)
        return (payload.get("choices") or [{}])[0].get("message", {}).get("content") or ""

    def chat_json(self, system: str, user: str, tag: str = "") -> dict:
        """返回解析后的 JSON 对象；失败抛 LLMError。结果按 prompt 缓存。"""
        key = prompt_key(self.model, system, user)
        cached = self._read_cache(key)
        if cached is not None:
            self.stats["cache_hits"] += 1
            _log(f"  [llm] {tag or key[:8]} 缓存命中")
            return cached

        last = "unknown"
        for attempt in range(len(self.backoff) + 1):
            try:
                self.stats["calls"] += 1
                content = self._post(system, user)
                data = _strip_json(content)
                self._write_cache(key, data)
                _log(f"  [llm] {tag or key[:8]} 完成（{len(content)} 字符）")
                return data
            except urllib.error.HTTPError as exc:
                last = f"HTTP {exc.code}"
                if exc.code != 429 and exc.code < 500:
                    break
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
                last = f"{type(exc).__name__}: {exc}"
            except (ValueError, json.JSONDecodeError) as exc:
                last = f"内容不可用: {exc}"
            except Exception as exc:  # 未知错误也只重试有限次
                last = f"{type(exc).__name__}: {exc}"

            self.stats["retries"] += 1
            if attempt >= len(self.backoff):
                break
            wait = self.backoff[attempt]
            _log(f"  [llm] {tag or key[:8]} 第 {attempt + 1} 次失败（{last}），{wait}s 后重试")
            time.sleep(wait)
        self.stats["failures"] += 1
        raise LLMError(f"{tag or key[:8]}: {last}")

    # ---------- 拆批 ----------
    def chat_json_split(
        self,
        system: str,
        items: Sequence[Any],
        render: Callable[[Sequence[Any]], str],
        tag: str,
        extract: Callable[[dict], Iterable[Any]] = lambda d: d.get("events", []),
        min_size: int | None = None,
    ) -> list:
        """一条 prompt 装不下/失败时对半拆开重试；小于 min_size 还失败就跳过并记日志。"""
        min_size = int(min_size or config.MIN_SPLIT)

        def run(part: Sequence[Any], name: str) -> list:
            if not part:
                return []
            try:
                return list(extract(self.chat_json(system, render(part), name)))
            except LLMError as exc:
                if len(part) <= min_size:
                    _log(f"  [llm] {name} 放弃 {len(part)} 条：{exc}")
                    return []
                mid = len(part) // 2
                return run(part[:mid], f"{name}a") + run(part[mid:], f"{name}b")

        return run(items, tag)
