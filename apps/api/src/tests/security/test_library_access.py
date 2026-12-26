"""Folder rules in the access checker, with a stand-in for the library: a
folder's restriction covers everything below it, for reads of one item and
for listings that load many."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from src.db.folders.folders import Folder
from src.db.media.media import Media, MediaTypeEnum
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup
from src.security.org_scope import get_org_scope, org_scope
from src.security.rbac import resource_access
from src.security.rbac.config import get_resource_config
from src.security.rbac.types import AccessAction

NOW = "2026-01-01"


def _media(org, uuid, **kw):
    return Media(
        name=uuid, media_uuid=uuid, org_id=org.id, public=kw.pop("public", True), media_type=MediaTypeEnum.UPLOAD,
        creation_date=NOW, update_date=NOW, **kw,
    )


def _folder(org, uuid, **kw):
    return Folder(name=uuid, folder_uuid=uuid, org_id=org.id, creation_date=NOW, update_date=NOW, **kw)


@pytest.fixture
async def library(db, org):
    """media_in sits in a private folder; its tree says who is kept out."""
    parent = _folder(org, "folder_private", public=False)
    db.add(parent)
    await db.commit()
    db.add_all([
        _media(org, "media_in"), _media(org, "media_root"),
        _folder(org, "folder_child", public=True, parent_folder_id=parent.id), _folder(org, "folder_top", public=True),
    ])
    await db.commit()
    tree = SimpleNamespace(
        any_private=lambda ids: parent.id in ids, blocks=lambda ids, groups, authored: parent.id in ids and 5 not in groups,
    )
    found = {"media_in": [parent.id], "media_root": []}
    module = SimpleNamespace(
        media_folder_ids=AsyncMock(side_effect=lambda _db, uuid: found[uuid]),
        media_folder_ids_many=AsyncMock(side_effect=lambda _db, uuids: {u: found[u] for u in uuids}),
        load_folder_tree=AsyncMock(return_value=tree),
        viewer_folder_grants=AsyncMock(return_value=(set(), set())),
        parent=parent,
    )
    with patch("importlib.import_module", return_value=module):
        assert resource_access._library_access() is module
    with patch.object(resource_access, "_library_access", return_value=module), \
         patch("src.core.ee_hooks.is_ee_available", return_value=True):
        yield module


async def _row(db, model, field, uuid):
    from sqlmodel import select

    return (await db.execute(select(model).where(getattr(model, field) == uuid))).scalars().one()


async def test_an_item_below_a_private_folder_is_private(db, org, library, mock_request, anonymous_user):
    checker = resource_access.ResourceAccessChecker(mock_request, db, anonymous_user)
    seen = {u: (await checker.check_access(u, AccessAction.READ)).allowed
            for u in ("media_in", "media_root", "folder_child", "folder_top")}
    assert seen == {"media_in": False, "media_root": True, "folder_child": False, "folder_top": True}
    library.load_folder_tree.assert_awaited_once()  # one tree for the org


async def test_a_restricted_folder_keeps_people_out_of_its_content(db, org, library, mock_request, regular_user):
    for grants, blocked in (((set(), set()), True), (({5}, set()), False)):
        library.viewer_folder_grants.return_value = grants
        checker = resource_access.ResourceAccessChecker(mock_request, db, regular_user)
        for uuid in ("media_in", "folder_child"):
            assert await checker._blocked_by_enclosing_folder(uuid, get_resource_config(uuid)) is blocked
        assert await checker._blocked_by_enclosing_folder("media_root", get_resource_config("media_root")) is False
        assert await checker._blocked_by_enclosing_folder("media_gone", get_resource_config("media_gone")) is False
        assert await checker._blocked_by_enclosing_folder("course_a", get_resource_config("course_a")) is False


async def test_a_group_does_not_open_what_its_folder_closes(db, org, library, mock_request, regular_user):
    db.add(UserGroup(id=8, name="G", description="", org_id=org.id, usergroup_uuid="usergroup_8", creation_date=NOW, update_date=NOW))
    db.add(UserGroupResource(usergroup_id=8, resource_uuid="media_in", org_id=org.id, creation_date=NOW, update_date=NOW))
    db.add(UserGroupUser(usergroup_id=8, user_id=regular_user.id, org_id=org.id, creation_date=NOW, update_date=NOW))
    await db.commit()
    checker = resource_access.ResourceAccessChecker(mock_request, db, regular_user)
    assert not (await checker.check_access("media_in", AccessAction.READ)).allowed
    library.viewer_folder_grants.return_value = ({5}, set())
    checker = resource_access.ResourceAccessChecker(mock_request, db, regular_user)
    assert (await checker.check_access("media_in", AccessAction.READ)).allowed


async def test_a_listing_loads_its_checks_at_once(db, org, library, mock_request, regular_user):
    """Authorship, groups and folders are read once for the whole listing."""
    db.add(ResourceAuthor(
        resource_uuid="media_root", user_id=regular_user.id, authorship=ResourceAuthorshipEnum.CREATOR,
        authorship_status=ResourceAuthorshipStatusEnum.ACTIVE, creation_date=NOW, update_date=NOW,
    ))
    db.add(UserGroup(id=8, name="G", description="", org_id=org.id, usergroup_uuid="usergroup_8", creation_date=NOW, update_date=NOW))
    db.add(UserGroupResource(usergroup_id=8, resource_uuid="media_in", org_id=org.id, creation_date=NOW, update_date=NOW))
    await db.commit()
    rows = [await _row(db, Media, "media_uuid", u) for u in ("media_in", "media_root")]
    await resource_access.prime_resource_access(mock_request, db, regular_user, rows, "media_uuid")
    checker = resource_access._get_request_checker(mock_request, db, regular_user)
    assert checker._author_cache == {"media_in": False, "media_root": True}
    assert [link.usergroup_id for link in checker._usergroup_links["media_in"]] == [8]
    assert checker._usergroup_links["media_root"] == []
    library.media_folder_ids_many.assert_awaited_once()
    # The groups the viewer is in are asked once for all the items listed.
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    assert await checker._current_groups_among(regular_user.id, [8], True, now) == set()
    with patch.object(db, "execute", side_effect=AssertionError("asked again")):
        assert await checker._current_groups_among(regular_user.id, [8], True, now) == set()
        await checker.prime(rows, "media_uuid")  # nothing left to load


async def test_rows_without_an_org_are_checked_later(db, mock_request, regular_user):
    db.add(ResourceAuthor(
        resource_uuid="course_loose", user_id=regular_user.id, authorship=ResourceAuthorshipEnum.CREATOR,
        authorship_status=ResourceAuthorshipStatusEnum.ACTIVE, creation_date=NOW, update_date=NOW,
    ))
    await db.commit()
    checker = resource_access.ResourceAccessChecker(mock_request, db, regular_user)
    await checker.prime([SimpleNamespace(course_uuid="course_loose")], "course_uuid")
    assert checker._author_cache == {}


async def test_a_caller_bound_to_an_org_stays_in_it(db, org, other_org, course, mock_request, admin_user):
    checker = resource_access.ResourceAccessChecker(mock_request, db, admin_user)
    with org_scope(other_org.id):
        denied = await checker.check_access(course.course_uuid, AccessAction.READ)
    assert not denied.allowed and "another organization" in denied.reason
    with org_scope(org.id):
        assert (await checker.check_access(course.course_uuid, AccessAction.READ)).allowed
    assert get_org_scope() is None


@pytest.mark.parametrize("module", ["local_content", "content_files"])
async def test_files_left_by_a_library_that_is_gone_stay_closed(
    db, org, other_org, mock_request, admin_user, regular_user, anonymous_user, module
):
    """Old files stay on disk where the library no longer exists. Neither the
    item's id nor the path to its file opens them, whoever asks."""
    import importlib

    from fastapi import HTTPException

    files = importlib.import_module(f"src.routers.{module}")
    db.add(_media(org, "media_old", public=True))
    await db.commit()
    with patch("src.core.ee_hooks.is_ee_available", return_value=False):
        for user in (admin_user, regular_user, anonymous_user):
            mock_request.state.rbac_checker = None
            checker = resource_access.ResourceAccessChecker(mock_request, db, user)
            for uuid in ("media_old", "media_gone", "folder_gone"):
                assert not (await checker.check_access(uuid, AccessAction.READ)).allowed
            with pytest.raises(HTTPException) as refused:
                await files._check_content_access(
                    f"orgs/{org.org_uuid}/media/media_old/file.pdf", user, db, request=mock_request
                )
            assert refused.value.status_code == 403
