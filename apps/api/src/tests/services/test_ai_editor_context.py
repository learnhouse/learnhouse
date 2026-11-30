"""What the editor AI (open-source editor stream) sends the model.

- the page: around the selection when the page is long, else its start and
  end (it used to be cut after the first 4,000 characters);
- the history: earlier answers without their TipTap JSON (the page itself
  rides on every message);
- one model call per message: no follow-up suggestions.
"""

import json
from unittest.mock import AsyncMock, patch

from src.routers.ai import ai as ai_router
from src.services.ai import editor as editor_service
from src.services.ai import metering
from src.services.ai.schemas.editor import CONTENT_END_MARKER, CONTENT_START_MARKER, SendEditorAIChatMessage

RATE_LIMIT_PATH = "src.services.security.rate_limiting.enforce_ai_rate_limit"


def _page(n: int) -> dict:
    return {"type": "doc", "content": [
        {"type": "paragraph", "content": [{"type": "text", "text": f"Paragraph {i} " + "words " * 30}]} for i in range(n)
    ]}


class TestContentWindow:
    def test_short_page_is_whole(self):
        assert editor_service._content_window("short page", "page") == "short page"

    def test_long_page_centres_on_the_selection(self):
        text = editor_service._serialize_tiptap_content_to_text(_page(80))
        assert len(text) > 3 * editor_service.EDITOR_CONTEXT_CHARS
        window = editor_service._content_window(text, "\n  Paragraph 60 words words\nmore")
        assert "Paragraph 60 " in window
        assert window.startswith(editor_service._CUT) and window.endswith(editor_service._CUT)
        assert len(window) <= editor_service.EDITOR_CONTEXT_CHARS + 2 * (len(editor_service._CUT) + 1)
        # The old cut never reached it.
        assert "Paragraph 60 " not in text[:4000]

    def test_selection_near_the_end_keeps_the_window_full(self):
        text = "x" * 9000 + "THE END"
        window = editor_service._content_window(text, "THE END")
        assert window.endswith("THE END") and window.startswith(editor_service._CUT)
        assert len(window) == editor_service.EDITOR_CONTEXT_CHARS + len(editor_service._CUT) + 1

    def test_selection_near_the_start(self):
        text = "START " + "y" * 9000
        window = editor_service._content_window(text, "START")
        assert window.startswith("START") and window.endswith(editor_service._CUT)

    def test_no_or_unknown_selection_keeps_start_and_end(self):
        text = "A" * 3000 + "MIDDLE" + "B" * 3000 + "Z"
        for selected in (None, "", "   ", "not on the page"):
            window = editor_service._content_window(text, selected)
            assert window.startswith("A") and window.endswith("Z") and "MIDDLE" not in window
            assert f"\n{editor_service._CUT}\n" in window


class TestHistoryForModel:
    def test_content_blocks_become_a_note(self):
        stored = [
            {"role": "user", "content": "Add a summary"},
            {"role": "model", "content": f"Adding it.\n\n{CONTENT_START_MARKER}\n" + json.dumps({"type": "paragraph"}) * 50 + f"\n{CONTENT_END_MARKER}\nDone."},
            {"role": "user", "content": "Shorter"},
            {"role": "model", "content": f"Cut off {CONTENT_START_MARKER} [{{\"type\":\"text\""},
            {"role": "model", "content": "Just an answer."},
            "legacy entry",
        ]
        out = editor_service._history_for_model(stored)
        assert out[0] == stored[0] and out[2] == stored[2] and out[4] == stored[4] and out[5] == "legacy entry"
        assert out[1]["content"] == f"Adding it.\n\n{editor_service.CONTENT_PLACED}\nDone."
        assert out[3]["content"] == f"Cut off {editor_service.CONTENT_PLACED}"
        assert len(json.dumps(out)) < len(json.dumps(stored)) / 2
        # The stored history itself is left alone.
        assert CONTENT_START_MARKER in stored[1]["content"]

    def test_non_list_passes_through(self):
        assert editor_service._history_for_model(None) is None


async def test_send_path_sends_the_trimmed_history_and_the_window(db, org, course, activity, admin_user):
    stored = [
        {"role": "user", "content": "Add a summary"},
        {"role": "model", "content": f"Adding it. {CONTENT_START_MARKER}{{\"type\":\"paragraph\"}}{CONTENT_END_MARKER}"},
    ]
    chat_obj = SendEditorAIChatMessage(
        aichat_uuid="chat_1", activity_uuid="activity_test", message="And a title",
        current_content=_page(80), selected_text="Paragraph 70 words",
    )
    with patch("src.security.features_utils.usage.reserve_ai_credit", new_callable=AsyncMock), \
         patch(RATE_LIMIT_PATH), \
         patch.object(editor_service, "model_for_tier", return_value="test-model"), \
         patch.object(editor_service, "get_chat_session_history", return_value={"aichat_uuid": "chat_1", "message_history": stored}), \
         patch.object(editor_service, "chat_session_belongs_to_user", return_value=True):
        context = await editor_service.editor_ai_send_message_stream(chat_obj, admin_user, db)
    history = context["chat_session"]["message_history"]
    assert history[1]["content"] == f"Adding it. {editor_service.CONTENT_PLACED}"
    assert "Paragraph 70 " in context["ai_friendly_text"]
    assert "User has selected this text" in context["ai_friendly_text"]


async def test_editor_stream_makes_one_model_call(db):
    """The editor never shows follow-up suggestions: none are generated (or billed)."""

    async def stream():
        yield "Here you go."

    meter = metering.Meter(feature="editor_ai", org_id=1)
    with patch.object(ai_router, "save_message_to_history"), \
         patch.object(ai_router, "track_ai_message", new=AsyncMock()), \
         patch.object(ai_router, "generate_follow_up_suggestions", new_callable=AsyncMock) as follow_ups, \
         patch.object(meter, "settle", new=AsyncMock(return_value=1)):
        frames = [f async for f in ai_router.editor_chat_event_generator(stream(), "chat_1", "act_1", "hi", "ctx", "m", org_id=1, meter=meter)]
    follow_ups.assert_not_called()
    types = [json.loads(f[6:])["type"] for f in frames]
    assert types[-2:] == ["done", "credits"] and "follow_ups" not in types
