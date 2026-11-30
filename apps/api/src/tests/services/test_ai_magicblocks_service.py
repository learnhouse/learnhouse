"""Behavioral tests for MagicBlock session creation/persistence.

Covers src/services/ai/magicblocks.py lines 63-64 (user_id parameter on
create_magicblock_session) and lines 77-78 (user_id stored on the session
object), plus the Redis round-trip via save/get so user_id survives
serialization.
"""
import json

from src.services.ai import magicblocks as mb
from src.services.ai.schemas.magicblocks import MagicBlockContext


def _context():
    return MagicBlockContext(
        course_title="C",
        course_description="D",
        activity_name="A",
        activity_content_summary="S",
    )


class _FakeRedis:
    """Minimal in-memory Redis good enough for setex/get of JSON sessions."""

    def __init__(self):
        self.store = {}

    def setex(self, key, ttl, value):
        self.store[key] = value
        return True

    def get(self, key):
        return self.store.get(key)


def test_create_stores_user_id_on_session(monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr(mb, "get_redis_connection", lambda: fake)

    session = mb.create_magicblock_session(
        block_uuid="b1",
        activity_uuid="a1",
        context=_context(),
        user_id=55,
    )

    assert session.user_id == 55
    assert session.block_uuid == "b1"
    assert session.activity_uuid == "a1"
    assert session.session_uuid.startswith("mb_")


def test_create_defaults_user_id_to_none(monkeypatch):
    monkeypatch.setattr(mb, "get_redis_connection", lambda: _FakeRedis())
    session = mb.create_magicblock_session(
        block_uuid="b1", activity_uuid="a1", context=_context()
    )
    assert session.user_id is None


def test_create_persists_user_id_to_redis(monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr(mb, "get_redis_connection", lambda: fake)

    session = mb.create_magicblock_session(
        block_uuid="b1", activity_uuid="a1", context=_context(), user_id=55
    )

    key = mb.MAGICBLOCK_SESSION_KEY.format(session_uuid=session.session_uuid)
    stored = json.loads(fake.store[key])
    assert stored["user_id"] == 55


def test_user_id_round_trips_through_get(monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr(mb, "get_redis_connection", lambda: fake)

    created = mb.create_magicblock_session(
        block_uuid="b1", activity_uuid="a1", context=_context(), user_id=55
    )

    loaded = mb.get_magicblock_session(created.session_uuid)
    assert loaded is not None
    assert loaded.user_id == 55
    assert loaded.session_uuid == created.session_uuid


def test_create_returns_session_even_when_no_redis(monkeypatch):
    monkeypatch.setattr(mb, "get_redis_connection", lambda: None)
    session = mb.create_magicblock_session(
        block_uuid="b1", activity_uuid="a1", context=_context(), user_id=77
    )
    assert session.user_id == 77


async def test_generate_stream_reraises_on_provider_error(monkeypatch):
    """A provider failure must propagate as an exception, not be yielded as an
    "Error: ..." content chunk. Yielding it leaked exception detail to the
    client and defeated the router's credit-refund logic.

    After the provider-agnostic refactor the failure originates in the shared
    ``llm.generate_stream`` rather than a Gemini client, so we inject it there.
    """
    import pytest

    async def _boom_stream(**kwargs):
        raise RuntimeError("upstream provider 500")
        yield  # pragma: no cover - makes this an async generator

    monkeypatch.setattr(mb, "generate_stream", _boom_stream)

    session = mb.create_magicblock_session(
        block_uuid="b1", activity_uuid="a1", context=_context(), user_id=1
    )

    with pytest.raises(RuntimeError):
        async for _ in mb.generate_magicblock_stream(
            prompt="hi", session=session, model_name="gemini-x"
        ):
            pass


async def test_style_reference_primes_history_with_exemplar(monkeypatch):
    """A style_reference must be injected as a user/model exemplar pair at the
    FRONT of the history so the new block inherits its design language."""
    captured = {}

    async def _fake_stream(**kwargs):
        captured.update(kwargs)
        yield "<!DOCTYPE html><html></html>"

    monkeypatch.setattr(mb, "get_redis_connection", lambda: _FakeRedis())
    monkeypatch.setattr(mb, "generate_stream", _fake_stream)

    session = mb.create_magicblock_session(
        block_uuid="b1", activity_uuid="a1", context=_context()
    )

    async for _ in mb.generate_magicblock_stream(
        prompt="make a quiz",
        session=session,
        style_reference="<html>REFERENCE_MARKER</html>",
    ):
        pass

    history = captured["history"]
    assert history[0]["role"] == "user"
    assert "STYLE REFERENCE" in history[0]["content"]
    assert "REFERENCE_MARKER" in history[0]["content"]
    assert history[1]["role"] == "model"


async def test_no_style_reference_leaves_history_empty_on_first_turn(monkeypatch):
    captured = {}

    async def _fake_stream(**kwargs):
        captured.update(kwargs)
        yield "<!DOCTYPE html><html></html>"

    monkeypatch.setattr(mb, "get_redis_connection", lambda: _FakeRedis())
    monkeypatch.setattr(mb, "generate_stream", _fake_stream)

    session = mb.create_magicblock_session(
        block_uuid="b1", activity_uuid="a1", context=_context()
    )

    async for _ in mb.generate_magicblock_stream(prompt="build", session=session):
        pass

    assert captured["history"] == []
    assert captured["user_prompt"] == "build"


async def test_iteration_uses_surgical_edit_prompt(monkeypatch):
    """When iterating on existing HTML, the user prompt must carry the strict
    surgical-edit rules and embed the current HTML."""
    captured = {}

    async def _fake_stream(**kwargs):
        captured.update(kwargs)
        yield "<!DOCTYPE html><html></html>"

    monkeypatch.setattr(mb, "get_redis_connection", lambda: _FakeRedis())
    monkeypatch.setattr(mb, "generate_stream", _fake_stream)

    session = mb.create_magicblock_session(
        block_uuid="b1", activity_uuid="a1", context=_context()
    )
    session.iteration_count = 1

    async for _ in mb.generate_magicblock_stream(
        prompt="change the color",
        session=session,
        current_html="<html>ORIGINAL_BODY</html>",
    ):
        pass

    user_prompt = captured["user_prompt"]
    assert "SURGICAL CHANGE" in user_prompt
    assert "STRICT EDIT RULES" in user_prompt
    assert "ORIGINAL_BODY" in user_prompt


async def test_generation_appends_revision_snapshot(monkeypatch):
    async def _fake_stream(**kwargs):
        yield "<!DOCTYPE html><html><body>hi</body></html>"

    monkeypatch.setattr(mb, "get_redis_connection", lambda: _FakeRedis())
    monkeypatch.setattr(mb, "generate_stream", _fake_stream)

    session = mb.create_magicblock_session(
        block_uuid="b1", activity_uuid="a1", context=_context()
    )
    assert session.revisions == []

    async for _ in mb.generate_magicblock_stream(prompt="build a widget", session=session):
        pass

    assert len(session.revisions) == 1
    rev = session.revisions[0]
    assert rev.prompt == "build a widget"
    assert rev.revision_uuid.startswith("rev_")
    assert "hi" in rev.html
    assert session.iteration_count == 1


async def test_revisions_are_capped_at_max(monkeypatch):
    from src.services.ai.schemas.magicblocks import MagicBlockRevision

    async def _fake_stream(**kwargs):
        yield "<!DOCTYPE html><html></html>"

    monkeypatch.setattr(mb, "get_redis_connection", lambda: _FakeRedis())
    monkeypatch.setattr(mb, "generate_stream", _fake_stream)

    session = mb.create_magicblock_session(
        block_uuid="b1", activity_uuid="a1", context=_context()
    )
    session.revisions = [
        MagicBlockRevision(
            revision_uuid=f"rev_{i}", prompt="p", html="<html></html>", created_at=0.0
        )
        for i in range(mb.MAX_REVISIONS)
    ]

    async for _ in mb.generate_magicblock_stream(prompt="one more", session=session):
        pass

    assert len(session.revisions) == mb.MAX_REVISIONS
    assert session.revisions[-1].prompt == "one more"


async def test_iteration_replaces_earlier_html_in_history_with_a_placeholder(monkeypatch):
    """The current HTML rides on the new turn in full; earlier generated
    documents in the history are superseded, so they are not re-sent."""
    captured = {}

    async def _fake_stream(**kwargs):
        captured.update(kwargs)
        yield "<!DOCTYPE html><html>NEW</html>"

    monkeypatch.setattr(mb, "get_redis_connection", lambda: _FakeRedis())
    monkeypatch.setattr(mb, "generate_stream", _fake_stream)

    from src.services.ai.schemas.magicblocks import MagicBlockMessage

    session = mb.create_magicblock_session(block_uuid="b1", activity_uuid="a1", context=_context())
    session.iteration_count = 2
    session.message_history = [
        MagicBlockMessage(role="user", content="build a pendulum"),
        MagicBlockMessage(role="model", content="<html>" + "OLD_V1" * 1000 + "</html>"),
        MagicBlockMessage(role="user", content="make it blue"),
        MagicBlockMessage(role="model", content="<html>" + "OLD_V2" * 1000 + "</html>"),
    ]

    async for _ in mb.generate_magicblock_stream(
        prompt="slower swing", session=session, current_html="<html>CURRENT</html>"
    ):
        pass

    history = captured["history"]
    assert [m["content"] for m in history if m["role"] == "user"] == ["build a pendulum", "make it blue"]
    assert all(m["content"] == mb.EARLIER_OUTPUT_PLACEHOLDER for m in history if m["role"] == "model")
    assert "OLD_V1" not in str(history) and "OLD_V2" not in str(history)
    assert "CURRENT" in captured["user_prompt"]
    # The full output is still stored for the session (revisions, GET).
    assert session.message_history[-1].content == "<!DOCTYPE html><html>NEW</html>"


async def test_history_keeps_outputs_when_there_is_no_current_html(monkeypatch):
    captured = {}

    async def _fake_stream(**kwargs):
        captured.update(kwargs)
        yield "<!DOCTYPE html><html></html>"

    monkeypatch.setattr(mb, "get_redis_connection", lambda: _FakeRedis())
    monkeypatch.setattr(mb, "generate_stream", _fake_stream)

    from src.services.ai.schemas.magicblocks import MagicBlockMessage

    session = mb.create_magicblock_session(block_uuid="b1", activity_uuid="a1", context=_context())
    session.iteration_count = 1
    session.message_history = [
        MagicBlockMessage(role="user", content="build"),
        MagicBlockMessage(role="model", content="<html>KEEP_ME</html>"),
    ]
    async for _ in mb.generate_magicblock_stream(prompt="again", session=session):
        pass
    assert captured["history"][1]["content"] == "<html>KEEP_ME</html>"


def test_system_prompt_puts_the_lesson_context_after_the_shared_brief():
    """The brief is byte-identical for every lesson (a cacheable prefix);
    only the trailing CONTEXT section changes."""
    a = mb.build_magicblock_system_prompt(_context())
    b = mb.build_magicblock_system_prompt(MagicBlockContext(
        course_title="Other", course_description="X", activity_name="Y", activity_content_summary="Z",
    ))
    assert a.startswith(mb.MAGICBLOCK_BRIEF) and b.startswith(mb.MAGICBLOCK_BRIEF)
    assert a != b
    assert "- Course: C" in a[len(mb.MAGICBLOCK_BRIEF):]
    assert "{" not in mb.MAGICBLOCK_BRIEF[:200]


def test_redis_connection_is_the_shared_client(monkeypatch):
    sentinel = object()
    monkeypatch.setattr(mb, "get_redis_client", lambda: sentinel)
    assert mb.get_redis_connection() is sentinel
