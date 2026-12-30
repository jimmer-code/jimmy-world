"""深度叙事长文模块（jworld.stories.deep）单测。"""

from __future__ import annotations

from jworld import config
from jworld.llm import LLMError
from jworld.stories.deep import normalize_report, write_deep_reports


def _sample_report(tag: str = "测试") -> dict:
    p = f"{tag}事件在过去四十八小时内经历了从外交施压到实质行动的陡峭转折，多方表态与市场定价出现明显分化。" * 4
    return {
        "lead": f"{tag}导语：局势在关键节点骤然升级，市场与政策层面的博弈正在进入深水区。" * 2,
        "sections": [
            {"heading": "从施压到升级的转折", "body": f"{p}\n\n{p}"},
            {"heading": "产业链与市场定价", "body": f"{p}\n\n{p}"},
        ],
    }


def test_normalize_report_validates_and_counts():
    rep = normalize_report(_sample_report("古巴"))
    assert rep is not None
    assert rep["chars"] >= 300
    assert len(rep["sections"]) == 2
    assert "\n\n" in rep["sections"][0]["body"]
    assert normalize_report({"lead": "太短", "sections": [{"heading": "短", "body": "太短"}]}) is None
    assert normalize_report({}) is None


def test_write_deep_reports_covers_deep_stories_threads_and_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DEEP_REPORTS", True)
    monkeypatch.setattr(config, "DEEP_REPORT_CACHE_DIR", tmp_path / "deep")

    class FakeClient:
        model = "test-model"
        use_cache = True
        concurrency = 2

        def __init__(self):
            self.calls = []

        def chat_json(self, sys_prompt, payload, tag):
            self.calls.append(tag)
            return _sample_report(tag)

    def make_data():
        stories = [
            {"id": 0, "tier": "deep", "title": "美空袭古巴", "brief": "简述", "thread": "us-cuba",
             "sources": [{"name": "BBC", "title": "Strike", "url": "https://ex.com/1"}]},
            {"id": 1, "tier": "brief", "title": "普通简讯", "brief": "简述", "thread": None, "sources": []},
        ]
        threads = [{"id": "us-cuba", "name": "美古冲突", "note": "局势升级", "story_ids": [0], "history": []}]
        items = [{"url": "https://ex.com/1", "summary": "详细正文内容" * 30}]
        return stories, threads, items

    client = FakeClient()
    s1, t1, items = make_data()
    res1 = write_deep_reports(client, s1, t1, items, prev={"threads": [{"id": "us-cuba", "note": "此前施压"}]})
    assert res1 == {"stories": 1, "threads": 1, "cache_hits": 0}
    assert s1[0].get("report") and s1[0]["report"]["chars"] >= 300
    assert "report" not in s1[1]
    assert t1[0].get("report") and t1[0]["report"]["chars"] >= 300
    assert len(client.calls) == 2

    # 第二轮应 100% 命中磁盘缓存，不再调用 LLM
    client2 = FakeClient()
    s2, t2, items2 = make_data()
    res2 = write_deep_reports(client2, s2, t2, items2)
    assert res2 == {"stories": 1, "threads": 1, "cache_hits": 2}
    assert len(client2.calls) == 0


def test_write_deep_reports_tolerates_llm_errors(monkeypatch):
    monkeypatch.setattr(config, "DEEP_REPORTS", True)

    class FailingClient:
        model = "test-model"
        use_cache = False
        concurrency = 1

        def chat_json(self, sys_prompt, payload, tag):
            raise LLMError("boom")

    stories = [{"id": 0, "tier": "deep", "title": "事件", "brief": "简述", "sources": []}]
    threads = [{"id": "t1", "name": "主线", "note": "概述", "story_ids": [0]}]
    res = write_deep_reports(FailingClient(), stories, threads, [])
    assert res == {"stories": 0, "threads": 0, "cache_hits": 0}
    assert "report" not in stories[0]
    assert "report" not in threads[0]


def test_build_edition_preserves_thread_report():
    from jworld.edition import build_edition

    rep = normalize_report(_sample_report("主线"))
    doc = build_edition(
        edition="2026-12-30-16", generated="2026-12-30T08:00:00Z", headline="测试总述",
        top=[0], stories=[{"id": 0, "title": "事件", "report": rep}], links=[],
        threads=[{"id": "t1", "name": "主线", "note": "概述", "story_ids": [0], "history": [], "report": rep}],
        data={}, data_notes={}, stats={}, model="test",
    )
    assert doc["stories"][0]["report"] == rep
    assert doc["threads"][0]["report"] == rep
