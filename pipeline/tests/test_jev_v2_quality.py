from __future__ import annotations

import copy

from jworld import edition, validate
from testdata import make_edition


class _FakeJevDelta:
    def __init__(self, results: dict | None = None, *, available: bool = True, boom: bool = False):
        self._results = results or {}
        self._available = available
        self._boom = boom
        self.jobs: list[tuple[int, str, str]] = []

    def available(self) -> bool:
        return self._available

    def adjudicate_deltas(self, jobs):
        self.jobs.extend(jobs)
        if self._boom:
            raise RuntimeError("jev timeout")
        return copy.deepcopy(self._results)


class _FakeJevAudit:
    def __init__(self, results: dict | None = None, *, available: bool = True, boom: bool = False):
        self._results = results or {}
        self._available = available
        self._boom = boom
        self.jobs: list[tuple[int, str, dict]] = []

    def available(self) -> bool:
        return self._available

    def audit_stories(self, jobs):
        self.jobs.extend(jobs)
        if self._boom:
            raise RuntimeError("jev audit error")
        return copy.deepcopy(self._results)


class _FakeLLM:
    def __init__(self, text: str = "改写后的合规摘要。", *, boom: bool = False):
        self._text = text
        self._boom = boom
        self.calls: list[tuple[str, str, str]] = []

    def chat_json(self, system: str, user: str, tag: str = ""):
        self.calls.append((system, user, tag))
        if self._boom:
            raise RuntimeError("llm error")
        return {"text": self._text}


def _prev_for_status():
    return {
        "generated": "2026-11-24T12:00:00Z",
        "stories": [
            {"id": 10, "title": "事件A", "brief": "旧内容A", "n": 2},
            {"id": 11, "title": "事件B", "brief": "旧内容B", "n": 2},
            {"id": 12, "title": "事件C", "brief": "旧内容C", "n": 2},
            {"id": 13, "title": "事件D", "brief": "旧内容D", "n": 2},
        ],
    }


def _stories_for_status():
    return [
        # 基线 ongoing（published_at <= prev_generated），Jev >= 0.65 改判 developing
        {"id": 1, "title": "事件A", "brief": "新进展A", "n": 2, "published_at": "2026-11-24T11:00:00Z"},
        # 基线 developing（published_at > prev_generated），Jev <= 0.35 改判 ongoing
        {"id": 2, "title": "事件B", "brief": "同内容B", "n": 2, "published_at": "2026-11-24T13:00:00Z"},
        # 基线 developing，Jev 0.50 不确定 -> 保留基线 developing
        {"id": 3, "title": "事件C", "brief": "中间态C", "n": 2, "published_at": "2026-11-24T13:00:00Z"},
        # 基线 ongoing，Jev 0.50 不确定 -> 保留基线 ongoing
        {"id": 4, "title": "事件D", "brief": "中间态D", "n": 2, "published_at": "2026-11-24T11:00:00Z"},
        # 未匹配上一版 -> new，不送 Jev
        {"id": 5, "title": "全新事件", "brief": "首次出现", "n": 1, "published_at": "2026-11-24T13:30:00Z"},
    ]


def test_apply_story_status_jev_thresholds_and_uncertain():
    prev = _prev_for_status()
    stories = _stories_for_status()
    jev = _FakeJevDelta({
        1: {"delta": "material_development", "p_dev": 0.65, "probs": {}},
        2: {"delta": "same_unchanged", "p_dev": 0.35, "probs": {}},
        3: {"delta": "material_development", "p_dev": 0.50, "probs": {}},
        4: {"delta": "same_unchanged", "p_dev": 0.50, "probs": {}},
    })
    edition.apply_story_status(stories, prev, {1: 10, 2: 11, 3: 12, 4: 13}, jev=jev)

    assert [s["status"] for s in stories] == ["developing", "ongoing", "developing", "ongoing", "new"]
    assert [job[0] for job in jev.jobs] == [1, 2, 3, 4]
    assert jev.jobs[0][1] == "事件A\n旧内容A"
    assert jev.jobs[0][2] == "事件A\n新进展A"


def test_apply_story_status_jev_truncates_text_and_handles_exception():
    prev = {"generated": "2026-11-24T12:00:00Z", "stories": [{"id": 10, "title": "长", "brief": "甲" * 700, "n": 1}]}
    stories = [{"id": 1, "title": "长", "brief": "乙" * 700, "n": 1, "published_at": "2026-11-24T11:00:00Z"}]
    jev = _FakeJevDelta(boom=True)
    edition.apply_story_status(stories, prev, {1: 10}, jev=jev)
    assert stories[0]["status"] == "ongoing"
    assert len(jev.jobs[0][1]) == 500
    assert len(jev.jobs[0][2]) == 500


def test_apply_story_status_jev_unavailable_keeps_baseline():
    prev = _prev_for_status()
    stories = _stories_for_status()[:2]
    jev = _FakeJevDelta({1: {"p_dev": 0.99}, 2: {"p_dev": 0.01}}, available=False)
    edition.apply_story_status(stories, prev, {1: 10, 2: 11}, jev=jev)
    assert [s["status"] for s in stories] == ["ongoing", "developing"]
    assert jev.jobs == []


def test_gate_jev_dirty_title_prefix_strip():
    doc = make_edition()
    doc["stories"][0]["title"] = "美股盘前：英伟达公布财报"
    doc["stories"][1]["title"] = "媒体：多家央行维持利率不变"
    doc["stories"][0]["sources"] = [{"name": "Reuters", "title": "Nvidia reports earnings"}]
    doc["stories"][1]["sources"] = [{"name": "Bloomberg", "title": "Central banks hold rates"}]
    jev = _FakeJevAudit({
        doc["stories"][0]["id"]: {"clean_title": 0.20, "facts_supported": 0.90, "grounding_grade": "faithful", "grounding_probs": {}},
        doc["stories"][1]["id"]: {"clean_title": 0.10, "facts_supported": 0.95, "grounding_grade": "faithful", "grounding_probs": {}},
    })
    report = validate.apply_fact_gate(doc, client=None, jev=jev)
    assert doc["stories"][0]["title"] == "英伟达公布财报"
    assert doc["stories"][1]["title"] == "多家央行维持利率不变"
    assert report["found"] >= 2 and report["fixed"] >= 2


def test_gate_jev_dirty_title_llm_rewrite_and_overlong_reject():
    doc = make_edition()
    s0, s1 = doc["stories"][0], doc["stories"][1]
    s0["title"] = "盘点今日三大市场看点"
    s0["sources"] = [{"name": "FT", "title": "Fed signals pause on rate cuts"}]
    s1["title"] = "另一汇总型标题表达"
    s1["sources"] = [{"name": "CNBC", "title": "Oil prices rise"}]
    jev = _FakeJevAudit({
        s0["id"]: {"clean_title": 0.15, "facts_supported": 0.90, "grounding_grade": "faithful", "grounding_probs": {}},
    })
    llm = _FakeLLM(text="美联储暗示暂停降息")
    report = validate.apply_fact_gate(doc, client=llm, jev=jev)
    assert s0["title"] == "美联储暗示暂停降息"
    assert report["rewrites"] == 1 and report["fixed"] >= 1

    # 超长改写（>24 字）被拒绝，保留原标题
    jev2 = _FakeJevAudit({s1["id"]: {"clean_title": 0.10, "facts_supported": 0.9, "grounding_grade": "faithful", "grounding_probs": {}}})
    long_llm = _FakeLLM(text="这是一个明显超过二十四个字符限制的非常冗长的改写后新闻标题示例")
    validate.apply_fact_gate(doc, client=long_llm, jev=jev2)
    assert s1["title"] == "另一汇总型标题表达"


def test_gate_jev_hallucination_rewrite_with_source_block():
    doc = make_edition()
    story = doc["stories"][0]
    story["tier"] = "deep"
    story["market_reaction"] = "板块反应。"
    story["watch_next"] = "后续关注。"
    story["sources"] = [{"name": "Reuters", "title": "ECB keeps rates unchanged at 2%"}]
    jev = _FakeJevAudit({
        story["id"]: {
            "clean_title": 0.95,
            "facts_supported": 0.20,
            "grounding_grade": "hallucinated_or_wrong",
            "grounding_probs": {"hallucinated_or_wrong": 0.85, "faithful": 0.05},
        },
    })
    llm = _FakeLLM(text="欧洲央行宣布维持利率在2%不变。")
    report = validate.apply_fact_gate(doc, client=llm, jev=jev)
    assert story["brief"] == "欧洲央行宣布维持利率在2%不变。"
    assert story["tier"] == "deep"
    assert report["rewrites"] == 1 and report["drops"] == 0
    assert "[Reuters] ECB keeps rates unchanged at 2%" in llm.calls[0][1]


def test_gate_jev_hallucination_demotes_without_client():
    doc = make_edition()
    story = doc["stories"][0]
    story["tier"] = "deep"
    story["market_reaction"] = "无依据市场反应。"
    story["watch_next"] = "无依据后续。"
    story["sources"] = [{"name": "AP", "title": "Talks stall in Geneva"}]
    doc.setdefault("stats", {})["deep_stories"] = sum(1 for s in doc["stories"] if s.get("tier") == "deep")
    before_deep = doc["stats"]["deep_stories"]
    jev = _FakeJevAudit({
        story["id"]: {
            "clean_title": 0.9,
            "facts_supported": 0.15,
            "grounding_grade": "hallucinated_or_wrong",
            "grounding_probs": {"hallucinated_or_wrong": 0.90},
        },
    })
    report = validate.apply_fact_gate(doc, client=None, jev=jev)
    assert story["tier"] == "brief"
    assert story["market_reaction"] == ""
    assert story["watch_next"] == ""
    assert report["found"] >= 1 and report["fixed"] >= 1 and report["drops"] == 1
    assert doc["stats"]["deep_stories"] == before_deep - 1
    assert doc["stats"]["gate_fixed"] == report["fixed"]


def test_gate_jev_noop_and_exception_and_no_sources():
    doc = make_edition()
    for s in doc["stories"]:
        s["sources"] = []
    base = copy.deepcopy(doc)
    assert validate.apply_fact_gate(doc, client=None, jev=None) == {"found": 0, "fixed": 0, "rewrites": 0, "drops": 0, "residual": 0}
    assert doc["stories"] == base["stories"]

    # 无 source title 的事件不送 Jev
    jev_empty = _FakeJevAudit({})
    validate.apply_fact_gate(doc, client=None, jev=jev_empty)
    assert jev_empty.jobs == []

    # 边界未达阈值 + 抛异常均不改动、不崩溃
    doc["stories"][0]["sources"] = [{"name": "BBC", "title": "Summit opens"}]
    doc["stories"][0]["tier"] = "deep"
    doc["stories"][0]["market_reaction"] = "保留。"
    jev_border = _FakeJevAudit({
        doc["stories"][0]["id"]: {
            "clean_title": 0.50,
            "facts_supported": 0.25,
            "grounding_grade": "hallucinated_or_wrong",
            "grounding_probs": {"hallucinated_or_wrong": 0.69},
        },
    })
    validate.apply_fact_gate(doc, client=None, jev=jev_border)
    assert doc["stories"][0]["tier"] == "deep"
    assert doc["stories"][0]["market_reaction"] == "保留。"

    jev_boom = _FakeJevAudit(boom=True)
    validate.apply_fact_gate(doc, client=None, jev=jev_boom)
    assert doc["stories"][0]["tier"] == "deep"
