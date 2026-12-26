"""Atlas writing a page open in a live room: editors see "Updated by Atlas".

run_tool marks the in-app agent's tool calls (``writing_agent``) and the
collab "Updated by" notice names the agent, with the member it acted for.
"""

from types import SimpleNamespace


from src.services.courses.activities.collab_notify import _editor, writing_agent


def test_editor_names_the_person_by_default():
    user = SimpleNamespace(id=4, first_name="Maya", last_name="Okafor", username="maya")
    assert _editor(user) == {"id": 4, "name": "Maya Okafor"}


def test_editor_names_the_agent_for_the_person():
    user = SimpleNamespace(id=4, first_name="Maya", last_name="Okafor", username="maya")
    token = writing_agent.set("Atlas")
    try:
        assert _editor(user) == {"id": 4, "name": "Atlas", "agent": True, "for": "Maya Okafor"}
    finally:
        writing_agent.reset(token)
    assert writing_agent.get() is None


