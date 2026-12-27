"""Regression tests: sessions and staff tokens stay where they were minted for,
imported files and links can't reach past the importer, and listings, search
and emails show only what the reader may see. Each failed before its fix."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from sqlmodel import select
from starlette.requests import Request

from src.db.communities.communities import Community
from src.db.communities.discussions import Discussion
from src.db.courses.activities import Activity, ActivityTypeEnum
from src.db.folders.folders import Folder
from src.db.messaging import Conversation, ConversationMember, Message
from src.db.usergroup_extras import UserGroupManager
from src.db.usergroups import UserGroup
from src.db.user_organizations import UserOrganization
from src.db.users import User
from src.security.session_context import (
    SessionProvenance,
    held_org_id,
    refuse_lms_session,
    set_session_provenance,
)

NOW = str(datetime(2026, 1, 1, 12, 0, 0))


@pytest.fixture(autouse=True)
def _reset_provenance():
    set_session_provenance(None)
    yield
    set_session_provenance(None)


async def _join(db, user_id, org_id, role_id=4):
    db.add(UserOrganization(user_id=user_id, org_id=org_id, role_id=role_id, creation_date=NOW, update_date=NOW))
    await db.commit()


async def _leave(db, user_id, org_id):
    row = (await db.execute(select(UserOrganization).where(
        UserOrganization.user_id == user_id, UserOrganization.org_id == org_id
    ))).scalars().one()
    await db.delete(row)
    await db.commit()


# ── sessions minted with an org's API token ─────────────────────────────


async def test_api_token_session_is_held_to_its_org_by_default(db, org, other_org, regular_user):
    """Without any policy set: the account joined another org after the
    session was minted, and that org never let the token in."""
    from src.services.orgs.auth_policy import SESSION_NOT_BOUND_CODE, evaluate_org_auth

    await _join(db, regular_user.id, other_org.id)
    set_session_provenance(SessionProvenance(amr="api_token", org_id=org.id))
    assert await evaluate_org_auth(db, regular_user.id, org.id) is None
    assert await evaluate_org_auth(db, regular_user.id, other_org.id) == {"code": SESSION_NOT_BOUND_CODE}
    assert held_org_id() == org.id


@pytest.mark.parametrize("amr,refused", [("api_token", True), ("lti", True), ("password", False), ("magic_login", False)])
def test_only_the_person_signed_in_changes_the_account(amr, refused):
    set_session_provenance(SessionProvenance(amr=amr, org_id=1))
    if not refused:
        refuse_lms_session()
        return
    with pytest.raises(HTTPException) as exc:
        refuse_lms_session()
    assert exc.value.status_code == 403


async def test_api_token_session_cannot_accept_an_invitation(db, org, regular_user, mock_request):
    from src.routers import onboarding

    set_session_provenance(SessionProvenance(amr="api_token", org_id=org.id))
    with patch.object(onboarding.invite_service, "accept_invite", new=AsyncMock()) as accept, patch.object(
        onboarding, "enforce_limit"
    ):
        with pytest.raises(HTTPException) as exc:
            await onboarding.api_accept_invite(mock_request, "org_other", regular_user, db)
    assert exc.value.detail["code"] == "API_TOKEN_SESSION_NOT_ALLOWED"
    accept.assert_not_awaited()


# ── staff tokens ────────────────────────────────────────────────────────


def _staff_request(path):
    return Request({
        "type": "http", "method": "GET", "path": path, "query_string": b"", "path_params": {},
        "headers": [(b"authorization", b"Bearer lh_sa_validvalue"), (b"host", b"test")],
    })


@pytest.mark.parametrize("path,allowed", [
    ("/api/v1/ee/backoffice/organizations", True),
    ("/api/v1/ee/superadmin/organizations", True),
    ("/api/v1/orgs/1/users", False),
    ("/api/v1/users/profile", False),
    ("/api/v1/ee/backoffice-lookalike", False),
    ("/api/v1/ee/payments/1/offers", False),
])
async def test_staff_token_only_works_on_the_console(path, allowed):
    from src.security import auth

    validate = AsyncMock(return_value=SimpleNamespace(id=1))
    with patch("src.security.backoffice.ensure_ee_backoffice_surface"), patch.object(
        auth, "validate_backoffice_api_token", new=validate
    ):
        if allowed:
            assert (await auth.get_current_user(_staff_request(path), MagicMock())).id == 1
            return
        with pytest.raises(HTTPException) as exc:
            await auth.get_current_user(_staff_request(path), MagicMock())
    assert exc.value.status_code == 403
    validate.assert_not_awaited()


def test_org_bypass_is_blocked_only_inside_the_block_and_for_that_account():
    from src.security.backoffice import backoffice_org_bypass_blocked, org_bypass_blocked

    with org_bypass_blocked(7):
        assert backoffice_org_bypass_blocked(7) and not backoffice_org_bypass_blocked(8)
    assert not backoffice_org_bypass_blocked(7)
    with pytest.raises(RuntimeError), org_bypass_blocked(7):
        raise RuntimeError
    assert not backoffice_org_bypass_blocked(7)


# ── proving the inbox ───────────────────────────────────────────────────


async def test_inbox_proof_ends_earlier_sessions_of_a_passwordless_account(db, regular_user):
    from src.services.auth.utils import claim_account_on_inbox_proof

    user = await db.get(User, regular_user.id)
    user.password, user.email_verified, user.email_verified_at = "", True, ""
    user.signup_method = "admin_api"
    db.add(user)
    await db.commit()
    with patch("src.security.auth.revoke_user_sessions_before") as revoke, patch(
        "src.services.auth.utils._drop_unverified_sso_links", new=AsyncMock()
    ):
        await claim_account_on_inbox_proof(user, db)
    assert user.password_changed_at is not None
    revoke.assert_called_once_with(user.id)


@pytest.mark.parametrize("fields,refused", [
    ({"signup_method": "admin_api"}, True),
    ({"signup_method": "admin_api", "password_changed_at": datetime(2026, 1, 1)}, False),
    ({"signup_method": "admin_api", "password": ""}, False),
    ({"signup_method": "email"}, False),
])
async def test_invitation_link_needs_a_password_the_person_chose(db, regular_user, fields, refused):
    from src.services.onboarding.invite_links import _prove_inbox
    from src.services.users.users import inbox_proven

    user = await db.get(User, regular_user.id)
    user.email_verified, user.email_verified_at = True, ""
    for key, value in fields.items():
        setattr(user, key, value)
    db.add(user)
    await db.commit()
    if refused:
        with pytest.raises(HTTPException) as exc:
            await _prove_inbox(db, user)
        assert exc.value.detail["code"] == "INVITE_SET_PASSWORD"
        assert not inbox_proven(user)
        return
    with patch("src.services.auth.utils._drop_unverified_sso_links", new=AsyncMock()):
        await _prove_inbox(db, user)
    assert inbox_proven(user)


# ── course packages ─────────────────────────────────────────────────────


def test_imported_metadata_keeps_generated_files_and_drops_forged_state():
    from src.services.courses.activities.activities import imported_activity_metadata

    kept = {
        "emoji": "x",
        "thumbnail": {"filename": "thumbnail_1.png"},
        "captions": {"status": "ready", "languages": [{"code": "en", "status": "ready"}]},
        "chapters": {"status": "ready", "items": []},
        "hls": {"status": "ready", "thumbnails": {"url": "hls/storyboard.vtt"}},
    }
    assert imported_activity_metadata(kept) == kept
    forged = imported_activity_metadata({
        "emoji": "x",
        "removed": {"course_uuid": "course_other"},
        "thumbnail": {"filename": "../../../../other/file.png"},
        "captions": {"status": "ready", "languages": [{"code": "../../x", "status": "ready"}, "en"]},
        "hls": {"status": "processing"},
    })
    assert forged == {"emoji": "x"}
    for url in ("https://evil.example/x.vtt", "../x.vtt", "/x.vtt", None):
        assert "thumbnails" not in imported_activity_metadata(
            {"hls": {"status": "ready", "thumbnails": {"url": url}}}
        )["hls"]
    assert imported_activity_metadata(None) is None
    assert imported_activity_metadata(["x"]) is None


@pytest.mark.parametrize("status", ["queued", "processing", "failed", "idle", None])
def test_import_drops_unfinished_video_jobs(status):
    from src.services.courses.activities.activities import imported_activity_metadata

    ready = {"code": "en", "status": "ready"}
    assert imported_activity_metadata({
        "captions": {"status": status, "languages": [ready]},
        "chapters": {"status": status},
    }) == {}


def test_import_keeps_finished_tracks_from_a_partial_caption_job():
    from src.services.courses.activities.activities import imported_activity_metadata

    ready = {"code": "en", "status": "ready"}
    captions = {"status": "partial", "languages": [
        ready, {"code": "fr", "status": "failed"}, {"code": "de", "status": "queued"},
    ]}
    assert imported_activity_metadata({"captions": captions}) == {
        "captions": {"status": "ready", "languages": [ready]},
    }


@pytest.mark.parametrize("name", ["../a.png", "a/b.png", "a\\b.png", "..", "", None, 3])
def test_a_stored_thumbnail_path_is_never_followed(name):
    from src.services.courses.activities.video_thumbnails import thumbnail_filename

    assert thumbnail_filename(Activity(extra_metadata={"thumbnail": {"filename": name}})) is None
    assert thumbnail_filename(Activity(extra_metadata={"thumbnail": {"filename": "t.png"}})) == "t.png"


@pytest.mark.parametrize("may_open", [True, False])
async def test_imported_play_link_needs_access_to_the_play(db, org, course, chapter, admin_user, mock_request, tmp_path, monkeypatch, may_open):
    from src.services.courses.transfer import import_service

    monkeypatch.chdir(tmp_path)
    linked = {"playground_uuid": "playground_1"}
    check = AsyncMock(return_value=linked) if may_open else AsyncMock(side_effect=HTTPException(403, "no"))
    with patch.object(import_service, "play_activity_content", new=check), patch.object(
        import_service, "is_s3_enabled", return_value=False
    ):
        activity = await import_service._import_activity(
            activity_path=str(tmp_path / "pkg"),
            activity_data={"name": "P", "activity_type": ActivityTypeEnum.TYPE_PLAY.value, "content": linked},
            new_course=SimpleNamespace(id=course.id), new_chapter=SimpleNamespace(id=chapter.id),
            new_course_path="content/orgs/o/courses/c", organization=org, db_session=AsyncMock(),
            request=mock_request, current_user=admin_user,
        )
    assert activity.content == (linked if may_open else {})


async def test_imported_play_link_without_an_importer_is_dropped(db, org):
    from src.services.courses.transfer.import_service import _imported_play_link

    assert await _imported_play_link({"playground_uuid": "playground_1"}, org, None, None, db) == {}


# ── folders in search ───────────────────────────────────────────────────


async def test_search_hides_folders_below_a_private_one(db, org, regular_user, anonymous_user, mock_request):
    from src.db.usergroup_resources import UserGroupResource
    from src.services.search.search import search_across_org

    def folder(id_, public, parent=None):
        return Folder(id=id_, name=f"Budget {id_}", description="", public=public, org_id=org.id,
                      folder_uuid=f"folder_{id_}", parent_folder_id=parent, creation_date=NOW, update_date=NOW)

    db.add(UserGroup(id=50, org_id=org.id, name="Board", usergroup_uuid="usergroup_50", description="",
                     creation_date=NOW, update_date=NOW))
    db.add_all([folder(1, True), folder(2, False), folder(3, True, 2), folder(4, True, 3)])
    db.add(UserGroupResource(usergroup_id=50, resource_uuid="folder_2", org_id=org.id, creation_date=NOW, update_date=NOW))
    await db.commit()
    with patch("src.services.search.search.search_courses", new=AsyncMock(return_value=[])):
        for reader in (anonymous_user, regular_user):
            found = await search_across_org(mock_request, reader, "test-org", "budget", db)
            assert ([f.id for f in found.folders], found.total_folders) == ([1], 1)


# ── what former members still receive ───────────────────────────────────


async def test_messages_stop_reaching_someone_who_left(db, org, admin_user, regular_user):
    from src.services.messaging import notify
    from src.services.notifications import events

    sent = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    db.add(Conversation(id=1, org_id=org.id, conversation_uuid="conversation_1", kind="dm", creation_date=sent, update_date=sent))
    for uid in (admin_user.id, regular_user.id):
        db.add(ConversationMember(conversation_id=1, user_id=uid, joined_at=sent))
    db.add(Message(id=1, org_id=org.id, conversation_id=1, message_uuid="message_1", sender_user_id=admin_user.id,
                   content="salary list", creation_date=sent))
    await db.commit()

    async def reached():
        with patch.object(events, "message_targets", return_value=[]) as targets:
            await events.notify_new_message(db, 1, 1)
        return {m.user_id for m in targets.call_args.args[2]}

    assert await reached() == {admin_user.id, regular_user.id}
    await _leave(db, regular_user.id, org.id)
    assert await reached() == {admin_user.id}
    sender = MagicMock()
    with patch("src.services.users.emails.send_unread_messages_email", sender):
        assert (await notify.run_unread_emails(db)).emails == 0
    sender.assert_not_called()


async def test_leaving_an_org_ends_group_management(db, org, other_org, regular_user):
    from src.services.orgs.users import _revoke_org_grants

    for gid, oid in ((60, org.id), (61, other_org.id)):
        db.add(UserGroup(id=gid, org_id=oid, name="G", usergroup_uuid=f"usergroup_{gid}", description="",
                         creation_date=NOW, update_date=NOW))
        db.add(UserGroupManager(usergroup_id=gid, user_id=regular_user.id, org_id=oid))
    await db.commit()
    await _revoke_org_grants(db, org, [regular_user.id])
    await db.commit()
    left = (await db.execute(select(UserGroupManager.usergroup_id))).scalars().all()
    assert left == [61]


# ── listings that named another org's data ──────────────────────────────


async def test_member_filters_refuse_another_orgs_group(db, org, other_org, admin_user, mock_request):
    from src.services.orgs.users import get_organization_users

    for gid, oid in ((70, org.id), (71, other_org.id)):
        db.add(UserGroup(id=gid, org_id=oid, name="G", usergroup_uuid=f"usergroup_{gid}", description="",
                         creation_date=NOW, update_date=NOW))
    await db.commit()
    await get_organization_users(mock_request, str(org.id), db, admin_user, usergroup_id=70, usergroup_filter="in_group")
    for wanted in ("in_group", "not_in_group", None):
        with pytest.raises(HTTPException) as exc:
            await get_organization_users(
                mock_request, str(org.id), db, admin_user, usergroup_id=71, usergroup_filter=wanted
            )
        assert exc.value.status_code == 404


def test_a_custom_role_name_carries_no_link_into_an_email():
    from src.services.orgs.invitations.service import role_label

    assert role_label(SimpleNamespace(id=99, name="Coach"), "en") == "Coach"
    label = role_label(SimpleNamespace(id=99, name="Coach https://evil.example/login"), "en")
    assert "evil.example" not in label
    assert "evil" not in role_label(SimpleNamespace(id=99, name="https://evil.example"), "en")


async def test_link_checker_connects_only_to_approved_addresses():
    from src.services.ai.tools import link_check
    from src.services.utils.ssrf_guard import _PinnedNetworkBackend

    link_check._cache.clear()
    seen = {}

    async def check(client, url):
        seen["backend"] = client._transport._pool._network_backend
        return {"state": "ok"}

    with patch.object(link_check, "_check_one", new=check):
        await link_check.check_links(["https://example.com/a"])
    assert isinstance(seen["backend"], _PinnedNetworkBackend)


# ── communities sold to members, through the assistant's tools ──────────


async def test_tools_do_not_list_threads_of_a_community_not_bought(db, org, admin_user):
    from src.services.ai.tools import ToolContext, communities, make_synthetic_request

    for cid in (1, 2):
        db.add(Community(id=cid, org_id=org.id, name=f"C{cid}", description="", public=True,
                         community_uuid=f"community_{cid}", creation_date=NOW, update_date=NOW))
        db.add(Discussion(id=cid, org_id=org.id, community_id=cid, title=f"Thread {cid}", content="", author_id=admin_user.id,
                          discussion_uuid=f"discussion_{cid}", creation_date=NOW, update_date=NOW))
    await db.commit()
    ctx = ToolContext(request=make_synthetic_request(), db_session=db, user=admin_user, org=org, org_slug=org.slug,
                      mode="execute", scope_key="test", surface="mcp", approved=False)

    async def paywall(request, db_session, user, uuid):
        if uuid == "community_2":
            raise HTTPException(status_code=402, detail="Not bought")

    with patch("src.core.ee_hooks.require_ee_resource_paid_access", new=paywall), patch.object(
        communities, "require_ee_resource_paid_access", new=paywall
    ):
        listed = await communities._list_discussions(ctx, communities.ListDiscussionsParams())
        assert "Thread 1" in json.dumps(listed, default=str) and "Thread 2" not in json.dumps(listed, default=str)
        with pytest.raises(HTTPException) as exc:
            await communities._list_discussions(ctx, communities.ListDiscussionsParams(community_uuid="community_2"))
        assert exc.value.status_code == 402
        page = await communities._get_community(ctx, communities.GetCommunityParams(community_uuid="community_2"))
        assert "Thread 2" not in json.dumps(page, default=str)


# ── recordings ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("router", ["local_content", "content_files"])
async def test_recording_files_follow_the_session(router, anonymous_user, mock_request):
    import importlib

    module = importlib.import_module(f"src.routers.{router}")
    path = "orgs/org_x/live_sessions/livesession_1/recordings/talk.mp4"
    gate = AsyncMock(side_effect=HTTPException(404, "File not found"))
    with patch("src.core.ee_hooks.get_ee_module", return_value=SimpleNamespace(require_recording_file_access=gate)):
        with pytest.raises(HTTPException):
            await module._check_content_access(path, anonymous_user, MagicMock(), mock_request)
        assert gate.await_args.args[1:3] == ("livesession_1", "talk.mp4")
        gate.side_effect = None
        # Allowed for this reader only: never cached as a public file.
        assert await module._check_content_access(path, anonymous_user, MagicMock(), mock_request) is False
    with patch("src.core.ee_hooks.get_ee_module", return_value=None), pytest.raises(HTTPException) as exc:
        await module._check_content_access(path, anonymous_user, MagicMock(), mock_request)
    assert exc.value.status_code == 404
    # Only the file itself is a path here: nothing above or below it.
    for other in ("orgs/org_x/live_sessions/livesession_1/recordings", path + "/more"):
        with pytest.raises(HTTPException) as exc:
            await module._check_content_access(other, anonymous_user, MagicMock(), mock_request)
        assert exc.value.status_code == 404


@pytest.mark.parametrize("router", ["local_content", "content_files"])
async def test_only_known_organization_folders_are_public(router, anonymous_user, regular_user, mock_request):
    import importlib

    check = importlib.import_module(f"src.routers.{router}")._check_content_access
    public = [
        *(f"{folder}/a.png" for folder in (
            "ai_images", "auth_backgrounds", "companies", "favicons", "landing", "logos",
            "newsletter_avatars", "og_images", "previews", "square_logos", "thumbnails",
        )),
        *(f"{owner}/x_1/thumbnails/a.png" for owner in (
            "boards", "communities", "folders", "paths", "playgrounds", "podcasts", "courses",
        )),
        "boards/board_1/media/a.png",
    ]
    for path in public:
        assert await check(f"orgs/org_x/{path}", anonymous_user, MagicMock(), mock_request) is True, path

    # Anything else stays closed until someone decides it is public.
    refused = [
        "exports/members.csv",
        "exports/export_1/thumbnails/a.png",
        "boards/board_1/exports/a.png",
        "boards/board_1/a.png",
        "logos",
        "logos/",
        "a.png",
        # A case-insensitive disk opens the same file under these names.
        "Live_Sessions/livesession_1/recordings/talk.mp4",
        "live_sessions/livesession_1/Recordings/talk.mp4",
    ]
    for path in refused:
        for user, code in ((anonymous_user, 401), (regular_user, 403)):
            with pytest.raises(HTTPException) as exc:
                await check(f"orgs/org_x/{path}", user, MagicMock(), mock_request)
            assert exc.value.status_code == code, path


@pytest.mark.parametrize(
    "header, expected",
    [("bytes=0-3", (0, 3)), ("bytes=4-", (4, 9)), ("bytes=-3", (7, 9)), ("bytes=2-99", (2, 9)),
     ("bytes=a-b", (0, 9)), ("bytes=0-1,4-5", (0, 9)), ("bytes=-", (0, 9)), ("items=1", (0, 9))],
)
def test_stored_files_accept_any_range_header(header, expected):
    from src.services.media.media_serve import _parse_range

    assert _parse_range(header, 10) == expected
