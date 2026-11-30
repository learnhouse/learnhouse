"""Sentence-aware, token-bounded chunks without downloadable language models."""

from bisect import bisect_left, bisect_right
import re

import tiktoken


_SENTENCE_END = re.compile(r'''[.!?。！？]+["'”’»)\]]*\s*|\n+''')


# Markdown headings, as the page extractor writes them ("## Title").
_HEADING = re.compile(r"^(#{1,6})[ \t]+(\S.*?)[ \t]*$", re.MULTILINE)
MAX_HEADING_CONTEXT_LINES = 3
MAX_HEADING_CONTEXT_CHARS = 120


def split_text(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    """Keep source characters intact while preferring sentence/paragraph ends.

    Token offsets are calculated once for the full document. Each window is
    checked independently because BPE tokenization can change at a boundary.
    The overlap never exceeds its token budget and every chunk adds new text.
    """
    return [text[start:end] for start, end in split_spans(text, chunk_size, chunk_overlap)]


def with_heading_context(text: str, spans: list[tuple[int, int]]) -> list[str]:
    """The chunks of ``text``, each continuation prefixed with the headings it
    sits under. A chunk cut from the middle of a section otherwise loses what
    the section is about, both for retrieval and for whoever reads it."""
    headings = [(m.start(), len(m.group(1)), m.group(0).strip()) for m in _HEADING.finditer(text)]
    chunks = []
    for start, end in spans:
        chunk = text[start:end]
        stack: list[tuple[int, str]] = []
        for position, level, line in headings:
            if position >= start:
                break
            stack = [h for h in stack if h[0] < level] + [(level, line[:MAX_HEADING_CONTEXT_CHARS])]
        opening = _HEADING.match(chunk.lstrip())
        if opening:
            # The chunk opens its own section: keep only the sections above it.
            stack = [h for h in stack if h[0] < len(opening.group(1))]
        lines = [line for _, line in stack[-MAX_HEADING_CONTEXT_LINES:]]
        chunks.append("\n".join([*lines, chunk.lstrip("\n")]) if lines else chunk)
    return chunks


def split_spans(text: str, chunk_size: int, chunk_overlap: int) -> list[tuple[int, int]]:
    """``split_text`` as (start, end) offsets into ``text``."""
    if chunk_size < 4 or not 0 <= chunk_overlap < chunk_size:
        raise ValueError("chunk_size must be at least 4 and overlap smaller than chunk_size")
    if not text.strip():
        return []

    tokenizer = tiktoken.get_encoding("cl100k_base")
    tokens = tokenizer.encode_ordinary(text)
    decoded, offsets = tokenizer.decode_with_offsets(tokens)
    if decoded != text:
        raise ValueError("Text must contain valid Unicode characters")
    offsets.append(len(text))
    boundaries = [match.end() for match in _SENTENCE_END.finditer(text)]

    chunks: list[tuple[int, int]] = []
    start = previous_end = 0
    while start < len(text):
        first_token = max(0, bisect_right(offsets, start) - 1)
        end = offsets[min(first_token + chunk_size, len(tokens))]
        end = max(end, start + 1)
        boundary_index = bisect_right(boundaries, end) - 1
        if end < len(text) and boundary_index >= 0 and boundaries[boundary_index] > previous_end:
            end = boundaries[boundary_index]
            # A heading belongs with the text after it: rather than end a
            # chunk on one, leave it to open the next chunk.
            while (boundary_index > 0 and boundaries[boundary_index - 1] > max(start, previous_end)
                   and _HEADING.fullmatch(text[boundaries[boundary_index - 1]:end].strip())):
                boundary_index -= 1
                end = boundaries[boundary_index]

        chunk_tokens = tokenizer.encode_ordinary(text[start:end])
        while len(chunk_tokens) > chunk_size:
            end -= 1
            chunk_tokens = tokenizer.encode_ordinary(text[start:end])
        if end <= previous_end:
            # A boundary can retokenize slightly larger than its original
            # window. Drop overlap and retry so even long unbroken text moves
            # forward without sacrificing any source characters.
            start = previous_end
            continue

        chunks.append((start, end))
        if end == len(text):
            break

        next_start = end
        if chunk_overlap:
            suffix_bytes = b"".join(
                tokenizer.decode_single_token_bytes(token)
                for token in chunk_tokens[-chunk_overlap:]
            )
            # A token may start midway through a UTF-8 character. Ignoring
            # only that incomplete prefix chooses a later character boundary;
            # emitted chunks always slice the original text, never decoded
            # token fragments, so no character is lost or replaced.
            next_start = end - len(suffix_bytes.decode("utf-8", errors="ignore"))
            while len(tokenizer.encode_ordinary(text[next_start:end])) > chunk_overlap:
                next_start += 1
            # Start the overlap at a sentence or line start when one falls
            # inside it, rather than mid-sentence.
            first = bisect_left(boundaries, next_start)
            if first < len(boundaries) and boundaries[first] < end:
                next_start = boundaries[first]
        start = next_start if next_start > start else end
        previous_end = end

    return chunks
