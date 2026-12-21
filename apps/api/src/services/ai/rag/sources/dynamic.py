"""Dynamic pages: the TipTap document plus the files its blocks uploaded."""

from __future__ import annotations

from typing import Callable, Optional

from sqlmodel import select

from src.db.courses.activities import Activity, ActivityTypeEnum
from src.db.courses.blocks import Block, BlockTypeEnum
from src.services.courses.activities.dynamic_content import strip_dynamic_content
from src.services.courses.activities.comment_marks import strip_comment_marks
from src.services.courses.activities import content_nodes
from src.services.courses.activities import experiences as exp
from src.services.ai.rag.media import Media, status_of, transcript_segments
from src.services.ai.rag.sources import SourceContext, source
from src.services.ai.rag.formats import (
    html_text,
    is_safe_file_name,
    join,
    read_pdf_pages,
    prose_strings,
)
from src.services.ai.rag.types import Segment, SourceType

# ProseMirror only defines heading levels 1-6.
MAX_HEADING_LEVEL = 6
MAX_MAGIC_HTML_CHARS = 20_000

# Folder each uploaded block type is stored under (see services/blocks/block_types).
_BLOCK_DIRS = {
    BlockTypeEnum.BLOCK_DOCUMENT_PDF: "pdfBlock",
    BlockTypeEnum.BLOCK_AUDIO: "audioBlock",
    BlockTypeEnum.BLOCK_VIDEO: "videoBlock",
    BlockTypeEnum.BLOCK_IMAGE: "imageBlock",
}


@source(ActivityTypeEnum.TYPE_DYNAMIC)
async def extract(activity: Activity, ctx: SourceContext) -> list[Segment]:
    # Markdown and embed pages only store an external URL, so the walk yields
    # nothing for them and they are found by name (activity_summary). Fetching
    # arbitrary URLs server-side is not worth the SSRF exposure.
    # The index is shared by every reader, so it only holds what every reader
    # sees: conditional blocks and variables are left out.
    segments = [Segment(
        text=extract_text_from_prosemirror(strip_comment_marks(strip_dynamic_content(activity.content))),
        source_type=SourceType.PAGE,
    )]
    blocks = (await ctx.db.execute(
        select(Block).where(Block.activity_id == activity.id)
    )).scalars().all()
    for block in blocks:
        segments += await _block_segments(block, activity, ctx)
    return segments


# ---------------------------------------------------------------------------
# Uploaded blocks
# ---------------------------------------------------------------------------

def _block_file_key(block: Block, ctx: SourceContext) -> Optional[str]:
    content = block.content or {}
    folder = _BLOCK_DIRS.get(block.block_type)
    file_id, file_format = content.get("file_id"), content.get("file_format")
    if not (folder and is_safe_file_name(block.block_uuid) and is_safe_file_name(file_id)
            and is_safe_file_name(file_format)):
        return None
    activity_uuid = content.get("activity_uuid") or (ctx.activity.activity_uuid if ctx.activity else "")
    if not is_safe_file_name(activity_uuid):
        return None
    return f"{ctx.activity_dir(activity_uuid)}/dynamic/blocks/{folder}/{block.block_uuid}/{file_id}.{file_format}"


async def _block_segments(block: Block, activity: Activity, ctx: SourceContext) -> list[Segment]:
    content = block.content or {}
    label = content.get("file_name") or ""

    if block.block_type == BlockTypeEnum.BLOCK_DOCUMENT_PDF:
        key = _block_file_key(block, ctx)
        return [
            Segment(text=text, source_type=SourceType.PDF_BLOCK, block_uuid=block.block_uuid, locator={"page": page})
            for page, text in (await read_pdf_pages(key) if key else [])
        ]

    if block.block_type in (BlockTypeEnum.BLOCK_AUDIO, BlockTypeEnum.BLOCK_VIDEO):
        source_type = SourceType.AUDIO_BLOCK if block.block_type == BlockTypeEnum.BLOCK_AUDIO else SourceType.VIDEO_BLOCK
        segments = []
        if label:
            kind = "Audio" if source_type == SourceType.AUDIO_BLOCK else "Video"
            segments.append(Segment(text=f"{kind} in activity '{activity.name}': {label}",
                                    source_type=source_type, block_uuid=block.block_uuid))
        key = _block_file_key(block, ctx)
        if key:
            media = Media(org_id=activity.org_id, owner="block", owner_id=block.id, source_key=key,
                          status=status_of(content))
            segments += await transcript_segments(ctx, media, source_type, block.block_uuid)
        return segments

    if block.block_type == BlockTypeEnum.BLOCK_IMAGE:
        alt = content.get("alt") or content.get("caption") or ""
        text = join([f"Image in activity '{activity.name}'", label and f"File: {label}",
                     alt and f"Description: {alt}"], ". ")
        return [Segment(text=text, source_type=SourceType.IMAGE_BLOCK, block_uuid=block.block_uuid)]

    if block.block_type == BlockTypeEnum.BLOCK_CUSTOM:
        text = join(prose_strings(content))
        return [Segment(text=text, source_type=SourceType.CUSTOM_BLOCK, block_uuid=block.block_uuid)]

    return []


# ---------------------------------------------------------------------------
# TipTap / ProseMirror document
# ---------------------------------------------------------------------------

def extract_text_from_prosemirror(content) -> str:
    """Walk a TipTap/ProseMirror JSON tree and return its text.

    Keeps heading hierarchy as # markers. Interactive blocks that keep their
    text in node attributes (quizzes, flipcards, scenarios, ...) are included,
    without answer keys or solutions.
    """
    if not content or not isinstance(content, dict):
        return ""
    parts: list[str] = []
    _walk_prosemirror_node(content, parts)
    return "\n".join(parts).strip()


def _walk_prosemirror_node(node: dict, parts: list[str]) -> None:
    handler = _NODE_HANDLERS.get(node.get("type", ""))
    if handler is not None:
        handler(node, parts)
        return
    for child in _child_nodes(node):
        _walk_prosemirror_node(child, parts)


def _child_nodes(node: dict) -> list:
    """Only the dict children of a stored node.

    ``content`` may be missing, a scalar, or hold non-node entries; dropping
    those keeps a poisoned row from crashing the whole re-index.
    """
    children = node.get("content")
    if not isinstance(children, list):
        return []
    return [child for child in children if isinstance(child, dict)]


def _attrs(node: dict) -> dict:
    attrs = node.get("attrs")
    return attrs if isinstance(attrs, dict) else {}


def _str(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _safe_heading_level(node: dict) -> int:
    """Clamp a stored heading level to the ProseMirror range.

    ``activity.content`` is free-form JSON, so ``level`` is untrusted: used raw
    as a string repeat count an oversized value asks for a multi-GB allocation
    and OOM-kills the indexing worker. Anything that isn't a real int is 1.
    """
    level = _attrs(node).get("level", 1)
    if isinstance(level, bool) or not isinstance(level, int):
        return 1
    return max(1, min(level, MAX_HEADING_LEVEL))


def _collect_inline_text(node: dict) -> str:
    texts = []
    for child in _child_nodes(node):
        if child.get("type") == "text":
            text = child.get("text", "")
            texts.append(text if isinstance(text, str) else "")
        elif child.get("type") == "hardBreak":
            texts.append("\n")
        elif child.get("type") == "inlineMath":
            latex = _str(_attrs(child).get("latex"))
            texts.append(f"${latex}$" if latex else "")
        else:
            texts.append(_collect_inline_text(child))
    return "".join(texts)


def _append(parts: list[str], text: str) -> None:
    if text:
        parts.append(text)


def _text(node, parts):
    text = node.get("text", "")
    if text and isinstance(text, str):
        parts.append(text)


def _heading(node, parts):
    texts = _collect_inline_text(node)
    if texts:
        parts.append("#" * _safe_heading_level(node) + " " + texts)


def _paragraph(node, parts):
    _append(parts, _collect_inline_text(node))


def _list(node, parts):
    for child in _child_nodes(node):
        _walk_prosemirror_node(child, parts)


def _list_item(node, parts):
    texts = []
    for child in _child_nodes(node):
        if child.get("type") == "paragraph":
            t = _collect_inline_text(child)
            if t:
                texts.append(t)
        else:
            _walk_prosemirror_node(child, parts)
    if texts:
        parts.append("- " + " ".join(texts))


def _blockquote(node, parts):
    for child in _child_nodes(node):
        sub_parts: list[str] = []
        _walk_prosemirror_node(child, sub_parts)
        parts.extend("> " + p for p in sub_parts)


def _code_block(node, parts):
    texts = _collect_inline_text(node)
    if texts:
        parts.append(f"```\n{texts}\n```")


def _callout(node, parts):
    texts = _collect_inline_text(node)
    if texts:
        parts.append(f"[{node.get('type')}] {texts}")


def _table(node, parts):
    _append(parts, _str(_attrs(node).get("caption")))
    for row in _child_nodes(node):
        cells = [t for t in (_collect_inline_text(cell) for cell in _child_nodes(row)) if t]
        if cells:
            parts.append(" | ".join(cells))


def _h5p(node, parts):
    # Embed-only: the interactive content lives on the author's H5P host, so
    # the title is all there is. An emptied block may still carry the title of
    # the embed it used to hold; skip it so search stops citing it.
    attrs = _attrs(node)
    if _str(attrs.get("h5pUrl")) and _str(attrs.get("title")):
        parts.append(f"[H5P interactive content] {_str(attrs.get('title'))}")


def _quiz(node, parts):
    # Question and option text plus the author's explanation. Never the key:
    # not the `correct` flags, short-answer accepted_answers or numeric
    # correct_value / tolerance.
    for question in _attrs(node).get("questions") or []:
        if not isinstance(question, dict) or not _str(question.get("question")):
            continue
        answers = [_str(a.get("answer")) for a in question.get("answers") or [] if isinstance(a, dict)]
        explanation = _str(question.get("explanation"))
        parts.append(join([f"Quiz question: {_str(question.get('question'))}",
                           *(f"- {a}" for a in answers if a),
                           explanation and f"Explanation: {explanation}"]))


def _flipcard(node, parts):
    attrs = _attrs(node)
    _append(parts, join([_str(attrs.get("question")) and f"Flashcard: {_str(attrs.get('question'))}",
                         _str(attrs.get("answer")) and f"Answer: {_str(attrs.get('answer'))}"]))


def _scenarios(node, parts):
    attrs = _attrs(node)
    lines = [_str(attrs.get("title")) and f"Scenario: {_str(attrs.get('title'))}"]
    for step in attrs.get("scenarios") or []:
        if not isinstance(step, dict):
            continue
        lines.append(_str(step.get("text")))
        for o in step.get("options") or []:
            if isinstance(o, dict) and _str(o.get("text")):
                lines.append(f"- {_str(o.get('text'))}")
                # Feedback a learner sees after picking this option (optional).
                lines.append(_str(o.get("feedback")))
        ending = step.get("ending")
        lines.append(_str(ending.get("title")) if isinstance(ending, dict) else "")
    _append(parts, join(lines))


def _flipcard_grid(node, parts):
    # The deck title (Experiences flashcards), then each card.
    _append(parts, _str(_attrs(node).get("title")) and f"Flashcards: {_str(_attrs(node).get('title'))}")
    for child in _child_nodes(node):
        _walk_prosemirror_node(child, parts)


# Experiences blocks. Like quizzes, search gets what a learner reads but not
# the answer key: no item -> category or venn zone mapping, no myth/fact or
# mistake flags, no right option, estimate, code lock or word guess answer, no
# pin -> label placement, no property grid ticks, and no reflection model
# answer or key points (learners write before they see them). Sequence steps,
# match sides and diagram labels are listed sorted rather than in their solved
# order. Explanations stay in: they are taught content, and search should
# find them.


def _sorted_texts(entries, key):
    return sorted({t for t in (_str(e.get(key)) for e in exp.items(entries)) if t}, key=str.casefold)


def _exp_head(label, attrs):
    title = _str(attrs.get("title"))
    return [f"{label}: {title}" if title else label, _str(attrs.get("instructions"))]


def _exp_sort(node, parts):
    attrs = _attrs(node)
    _append(parts, join([
        *_exp_head("Sorting activity", attrs),
        *(f"Category: {c}" for c in _sorted_texts(attrs.get("categories"), "label")),
        *(f"- {t}" for t in _sorted_texts(attrs.get("items"), "text")),
        *(_str(i.get("explanation")) for i in exp.items(attrs.get("items"))),
    ]))


def _exp_sequence(node, parts):
    attrs = _attrs(node)
    _append(parts, join([
        *_exp_head("Ordering activity", attrs),
        *(f"- {t}" for t in _sorted_texts(attrs.get("items"), "text")),
    ]))


def _exp_match(node, parts):
    attrs = _attrs(node)
    _append(parts, join([
        *_exp_head("Matching activity", attrs),
        *(f"- {t}" for t in _sorted_texts(attrs.get("pairs"), "left")),
        *(f"- {t}" for t in _sorted_texts(attrs.get("pairs"), "right")),
    ]))


def _exp_hotspot(node, parts):
    attrs = _attrs(node)
    spots = exp.items(attrs.get("spots"))
    _append(parts, join([
        *_exp_head("Image activity", attrs),
        *(join([_str(s.get("label")), _str(s.get("explanation"))], " - ") for s in spots),
    ]))


def _exp_gaps(node, parts):
    attrs = _attrs(node)
    words = sorted({a[0] for a in exp.gap_answers(attrs.get("text"))}, key=str.casefold)
    _append(parts, join([
        *_exp_head("Fill the gaps", attrs),
        _str(exp.gaps_text(attrs.get("text"), answers=False)),
        words and f"Word bank: {', '.join(words)}",
    ]))


def _exp_myth_fact(node, parts):
    attrs = _attrs(node)
    _append(parts, join([
        *_exp_head("Myth or fact", attrs),
        *(join([_str(st.get("text")) and f"Statement: {_str(st.get('text'))}", _str(st.get("explanation"))])
          for st in exp.items(attrs.get("statements"))),
    ]))


def _exp_speed_round(node, parts):
    attrs = _attrs(node)
    lines = _exp_head("Speed round", attrs)
    for q in exp.items(attrs.get("questions")):
        options = q.get("options") if isinstance(q.get("options"), list) else []
        lines.append(join([_str(q.get("prompt")) and f"Question: {_str(q.get('prompt'))}",
                           *(f"- {_str(o)}" for o in options if _str(o))]))
    _append(parts, join(lines))


def _exp_estimate(node, parts):
    attrs = _attrs(node)
    _append(parts, join([_str(attrs.get("question")) and f"Estimate: {_str(attrs.get('question'))}",
                         _str(attrs.get("explanation"))]))


def _exp_spot_mistake(node, parts):
    attrs = _attrs(node)
    segments = exp.items(attrs.get("segments"))
    glue = "\n" if attrs.get("kind") == "code" else " "
    passage = glue.join(t for t in (_str(s.get("text")) for s in segments) if t)
    _append(parts, join([*_exp_head("Spot the mistake", attrs), passage,
                         *(_str(s.get("explanation")) for s in segments)]))


def _exp_code_lock(node, parts):
    attrs = _attrs(node)
    clues = exp.items(attrs.get("clues"))
    _append(parts, join([
        *_exp_head("Puzzle", attrs), _str(attrs.get("story")),
        *(join([_str(c.get("question")) and f"Clue: {_str(c.get('question'))}",
                _str(c.get("hint")) and f"Hint: {_str(c.get('hint'))}"]) for c in clues),
        _str(attrs.get("reward")),
    ]))


def _exp_venn(node, parts):
    attrs = _attrs(node)
    sets = attrs.get("sets") if isinstance(attrs.get("sets"), dict) else {}
    labels = [_str(s.get("label")) for s in (sets.get("a"), sets.get("b")) if isinstance(s, dict)]
    _append(parts, join([
        *_exp_head("Compare", attrs),
        " / ".join(t for t in labels if t) and f"Sets: {' / '.join(t for t in labels if t)}",
        *(f"- {t}" for t in _sorted_texts(attrs.get("items"), "text")),
        *(_str(i.get("explanation")) for i in exp.items(attrs.get("items"))),
    ]))


def _exp_label(node, parts):
    attrs = _attrs(node)
    distractors = attrs.get("distractors") if isinstance(attrs.get("distractors"), list) else []
    labels = {t for t in (_str(p.get("label")) for p in exp.items(attrs.get("pins"))) if t}
    labels |= {t for t in (_str(x) for x in distractors) if t}
    _append(parts, join([
        *_exp_head("Label the diagram", attrs),
        labels and f"Labels: {', '.join(sorted(labels, key=str.casefold))}",
    ]))


def _exp_word_guess(node, parts):
    attrs = _attrs(node)
    _append(parts, join([
        *_exp_head("Word guess", attrs),
        *(join([_str(w.get("clue")) and f"Clue: {_str(w.get('clue'))}", _str(w.get("explanation"))])
          for w in exp.items(attrs.get("words"))),
    ]))


def _exp_confidence(node, parts):
    attrs = _attrs(node)
    lines = _exp_head("Confidence check", attrs)
    for q in exp.items(attrs.get("questions")):
        options = q.get("options") if isinstance(q.get("options"), list) else []
        lines.append(join([_str(q.get("prompt")) and f"Question: {_str(q.get('prompt'))}",
                           *(f"- {_str(o)}" for o in options if _str(o)), _str(q.get("explanation"))]))
    _append(parts, join(lines))


def _exp_matrix(node, parts):
    attrs = _attrs(node)
    rows = [t for t in (_str(r.get("label")) for r in exp.items(attrs.get("rows"))) if t]
    columns = [t for t in (_str(c.get("label")) for c in exp.items(attrs.get("columns"))) if t]
    _append(parts, join([
        *_exp_head("Property grid", attrs),
        columns and f"Properties: {', '.join(columns)}",
        *(f"- {t}" for t in rows),
    ]))


def _exp_reflect(node, parts):
    attrs = _attrs(node)
    guiding = attrs.get("guidingQuestions") if isinstance(attrs.get("guidingQuestions"), list) else []
    _append(parts, join([
        _str(attrs.get("title")) and f"Reflection: {_str(attrs.get('title'))}",
        _str(attrs.get("prompt")),
        *(f"- {_str(g)}" for g in guiding if _str(g)),
    ]))


def _math(node, parts):
    equation = _str(_attrs(node).get("math_equation"))
    if equation:
        parts.append(f"$$ {equation} $$")


def _code_playground(node, parts):
    # The exercise as a learner sees it: never the solution or test cases.
    attrs = _attrs(node)
    hints = [h for h in (_str(h) for h in attrs.get("hints") or []) if h]
    starter = _str(attrs.get("starterCode"))
    _append(parts, join([
        _str(attrs.get("description")) and f"Coding exercise ({_str(attrs.get('languageName')) or 'code'}): "
                                           f"{_str(attrs.get('description'))}",
        *(f"Hint: {h}" for h in hints),
        starter and f"```\n{starter}\n```",
    ]))


def _web_preview(node, parts):
    attrs = _attrs(node)
    _append(parts, join([_str(attrs.get("title")) and f"Link: {_str(attrs.get('title'))}",
                         _str(attrs.get("description"))]))


def _library(node, parts):
    snapshot = _attrs(node).get("snapshot")
    if isinstance(snapshot, dict) and _str(snapshot.get("name")):
        parts.append(f"Resource: {_str(snapshot.get('name'))}")


def _magic(node, parts):
    attrs = _attrs(node)
    html = attrs.get("htmlContent")
    body = html_text(html[:MAX_MAGIC_HTML_CHARS]) if isinstance(html, str) and html.strip() else ""
    if body:
        _append(parts, join([_str(attrs.get("title")) and f"Interactive element: {_str(attrs.get('title'))}", body]))


def _children_of(node, parts):
    for child in _child_nodes(node):
        _walk_prosemirror_node(child, parts)


def _titled(label: str, *keys: str):
    """A container whose attrs title its content (a tab, a timeline step...)."""
    def handler(node, parts):
        attrs = _attrs(node)
        title = " ".join(t for t in (_str(attrs.get(k)) for k in keys) if t)
        if title:
            parts.append(f"{label}: {title}" if label else title)
        _children_of(node, parts)
    return handler


def _toggle(node, parts):
    _append(parts, _str(_attrs(node).get("summary")))
    _children_of(node, parts)


def _modern_callout(node, parts):
    title = _str(_attrs(node).get("title"))
    if title:
        parts.append(title)
    _children_of(node, parts)


def _task_item(node, parts):
    texts = [t for t in (_collect_inline_text(c) for c in _child_nodes(node) if c.get("type") == "paragraph") if t]
    if texts:
        parts.append("- " + " ".join(texts))


def _quote_block(node, parts):
    _blockquote(node, parts)
    attrs = _attrs(node)
    who = ", ".join(t for t in (_str(attrs.get("author")), _str(attrs.get("role"))) if t)
    if who:
        parts.append(f"— {who}")


def _table_of_contents(node, parts):
    # Lists the page's headings, which are indexed where they are.
    return None


def _gallery(node, parts):
    for image in _attrs(node).get("images") or []:
        if isinstance(image, dict):
            _append(parts, join([_str(image.get("caption")), _str(image.get("alt"))], ". "))


def _image_compare(node, parts):
    attrs = _attrs(node)
    sides = [attrs.get(k) if isinstance(attrs.get(k), dict) else {} for k in ("before", "after")]
    labels = [join([_str(s.get("label")), _str(s.get("alt"))], ": ") for s in sides]
    if any(labels):
        parts.append("Image comparison: " + " / ".join(x for x in labels if x))


def _chart(node, parts):
    attrs = _attrs(node)
    data = attrs.get("data") if isinstance(attrs.get("data"), dict) else {}
    labels = [_str(x) for x in data.get("labels") or []]
    lines = [_str(attrs.get("title")) and f"Chart: {_str(attrs.get('title'))}"]
    for series in data.get("series") or []:
        if not isinstance(series, dict):
            continue
        values = series.get("values") if isinstance(series.get("values"), list) else []
        pairs = [f"{label} {value:g}" for label, value in zip(labels, values)
                 if label and isinstance(value, (int, float)) and not isinstance(value, bool)]
        name = _str(series.get("name"))
        if name or pairs:
            lines.append(f"{name}: {', '.join(pairs)}" if pairs else name)
    if len(lines) == 1 and any(labels):
        lines.append(", ".join(x for x in labels if x))
    _append(parts, join(lines))


def _registered(node, parts):
    """A block registered from outside the core editor (content_nodes)."""
    registered = content_nodes.get(node.get("type"))
    lines = registered.lines(_attrs(node)) if registered else []
    if lines:
        _append(parts, join([f"{registered.label}: {lines[0]}", *lines[1:]]))


def _stats(node, parts):
    for item in _attrs(node).get("items") or []:
        if not isinstance(item, dict):
            continue
        value = item.get("value")
        value = _str(value) if not isinstance(value, (int, float)) or isinstance(value, bool) else f"{value:g}"
        shown = f"{_str(item.get('prefix'))}{value}{_str(item.get('suffix'))}" if value else ""
        _append(parts, join([" ".join(x for x in (shown, _str(item.get("label"))) if x),
                             _str(item.get("description"))], ": "))


def _file_card(node, parts):
    attrs = _attrs(node)
    _append(parts, join([_str(attrs.get("name")) and f"File: {_str(attrs.get('name'))}",
                         _str(attrs.get("description"))], ". "))


_NODE_HANDLERS: dict[str, Callable[[dict, list[str]], None]] = {
    "text": _text,
    "heading": _heading,
    "paragraph": _paragraph,
    "bulletList": _list,
    "orderedList": _list,
    "listItem": _list_item,
    "blockquote": _blockquote,
    "codeBlock": _code_block,
    "calloutInfo": _callout,
    "calloutWarning": _callout,
    "calloutDanger": _callout,
    "calloutSuccess": _callout,
    "table": _table,
    "blockH5P": _h5p,
    "blockQuiz": _quiz,
    "flipcard": _flipcard,
    "scenarios": _scenarios,
    "flipcardGrid": _flipcard_grid,
    "blockMathEquation": _math,
    "blockCode": _code_playground,
    "blockWebPreview": _web_preview,
    "blockLibrary": _library,
    "blockMagic": _magic,
    "expSort": _exp_sort,
    "expSequence": _exp_sequence,
    "expMatch": _exp_match,
    "expHotspot": _exp_hotspot,
    "expGaps": _exp_gaps,
    "expMythFact": _exp_myth_fact,
    "expSpeedRound": _exp_speed_round,
    "expEstimate": _exp_estimate,
    "expSpotMistake": _exp_spot_mistake,
    "expCodeLock": _exp_code_lock,
    "expVenn": _exp_venn,
    "expLabel": _exp_label,
    "expWordGuess": _exp_word_guess,
    "expConfidence": _exp_confidence,
    "expMatrix": _exp_matrix,
    "expReflect": _exp_reflect,
    "toggleBlock": _toggle,
    "callout": _modern_callout,
    "tabItem": _titled("", "title"),
    "timelineItem": _titled("", "label", "title"),
    "keyTakeaways": _titled("", "title"),
    "taskItem": _task_item,
    "quoteBlock": _quote_block,
    "tableOfContents": _table_of_contents,
    "gallery": _gallery,
    "imageCompare": _image_compare,
    "chart": _chart,
    "statHighlights": _stats,
    "fileCard": _file_card,
    **{name: _registered for name in content_nodes.names()},
}
