"""Unit tests for src/services/ai/captions.py (VTT engine, no real model/ffmpeg)."""

import src.services.ai.captions as cap


# --- VTT sanitizing --------------------------------------------------------

def test_sanitize_adds_header_and_strips_fences():
    raw = "```vtt\n00:00:01.000 --> 00:00:02.000\nHello\n```"
    out = cap.sanitize_vtt(raw)
    assert out.startswith("WEBVTT")
    assert "```" not in out
    assert "Hello" in out


def test_sanitize_converts_srt_commas():
    raw = "WEBVTT\n\n00:00:01,500 --> 00:00:02,750\nHi"
    out = cap.sanitize_vtt(raw)
    assert "00:00:01.500 --> 00:00:02.750" in out


def test_sanitize_empty():
    assert cap.sanitize_vtt("") == "WEBVTT\n"


# --- shifting / merging ----------------------------------------------------

def test_shift_vtt_offsets_timestamps():
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nA\n"
    out = cap.shift_vtt(vtt, 600)  # +10 min
    assert "00:10:01.000 --> 00:10:02.000" in out


def test_shift_vtt_noop_on_zero():
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nA\n"
    assert cap.shift_vtt(vtt, 0) == vtt


def test_merge_chunks_single_header():
    a = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nA\n"
    b = "WEBVTT\n\n00:10:01.000 --> 00:10:02.000\nB\n"
    merged = cap.merge_vtt_chunks([a, b])
    assert merged.count("WEBVTT") == 1
    assert "A" in merged and "B" in merged
    assert "00:10:01.000" in merged


def test_has_cues():
    assert cap.has_cues("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nX")
    assert not cap.has_cues("WEBVTT\n\n(no cues)")


def test_mm_ss_timestamps_recognized():
    # Gemini emits MM:SS.mmm (no hours), and this MUST be recognized as cues,
    # otherwise every real transcript fails with "no cues".
    vtt = "WEBVTT\n\n00:01.800 --> 00:03.200\nHello"
    assert cap.has_cues(vtt)
    shifted = cap.shift_vtt(vtt, 600)  # +10 min -> normalizes to HH:MM:SS
    assert "00:10:01.800 --> 00:10:03.200" in shifted


def test_sanitize_srt_comma_mm_ss():
    out = cap.sanitize_vtt("WEBVTT\n\n00:01,800 --> 00:03,200\nHi")
    assert "00:01.800 --> 00:03.200" in out
    assert cap.has_cues(out)


# --- credit estimation -----------------------------------------------------

def test_estimate_credits():
    assert cap.estimate_credits(0, 0) == 1          # min 1
    assert cap.estimate_credits(60, 0) == 1         # <10min -> 1 chunk
    assert cap.estimate_credits(600, 0) == 1        # exactly 10min -> 1 chunk
    assert cap.estimate_credits(601, 0) == 2        # spills to 2 chunks
    assert cap.estimate_credits(600, 3) == 4        # 1 chunk + 3 translations


# --- transcription / translation (mocked model) ----------------------------

async def test_transcribe_stitches_chunks(monkeypatch, tmp_path):
    calls = {"n": 0}

    async def _fake_generate(**kwargs):
        calls["n"] += 1
        return "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nline"

    import src.services.ai.llm as llm
    monkeypatch.setattr(llm, "generate", _fake_generate)

    c0 = tmp_path / "chunk_0000.mp3"
    c1 = tmp_path / "chunk_0001.mp3"
    c0.write_bytes(b"ID3fake0")
    c1.write_bytes(b"ID3fake1")

    out = await cap.transcribe_to_vtt([str(c0), str(c1)], "gemini-x", source_language="en")
    assert calls["n"] == 2
    assert out.count("WEBVTT") == 1
    # chunk 0 keeps its time, chunk 1 is offset by +10 min.
    assert "00:00:01.000 --> 00:00:02.000" in out
    assert "00:10:01.000 --> 00:10:02.000" in out


async def test_transcribe_raises_without_cues(monkeypatch, tmp_path):
    async def _empty(**kwargs):
        return "WEBVTT\n\n(silence)"

    import src.services.ai.llm as llm
    monkeypatch.setattr(llm, "generate", _empty)
    c0 = tmp_path / "chunk_0000.mp3"
    c0.write_bytes(b"x")
    import pytest
    with pytest.raises(cap.NoSpeechError):
        await cap.transcribe_to_vtt([str(c0)], "gemini-x")


async def test_transcribe_raises_on_no_audio():
    import pytest
    with pytest.raises(ValueError):
        await cap.transcribe_to_vtt([], "gemini-x")


async def test_translate_vtt(monkeypatch):
    async def _fake(**kwargs):
        # echo a translated cue
        return "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nBonjour"

    import src.services.ai.llm as llm
    monkeypatch.setattr(llm, "generate", _fake)
    out = await cap.translate_vtt("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHello", "French", "gemini-x")
    assert "Bonjour" in out and out.startswith("WEBVTT")


async def test_translate_raises_without_cues(monkeypatch):
    async def _fake(**kwargs):
        return "sorry I cannot"

    import src.services.ai.llm as llm
    monkeypatch.setattr(llm, "generate", _fake)
    import pytest
    with pytest.raises(ValueError):
        await cap.translate_vtt("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHello", "French", "gemini-x")


# --- missing ffmpeg ----------------------------------------------------------

def test_run_reports_missing_binary_instead_of_crashing():
    rc, out, err = cap._run(["/nonexistent/ffmpeg-lh-test", "-version"], 5)
    assert rc == 127
    assert out == b""
    assert b"not found" in err


async def test_extract_audio_chunks_reports_a_video_without_audio(monkeypatch, tmp_path, caplog):
    """ffmpeg's "no stream" failure means the upload has no audio track: an
    expected outcome raised as NoSpeechError, not logged as an error."""
    import logging

    import pytest

    stderr = (
        b"[out#0/segment @ 0x1] Output file does not contain any stream\n"
        b"Error opening output files: Invalid argument\n"
    )
    monkeypatch.setattr(cap, "_run", lambda args, timeout: (234, b"", stderr))
    with caplog.at_level(logging.INFO, logger=cap.logger.name), pytest.raises(cap.NoSpeechError):
        await cap.extract_audio_chunks(str(tmp_path / "in.mp4"), str(tmp_path))
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


async def test_extract_audio_chunks_logs_other_ffmpeg_failures(monkeypatch, tmp_path, caplog):
    import logging

    monkeypatch.setattr(cap, "_run", lambda args, timeout: (1, b"", b"Invalid data found when processing input"))
    with caplog.at_level(logging.ERROR, logger=cap.logger.name):
        assert await cap.extract_audio_chunks(str(tmp_path / "in.mp4"), str(tmp_path)) == []
    assert [r.levelno for r in caplog.records] == [logging.ERROR]


async def test_extract_audio_chunks_returns_empty_when_ffmpeg_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("LEARNHOUSE_FFMPEG_PATH", "/nonexistent/ffmpeg-lh-test")
    assert await cap.extract_audio_chunks(str(tmp_path / "in.mp4"), str(tmp_path)) == []


async def test_transcribe_runs_chunks_concurrently_and_keeps_their_order(monkeypatch, tmp_path):
    import asyncio

    state = {"running": 0, "peak": 0}
    paths = []
    for i in range(5):
        p = tmp_path / f"c{i}.mp3"
        p.write_bytes(b"x")
        paths.append(str(p))

    async def fake_chunk(path, model_name, source_language):
        state["running"] += 1
        state["peak"] = max(state["peak"], state["running"])
        idx = paths.index(path)
        # Later chunks finish first: the merge must still follow chunk order.
        await asyncio.sleep(0.01 * (5 - idx))
        state["running"] -= 1
        return f"WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nchunk{idx}\n"

    monkeypatch.setattr(cap, "_transcribe_chunk", fake_chunk)
    out = await cap.transcribe_to_vtt(paths, "gemini-x")
    assert state["peak"] == cap.TRANSCRIBE_CONCURRENCY
    assert [out.index(f"chunk{i}") for i in range(5)] == sorted(out.index(f"chunk{i}") for i in range(5))
    # Chunk 3 is offset by 3 x CHUNK_SECONDS.
    assert "00:30:01.000" in out


async def test_transcribe_failure_cancels_the_other_chunks(monkeypatch, tmp_path):
    import asyncio

    import pytest

    cancelled, started = [], []

    async def fake_chunk(path, model_name, source_language):
        started.append(path)
        if path.endswith("bad"):
            raise ValueError("provider said no")
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            cancelled.append(path)
            raise
        return "WEBVTT\n"

    monkeypatch.setattr(cap, "_transcribe_chunk", fake_chunk)
    with pytest.raises(ValueError, match="provider said no"):
        await cap.transcribe_to_vtt(["a", "bad", "c", "d"], "gemini-x")
    # The chunk running alongside the failure was cancelled, and the ones
    # still waiting for a slot never called the model.
    assert cancelled == ["a"]
    assert started == ["a", "bad"]
