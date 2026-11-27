"""早晚报 / 要闻汇总稿识别：多事件综合合集不当作单一事件报道。"""

from __future__ import annotations

import re

_ROUNDUP_ZH_STRONG = (
    "早间必读", "隔夜要闻", "要闻汇总", "盘前速递", "盘前必读", "每日要闻",
    "新闻早餐", "财经早餐", "早间资讯", "晚间资讯", "一周要闻", "市场综述",
)
_ROUNDUP_ZH_BOOK_RE = re.compile(
    r"《(?:早间必读|隔夜要闻|要闻汇总|盘前速递|盘前必读|每日要闻|新闻早餐|财经早餐|早间资讯|晚间资讯|一周要闻)》"
)
_ROUNDUP_ZH_WEAK_RE = re.compile(
    r"(?:^|[\s｜|丨\-—–·])(?:[【\[《][\w\u4e00-\u9fff]{0,10}(?:早报|晚报)[】\]》]"
    r"|[\w\u4e00-\u9fff]{0,10}(?:早报|晚报)\s*(?:[：:｜|丨\-—–·]|\d{2,4}\s*年|$))"
)
_ROUNDUP_EN_RE = re.compile(
    r"\b(?:morning\s+bid|morning\s+briefing|evening\s+briefing|daily\s+briefing|"
    r"five\s+things\s+to\s+know|what\s+to\s+know\s+today|markets?\s+wrap|news\s+roundup|"
    r"top\s+stories|daybook|morning\s+call)\b",
    re.I,
)


def is_roundup(title: str, summary: str = "") -> bool:
    """是否明显是多事件综合合集/早晚报汇总稿（而非单一事件报道）。

    摘要只信开头 80 字：不少单事件稿末尾带「订阅 Morning Briefing」
    之类的栏目推广，不能据此把正文误判成汇总稿。
    """
    probes = [str(title or ""), str(summary or "").strip()[:80]]
    for text in probes:
        if not text:
            continue
        if any(key in text for key in _ROUNDUP_ZH_STRONG):
            return True
        if _ROUNDUP_ZH_BOOK_RE.search(text) or _ROUNDUP_ZH_WEAK_RE.search(text) or _ROUNDUP_EN_RE.search(text):
            return True
    return False
