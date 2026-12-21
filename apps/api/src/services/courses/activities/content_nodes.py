"""Page node types that come from outside the core editor schema.

An edition or extension can add its own blocks to pages (the Enterprise
Edition adds some). It describes each one as a `ContentNode` and registers it
here; the core content code reads the registrations wherever it lists node
types: the page schema and its checks (doc_ops), typed blocks (block_specs),
the block catalog (content_blocks), search text, translations, outlines and
the Markdown read-back. A registered node is then checked, read, searched and
translated like a built-in one.

The Enterprise Edition registers its nodes from ``ee.services.content_nodes``
(``register_content_nodes(register)``), loaded the first time the registry is
read. That module must stay light: it is imported while the core modules that
read the registry are still being imported themselves.

Pages outlive the code that wrote them: an organization can lose the edition
that added a block, or move its content to an install without it. Node types
named in `KEPT` stay loadable when nothing registers them. Pages holding them
load, save and edit as before; the nodes are kept exactly as stored and show
no text, and new ones cannot be written.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping

logger = logging.getLogger(__name__)

EE_MODULE = "ee.services.content_nodes"

# Node types an optional edition adds, and the attributes they store. Without
# their registration they are kept untouched (see the module docstring).
KEPT: dict[str, tuple[str, ...]] = {
    "diagram": ("title", "data"),
    "scene3d": ("title", "data"),
}


def _no_lines(attrs: dict) -> list[str]:
    return []


def _no_strings(attrs: dict) -> Iterable[tuple[dict, str]]:
    return ()


@dataclass(frozen=True)
class TypedBlock:
    """How assistants write the node as a typed block (block_specs)."""

    name: str                    # the block's `type`, e.g. "my_block"
    model: type                  # pydantic model; its `type` field is Literal[name]
    build: Callable[[Any], dict]  # a validated model -> the editor node
    example: dict
    note: str = ""


@dataclass(frozen=True)
class ContentNode:
    name: str                    # the editor node type
    label: str                   # what a reader calls it ("Chart")
    attrs: tuple[str, ...]       # the attributes it stores (it has no children)
    # attribute -> check returning what is wrong with a value, or None
    validators: Mapping[str, Callable[[Any], str | None]] = field(default_factory=dict)
    # attrs -> the lines a learner reads in it (search, outlines, models)
    lines: Callable[[dict], list[str]] = _no_lines
    # attrs -> (owner, key) of each text replace_text may change
    strings: Callable[[dict], Iterable[tuple[dict, str]]] = _no_strings
    # translation paths into attrs ("title", "data.items.*.label")
    text_attrs: tuple[str, ...] = ()
    # describe_activity_blocks: its catalog entry and other names for it
    catalog: Mapping[str, Any] | None = None
    aliases: Mapping[str, str] = field(default_factory=dict)
    block: TypedBlock | None = None
    # A paragraph for the MCP Markdown guide.
    guide: str = ""


_NODES: dict[str, ContentNode] = {}
_loaded = False


def register(node: ContentNode) -> None:
    """Add a node type (a second registration of a name replaces the first).
    Register before the core content modules are imported: they read the
    registry once, as they load."""
    _NODES[node.name] = node


def nodes() -> tuple[ContentNode, ...]:
    _load()
    return tuple(_NODES.values())


def names() -> tuple[str, ...]:
    return tuple(node.name for node in nodes())


def get(name: Any) -> ContentNode | None:
    _load()
    return _NODES.get(name) if isinstance(name, str) else None


def kept() -> dict[str, tuple[str, ...]]:
    """The `KEPT` node types nothing registered: loadable, never written."""
    _load()
    return {name: attrs for name, attrs in KEPT.items() if name not in _NODES}


def typed_blocks() -> tuple[TypedBlock, ...]:
    return tuple(node.block for node in nodes() if node.block is not None)


def _load() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    from src.core.ee_hooks import is_ee_available

    if not is_ee_available():
        return
    try:
        if importlib.util.find_spec(EE_MODULE) is None:
            return
        module = importlib.import_module(EE_MODULE)
        module.register_content_nodes(register)
    except Exception:
        # Pages still load without them: their nodes are KEPT.
        logger.exception("content nodes: could not load %s", EE_MODULE)
