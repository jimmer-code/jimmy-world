"""直连 OpenCode Go 路由、请求头（UA + x-opencode-session）、代理策略与缓存清理的单测。

全部 mock，不打真实收费 API。
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from pathlib import Path

import pytest

from jworld import config
from jworld.llm import LLMClient, _is_private_host, prune_cache_dir

_OPENCODE_URL = "https://opencode.ai/zen/go/v1/chat/completions"
_MAGPIE_URL = "http://100.75.5.101:3425/v1/chat/completions"


@pytest.fixture(autouse=True)
def _clean_llm_env(monkeypatch):
    for key in (
        "OPENCODE_API_KEY",
        "MAGPIE_API_KEY",
        "JW_LLM_PROVIDER",
        "JW_LLM_BASE",
        "JW_MODEL",
        "OPENCODE_BASE_URL",
    ):
        monkeypatch.delenv(key, raising=False)


# ---------------------------------------------------------------- 路由

def test_resolve_prefers_opencode(monkeypatch):
    monkeypatch.setenv("OPENCODE_API_KEY", "ok")
    monkeypatch.setenv("MAGPIE_API_KEY", "mk")
    target = config.resolve_llm_target()
    assert target["provider"] == "opencode"
    assert target["base_url"] == _OPENCODE_URL
    assert target["model"] == "deepseek-v4.1-flash"  # 直连不带 opencode-go/ 前缀
    assert target["api_key_env"] == "OPENCODE_API_KEY"


def test_resolve_falls_back_to_magpie_without_opencode_key(monkeypatch):
    monkeypatch.setenv("MAGPIE_API_KEY", "mk")
    target = config.resolve_llm_target()
    assert target["provider"] == "magpie"
    assert target["base_url"] == _MAGPIE_URL
    assert target["model"] == "opencode-go/deepseek-v4.1-flash"
    assert target["api_key_env"] == "MAGPIE_API_KEY"


def test_resolve_provider_forced(monkeypatch):
    monkeypatch.setenv("OPENCODE_API_KEY", "ok")
    monkeypatch.setenv("MAGPIE_API_KEY", "mk")
    monkeypatch.setenv("JW_LLM_PROVIDER", "magpie")
    assert config.resolve_llm_target()["provider"] == "magpie"

    monkeypatch.setenv("JW_LLM_PROVIDER", "opencode")
    monkeypatch.delenv("OPENCODE_API_KEY")
    with pytest.raises(SystemExit):  # 强制 opencode 但没 key
        config.resolve_llm_target()


def test_resolve_errors_when_no_keys():
    with pytest.raises(SystemExit):
        config.resolve_llm_target()


def test_resolve_base_url_normalization_and_overrides(monkeypatch):
    monkeypatch.setenv("OPENCODE_API_KEY", "ok")
    for base in (
        "https://opencode.ai/zen/go/v1",
        "https://opencode.ai/zen/go/v1/",
        "https://opencode.ai/zen/go/v1/chat/completions",
    ):
        monkeypatch.setenv("OPENCODE_BASE_URL", base)
        assert config.resolve_llm_target()["base_url"] == _OPENCODE_URL, base

    monkeypatch.setenv("JW_LLM_BASE", "https://gw.example.com/v1/chat/completions")
    monkeypatch.setenv("JW_MODEL", "my-model")
    target = config.resolve_llm_target()
    assert target["base_url"] == "https://gw.example.com/v1/chat/completions"  # JW_LLM_BASE 最高优先级
    assert target["model"] == "my-model"


def test_api_key_prefers_opencode_then_magpie(monkeypatch):
    monkeypatch.setenv("MAGPIE_API_KEY", "mk")
    assert config.api_key() == "mk"
    monkeypatch.setenv("OPENCODE_API_KEY", "ok")
    assert config.api_key() == "ok"
    monkeypatch.delenv("OPENCODE_API_KEY")
    monkeypatch.delenv("MAGPIE_API_KEY")
    with pytest.raises(SystemExit):
        config.api_key()


# ---------------------------------------------------------------- LLMClient 路由与请求头

class _Resp:
    def read(self):
        return json.dumps({"choices": [{"message": {"content": "{}"}}]}).encode()


def _capture_requests(client: LLMClient) -> list:
    requests: list = []

    class Opener:
        def open(self, req, timeout=None):
            requests.append(req)
            return _Resp()

    client._opener = Opener()
    return requests


def _headers(req) -> dict:
    return {k.lower(): v for k, v in req.header_items()}


def test_client_uses_opencode_route(monkeypatch):
    monkeypatch.setenv("OPENCODE_API_KEY", "k-op")
    client = LLMClient(cache=False)
    assert client.provider == "opencode"
    assert client.model == "deepseek-v4.1-flash"
    assert client.base_url == _OPENCODE_URL
    assert client.api_key == "k-op"


def test_client_uses_magpie_route(monkeypatch):
    monkeypatch.setenv("MAGPIE_API_KEY", "k-mg")
    client = LLMClient(cache=False)
    assert client.provider == "magpie"
    assert client.model == "opencode-go/deepseek-v4.1-flash"
    assert client.base_url == _MAGPIE_URL
    assert client.api_key == "k-mg"


def test_opencode_request_has_ua_and_session_header():
    client = LLMClient(
        api_key="k", base_url=_OPENCODE_URL, model="deepseek-v4.1-flash", cache=False
    )
    requests = _capture_requests(client)
    client.chat_json("sys", "user")
    headers = _headers(requests[0])
    assert headers["authorization"] == "Bearer k"
    assert headers["content-type"] == "application/json"
    assert "mozilla" in headers["user-agent"].lower()
    assert headers["x-opencode-session"].startswith("jworld-")


def test_magpie_request_has_ua_but_no_session_header():
    client = LLMClient(api_key="k", base_url=_MAGPIE_URL, model="m", cache=False)
    requests = _capture_requests(client)
    client.chat_json("sys", "user")
    headers = _headers(requests[0])
    assert "mozilla" in headers["user-agent"].lower()
    assert "x-opencode-session" not in headers


def test_provider_explicit_override_adds_session_header():
    # host 不含 opencode，但显式声明 provider=opencode 时照样带 session 头
    client = LLMClient(
        api_key="k", base_url="https://gw.example.com/v1/chat/completions",
        model="m", cache=False, provider="opencode",
    )
    requests = _capture_requests(client)
    client.chat_json("sys", "user")
    headers = _headers(requests[0])
    assert "x-opencode-session" in headers


# ---------------------------------------------------------------- 代理策略

def test_is_private_host():
    for url in (
        "http://100.75.5.101:3425/v1/chat/completions",  # Tailscale
        "http://127.0.0.1:8080/x",
        "http://localhost:3425/x",
        "http://10.0.0.2/x",
        "http://192.168.1.10/x",
        "http://172.16.0.1/x",
        "http://172.31.255.1/x",
    ):
        assert _is_private_host(url), url
    for url in (
        _OPENCODE_URL,
        "https://example.com/x",
        "http://172.32.0.1/x",  # 172.32 不在 16-31
        "http://11.0.0.1/x",    # 11.x 不是 10.x
        "http://101.0.0.1/x",   # 101.x 不是 100.x
        "http://193.168.1.1/x", # 193.168 不是 192.168
    ):
        assert not _is_private_host(url), url


def _record_build_opener(monkeypatch) -> list:
    calls: list = []
    real = urllib.request.build_opener
    monkeypatch.setattr(
        urllib.request, "build_opener", lambda *h: calls.append(h) or real(*h)
    )
    return calls


def test_private_target_bypasses_proxy(monkeypatch):
    monkeypatch.setenv("MAGPIE_API_KEY", "k")
    calls = _record_build_opener(monkeypatch)
    client = LLMClient(cache=False)
    assert client._bypass_proxy is True
    # 私网目标：显式塞一个空代理表 ProxyHandler → 直连
    assert len(calls) == 1 and len(calls[0]) == 1
    assert isinstance(calls[0][0], urllib.request.ProxyHandler)
    assert calls[0][0].proxies == {}


def test_public_target_uses_default_opener(monkeypatch):
    monkeypatch.setenv("OPENCODE_API_KEY", "k")
    calls = _record_build_opener(monkeypatch)
    client = LLMClient(cache=False)
    assert client._bypass_proxy is False
    assert calls == [()]  # 公网目标：无参默认 opener，正常走系统网络/代理
    client2 = LLMClient(
        api_key="k", base_url="https://opencode.ai/zen/go/v1/chat/completions", model="m", cache=False
    )
    assert client2._bypass_proxy is False
    assert calls == [(), ()]


# ---------------------------------------------------------------- 7 天缓存清理

def test_prune_cache_dir_removes_old_files(tmp_path: Path):
    old_file = tmp_path / "old.json"
    new_file = tmp_path / "new.json"
    sub = tmp_path / "sub"
    sub.mkdir()
    old_sub_file = sub / "old.json"
    for path in (old_file, new_file, old_sub_file):
        path.write_text("{}")
    old_ts = time.time() - 8 * 86400
    os.utime(old_file, (old_ts, old_ts))
    os.utime(old_sub_file, (old_ts, old_ts))

    removed = prune_cache_dir(tmp_path, max_age_days=7)
    assert removed == 2
    assert new_file.exists() and not old_file.exists() and not old_sub_file.exists()
    assert not sub.exists()  # 空掉的子目录顺手清掉


def test_prune_cache_dir_keeps_fresh_and_missing_dir(tmp_path: Path):
    fresh = tmp_path / "fresh.json"
    fresh.write_text("{}")
    assert prune_cache_dir(tmp_path, max_age_days=7) == 0
    assert fresh.exists()
    assert prune_cache_dir(tmp_path / "不存在") == 0
    assert prune_cache_dir(fresh) == 0  # 传文件也不炸
