"""Folder listings read every folder's children with one query per kind.

A page of folders (each with its sub-folders, items and breadcrumbs) and a
folder of RBAC-gated items must not cost a round of queries per folder or per
item. Runs against the in-memory database, counting the statements sent.
"""

from contextlib import contextmanager
from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import event
from starlette.requests import Request

from src.db.courses.courses import Course
from src.db.folders.folder_content import FolderContent
from src.db.folders.folders import FolderCreate
from src.db.media.media import Media, MediaTypeEnum
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroups import UserGroup
from src.services.folders import folders as svc


@pytest.fixture(autouse=True)
def _no_webhooks():
    with patch("src.services.folders.folders.dispatch_webhooks", new_callable=AsyncMock):
        yield


def _now():
    return str(datetime.now())


def _request():
    return Request({"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b""})


@contextmanager
def _statements(db):
    seen: list[str] = []

    def _record(conn, cursor, statement, *args):
        seen.append(" ".join(statement.split()))

    engine = db.bind.sync_engine
    event.listen(engine, "before_cursor_execute", _record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", _record)


async def _folder(db, org, admin_user, name, parent=None, public=True):
    return await svc.create_folder(
        _request(),
        FolderCreate(name=name, org_id=org.id, public=public, parent_folder_uuid=parent.folder_uuid if parent else None),
        admin_user,
        db,
    )


async def _media(db, org, uuid, public=False):
    db.add(Media(
        name=uuid, media_type=MediaTypeEnum.EMBED, public=public, org_id=org.id,
        media_uuid=uuid, url="https://example.com", creation_date=_now(), update_date=_now(),
    ))
    await db.commit()


async def _course(db, org, idx, published=True):
    db.add(Course(
        id=500 + idx, name=f"Course {idx}", description="", public=True, published=published,
        open_to_contributors=False, org_id=org.id, course_uuid=f"course_l{idx}",
        creation_date=_now(), update_date=_now(),
    ))
    await db.commit()


async def _place(db, org, folder, uuid, position=0):
    db.add(FolderContent(folder_id=folder.id, resource_uuid=uuid, org_id=org.id, position=position))
    await db.commit()


async def _library(db, org, admin_user, roots: int, start: int = 0):
    """`roots` root folders, each with two sub-folders and a mix of items."""
    made = []
    for i in range(start, start + roots):
        root = await _folder(db, org, admin_user, f"Root {i}")
        await _folder(db, org, admin_user, f"Sub {i}a", parent=root)
        await _folder(db, org, admin_user, f"Sub {i}b", parent=root, public=False)
        await _course(db, org, i * 2)
        await _course(db, org, i * 2 + 1, published=False)
        await _media(db, org, f"media_l{i}")
        # Ties on position keep the type grouping the rows first name.
        await _place(db, org, root, f"media_l{i}", position=0)
        await _place(db, org, root, f"course_l{i * 2}", position=0)
        await _place(db, org, root, f"course_l{i * 2 + 1}", position=1)
        made.append(root)
    return made


def _dump(read):
    return read.model_dump()


class TestFolderPage:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("viewer", ["admin_user", "regular_user", "anonymous_user"])
    async def test_page_matches_single_folder_reads(
        self, db, org, admin_user, regular_user, anonymous_user, viewer
    ):
        user = {"admin_user": admin_user, "regular_user": regular_user, "anonymous_user": anonymous_user}[viewer]
        await _library(db, org, admin_user, roots=3)

        page = await svc.get_folders(_request(), str(org.id), user, db)
        assert [f.name for f in page] == ["Root 0", "Root 1", "Root 2"]
        for listed in page:
            single = await svc.get_folder(_request(), listed.folder_uuid, user, db)
            assert _dump(listed) == _dump(single)

        first = page[0]
        if viewer == "anonymous_user":
            assert [s.name for s in first.subfolders] == ["Sub 0a"]
            assert [i.resource_uuid for i in first.items] == ["course_l0"]
        else:
            assert [s.name for s in first.subfolders] == ["Sub 0a", "Sub 0b"]
            expected = ["course_l0", "media_l0"] + (["course_l1"] if viewer == "admin_user" else [])
            assert sorted(i.resource_uuid for i in first.items) == sorted(expected)
        assert [c.name for c in first.breadcrumbs] == ["Root 0"]

    @pytest.mark.asyncio
    async def test_page_query_count_does_not_grow_with_folders(self, db, org, admin_user, regular_user):
        await _library(db, org, admin_user, roots=2)
        await svc.get_folders(_request(), str(org.id), regular_user, db)
        with _statements(db) as two:
            await svc.get_folders(_request(), str(org.id), regular_user, db)
        await _library(db, org, admin_user, roots=4, start=2)
        # Both counts are taken with the session memo as warm as the other's.
        await svc.get_folders(_request(), str(org.id), regular_user, db)
        with _statements(db) as six:
            page = await svc.get_folders(_request(), str(org.id), regular_user, db)
        assert len(page) == 6
        assert len(six) <= len(two)
        assert [s for s in six if "WHERE folder.parent_folder_id = " in s] == []
        assert [s for s in six if "WHERE foldercontent.folder_id = " in s] == []

    @pytest.mark.asyncio
    async def test_sub_folder_page_shares_the_walk_up(self, db, org, admin_user, regular_user):
        top = await _folder(db, org, admin_user, "Top")
        mid = await _folder(db, org, admin_user, "Mid", parent=top)
        for name in ("One", "Two", "Three"):
            await _folder(db, org, admin_user, name, parent=mid)

        with _statements(db) as statements:
            page = await svc.get_folders(
                _request(), str(org.id), regular_user, db, parent_folder_uuid=mid.folder_uuid
            )
        assert [[c.name for c in f.breadcrumbs] for f in page] == [
            ["Top", "Mid", "One"], ["Top", "Mid", "Three"], ["Top", "Mid", "Two"],
        ]
        parent_walk = [s for s in statements if s.startswith("SELECT folder.") and "WHERE folder.id = " in s]
        assert len(parent_walk) <= 3  # the access check on Mid, then Mid and Top once each

    @pytest.mark.asyncio
    async def test_empty_page(self, db, org, regular_user):
        assert await svc.get_folders(_request(), str(org.id), regular_user, db) == []
        assert await svc._folders_to_read(db, [], True) == []


class TestFolderItems:
    @pytest.mark.asyncio
    async def test_gated_items_load_their_usergroup_links_at_once(self, db, org, admin_user, regular_user):
        folder = await _folder(db, org, admin_user, "Media")
        for i in range(5):
            await _media(db, org, f"media_g{i}")
            await _place(db, org, folder, f"media_g{i}", position=i)
        db.add(UserGroup(
            id=90, name="Closed", description="", org_id=org.id, usergroup_uuid="usergroup_closed",
            creation_date=_now(), update_date=_now(),
        ))
        db.add(UserGroupResource(
            usergroup_id=90, resource_uuid="media_g4", org_id=org.id, creation_date=_now(), update_date=_now(),
        ))
        await db.commit()

        with _statements(db) as statements:
            read = await svc.get_folder(_request(), folder.folder_uuid, regular_user, db)

        # The one restricted to a group the member is not in stays out.
        assert [i.resource_uuid for i in read.items] == [f"media_g{i}" for i in range(4)]
        assert [s for s in statements if "WHERE usergroupresource.resource_uuid = " in s] == []
        assert [s for s in statements if "WHERE foldercontent.resource_uuid = " in s] == []
