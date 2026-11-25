"""架构适应度测试：用 AST 守住几条只能靠纪律维持的边界。

不引入任何新依赖，只读源码做静态检查：
- 常驻快轨脚本必须只用标准库（tencent 上它们是单文件拷贝，跑在没装依赖的 python3 里）；
- validation 包不得反向依赖业务编排模块（stories / edition / layers / data_notes）；
- 拆分后的文件不得再长回单体。
"""

from __future__ import annotations

import ast
import importlib
import sys
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
JWORLD = PIPELINE / "jworld"
VALIDATION = JWORLD / "validation"

LIVE_POLLERS = ("calendar_live.py", "market_live.py")
FORBIDDEN_VALIDATION_DEPS = ("stories", "edition", "layers", "data_notes")
FILE_LINE_CAP = 460
FACADE_LINE_CAP = 120


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _imports(path: Path):
    """产出 (模块名, 相对层级)。层级 0 为绝对 import。"""
    for node in ast.walk(_parse(path)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, 0
        elif isinstance(node, ast.ImportFrom):
            yield node.module or "", node.level


def _resolved_targets(path: Path):
    """把 import 解析成绝对模块路径；from X import y 连 y 一起给出。"""
    package = ["jworld", "validation"]   # 这些文件都在 jworld/validation/ 下
    for node in ast.walk(_parse(path)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - (node.level - 1)]
            else:
                base = []
            head = [*base, *([node.module] if node.module else [])]
            yield ".".join(head)
            for alias in node.names:
                if alias.name != "*":
                    yield ".".join([*head, alias.name])


def _line_count(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def test_live_pollers_stdlib_only():
    """calendar_live.py / market_live.py 只能 import 标准库（单文件拷到服务器上跑）。"""
    stdlib = set(sys.stdlib_module_names)
    assert stdlib, "sys.stdlib_module_names 为空，解释器版本太老"

    for name in LIVE_POLLERS:
        path = JWORLD / name
        assert path.exists(), f"缺少常驻快轨脚本 {path}"
        for module, level in _imports(path):
            assert level == 0, f"{name} 不能有相对 import（{'.' * level}{module}）"
            root = module.split(".")[0]
            assert root in stdlib, f"{name} 引入了非标准库模块 {root!r}"
            assert not root.startswith("jworld"), f"{name} 不能依赖 jworld 包（{root!r}）"


def test_validation_layer_boundaries():
    """validation 包只依赖自身与 config/geo，不得反向依赖业务编排模块。"""
    files = sorted(VALIDATION.glob("*.py"))
    assert files, "validation 包为空"

    for path in files:
        for target in _resolved_targets(path):
            parts = [p for p in target.split(".") if p]
            if len(parts) < 2 or parts[0] != "jworld":
                continue
            assert parts[1] not in FORBIDDEN_VALIDATION_DEPS, (
                f"{path.name} 反向依赖了业务模块 {target!r}"
            )


def test_validation_file_size_cap():
    """拆分后的每个文件都保持在可读尺寸内。"""
    for path in sorted(VALIDATION.glob("*.py")) + [JWORLD / "validate.py"]:
        lines = _line_count(path)
        assert lines <= FILE_LINE_CAP, f"{path} 有 {lines} 行，超过 {FILE_LINE_CAP} 行上限"


def test_validate_facade_stays_thin():
    """jworld/validate.py 只是兼容门面，不许把逻辑搬回去。"""
    path = JWORLD / "validate.py"
    lines = _line_count(path)
    assert lines <= FACADE_LINE_CAP, f"validate.py 有 {lines} 行，超过门面上限 {FACADE_LINE_CAP}"

    definitions = [
        node for node in _parse(path).body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]
    assert not definitions, (
        "validate.py 里不应再定义函数/类："
        + ", ".join(getattr(node, "name", "?") for node in definitions)
    )


def test_validation_modules_import_independently():
    """包的每个模块都能独立 import（没有隐式的前后顺序依赖）。"""
    for path in sorted(VALIDATION.glob("*.py")):
        module = "jworld.validation" if path.stem == "__init__" else f"jworld.validation.{path.stem}"
        importlib.import_module(module)
