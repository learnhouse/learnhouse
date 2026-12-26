"""Pages holding blocks of an edition this install lacks (content_nodes.KEPT).

An organization can lose the edition that added a block type, or move its
pages to an install without it. Those blocks must load and survive a
translation untouched.
"""

import copy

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
