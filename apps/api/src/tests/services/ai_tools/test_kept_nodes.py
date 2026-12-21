"""Pages holding blocks of an edition this install lacks (content_nodes.KEPT).

An organization can lose the edition that added a block type, or move its
pages to an install without it. Without the registration, those blocks must
load, survive every write and read path untouched, and show no text; they
cannot be newly written.
"""

import copy
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.services.ai.tools import block_specs as bs
from src.services.ai.tools import content_blocks as cb
from src.services.ai.tools import doc_ops as d
from src.services.ai.tools import markdown as md
from src.services.ai.rag.sources.dynamic import extract_text_from_prosemirror
from src.services.courses.activities import content_nodes
from src.services.courses.translations import content as tr

API = Path(__file__).resolve().parents[4]
REGISTERED = bool(content_nodes.names())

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


oss_only = pytest.mark.skipif(REGISTERED, reason="EE blocks are registered in this process; see the subprocess test")


def test_runs_without_the_registration_too():
    """When something registered the blocks here (the EE suite in the same
    run), check the install without them in a clean process."""
    if not REGISTERED:
        return
    env = {k: v for k, v in os.environ.items() if k != "LEARNHOUSE_FORCE_EE"}
    env["LEARNHOUSE_DISABLE_EE"] = "1"
    done = subprocess.run(
        [sys.executable, "-m", "pytest", str(Path(__file__).relative_to(API)), "-q", "-p", "no:cacheprovider"],
        cwd=API, env=env, capture_output=True, text=True, timeout=300,
    )
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]


@oss_only
def test_the_page_loads_and_new_ones_cannot_be_written():
    assert set(content_nodes.kept()) == {"diagram", "scene3d"}
    assert d.loadable_problems(page()) == []
    problems = d.strict_problems(copy.deepcopy(DIAGRAM))
    assert problems and "cannot be written here" in problems[0]


@oss_only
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


@oss_only
def test_they_show_no_text_and_replace_text_skips_them():
    doc = page()
    assert "Seed" not in d.block_text(doc) and "Tyre" not in d.block_text(doc)
    assert "Seed" not in extract_text_from_prosemirror(doc)
    assert list(d._attr_strings(doc["content"][1])) == []


@oss_only
def test_markdown_keeps_them():
    text = md.doc_to_markdown(page())
    assert "<!-- block [1] diagram" in text and "<!-- block [3] scene3d" in text
    kept = [n for n in md.convert(text, keep_blocks=True).doc["content"] if n["type"] == md.KEEP]
    assert [(n["path"], n["node_type"]) for n in kept] == [([1], "diagram"), ([3], "scene3d")]


@oss_only
def test_translation_leaves_them_untouched():
    doc = page()
    segments = tr.iter_segments(doc)
    assert {s.node_type for s in segments} <= {"paragraph"}
    translated, _ = tr.apply_segments(doc, {s.id: s.text.upper() for s in segments})
    assert translated["content"][1] == DIAGRAM and translated["content"][3] == SCENE


@oss_only
def test_no_typed_block_or_catalog_entry():
    assert "diagram" not in bs.BLOCK_TYPES and "scene_3d" not in bs.BLOCK_TYPES
    assert "diagram" not in cb.CATALOG and "scene3d" not in cb.CATALOG
    # "diagram" still means the labelled picture, as before.
    assert cb._LOOKUP[cb._key("diagram")] == "expLabel"
