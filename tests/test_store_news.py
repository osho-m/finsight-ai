from datetime import date

from finsight import store


def test_news_after_counts_and_lists_only_later_stories(database):
    count, rows = store.get_news_after("TEST", date(2025, 6, 30))
    assert count == 1
    assert [r["headline"] for r in rows] == ["Test Corp losses raise concern"]


def test_news_after_last_story_is_empty(database):
    assert store.get_news_after("TEST", date(2025, 7, 5)) == (0, [])
