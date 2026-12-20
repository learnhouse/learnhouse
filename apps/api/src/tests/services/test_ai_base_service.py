"""Behavioral tests for chat_session_belongs_to_user (IDOR ownership guard).

Covers src/services/ai/base.py lines 237-260. The function reads the
``chat_meta:<uuid>`` Redis key and decides whether the chat session is owned
by the requesting user. Documented behavior (read from the source):

- No Redis configured -> returns True (fail-open; nothing to protect yet).
- Meta and history both missing -> returns True (brand-new/expired session
  is ownable).
- Meta missing but history present -> False (owner unknown, fail closed).
- Meta user_id matches -> True.
- Meta user_id differs -> False.
- Redis raises -> returns False (fail-closed on unexpected errors).
"""
import json
from unittest.mock import AsyncMock

from src.services.ai import base


async def test_follow_up_questions_have_model_headroom_and_keep_the_three_item_limit(monkeypatch):
    generate = AsyncMock(return_value="1. Why?\n2. How?\n3. What next?\n4. More?")
    monkeypatch.setattr(base, "generate", generate)

    suggestions = await base.generate_follow_up_suggestions("An explanation", "", "model", "My question")

    assert suggestions == ["Why?", "How?", "What next?"]
    assert generate.await_args.kwargs["max_tokens"] > 150


def _fake_redis_returning(meta_value, history_exists=False):
    class _Redis:
        def get(self, key):
            assert key == "chat_meta:abc-uuid"
            return meta_value

        def exists(self, key):
            assert key == "chat_history:abc-uuid"
            return 1 if history_exists else 0

    return _Redis()


def test_returns_true_when_no_redis(monkeypatch):
    monkeypatch.setattr(base, "_get_redis", lambda: None)
    assert base.chat_session_belongs_to_user("abc-uuid", 7) is True


def test_returns_true_when_meta_missing(monkeypatch):
    monkeypatch.setattr(base, "_get_redis", lambda: _fake_redis_returning(None))
    assert base.chat_session_belongs_to_user("abc-uuid", 7) is True


def test_returns_false_when_meta_missing_but_history_exists(monkeypatch):
    monkeypatch.setattr(
        base, "_get_redis", lambda: _fake_redis_returning(None, history_exists=True)
    )
    assert base.chat_session_belongs_to_user("abc-uuid", 7) is False


def test_returns_true_when_user_id_matches(monkeypatch):
    meta = json.dumps({"aichat_uuid": "abc-uuid", "user_id": 7, "title": "x"})
    monkeypatch.setattr(base, "_get_redis", lambda: _fake_redis_returning(meta))
    assert base.chat_session_belongs_to_user("abc-uuid", 7) is True


def test_returns_true_when_user_id_matches_bytes(monkeypatch):
    """Redis often returns bytes; the code decodes them."""
    meta = json.dumps({"aichat_uuid": "abc-uuid", "user_id": 7}).encode("utf-8")
    monkeypatch.setattr(base, "_get_redis", lambda: _fake_redis_returning(meta))
    assert base.chat_session_belongs_to_user("abc-uuid", 7) is True


def test_returns_false_when_user_id_differs(monkeypatch):
    meta = json.dumps({"aichat_uuid": "abc-uuid", "user_id": 999})
    monkeypatch.setattr(base, "_get_redis", lambda: _fake_redis_returning(meta))
    assert base.chat_session_belongs_to_user("abc-uuid", 7) is False


def test_returns_false_when_redis_raises(monkeypatch):
    class _Boom:
        def get(self, key):
            raise RuntimeError("redis down")

    monkeypatch.setattr(base, "_get_redis", lambda: _Boom())
    assert base.chat_session_belongs_to_user("abc-uuid", 7) is False


# ── chat history goes through the shared Redis client ──────────────────────


class _History:
    def __init__(self, stored=None, fail=False):
        self.kv = dict(stored or {})
        self.fail = fail

    def get(self, key):
        if self.fail:
            raise ConnectionError("redis down")
        return self.kv.get(key)

    def setex(self, key, ttl, value):
        self.kv[key] = value

    def zadd(self, key, mapping):
        self.kv[key] = mapping

    def expire(self, key, ttl):
        pass


def test_redis_is_the_shared_pool_client(monkeypatch):
    shared = object()
    monkeypatch.setattr(base, "get_redis_client", lambda: shared)
    assert base._get_redis() is shared


def test_history_reads_bytes_and_text(monkeypatch):
    turns = [{"role": "user", "content": "hi"}]
    for raw in (json.dumps(turns).encode(), json.dumps(turns)):
        monkeypatch.setattr(base, "_get_redis", lambda raw=raw: _History({"chat_history:s1": raw}))
        assert base.get_chat_session_history("s1") == {"message_history": turns, "aichat_uuid": "s1"}


def test_history_is_empty_without_redis_or_when_it_fails(monkeypatch):
    monkeypatch.setattr(base, "_get_redis", lambda: None)
    fresh = base.get_chat_session_history()
    assert fresh["message_history"] == [] and fresh["aichat_uuid"].startswith("aichat_")
    monkeypatch.setattr(base, "_get_redis", lambda: _History(fail=True))
    assert base.get_chat_session_history("s1")["message_history"] == []
    monkeypatch.setattr(base, "_get_redis", lambda: _History({"chat_history:s1": 12}))
    assert base.get_chat_session_history("s1")["message_history"] == []


def test_save_appends_to_history_and_skips_without_redis(monkeypatch):
    monkeypatch.setattr(base, "_get_redis", lambda: None)
    base.save_message_to_history("s1", "q", "a", user_id=1)  # nothing to write to: no error
    r = _History({"chat_history:s1": json.dumps([{"role": "user", "content": "q0"}, {"role": "model", "content": "a0"}])})
    monkeypatch.setattr(base, "_get_redis", lambda: r)
    base.save_message_to_history("s1", "q1", "a1", user_id=1, sources=[{"id": 1}])
    history = json.loads(r.kv["chat_history:s1"])
    assert [m["content"] for m in history] == ["q0", "a0", "q1", "a1"]
    assert history[-1]["sources"] == [{"id": 1}]
    assert "chat_meta:s1" not in r.kv  # not the first exchange: metadata already exists
