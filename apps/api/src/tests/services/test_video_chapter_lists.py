"""A video's chapter list is cleaned the same way whoever wrote it."""

from types import SimpleNamespace

from src.services.utils.video_chapters import MAX_CHAPTERS, normalize_chapters


def test_a_messy_list_is_cleaned():
    raw = [
        {"start_seconds": 60, "title": '  "Setting   up." '}, SimpleNamespace(start_seconds="5", title="Intro"),
        {"start": 65, "title": "Too close"}, {"start": "x", "title": "No time"}, {"start": 10, "title": None},
        {"start": -1, "title": "Before"}, {"start": float("nan"), "title": "Nowhere"}, {"start": 90, "title": " "},
        {"start": 500, "title": "After the end"},
    ]
    assert normalize_chapters(raw, 300) == [{"start": 0.0, "title": "Intro"}, {"start": 60.0, "title": "Setting up"}]


def test_one_chapter_is_no_list_and_long_lists_are_cut():
    assert normalize_chapters([{"start": 0, "title": "All"}], None) == [] and normalize_chapters(None, None) == []
    many = [{"start": i * 60, "title": f"Part {i}"} for i in range(40)]
    assert len(normalize_chapters(many, None)) == MAX_CHAPTERS
