"""Editor Plus content in the RAG index and in page translations."""

import copy

from src.services.courses.translations import content as c
from src.tests.services.editor_plus_fixtures import plus_page


# ─── RAG ─────────────────────────────────────────────────────────────────────


# ─── translations ────────────────────────────────────────────────────────────


def test_translation_segments_of_new_attrs():
    segs = c.iter_segments(plus_page())
    attrs: dict = {}
    for seg in segs:
        if seg.kind == "attr":
            attrs.setdefault((seg.node_type, seg.attr_path), seg.text)
    for key, value in {
        ("table", ("caption",)): "Team progress",
        ("callout", ("title",)): "Remember",
        ("tabItem", ("title",)): "Light",
        ("timelineItem", ("label",)): "Step 1",
        ("tableOfContents", ("title",)): "On this page",
        ("keyTakeaways", ("title",)): "Remember this",
        ("chart", ("data", "labels", 1)): "High",
        ("chart", ("data", "series", 0, "name")): "Height",
        ("statHighlights", ("items", 0, "description")): "of learners",
        ("gallery", ("images", 0, "caption")): "A leaf",
        ("imageCompare", ("before", "alt")): "Green tree",
        ("fileCard", ("description",)): "Print it.",
        ("quoteBlock", ("role",)): "Designer",
        ("blockQuiz", ("questions", 1, "accepted_answers", 0)): "chlorophyll",
        ("blockQuiz", ("questions", 0, "explanation")): "Chlorophyll reflects green light.",
    }.items():
        assert attrs.get(key) == value, key
    # Symbols, numbers and numeric answers are never sent for translation.
    assert ("statHighlights", ("items", 0, "suffix")) not in attrs
    assert ("blockQuiz", ("questions", 1, "accepted_answers", 1)) not in attrs
    assert not any("correct_value" in s.attr_path or "value" in s.attr_path for s in segs)
    math = next(s for s in segs if s.kind == "text" and s.text.startswith("Energy"))
    assert math.text == "Energy is <x1/> here." and math.atoms[1]["type"] == "inlineMath"


def test_translated_page_keeps_structure_and_answer_list_length():
    page = plus_page()
    segs = c.iter_segments(page)
    translated, report = c.apply_segments(page, {s.id: f"«{s.text}»" for s in segs})
    assert report["missing"] == [] and report["applied"] == len(segs)
    quiz = translated["content"][-1]["attrs"]["questions"]
    assert quiz[1]["accepted_answers"] == ["«chlorophyll»", "42"] and quiz[2]["correct_value"] == 6
    chart = next(n for n in translated["content"] if n["type"] == "chart")
    assert chart["attrs"]["data"]["labels"] == ["«Low»", "«High»"] and chart["attrs"]["data"]["series"][0]["values"] == [4, 15.5]
    stats = next(n for n in translated["content"] if n["type"] == "statHighlights")["attrs"]["items"]
    assert stats[0]["value"] == "92" and stats[0]["suffix"] == "%" and stats[1]["prefix"] == "~"
    para = translated["content"][1]
    assert para["attrs"] == {"textAlign": "justify"} and para["content"][1] == {"type": "inlineMath", "attrs": {"latex": "E=mc^2"}}
    stripped = copy.deepcopy(translated)
    assert c.current_translations(page, stripped)
