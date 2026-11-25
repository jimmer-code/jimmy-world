"""版次校验与语义事实闸门。

按职责分层，依赖单向：normalizers（纯确定性工具）← schema / rules ← gate。
这些模块不 import stories / edition / layers / data_notes，避免把业务编排拖进来。
"""

from __future__ import annotations

from .gate import apply_fact_gate, fact_view
from .normalizers import (
    annotate_index_basis,
    apply_severity,
    fix_index_percent,
    index_view,
    severity_of,
    urgent_eligible,
)
from .rules import RULES, SAME_DAY_CHECKS, Rule, find_violations
from .schema import validate_edition, validate_file

__all__ = [
    "RULES",
    "Rule",
    "SAME_DAY_CHECKS",
    "annotate_index_basis",
    "apply_fact_gate",
    "apply_severity",
    "fact_view",
    "find_violations",
    "fix_index_percent",
    "index_view",
    "severity_of",
    "urgent_eligible",
    "validate_edition",
    "validate_file",
]
