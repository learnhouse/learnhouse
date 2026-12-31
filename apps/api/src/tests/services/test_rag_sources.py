"""Source extractors: every kind of course content becomes indexable text."""

from unittest.mock import patch



ACTIVITY_DIR = "content/orgs/org_test/courses/course_test/activities"


# ---------------------------------------------------------------------------
# Every activity
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Dynamic pages
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Documents, video, custom
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Assignments
# ---------------------------------------------------------------------------


SECRET = "SECRET_ANSWER_KEY"


# ---------------------------------------------------------------------------
# Course-level text
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Format helpers
# ---------------------------------------------------------------------------


class TestEERegistration:
    def test_ee_hook_is_called_when_present(self):
        from src.core import ee_hooks

        hooks = type("Hooks", (), {"register_rag_sources": staticmethod(lambda: calls.append(1))})
        calls: list[int] = []
        with patch.object(ee_hooks, "get_ee_hooks", return_value=hooks):
            ee_hooks.register_ee_rag_sources()
        assert calls == [1]

    def test_ee_failure_never_breaks_core(self):
        from src.core import ee_hooks

        def boom():
            raise RuntimeError("bad ee")

        hooks = type("Hooks", (), {"register_rag_sources": staticmethod(boom)})
        with patch.object(ee_hooks, "get_ee_hooks", return_value=hooks):
            ee_hooks.register_ee_rag_sources()  # logged, not raised
        with patch.object(ee_hooks, "get_ee_hooks", return_value=None):
            ee_hooks.register_ee_rag_sources()
