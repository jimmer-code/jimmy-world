from jworld.stories import pick_top


def test_single_source_story_not_top():
    stories = [
        {"id": 0, "imp": 10, "n": 1, "region": "asia", "thread": None},
        {"id": 1, "imp": 8, "n": 6, "region": "europe", "thread": None},
    ]
    assert pick_top(stories, n=1) == [1]
