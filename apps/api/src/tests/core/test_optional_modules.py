"""Core hands work to optional modules when an install has them, and carries on
without them. The modules are stand-ins here."""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from src.core import ee_hooks
from src.db.messaging import Conversation, Message
from src.services import content_index
from src.services.courses.activities import content_nodes
from src.services.courses.migration import migration_service
from src.services.courses.migration.models import MigrationTreeStructure
from src.services.moderation import reports
from src.services.onboarding import starter
from src.services.orgs import orgs

NOW = "2026-01-01T00:00:00+00:00"


@contextmanager
def provides(target: str, **modules):
    """``target``'s module finds these optional modules (dots as ``__``)."""
    found = {name.replace("__", "."): module for name, module in modules.items()}
    with patch(f"{target}.get_ee_module", new=found.get):
        yield


# ── hooks ───────────────────────────────────────────────────────────────


async def test_events_reach_the_modules_that_care(db):
    groups, folders, paths = MagicMock(), AsyncMock(), AsyncMock()
    with provides(
        "src.core.ee_hooks", ee__services__usergroups__advanced=groups,
        ee__services__folders__folders=folders, ee__services__paths__paths=paths,
    ):
        ee_hooks.notify_ee_learner_progress(3, 9)
        await ee_hooks.remove_from_ee_folders(db, ["course_a"])
        await ee_hooks.notify_ee_course_completed(None, 3, 9, db)
    groups.on_course_progress.assert_called_once_with(9)
    folders.remove_from_folders.assert_awaited_once_with(db, ["course_a"])
    paths.check_paths_for_completed_course.assert_awaited_once_with(None, 3, 9, db)


def test_the_cli_can_be_extended():
    hooks = MagicMock()
    with patch("src.core.ee_hooks.get_ee_hooks", return_value=hooks):
        ee_hooks.register_ee_cli("cli")
    hooks.register_cli.assert_called_once_with("cli")


async def test_disconnecting_apps_never_reads_a_failure_as_nothing_connected(db, monkeypatch):
    monkeypatch.setattr("src.core.ee_hooks.is_ee_available", lambda: False)
    assert await ee_hooks.revoke_ee_app_grants(db, 1) == 0

    monkeypatch.setattr("src.core.ee_hooks.is_ee_available", lambda: True)
    oauth = SimpleNamespace(revoke_member_grants=AsyncMock(return_value=2))
    with patch("src.core.ee_hooks.importlib.import_module", return_value=oauth):
        assert await ee_hooks.revoke_ee_app_grants(db, 1, 4) == 2
    with patch("src.core.ee_hooks.importlib.import_module", side_effect=ImportError("broken")):
        with pytest.raises(ImportError):
            await ee_hooks.revoke_ee_app_grants(db, 1)


# ── search index ────────────────────────────────────────────────────────


async def test_content_changes_are_queued_for_the_index(db):
    queue = MagicMock(enqueue_course=AsyncMock(return_value=4))
    with patch.object(content_index, "_queue", return_value=queue):
        content_index.index_course(7)
        assert await content_index.enqueue_course(7, db, transcribe=True) == 4
    queue.index_course.assert_called_once_with(7)
    queue.enqueue_course.assert_awaited_once_with(7, db, transcribe=True)


def test_typed_blocks_are_the_nodes_that_declare_one():
    nodes = [SimpleNamespace(block="a"), SimpleNamespace(block=None), SimpleNamespace(block="b")]
    with patch.object(content_nodes, "nodes", return_value=nodes):
        assert content_nodes.typed_blocks() == ("a", "b")


# ── imports from another platform ───────────────────────────────────────


async def test_an_import_uses_the_suggested_structure_or_a_plain_one(tmp_path, monkeypatch):
    temp_id = str(uuid4())
    (tmp_path / temp_id).mkdir()
    (tmp_path / temp_id / "manifest.json").write_text(
        '{"files": [{"file_id": "f1", "filename": "intro.mp4", "extension": "mp4", "size": 1}]}'
    )
    monkeypatch.setattr(migration_service, "_TEMP_BASE_REAL", str(tmp_path.resolve()))
    smart = MigrationTreeStructure(course_name="Smart", chapters=[])
    helper = SimpleNamespace(suggest=AsyncMock(side_effect=[smart, None]))
    with provides("src.services.courses.migration.migration_service", ee__services__ai__course_import=helper):
        assert (await migration_service.suggest_structure(temp_id, "Course")).course_name == "Smart"
        plain = await migration_service.suggest_structure(temp_id, "Course")
    assert plain.course_name == "Course" and plain.chapters[0].activities
    assert (await migration_service.suggest_structure(temp_id, "Course")).course_name == "Course"


# ── moderation, website ─────────────────────────────────────────────────


async def test_a_reported_message_is_removed_once(db, org, regular_user):
    report = SimpleNamespace(target_uuid="message_1", org_id=org.id)
    messaging = SimpleNamespace(soft_delete_message=AsyncMock())
    with provides("src.services.moderation.reports", ee__services__messaging__messaging=messaging):
        await reports._remove_message(report, db)  # already gone
        messaging.soft_delete_message.assert_not_awaited()
        conversation = Conversation(org_id=org.id, conversation_uuid="conversation_1", creation_date=NOW, update_date=NOW)
        db.add(conversation)
        await db.flush()
        db.add(Message(
            message_uuid="message_1", org_id=org.id, conversation_id=conversation.id, sender_id=regular_user.id,
            content="hi", creation_date=NOW, update_date=NOW,
        ))
        await db.commit()
        await reports._remove_message(report, db)
    message, found, _db = messaging.soft_delete_message.await_args.args
    assert (message.message_uuid, found.id) == ("message_1", conversation.id)


async def test_the_starter_website_is_published(db, org, admin_user):
    landing = MagicMock(
        ensure_home=AsyncMock(), template_for_org=AsyncMock(), _validated=AsyncMock(return_value={"ok": 1}),
        publish_doc=AsyncMock(return_value=SimpleNamespace(page_uuid="page_1")),
    )
    with provides("src.services.onboarding.starter", ee__services__landing__service=landing):
        assert await starter.apply_website_template(db, org, admin_user, "school") == "page_1"
    landing.template_for_org.assert_awaited_once_with(db, org, "school")
    assert landing.publish_doc.await_args.args[2] == {"ok": 1}


async def test_a_classic_landing_is_converted(db, org, admin_user, mock_request):
    landing = SimpleNamespace(import_legacy=AsyncMock(return_value={"page_uuid": "page_1", "published_version": 1}))
    with patch.object(orgs, "rbac_check", new=AsyncMock()), provides(
        "src.services.orgs.orgs", ee__services__landing__service=landing
    ):
        out = await orgs.update_org_landing(mock_request, {"sections": []}, org.id, admin_user, db)
    assert out["page"]["page_uuid"] == "page_1"
    landing.import_legacy.assert_awaited_once()
