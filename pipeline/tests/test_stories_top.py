from jworld.stories import pick_top


def test_single_source_story_not_top():
    stories = [
        {"id": 0, "imp": 10, "n": 1, "region": "asia", "thread": None},
        {"id": 1, "imp": 8, "n": 6, "region": "europe", "thread": None},
    ]
    assert pick_top(stories, n=1) == [1]


def test_same_media_burst_treated_as_single_source():
    """单媒体连发（sources_unique=1, n=3）按单源处理，不占多源 Top 席位。"""
    stories = [
        {"id": 0, "imp": 10, "n": 3, "sources_unique": 1, "region": "asia", "thread": None},
        {"id": 1, "imp": 8, "n": 6, "sources_unique": 3, "region": "europe", "thread": None},
    ]
    assert pick_top(stories, n=1) == [1]
