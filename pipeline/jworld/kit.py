"""全流水线共用的零依赖小工具：日志、时间、数字、标题指纹、原子写。

只用 Python 标准库，不读配置、不发网络请求，任何模块都可以安全 import。
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

BJ = timezone(timedelta(hours=8))
_SQUEEZE = re.compile(r"[\s\W_]+")


def log(msg: str) -> None:
    """流水线日志统一走 stderr，不污染 stdout 数据。"""
    print(msg, file=sys.stderr, flush=True)


def now_z() -> str:
    """当前 UTC 时间，秒级精度、Z 结尾（版次 generated 口径）。"""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_dt(value) -> datetime | None:
    """ISO 时间串 → 带时区 datetime；解析不了返回 None。"""
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def is_num(value) -> bool:
    """真数字（排除 bool，Python 里 True 也是 int）。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def squeeze(text) -> str:
    """去掉空白与符号、转小写：标题指纹与二元组的统一口径。"""
    return _SQUEEZE.sub("", str(text or "").lower())


def bigrams(text) -> frozenset[str]:
    """字符二元组集合（中文同题判定）；单字返回单字集，空串返回空集。"""
    t = squeeze(text)
    return frozenset(t[i : i + 2] for i in range(len(t) - 1)) or (
        frozenset((t,)) if t else frozenset()
    )


def jaccard(left, right) -> float:
    """字符二元组 Jaccard；参数可以是字符串或已算好的 bigram 集合。"""
    a = left if isinstance(left, (set, frozenset)) else bigrams(left)
    b = right if isinstance(right, (set, frozenset)) else bigrams(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def read_json(path: str | Path, default=None):
    """读 JSON；文件缺失或损坏返回 default。"""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _atomic_write(path: Path, write) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            write(handle)
        os.chmod(tmp, 0o644)  # mkstemp 默认 0600，网页服务器读不了
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_text_atomic(path: str | Path, text: str) -> None:
    _atomic_write(Path(path), lambda handle: handle.write(text))


def write_json_atomic(path: str | Path, data) -> None:
    def dump(handle):
        json.dump(data, handle, ensure_ascii=False, indent=1)
        handle.write("\n")

    _atomic_write(Path(path), dump)
