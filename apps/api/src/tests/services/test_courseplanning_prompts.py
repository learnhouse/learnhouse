"""Course planning prompts: what each model call is sent.

Iterations send the current plan once (earlier plans in the history are
superseded), the activity system prompt is the same for every activity (the
activity itself rides on the user turn), and concurrent activity writes keep
each other's iteration counts.
"""
import json

from src.services.ai import courseplanning as cp
from src.services.ai.schemas.courseplanning import (
    ActivityPlan,
    ChapterPlan,
    CoursePlan,
    CoursePlanningMessage,
)


class _FakeRedis:
    def __init__(self):
        self.store = {}

    def setex(self, key, ttl, value):
        self.store[key] = value
        return True

    def get(self, key):
        return self.store.get(key)


def _plan(name="Planned"):
    return CoursePlan(
        name=name, description="d", learnings="l", tags=["t"],
        chapters=[ChapterPlan(name="Ch", description="cd", activities=[ActivityPlan(name="A", description="ad")])],
    )


def _capture(monkeypatch, output):
    captured = {}

    async def fake_stream(**kwargs):
        captured.update(kwargs)
        yield output

    monkeypatch.setattr(cp, "generate_stream", fake_stream)
    return captured


def test_redis_connection_is_the_shared_client(monkeypatch):
    sentinel = object()
    monkeypatch.setattr(cp, "get_redis_client", lambda: sentinel)
    assert cp.get_redis_connection() is sentinel


async def test_iteration_sends_the_current_plan_once(monkeypatch):
    monkeypatch.setattr(cp, "get_redis_connection", lambda: _FakeRedis())
    captured = _capture(monkeypatch, json.dumps(_plan("Updated").model_dump()))
    session = cp.create_course_planning_session(org_id=1, user_id=1)
    session.planning_iteration_count = 2
    session.message_history = [
        CoursePlanningMessage(role="user", content="a python course"),
        CoursePlanningMessage(role="model", content="OLD_PLAN_ONE" * 50),
        CoursePlanningMessage(role="user", content="add a chapter"),
        CoursePlanningMessage(role="model", content="OLD_PLAN_TWO" * 50),
    ]

    async for _ in cp.generate_course_plan_stream(prompt="shorter", session=session, current_plan=_plan("Current")):
        pass

    history = captured["history"]
    assert [m["content"] for m in history if m["role"] == "user"] == ["a python course", "add a chapter"]
    assert all(m["content"] == cp.EARLIER_PLAN_PLACEHOLDER for m in history if m["role"] == "model")
    assert "OLD_PLAN" not in str(history)
    # The current plan is in the user turn, compact (no indentation).
    assert '"name": "Current"' in captured["user_prompt"]
    assert '\n  "name"' not in captured["user_prompt"]
    # The session still stores the full output and the parsed plan.
    assert session.current_plan.name == "Updated"
    assert session.message_history[-1].content.startswith("{")


async def test_first_plan_keeps_the_history_as_is(monkeypatch):
    monkeypatch.setattr(cp, "get_redis_connection", lambda: _FakeRedis())
    captured = _capture(monkeypatch, json.dumps(_plan().model_dump()))
    session = cp.create_course_planning_session(org_id=1, user_id=1)
    async for _ in cp.generate_course_plan_stream(prompt="a course", session=session):
        pass
    assert captured["history"] == []
    assert "a course" in captured["user_prompt"]


def test_activity_system_prompt_is_the_same_for_every_activity():
    a = cp.build_activity_content_system_prompt(language="fr")
    assert a == cp.build_activity_content_system_prompt(language="fr")
    assert "French" in a
    assert "<user_content>" not in a


async def test_activity_context_rides_on_the_user_turn(monkeypatch):
    store = _FakeRedis()
    monkeypatch.setattr(cp, "get_redis_connection", lambda: store)
    captured = _capture(monkeypatch, '{"type": "doc", "content": []}')
    session = cp.create_course_planning_session(org_id=1, user_id=1, language="de")

    async for _ in cp.generate_activity_content_stream(
        session=session, activity_uuid="act_1", activity_name="Loops", activity_description="for and while",
        chapter_name="Basics", course_name="Python", course_description="Learn Python",
    ):
        pass

    assert captured["system_prompt"] == cp.build_activity_content_system_prompt(language="de")
    user = captured["user_prompt"]
    assert "ACTIVITY: <user_content>Loops</user_content>" in user
    assert "CHAPTER: <user_content>Basics</user_content>" in user
    assert user.rstrip().endswith("Generate comprehensive educational content for this activity: Loops")


async def test_activity_iteration_keeps_context_and_current_content(monkeypatch):
    monkeypatch.setattr(cp, "get_redis_connection", lambda: _FakeRedis())
    captured = _capture(monkeypatch, '{"type": "doc", "content": []}')
    session = cp.create_course_planning_session(org_id=1, user_id=1)
    session.activity_iteration_counts["act_1"] = 1

    async for _ in cp.generate_activity_content_stream(
        session=session, activity_uuid="act_1", activity_name="Loops", activity_description="d",
        chapter_name="c", course_name="P", course_description="x",
        prompt="add a quiz", current_content='{"type": "doc", "content": ["CURRENT"]}',
    ):
        pass

    user = captured["user_prompt"]
    assert user.startswith("COURSE: <user_content>P</user_content>")
    assert "CURRENT" in user and "add a quiz" in user


async def test_concurrent_activity_writes_keep_each_others_counts(monkeypatch):
    """Two activities of one session written at once: the second save must
    not drop the count the first one recorded."""
    store = _FakeRedis()
    monkeypatch.setattr(cp, "get_redis_connection", lambda: store)
    _capture(monkeypatch, '{"type": "doc", "content": []}')
    created = cp.create_course_planning_session(org_id=1, user_id=1)

    # Both streams start from the same stored copy (as two requests would).
    first = cp.get_course_planning_session(created.session_uuid)
    second = cp.get_course_planning_session(created.session_uuid)
    kwargs = dict(activity_name="A", activity_description="d", chapter_name="c", course_name="P", course_description="x")
    async for _ in cp.generate_activity_content_stream(session=first, activity_uuid="act_1", **kwargs):
        pass
    async for _ in cp.generate_activity_content_stream(session=second, activity_uuid="act_2", **kwargs):
        pass

    stored = cp.get_course_planning_session(created.session_uuid)
    assert stored.activity_iteration_counts == {"act_1": 1, "act_2": 1}
    assert second.activity_iteration_counts == {"act_1": 1, "act_2": 1}


async def test_activity_count_still_saved_when_the_session_cannot_be_reread(monkeypatch):
    saved = []
    monkeypatch.setattr(cp, "get_course_planning_session", lambda uuid: None)
    monkeypatch.setattr(cp, "save_course_planning_session", lambda s: saved.append(s) or True)
    _capture(monkeypatch, '{"type": "doc", "content": []}')
    session = cp.CoursePlanningSessionData(
        session_uuid="cp_x", org_id=1, language="en", planning_iteration_count=0, max_planning_iterations=10,
        activity_iteration_counts={}, max_activity_iterations=6, message_history=[],
    )
    async for _ in cp.generate_activity_content_stream(
        session=session, activity_uuid="act_9", activity_name="A", activity_description="d",
        chapter_name="c", course_name="P", course_description="x",
    ):
        pass
    assert saved and saved[0].activity_iteration_counts == {"act_9": 1}
