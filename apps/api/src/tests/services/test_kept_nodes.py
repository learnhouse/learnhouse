"""Pages holding blocks of an edition this install lacks (content_nodes.KEPT).

An organization can lose the edition that added a block type, or move its
pages to an install without it. Those blocks must load, survive every write
and read path untouched, and show no text; they cannot be newly written.
"""

import copy

import pytest

from src.services.ai.tools import block_specs as bs
from src.services.ai.tools import content_blocks as cb
from src.services.ai.tools import doc_ops as d
from src.services.ai.tools import markdown as md
from src.services.courses.activities import content_nodes
from src.services.courses.translations import content as tr

DIAGRAM = {"type": "diagram", "attrs": {"title": "Loop", "data": {
    "nodes": [{"id": "a", "label": "Seed", "detail": "Starts it"}, {"id": "b", "label": "Tree"}],
    "links": [{"from": "a", "to": "b", "label": "grows"}]}}}
SCENE = {"type": "scene3d", "attrs": {"title": "Wheel", "data": {
    "parts": [{"id": "w", "shape": "cylinder", "label": "Tyre", "radius": 1, "length": 0.3, "motion": {"kind": "spin"}}]}}}


def page() -> dict:
    return {"type": "doc", "content": [
        {"type": "paragraph", "content": [{"type": "text", "text": "Intro"}]},
        copy.deepcopy(DIAGRAM),
        {"type": "paragraph", "content": [{"type": "text", "text": "Outro"}]},
        copy.deepcopy(SCENE),
    ]}


def test_the_blocks_are_known_without_their_edition():
    assert {"diagram", "scene3d"} <= set(content_nodes.kept())


def test_translation_leaves_them_untouched():
    doc = page()
    segments = tr.iter_segments(doc)
    assert {s.node_type for s in segments} <= {"paragraph"}
    translated, _ = tr.apply_segments(doc, {s.id: s.text.upper() for s in segments})
    assert translated["content"][1] == DIAGRAM and translated["content"][3] == SCENE


def test_the_page_loads_and_new_ones_cannot_be_written():
    assert d.loadable_problems(page()) == []
    problems = d.strict_problems(copy.deepcopy(DIAGRAM))
    assert problems and "cannot be written here" in problems[0]


def test_edits_around_them_leave_them_as_stored():
    doc = page()
    editor = d.Editor(doc)
    editor.replace([0], [d.paragraph([d.text_node("New intro")])])
    editor.move([3], "before", [1])
    editor.delete([1])  # paths name blocks as the page was: the diagram
    editor.check()
    assert doc["content"][1] == SCENE
    assert DIAGRAM not in doc["content"]
    with pytest.raises(d.DocError, match="cannot be written here"):
        edit = d.Editor(page())
        edit.set_attrs([1], {"title": "Changed"})
        edit.check()


def test_they_show_no_text_and_replace_text_skips_them():
    doc = page()
    assert "Seed" not in d.block_text(doc) and "Tyre" not in d.block_text(doc)
    assert list(d._attr_strings(doc["content"][1])) == []


def test_markdown_keeps_them():
    text = md.doc_to_markdown(page())
    assert "<!-- block [1] diagram" in text and "<!-- block [3] scene3d" in text
    kept = [n for n in md.convert(text, keep_blocks=True).doc["content"] if n["type"] == md.KEEP]
    assert [(n["path"], n["node_type"]) for n in kept] == [([1], "diagram"), ([3], "scene3d")]


def test_no_typed_block_or_catalog_entry():
    assert "diagram" not in bs.BLOCK_TYPES and "scene_3d" not in bs.BLOCK_TYPES
    for name in content_nodes.kept():
        assert name not in cb.CATALOG, name
