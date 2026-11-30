"""Token budgets and complete source coverage for local RAG chunking."""

import pytest
import tiktoken

from src.services.ai.rag.text_chunking import split_text


def _tokens(text):
    return tiktoken.get_encoding("cl100k_base").encode_ordinary(text)


@pytest.mark.parametrize("text", ["", "  \n\t", "\r\n\r\n"])
def test_empty_text_has_no_chunks(text):
    assert split_text(text, 512, 50) == []


def test_short_text_is_preserved_as_one_chunk():
    text = "  First sentence. Second sentence without punctuation\n"
    assert split_text(text, 512, 50) == [text]


@pytest.mark.parametrize("text", [
    "Hello world! " * 1000,
    "مرحبا بالعالم. 日本語の文章です。 👩🏽‍🚀🚀 café e\u0301\n" * 300,
    "a" * 30000,
    "🧑🏽‍💻" * 1000,
    "<|endoftext|> should be ordinary user content. " * 300,
], ids=["english", "multilingual", "unbroken", "emoji", "special-token-text"])
def test_zero_overlap_preserves_every_character_and_token_budget(text):
    chunks = split_text(text, 64, 0)
    assert "".join(chunks) == text
    assert all(chunk and len(_tokens(chunk)) <= 64 for chunk in chunks)
    assert all("\ufffd" not in chunk for chunk in chunks)


@pytest.mark.parametrize("size,overlap", [(64, 12), (8, 7)])
@pytest.mark.parametrize("kind", ["paragraphs", "unbroken", "multilingual"])
def test_overlap_is_deterministic_bounded_and_loses_no_text(size, overlap, kind):
    if kind == "paragraphs":
        text = "\n\n".join(f"Lesson {i:04}: a distinct point about learning number {i}." for i in range(30))
    elif kind == "unbroken":
        text = " ".join(f"distinct_word_{i:04}" for i in range(100))
    else:
        text = "\n".join(f"{i:04} 日本語の文章です。 👩🏽‍🚀 مرحبا بالعالم {i:04}." for i in range(30))
    chunks = split_text(text, size, overlap)
    assert chunks == split_text(text, size, overlap)
    _assert_complete_overlap(text, chunks, size, overlap)


def _assert_complete_overlap(text, chunks, size, overlap_budget):
    previous_start = previous_end = 0
    overlap_seen = False
    for index, chunk in enumerate(chunks):
        start = 0 if index == 0 else text.find(chunk, previous_start + 1)
        while index and start >= 0 and (
            start + len(chunk) <= previous_end
            or len(_tokens(text[start:previous_end])) > overlap_budget
        ):
            start = text.find(chunk, start + 1)
        assert 0 <= start <= previous_end
        assert start + len(chunk) > previous_end
        assert len(_tokens(chunk)) <= size
        if index:
            overlap = text[start:previous_end]
            assert len(_tokens(overlap)) <= overlap_budget
            overlap_seen |= bool(overlap)
        previous_start, previous_end = start, start + len(chunk)
    assert previous_end == len(text)
    assert overlap_seen


def test_embedding_service_uses_default_budget_and_overlap():
    from src.services.ai.rag.embedding_service import chunk_text

    text = "\n\n".join(f"Lesson {i:04}: a distinct point about learning number {i}." for i in range(300))
    chunks = chunk_text(text)
    assert len(chunks) > 1
    assert chunks == split_text(text, 512, 50)
    _assert_complete_overlap(text, chunks, 512, 50)


def test_chunk_prefers_complete_sentences_and_paragraphs():
    sentence = "Learning works better through practice.\n\n"
    chunks = split_text(sentence * 100, 32, 0)
    assert len(chunks) > 1
    assert all(chunk.endswith(".\n\n") for chunk in chunks)


@pytest.mark.parametrize("size,overlap", [(0, 0), (3, 0), (8, -1), (8, 8)])
def test_invalid_budgets_are_rejected(size, overlap):
    with pytest.raises(ValueError):
        split_text("lesson", size, overlap)


def test_overlap_starts_at_a_sentence_start_when_one_fits():
    sentences = [f"Point {i:03} explains one idea about learning in detail." for i in range(60)]
    text = " ".join(sentences)
    chunks = split_text(text, 64, 30)
    assert len(chunks) > 2
    # Every continuation opens with a whole sentence, not its tail.
    assert all(chunk.startswith("Point ") for chunk in chunks)
    _assert_complete_overlap(text, chunks, 64, 30)


def test_overlap_without_a_sentence_start_keeps_its_token_tail():
    text = " ".join(f"word{i:04}" for i in range(400))  # one endless sentence
    chunks = split_text(text, 64, 12)
    assert not chunks[1].startswith("word0000")
    _assert_complete_overlap(text, chunks, 64, 12)


def test_split_spans_slice_the_text():
    from src.services.ai.rag.text_chunking import split_spans

    text = "\n\n".join(f"Lesson {i:04}: a distinct point about learning number {i}." for i in range(60))
    spans = split_spans(text, 64, 12)
    assert [text[start:end] for start, end in spans] == split_text(text, 64, 12)
    assert split_spans("   ", 64, 12) == []


class TestHeadingContext:
    def _chunks(self, text, size=40, overlap=0):
        from src.services.ai.rag.text_chunking import split_spans, with_heading_context

        return with_heading_context(text, split_spans(text, size, overlap))

    def test_continuations_carry_the_headings_they_sit_under(self):
        body = " ".join(f"Refund step {i} needs a receipt and a reason." for i in range(20))
        text = f"# Refunds\n## Partial refunds\n{body}\n## Full refunds\nShort section."
        chunks = self._chunks(text)
        assert chunks[0].startswith("# Refunds\n## Partial refunds\nRefund step 0")
        middle = [c for c in chunks[1:] if "Refund step" in c]
        assert middle and all(c.startswith("# Refunds\n## Partial refunds\n") for c in middle)
        # A chunk that opens its own section keeps only the sections above it.
        last = next(c for c in chunks if "## Full refunds" in c)
        assert not last.startswith("# Refunds\n## Partial refunds")

    def test_section_opening_chunk_gets_only_its_parents(self):
        from src.services.ai.rag.text_chunking import with_heading_context

        text = "# Returns\nIntro sentence.\n## Restocking fees\nFees cover handling costs."
        cut = text.index("## Restocking")
        assert with_heading_context(text, [(0, cut), (cut, len(text))]) == [
            "# Returns\nIntro sentence.\n",
            "# Returns\n## Restocking fees\nFees cover handling costs.",
        ]

    def test_chain_is_capped_and_long_headings_are_clipped(self):
        from src.services.ai.rag.text_chunking import MAX_HEADING_CONTEXT_CHARS, with_heading_context

        heads = "\n".join(f"{'#' * level} Level {level}" for level in range(1, 6))
        text = f"{heads}\nDeep detail."
        cut = text.index("Deep")
        assert with_heading_context(text, [(0, cut), (cut, len(text))])[1] == (
            "### Level 3\n#### Level 4\n##### Level 5\nDeep detail."
        )
        text = f"# {'H' * 300}\nBody text."
        cut = text.index("Body")
        context = with_heading_context(text, [(0, cut), (cut, len(text))])[1].split("\n")[0]
        assert len(context) == MAX_HEADING_CONTEXT_CHARS

    def test_chunks_do_not_end_on_a_heading(self):
        body = " ".join(f"Refund step {i} needs a receipt and a reason." for i in range(20))
        text = f"# Refunds\n## Partial refunds\n{body}\n## Full refunds\n### Cards\nShort section."
        chunks = split_text(text, 40, 0)
        assert "".join(chunks) == text
        assert not any(chunk.rstrip().endswith(("## Full refunds", "### Cards")) for chunk in chunks)
        assert chunks[-1].startswith("## Full refunds\n")

    def test_text_without_headings_is_unchanged(self):
        text = " ".join(f"Plain sentence {i} without any heading." for i in range(40))
        assert self._chunks(text) == split_text(text, 40, 0)

    def test_embedding_service_adds_headings_only_when_asked(self):
        from src.services.ai.rag.embedding_service import chunk_text

        body = " ".join(f"Point {i} about mitochondria and energy." for i in range(200))
        text = f"# Cells\n{body}"
        plain, with_headings = chunk_text(text), chunk_text(text, headings=True)
        assert len(plain) == len(with_headings) > 1
        assert not plain[1].startswith("# Cells") and with_headings[1].startswith("# Cells\n")
