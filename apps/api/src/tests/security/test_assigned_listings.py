"""
Dashboard lists (``assigned_only``) show an instructor the courses and podcasts
they author, or that are shared with one of their user groups, and nothing
else. The catalog keeps listing every item they may open, and roles that manage
everybody's content keep seeing all of it.
"""

from datetime import datetime, timedelta, timezone

import pytest

from src.db.courses.courses import Course
from src.db.podcasts.podcasts import Podcast
from src.db.resource_authors import (
    ResourceAuthor,
    ResourceAuthorshipEnum,
    ResourceAuthorshipStatusEnum,
)
from src.db.roles import Role, RoleTypeEnum
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup
from src.db.users import APITokenUser, PublicUser, User
from src.services.courses.courses import get_courses_orgslug
from src.services.podcasts.podcasts import get_podcasts_orgslug
from src.tests.conftest import USER_RIGHTS

NOW = str(datetime(2026, 1, 1))
KINDS = ["course", "podcast"]


@pytest.fixture(autouse=True)
def podcasts_feature_on(monkeypatch):
    async def enabled(org_id, db_session):
        return True

    monkeypatch.setattr("src.services.podcasts.podcasts._is_podcasts_feature_enabled", enabled)


def _rights(**overrides):
    """The Instructor preset for courses and podcasts: create, and edit own."""
    rights = USER_RIGHTS.model_dump()
    for kind in ("courses", "podcasts"):
        rights[kind].update(
            action_create=True, action_update_own=True, action_delete_own=True, **overrides
        )
    rights["dashboard"]["action_access"] = True
    return rights


async def _member(db, org, *, user_id, role):
    db.add(User(
        id=user_id, username=f"u{user_id}", first_name="U", last_name=str(user_id),
        email=f"u{user_id}@test.com", password="x", user_uuid=f"user_{user_id}",
        creation_date=NOW, update_date=NOW,
    ))
    await db.commit()
    db.add(UserOrganization(
        user_id=user_id, org_id=org.id, role_id=role.id, creation_date=NOW, update_date=NOW,
    ))
    await db.commit()
    return PublicUser(
        id=user_id, username=f"u{user_id}", first_name="U", last_name=str(user_id),
        email=f"u{user_id}@test.com", user_uuid=f"user_{user_id}",
    )


async def _role(db, org, role_id, rights):
    role = Role(
        id=role_id, name=f"Role {role_id}", org_id=org.id,
        role_type=RoleTypeEnum.TYPE_ORGANIZATION, role_uuid=f"role_{role_id}",
        rights=rights, creation_date=NOW, update_date=NOW,
    )
    db.add(role)
    await db.commit()
    await db.refresh(role)
    return role


@pytest.fixture
async def instructor(db, org):
    return await _member(db, org, user_id=20, role=await _role(db, org, 3, _rights()))


async def _item(db, org, kind, name, *, public=False, published=True):
    common = dict(
        name=name, description="", public=public, published=published, org_id=org.id,
        creation_date=NOW, update_date=NOW,
    )
    if kind == "course":
        row = Course(course_uuid=f"course_{name}", open_to_contributors=False, **common)
    else:
        row = Podcast(podcast_uuid=f"podcast_{name}", about="", tags="", thumbnail_image="", **common)
    db.add(row)
    await db.commit()
    return f"{kind}_{name}"


async def _author(db, uuid, user, *, authorship=ResourceAuthorshipEnum.CREATOR,
                  status=ResourceAuthorshipStatusEnum.ACTIVE):
    db.add(ResourceAuthor(
        resource_uuid=uuid, user_id=user.id, authorship=authorship, authorship_status=status,
        creation_date=NOW, update_date=NOW,
    ))
    await db.commit()


async def _share(db, org, uuid, user, *, group_id=1, expires_at=None):
    if await db.get(UserGroup, group_id) is None:
        db.add(UserGroup(
            id=group_id, name=f"Group {group_id}", description="", org_id=org.id,
            usergroup_uuid=f"usergroup_{group_id}", creation_date=NOW, update_date=NOW,
        ))
        await db.commit()
        if user is not None:
            db.add(UserGroupUser(
                usergroup_id=group_id, user_id=user.id, org_id=org.id,
                creation_date=NOW, update_date=NOW,
            ))
    db.add(UserGroupResource(
        usergroup_id=group_id, resource_uuid=uuid, org_id=org.id,
        creation_date=NOW, update_date=NOW, expires_at=expires_at,
    ))
    await db.commit()


async def _names(db, mock_request, user, kind, *, assigned_only=True, include_unpublished=True):
    listing = get_courses_orgslug if kind == "course" else get_podcasts_orgslug
    rows = await listing(
        mock_request, user, "test-org", db, 1, 50, include_unpublished, assigned_only=assigned_only,
    )
    return sorted(row.name for row in rows)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", KINDS)
class TestAssignedListings:
    async def test_instructor_sees_own_items_not_colleagues(
        self, db, org, instructor, regular_user, mock_request, kind
    ):
        await _author(db, await _item(db, org, kind, "mine"), instructor)
        await _author(db, await _item(db, org, kind, "my_draft", published=False), instructor)
        await _author(db, await _item(db, org, kind, "theirs"), regular_user)
        await _author(db, await _item(db, org, kind, "their_public", public=True), regular_user)
        await _author(db, await _item(db, org, kind, "their_draft", published=False), regular_user)

        assert await _names(db, mock_request, instructor, kind) == ["mine", "my_draft"]
        # The catalog is unchanged: a colleague's published item stays available.
        assert await _names(
            db, mock_request, instructor, kind, assigned_only=False, include_unpublished=False
        ) == ["mine", "my_draft", "their_public", "theirs"]

    async def test_co_author_sees_the_item_once_active(self, db, org, instructor, mock_request, kind):
        await _author(
            db, await _item(db, org, kind, "shared", published=False), instructor,
            authorship=ResourceAuthorshipEnum.CONTRIBUTOR,
        )
        await _author(
            db, await _item(db, org, kind, "pending"), instructor,
            authorship=ResourceAuthorshipEnum.CONTRIBUTOR,
            status=ResourceAuthorshipStatusEnum.PENDING,
        )
        assert await _names(db, mock_request, instructor, kind) == ["shared"]

    async def test_reporter_has_nothing_to_manage(self, db, org, instructor, mock_request, kind):
        for name, published in (("reported", True), ("reported_draft", False)):
            await _author(
                db, await _item(db, org, kind, name, published=published), instructor,
                authorship=ResourceAuthorshipEnum.REPORTER,
            )
        assert await _names(db, mock_request, instructor, kind) == []

    async def test_items_shared_with_their_group(
        self, db, org, instructor, regular_user, mock_request, kind
    ):
        await _share(db, org, await _item(db, org, kind, "group"), instructor)
        await _share(db, org, await _item(db, org, kind, "group_draft", published=False), instructor)
        await _share(
            db, org, await _item(db, org, kind, "expired"), instructor,
            expires_at=datetime.now(timezone.utc) - timedelta(days=1),
        )
        await _share(db, org, await _item(db, org, kind, "other_group"), regular_user, group_id=2)
        assert await _names(db, mock_request, instructor, kind) == ["group"]

    async def test_admin_still_sees_everything(
        self, db, org, admin_user, instructor, mock_request, kind
    ):
        await _author(db, await _item(db, org, kind, "a"), instructor)
        await _item(db, org, kind, "b", published=False)
        assert await _names(db, mock_request, admin_user, kind) == ["a", "b"]

    async def test_role_that_edits_every_item_is_not_narrowed(self, db, org, mock_request, kind):
        editor = await _member(
            db, org, user_id=30, role=await _role(db, org, 50, _rights(action_update=True))
        )
        await _item(db, org, kind, "somebody_elses")
        assert await _names(db, mock_request, editor, kind) == ["somebody_elses"]

    async def test_authorship_ends_with_membership(
        self, db, org, other_org, mock_request, kind
    ):
        """Someone who left the org keeps their author row but gets no list."""
        outsider = await _member(
            db, other_org, user_id=40, role=await _role(db, other_org, 51, _rights())
        )
        await _author(db, await _item(db, org, kind, "left_behind"), outsider)
        assert await _names(db, mock_request, outsider, kind) == []

    async def test_anonymous_gets_nothing(self, db, org, anonymous_user, mock_request, kind):
        await _item(db, org, kind, "open", public=True)
        assert await _names(db, mock_request, anonymous_user, kind) == []


@pytest.mark.asyncio
async def test_api_token_is_not_narrowed(db, org, mock_request):
    await _item(db, org, "course", "any")
    token = APITokenUser(
        org_id=org.id, created_by_user_id=1, rights=_rights(), token_name="t",
    )
    assert await _names(db, mock_request, token, "course") == ["any"]


@pytest.mark.asyncio
async def test_catalog_hides_drafts_a_group_member_cannot_open(db, org, instructor, mock_request):
    await _share(db, org, await _item(db, org, "course", "draft", published=False), instructor)
    assert await _names(
        db, mock_request, instructor, "course", assigned_only=False, include_unpublished=False
    ) == []
