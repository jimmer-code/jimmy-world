from __future__ import annotations

import json
from pathlib import Path

from jworld import cluster, edition, stories
from jworld.geo import Geo
from jworld.jev import JevClient


class VectorEmbedder:
    def __init__(self, vectors):
        self.vectors = vectors

    def embed(self, texts):
        return self.vectors


def test_embedding_clusters_and_fallback_vectors(monkeypatch):
    items = [
        {"title": "伊朗谈判取得进展", "summary": "美国与伊朗代表会面", "hours_ago": 1, "source": "a"},
        {"title": "美国伊朗继续谈判", "summary": "双方代表讨论停火", "hours_ago": 2, "source": "b"},
    ]
    out = cluster.cluster_items(items, embedder=VectorEmbedder([[1, 0], [0.99, 0.1]]), threshold=0.7)
    assert len(out["clusters"]) == 1
    fallback = cluster._fallback_vectors(["伊朗谈判", "伊朗停火"])
    assert len(fallback) == 2 and cluster._sparse_cosine(fallback[0], fallback[1]) > 0


def test_cluster_entity_guard_time_decay_and_gray_pairs():
    items = [
        {"title": "美国总统谈判", "hours_ago": 0, "region": "americas"},
        {"title": "美国总统会面", "hours_ago": 1, "region": "americas"},
        {"title": "日本首相会面", "hours_ago": 1, "region": "asia"},
        {"title": "日本首相会面后续", "hours_ago": 40, "region": "asia"},
    ]
    vectors = [[1, 0], [0.99, 0.1], [0.8, 0.6], [0.8, 0.6]]
    out = cluster.cluster_items(items, embedder=VectorEmbedder(vectors), threshold=0.78)
    # The first two share an entity and are close. The unrelated Japan item
    # does not get absorbed into that cluster by the entity guard.
    assert any(set(c["ids"]) == {0, 1} for c in out["clusters"])
    assert len(out["clusters"]) >= 2
    delayed = cluster.cluster_items(
        [{"title": "法国选举", "hours_ago": 0}, {"title": "德国选举", "hours_ago": 0}],
        embedder=VectorEmbedder([[1, 0], [0.8, 0.6]]), threshold=0.9,
    )
    assert delayed["gray_pairs"] and delayed["gray_pairs"][0]["similarity"] == 0.8


class Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


def test_jev_decisions_request_parse_and_disk_cache(monkeypatch, tmp_path: Path):
    seen = []

    def fake_urlopen(request, timeout):
        body = json.loads(request.data)
        seen.append((request.full_url, request.get_header("Authorization"), body))
        if "same_event" in body["questions"]:
            return Response({"answers": {"same_event": {"type": "noul", "noul": 0.9}}})
        return Response({
            "answers": {
                "is_real_news": {"type": "noul", "noul": 0.92},
                "impact": {"type": "score", "score": 3.2},
                "materiality": {"type": "score", "score": 3.4},
                "durability": {"type": "score", "score": 2.8},
                "market_impact": {"type": "score", "score": 3.0},
                "china_relevance": {"type": "noul", "noul": 0.70},
            }
        })

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    client = JevClient(api_key="secret", base_url="https://openrouter.ai/api/alpha/decisions", cache_dir=tmp_path)
    assert client.adjudicate_merge("A", "B") == 0.9
    assert len(seen) == 1
    assert seen[0][0].endswith("/decisions")
    assert seen[0][1] == "Bearer secret"
    assert seen[0][2]["model"] == "typesafe/jev-1.14"
    assert seen[0][2]["questions"]["same_event"]["type"] == "noul"
    assert client.adjudicate_merge("A", "B") == 0.9
    assert len(seen) == 1

    scored = client.score_clusters([{"ids": [0], "sources_n": 2, "min_hours_ago": 1}], [{"title": "央行降准", "source": "WSCN"}])
    assert scored[0]["is_real_news"] == 0.92
    assert scored[0]["importance"] == "high"
    assert scored[0]["importance_score"] > 8.0
    for dim in ("impact", "materiality", "durability", "market_impact"):
        assert 1.0 <= scored[0][dim] <= 5.0
        assert seen[1][2]["questions"][dim]["type"] == "score"
        assert len(seen[1][2]["questions"][dim]["criteria"]) == 5
    assert scored[0]["impact"] == 4.2
    assert scored[0]["materiality"] == 4.4


def test_jev_without_key_uses_heuristic_score():
    client = JevClient(api_key="")
    scores = client.score_clusters([{"sources_n": 3, "min_hours_ago": 2, "is_china_hint": True}], [])
    assert scores[0]["is_real_news"] > 0.25
    assert scores[0]["china_relevance"] >= 0.7
    assert scores[0]["importance_score"] > 5.0
    for dim in ("impact", "materiality", "durability", "market_impact"):
        assert 1.0 <= scores[0][dim] <= 5.0


class MissingCardClient:
    concurrency = 1

    def __init__(self):
        self.calls = []

    def chat_json(self, system, user, tag=""):
        self.calls.append((tag, user))
        ids = [int(line.split("事件 ", 1)[1].split()[0].split("（", 1)[0]) for line in user.splitlines() if line.startswith("事件 ")]
        if tag == "C-0":
            return {"cards": [{"id": ids[0], "title": "第一件事", "brief": "简介", "why": "影响", "country": "伊朗", "iso3": "IRN", "place": "德黑兰，伊朗", "lat": 35.7, "lng": 51.4, "cat": "politics"}]}
        return {"cards": [{"id": sid, "title": f"事件{sid}", "brief": "简介", "why": "影响", "country": "伊朗", "iso3": "IRN", "place": "德黑兰，伊朗", "lat": 35.7, "lng": 51.4, "cat": "politics"} for sid in ids]}


def test_step_c_retries_all_missing_ids():
    client = MissingCardClient()
    items = [{"title": f"原始标题{i}", "source": "test", "url": f"https://e/{i}"} for i in range(3)]
    cands = [{"e": f"事件{i}", "ids": [i], "imp": 8} for i in range(3)]
    groups = [{"cands": [i], "imp": 8} for i in range(3)]
    # 深度与快讯分批生成：全用快讯档，三件同在 C-0 一批，首轮漏掉两件后拆半重跑
    out = stories.step_c(client, Geo(), cands, items, groups, deep_ids=set())
    assert len(out) == 3
    assert {row["title"] for row in out} == {"第一件事", "事件1", "事件2"}
    assert any("missing" in tag for tag, _ in client.calls)


class DClient:
    def __init__(self):
        self.payloads = []

    def chat_json(self, system, user, tag=""):
        self.payloads.append(user)
        return {}


def test_step_d_am_pm_prompt_differs():
    rows = [{"id": 0, "title": "一件事", "brief": "简介", "place": "德黑兰，伊朗"}]
    client = DClient()
    stories.step_d(client, rows, {}, None, edition="2026-11-24-am")
    stories.step_d(client, rows, {}, None, edition="2026-11-24-pm")
    assert "早报" in client.payloads[0]
    assert "晚报" in client.payloads[1]


def test_save_rebuilds_index_from_editions(tmp_path: Path):
    doc = edition.build_edition(
        edition="2026-11-24-pm", generated="2026-11-24T10:00:00Z", headline="今日世界发生了几件值得关注的事情" * 2,
        top=[], stories=[], links=[], threads=[], data={}, data_notes={}, stats={}, model="test"
    )
    edition.save(tmp_path, doc)
    doc2 = dict(doc)
    doc2["id"] = "2026-11-24-am"
    edition.save(tmp_path, doc2)
    index = json.loads((tmp_path / "index.json").read_text())
    assert [row["id"] for row in index] == ["2026-11-24-pm", "2026-11-24-am"]


def test_jev_v2_defaults_and_gray_pair_lower_bound_062():
    from jworld import config

    assert config.JEV_BASE_URL == "https://openrouter.ai/api/v1/decisions"
    assert config.JEV_PAIR_CAP == 26

    items = [
        {"title": "法国选举结果", "hours_ago": 0},
        {"title": "德国选举结果", "hours_ago": 0},
    ]
    # 0.60 below new 0.62 lower bound -> excluded from gray_pairs
    low = cluster.cluster_items(items, embedder=VectorEmbedder([[1.0, 0.0], [0.60, 0.80]]), threshold=0.9)
    assert low["gray_pairs"] == []
    # 0.64 >= 0.62 -> included in gray_pairs
    high = cluster.cluster_items(items, embedder=VectorEmbedder([[1.0, 0.0], [0.64, 0.7684]]), threshold=0.9)
    assert len(high["gray_pairs"]) == 1
    assert 0.62 <= high["gray_pairs"][0]["similarity"] < 0.9


def test_jev_choice_helper_and_multimodal_decide_key(tmp_path: Path):
    assert JevClient._choice({"choice": "single_hard_news", "probabilities": {"single_hard_news": 0.6, "pr_or_noise": 0.2}}) == (
        "single_hard_news", {"single_hard_news": 0.75, "pr_or_noise": 0.25}, 0.75,
    )
    assert JevClient._choice({"probabilities": {"a": 0.3, "b": 0.7}, "confidence": 82}) == (
        "b", {"a": 0.3, "b": 0.7}, 0.82,
    )
    assert JevClient._choice({"choice": "tie"}) == ("tie", {"tie": 1.0}, 1.0)
    assert JevClient._choice("editorial_photo") == ("editorial_photo", {"editorial_photo": 1.0}, 1.0)
    assert JevClient._choice(None) == (None, {}, 0.0)

    client = JevClient(api_key="k", cache_dir=tmp_path)
    p_list_a = client._key([{"type": "text", "text": "hi"}, {"type": "image_url", "image_url": {"url": "data:x"}}], {"q": 1})
    p_list_b = client._key([{"type": "text", "text": "hi"}, {"type": "image_url", "image_url": {"url": "data:x"}}], {"q": 1})
    p_dict_a = client._key({"b": 2, "a": 1}, {"q": 1})
    p_dict_b = client._key({"a": 1, "b": 2}, {"q": 1})
    assert p_list_a == p_list_b
    assert p_dict_a == p_dict_b
    assert p_list_a != p_dict_a


def test_jev_score_clusters_article_type_criteria_and_confidence(monkeypatch):
    client = JevClient(api_key="secret")
    seen = {}

    def fake_decide(state, questions, tag=""):
        seen.update(questions)
        return {
            "is_real_news": {"noul": 0.88},
            "china_relevance": {"noul": 0.72},
            "article_type": {
                "choice": "routine_admin_or_corp",
                "probabilities": {"routine_admin_or_corp": 0.7, "single_hard_news": 0.3},
                "confidence": 0.7,
            },
            "impact": {"score": 2.0, "confidence": 0.8},
            "materiality": {"score": 3.0, "confidence": 0.6},
            "durability": {"score": 2.0, "confidence": 0.7},
            "market_impact": {"score": 1.5, "confidence": 0.9},
            "china_investor_impact": {"score": 1.8, "confidence": 0.5},
        }

    monkeypatch.setattr(client, "decide", fake_decide)
    scored = client.score_clusters([{"ids": [0], "sources_n": 2, "min_hours_ago": 1}], [{"title": "某行完成定增"}])
    assert set(seen["is_real_news"]["criteria"]) == {"true", "false"}
    assert set(seen["china_relevance"]["criteria"]) == {"true", "false"}
    assert seen["article_type"]["type"] == "choice"
    assert set(seen["article_type"]["criteria"]) == {
        "single_hard_news", "multi_topic_digest", "commentary_opinion", "routine_admin_or_corp", "pr_or_noise",
    }
    assert scored[0]["article_type"] == "routine_admin_or_corp"
    assert scored[0]["article_type_conf"] == 0.7
    assert scored[0]["article_type_probs"] == {"routine_admin_or_corp": 0.7, "single_hard_news": 0.3}
    assert scored[0]["confidence"] == 0.7


def test_jev_adjudicate_relation_and_shared_v2_methods(monkeypatch):
    client = JevClient(api_key="secret")
    captured = []

    def fake_decide(state, questions, tag=""):
        captured.append((tag, state, questions))
        if tag == "relation":
            if "SUBSET" in state:
                return {"relation": {"choice": "duplicate_or_subset", "probabilities": {"duplicate_or_subset": 0.82, "distinct_related": 0.14, "unrelated": 0.04}}}
            if "LEGACY" in state:
                return {"same_event": {"noul": 0.77}}
            return {"relation": {"choice": "distinct_related", "probabilities": {"duplicate_or_subset": 0.1, "distinct_related": 0.85, "unrelated": 0.05}}}
        if tag == "audit":
            return {
                "facts_supported": {"noul": 0.91},
                "grounding_grade": {"choice": "faithful", "probabilities": {"faithful": 0.9, "minor_extrapolation": 0.1, "hallucinated_or_wrong": 0.0}},
                "clean_single_event_title": {"noul": 0.95},
                "editorial_value": {"score": 2.6},
            }
        if tag == "delta":
            return {"edition_delta": {"choice": "material_development", "probabilities": {"material_development": 0.86, "same_unchanged": 0.14}}}
        if tag == "image":
            return {"photo_quality": {"choice": "editorial_photo", "probabilities": {"editorial_photo": 0.88, "logo_or_banner": 0.08, "broken_or_cluttered": 0.04}, "confidence": 0.88}}
        return {}

    monkeypatch.setattr(client, "decide", fake_decide)
    rels = client.adjudicate_relations([(0, 1, "SUBSET A", "SUBSET B"), (2, 3, "LEGACY A", "LEGACY B"), (4, 5, "X", "Y")])
    assert rels[(0, 1)]["relation"] == "duplicate_or_subset" and rels[(0, 1)]["p_dup"] == 0.82
    assert rels[(2, 3)]["relation"] == "duplicate_or_subset" and rels[(2, 3)]["p_dup"] == 0.77
    assert rels[(4, 5)]["relation"] == "distinct_related" and rels[(4, 5)]["p_dup"] == 0.1

    audits = client.audit_stories([(7, "Source body", {"title": "T", "brief": "B"})])
    assert audits[7]["facts_supported"] == 0.91
    assert audits[7]["grounding_grade"] == "faithful"
    assert audits[7]["clean_title"] == 0.95
    assert audits[7]["editorial_value"] == 3.6

    deltas = client.adjudicate_deltas([(3, "Old text", "New text")])
    assert deltas[3]["delta"] == "material_development" and deltas[3]["p_dev"] == 0.86

    img = client.screen_image("AAAA", "Summit photo")
    assert img == {"quality": "editorial_photo", "probs": {"editorial_photo": 0.88, "logo_or_banner": 0.08, "broken_or_cluttered": 0.04}, "confidence": 0.88}
    img_state = next(s for t, s, _ in captured if t == "image")
    assert isinstance(img_state, list)
    assert img_state[1] == {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}}

    offline = JevClient(api_key="")
    assert offline.audit_story("src", {"title": "t"}) == {}
    assert offline.adjudicate_delta("a", "b") == {}
    assert offline.screen_image("AAAA") == {}
