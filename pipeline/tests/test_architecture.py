"""架构适应度测试：用 AST 守住只能靠纪律维持的跨层边界与模块规模。

不引入任何新依赖，只读源码做静态检查：
- 常驻快轨脚本（calendar_live.py / market_live.py）只用 Python 标准库；
- validation / layers / stories 三大包严格单向依赖，不反向耦合、不产生循环引用；
- 纯确定性内核（layers/facts.py、layers/basis.py）零网络与零 LLM 依赖；
- 已拆分后的前后端模块单文件受行数上限守护，防止再次膨胀回单体。
"""

from __future__ import annotations

import ast
import importlib
import sys
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
REPO = PIPELINE.parent
JWORLD = PIPELINE / "jworld"
VALIDATION = JWORLD / "validation"
LAYERS = JWORLD / "layers"
STORIES = JWORLD / "stories"
WEB_JS = REPO / "web" / "js"

LIVE_POLLERS = ("calendar_live.py", "market_live.py")
FORBIDDEN_VALIDATION_DEPS = ("stories", "edition", "layers", "data_notes")
FORBIDDEN_LAYERS_DEPS = ("stories", "edition", "validate", "validation", "data_notes")
FORBIDDEN_STORIES_DEPS = ("layers",)
FORBIDDEN_PURE_IMPORTS = ("urllib", "http", "requests", "httpx", "socket")
VALIDATION_LINE_CAP = 460
STORIES_LINE_CAP = 450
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


def _resolved_targets(path: Path, package: list[str]):
    """把 import 解析成绝对模块路径；from X import y 连 y 一起给出。"""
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
        for target in _resolved_targets(path, ["jworld", "validation"]):
            parts = [p for p in target.split(".") if p]
            if len(parts) < 2 or parts[0] != "jworld":
                continue
            assert parts[1] not in FORBIDDEN_VALIDATION_DEPS, (
                f"{path.name} 反向依赖了业务模块 {target!r}"
            )


def test_layers_package_boundaries_and_pure_core():
    """layers 包不反向依赖 stories/edition/validation；facts.py 与 basis.py 零网络、零 LLM。"""
    files = sorted(LAYERS.glob("*.py"))
    assert files, "layers 包为空"

    for path in files:
        for target in _resolved_targets(path, ["jworld", "layers"]):
            parts = [p for p in target.split(".") if p]
            if len(parts) >= 2 and parts[0] == "jworld":
                assert parts[1] not in FORBIDDEN_LAYERS_DEPS, (
                    f"layers/{path.name} 反向依赖了 {target!r}"
                )

    for pure_name in ("facts.py", "basis.py"):
        path = LAYERS / pure_name
        assert path.exists(), f"缺少纯事实模块 {path}"
        for target in _resolved_targets(path, ["jworld", "layers"]):
            parts = [p for p in target.split(".") if p]
            assert parts and parts[0] not in FORBIDDEN_PURE_IMPORTS, (
                f"layers/{pure_name} 不应引入网络库 {target!r}"
            )
            if len(parts) >= 2 and parts[0] == "jworld":
                assert parts[1] != "llm", f"layers/{pure_name} 不应引入 LLM 模块 {target!r}"


def test_stories_package_boundaries():
    """stories 包不直接 import layers（数据层通过 build() 参数注入，保持解耦）。"""
    files = sorted(STORIES.glob("*.py"))
    assert files, "stories 包为空"

    for path in files:
        for target in _resolved_targets(path, ["jworld", "stories"]):
            parts = [p for p in target.split(".") if p]
            if len(parts) >= 2 and parts[0] == "jworld":
                assert parts[1] not in FORBIDDEN_STORIES_DEPS, (
                    f"stories/{path.name} 直接依赖了 {target!r}"
                )


def test_refactored_packages_file_size_caps():
    """已拆分的三大 Python 包与 validate 门面保持在可读尺寸内。"""
    targets = (
        sorted(VALIDATION.glob("*.py"))
        + [JWORLD / "validate.py"]
        + sorted(LAYERS.glob("*.py"))
        + sorted(STORIES.glob("*.py"))
    )
    story_files = sorted(STORIES.glob("*.py"))
    assert len(story_files) == 8, "stories/ 固定为 8 个模块，不能靠新增文件逃避拆分"
    for path in targets:
        lines = _line_count(path)
        cap = STORIES_LINE_CAP if path.parent == STORIES else VALIDATION_LINE_CAP
        assert lines <= cap, f"{path} 有 {lines} 行，超过 {cap} 行上限"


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


def test_refactored_modules_import_independently():
    """已拆分三大包的每个子模块都能独立 import（无循环初始化顺序依赖）。"""
    for pkg_name, pkg_dir in (("validation", VALIDATION), ("layers", LAYERS), ("stories", STORIES)):
        for path in sorted(pkg_dir.glob("*.py")):
            module = f"jworld.{pkg_name}" if path.stem == "__init__" else f"jworld.{pkg_name}.{path.stem}"
            importlib.import_module(module)
