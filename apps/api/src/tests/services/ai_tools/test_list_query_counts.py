"""The read tools answer a list with the same number of queries whatever its
length, and reading in bulk never shows a caller something the check of each
item would have refused."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.communities.communities import Community
from src.db.courses.activities import Activity, ActivitySubTypeEnum, ActivityTypeEnum
from src.db.courses.assignments import Assignment, GradingTypeEnum
from src.db.courses.chapter_activities import ChapterActivity
from src.db.courses.chapters import Chapter
from src.db.courses.courses import Course
from src.db.folders.folders import Folder
from src.db.media.media import Media, MediaTypeEnum
from src.db.podcasts.episodes import PodcastEpisode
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
from src.services.ai.tools import (
    ToolRegistry,
    assignments,
    discovery,
    library,
    podcasts,
    refs,
    usergroups,
)
from src.services.ai.tools.base import make_synthetic_request
from src.services.courses.activities import assignments as assignments_service
from src.services.courses.activities.access import verify_activity_reader_access
from src.tests.conftest import USER_RIGHTS
from src.tests.services.ai_tools.test_content import ctx_for, denied, ok
from src.tests.services.test_library_query_batching import _statements

NOW = str(datetime(2026, 1, 1, 12, 0, 0))
DATES = {"creation_date": NOW, "update_date": NOW}
CREW, OTHERS = 1, 2  # user groups


@pytest.fixture
def registry():
    r = ToolRegistry()
    for module in (assignments, discovery, library, podcasts, usergroups):
        r.register_all(module.SPECS)
    return r


@pytest.fixture(autouse=True)
def environment():
    with patch.object(refs, "web_base", new=AsyncMock(return_value="https://acme.test")), \
            patch("src.services.security.rate_limiting.check_search_rate_limit", return_value=(True, 0)), \
            patch("src.services.podcasts.podcasts._is_podcasts_feature_enabled", new=AsyncMock(return_value=True)):
        yield


async def _person(db, org, uid: int, name: str, role_id: int = 4) -> PublicUser:
    db.add(User(id=uid, username=name, first_name="", last_name="", email=f"{name}@test.com", password="x",
                user_uuid=f"user_{name}", **DATES))
    await db.commit()
    db.add(UserOrganization(user_id=uid, org_id=org.id, role_id=role_id, **DATES))
    await db.commit()
    return PublicUser(id=uid, username=name, first_name="", last_name="", email=f"{name}@test.com", user_uuid=f"user_{name}")


@pytest.fixture
async def people(db, org, other_org, admin_user, regular_user):
    """An admin, a plain member, a member of the crew group, an author who may
    edit only their own courses, and someone from another organization."""
    own_only = USER_RIGHTS.model_dump()
    own_only["courses"]["action_update_own"] = True
    db.add(Role(id=3, name="Instructor", org_id=org.id, role_type=RoleTypeEnum.TYPE_ORGANIZATION,
                role_uuid="role_instructor", rights=own_only, **DATES))
    await db.commit()
    crew = await _person(db, org, 10, "crew")
    author = await _person(db, org, 11, "author", role_id=3)
    outsider = await _person(db, other_org, 12, "outsider")
    for group_id, name in ((CREW, "Crew"), (OTHERS, "Others")):
        db.add(UserGroup(id=group_id, name=name, description="", org_id=org.id, usergroup_uuid=f"usergroup_{name.lower()}", **DATES))
    await db.commit()
    db.add(UserGroupUser(usergroup_id=CREW, user_id=crew.id, org_id=org.id, **DATES))
    await db.commit()
    token = APITokenUser(
        id=77, org_id=org.id, created_by_user_id=admin_user.id, token_name="Reader",
        rights={"courses": {"action_read": True}, "assignments": {"action_read": True}},
    )
    return {"admin": admin_user, "member": regular_user, "crew": crew, "author": author, "outsider": outsider, "token": token}


def _link(org, uuid: str, group_id: int = CREW, **window) -> UserGroupResource:
    return UserGroupResource(usergroup_id=group_id, resource_uuid=uuid, org_id=org.id, **DATES, **window)


def _authored(uuid: str, user_id: int) -> ResourceAuthor:
    return ResourceAuthor(
        resource_uuid=uuid, user_id=user_id, authorship=ResourceAuthorshipEnum.CREATOR,
        authorship_status=ResourceAuthorshipStatusEnum.ACTIVE, **DATES,
    )


async def _course(db, org, n: int, *, public=False, published=True, group: int | None = CREW, author: int | None = None, **window):
    """Course ``n`` with a "Knots" chapter, page and assignment."""
    db.add(Course(id=n, name=f"Course {n}", description="", public=public, published=published,
                  open_to_contributors=False, org_id=org.id, course_uuid=f"course_{n}", **DATES))
    await db.commit()
    db.add(Chapter(id=n, name=f"Knots {n}", description="", org_id=org.id, course_id=n, chapter_uuid=f"chapter_{n}", **DATES))
    db.add(Activity(id=n, name=f"Knots page {n}", activity_type=ActivityTypeEnum.TYPE_ASSIGNMENT,
                    activity_sub_type=ActivitySubTypeEnum.SUBTYPE_ASSIGNMENT_ANY, content={}, published=True,
                    org_id=org.id, course_id=n, activity_uuid=f"activity_{n}", **DATES))
    await db.commit()
    db.add(ChapterActivity(order=1, chapter_id=n, activity_id=n, course_id=n, org_id=org.id, **DATES))
    db.add(Assignment(id=n, title=f"Knots task {n}", description="", due_date="", published=True, ungraded=False,
                      grading_type=GradingTypeEnum.NUMERIC, org_id=org.id, course_id=n, chapter_id=n, activity_id=n,
                      assignment_uuid=f"assignment_{n}", **DATES))
    if group:
        db.add(_link(org, f"course_{n}", group, **window))
    if author:
        db.add(_authored(f"course_{n}", author))
    await db.commit()


async def _run(registry, db, org, user, tool: str, **args):
    """The tool's result and its number of queries, on a session of its own as
    a real request has."""
    async with async_sessionmaker(db.bind, class_=AsyncSession, expire_on_commit=False)() as session:
        with _statements(db) as seen:
            result = await ok(registry, ctx_for(session, org, user), tool, **args)
        return result, len(seen)


def _uuids(result, key="items") -> set[str]:
    return {i["uuid"] for i in result[key]}


@pytest.mark.parametrize("tool, args", [
    ("search", {"query": "knots"}),
    ("list_assignments", {}),
    ("browse_library", {}),
    ("get_usergroup", {"usergroup_uuid": "usergroup_crew"}),
    ("list_podcasts", {}),
])
async def test_someone_from_another_organization_gets_nothing(registry, db, org, people, tool, args):
    await denied(registry, ctx_for(db, org, people["outsider"]), tool, **args)


# ─── search and assignments ──────────────────────────────────────────────────

SEARCH = {"query": "knots", "kinds": ["chapter", "activity"], "limit": 25}


@pytest.mark.parametrize("tool, args, key", [("search", SEARCH, "matches"), ("list_assignments", {}, "items")])
@pytest.mark.parametrize("who", ["admin", "crew", "author", "token"])
async def test_queries_do_not_grow_with_courses(registry, db, org, people, who, tool, args, key):
    async def courses(numbers):
        for n in numbers:
            await _course(db, org, n, author=people["author"].id)

    await courses((1, 2))
    few, few_queries = await _run(registry, db, org, people[who], tool, **args)
    await courses(range(3, 11))
    many, many_queries = await _run(registry, db, org, people[who], tool, **args)

    assert len(many[key]) == 5 * len(few[key]) > 0
    assert many_queries == few_queries


async def _mixed_courses(db, org, people):
    past = datetime.now(timezone.utc) - timedelta(days=1)
    await _course(db, org, 1, public=True, group=None)
    await _course(db, org, 2, group=CREW)
    await _course(db, org, 3, group=OTHERS)
    await _course(db, org, 4, published=False, group=CREW, author=people["author"].id)
    await _course(db, org, 5, public=True, published=False, group=None)
    await _course(db, org, 6, group=CREW, expires_at=past)
    await _course(db, org, 7, group=None)


READABLE = {
    "admin": {1, 2, 3, 4, 5, 6, 7},
    "member": {1, 7},
    "crew": {1, 2, 7},
    "author": {1, 4, 7},
}


@pytest.mark.parametrize("who", READABLE)
async def test_search_only_finds_what_the_caller_can_read(registry, db, org, people, who):
    await _mixed_courses(db, org, people)
    draft = await db.get(Activity, 1)
    draft.published = False
    db.add(draft)
    await db.commit()

    found, _ = await _run(registry, db, org, people[who], "search", **SEARCH)

    chapters = {f"chapter_{n}" for n in READABLE[who]}
    # The page of course 1 is a draft: only someone who edits the course sees it.
    pages = {f"activity_{n}" for n in READABLE[who] if n != 1 or who == "admin"}
    assert _uuids(found, "matches") == chapters | pages


@pytest.mark.parametrize("who", READABLE)
async def test_assignments_only_list_what_the_caller_can_read(registry, db, org, people, who):
    await _mixed_courses(db, org, people)
    task = await db.get(Assignment, 7)
    task.published = False
    page = await db.get(Activity, 2)
    page.lock_type = "restricted"
    db.add_all([task, page, _link(org, "activity_2", OTHERS)])
    chapter = await db.get(Chapter, 1)
    chapter.lock_type = "restricted"
    db.add(chapter)
    await db.commit()

    listed, _ = await _run(registry, db, org, people[who], "list_assignments")

    # 7 is a draft and the chapter of 1 is locked. The lock on page 2 gives way
    # to the crew's access to the whole course.
    expected = READABLE[who] - (set() if who == "admin" else {1, 7})
    assert _uuids(listed) == {f"assignment_{n}" for n in expected}
    editor = {"admin": expected, "author": {4}}.get(who, set())
    assert {i["uuid"] for i in listed["items"] if "submissions" in i} == {f"assignment_{n}" for n in editor}


async def test_assignments_go_on_past_courses_the_caller_cannot_open(registry, db, org, people):
    with patch.object(assignments, "COURSES_PER_ROUND", 2):
        for n in range(1, 8):
            await _course(db, org, n, group=CREW if n in (4, 6, 7) else OTHERS)
        first, _ = await _run(registry, db, org, people["crew"], "list_assignments", limit=2)
        assert [i["uuid"] for i in first["items"]] == ["assignment_4", "assignment_6"] and first["has_more"]
        rest, _ = await _run(registry, db, org, people["crew"], "list_assignments", limit=2, cursor=first["next_cursor"])
        assert [i["uuid"] for i in rest["items"]] == ["assignment_7"] and not rest["has_more"]


async def test_assignments_stop_on_a_refusal_that_is_not_about_access(registry, db, org, people):
    await _course(db, org, 1)
    ctx = ctx_for(db, org, people["admin"])
    broken = AsyncMock(side_effect=HTTPException(status_code=402, detail="Payment required"))
    with patch.object(assignments, "authorize_assignment_access", new=broken), pytest.raises(HTTPException) as e:
        await assignments._list_assignments(ctx, assignments.ListAssignmentsParams())
    assert e.value.status_code == 402


# ─── library folders ─────────────────────────────────────────────────────────


async def test_a_page_in_two_chapters_gets_the_same_answer_as_when_opened(registry, db, org, people):
    for n in (1, 2):
        await _course(db, org, n, public=True, group=None)
    # Page 1 is also in a second chapter, which is locked.
    db.add(Chapter(id=9, name="Locked", description="", org_id=org.id, course_id=1, chapter_uuid="chapter_9", lock_type="restricted", **DATES))
    await db.commit()
    db.add(ChapterActivity(order=1, chapter_id=9, activity_id=1, course_id=1, org_id=org.id, **DATES))
    await db.commit()

    with patch.object(assignments_service, "verify_activity_reader_access", wraps=verify_activity_reader_access) as gate:
        listed, _ = await _run(registry, db, org, people["member"], "list_assignments")

    # The gate looks the chapter up itself when a page has more than one.
    chapters = {c.args[1].id: c.kwargs["parent_chapter"] for c in gate.await_args_list}
    assert chapters[1] is None and chapters[2].id == 2
    try:
        await verify_activity_reader_access(
            make_synthetic_request(), await db.get(Activity, 1), await db.get(Course, 1), people["member"], db)
        opens = {"assignment_1"}
    except HTTPException:
        opens = set()
    assert _uuids(listed) == opens | {"assignment_2"}


async def _folder(db, org, n: int, *, public=False, group: int | None = CREW, author: int | None = None):
    db.add(Folder(id=n, name=f"Folder {n}", description="", public=public, org_id=org.id, folder_uuid=f"folder_{n}", **DATES))
    if group:
        db.add(_link(org, f"folder_{n}", group))
    if author:
        db.add(_authored(f"folder_{n}", author))
    await db.commit()


@pytest.mark.parametrize("who", ["admin", "crew", "author"])
async def test_browsing_the_library_does_not_grow_with_folders(registry, db, org, people, who):
    async def folders(numbers):
        for n in numbers:
            await _folder(db, org, n, author=people["author"].id)

    await folders((1, 2))
    few, few_queries = await _run(registry, db, org, people[who], "browse_library")
    await folders(range(3, 11))
    many, many_queries = await _run(registry, db, org, people[who], "browse_library")

    assert len(few["items"]) == 2 and len(many["items"]) == 10
    assert many_queries == few_queries


@pytest.mark.parametrize("who, expected", [
    ("admin", {1, 2, 3, 4}), ("member", {1, 4}), ("crew", {1, 2, 4}), ("author", {1, 3, 4}),
])
async def test_browsing_only_shows_folders_the_caller_can_read(registry, db, org, people, who, expected):
    await _folder(db, org, 1, public=True, group=None)
    await _folder(db, org, 2, group=CREW)
    await _folder(db, org, 3, group=OTHERS, author=people["author"].id)
    await _folder(db, org, 4, group=None)
    out, _ = await _run(registry, db, org, people[who], "browse_library")
    assert _uuids(out) == {f"folder_{n}" for n in expected}


# ─── what a group unlocks ────────────────────────────────────────────────────


async def test_get_usergroup_does_not_grow_with_links(registry, db, org, people):
    async def linked(numbers):
        for n in numbers:
            await _course(db, org, n)
            await _folder(db, org, n)

    await linked((1,))
    few, few_queries = await _run(registry, db, org, people["admin"], "get_usergroup", usergroup_uuid="usergroup_crew")
    await linked(range(2, 6))
    many, many_queries = await _run(registry, db, org, people["admin"], "get_usergroup", usergroup_uuid="usergroup_crew")

    assert few["resources"]["total"] == 2 and many["resources"]["total"] == 10
    assert all(i["name"] for i in many["resources"]["items"])
    assert many_queries == few_queries


async def test_get_usergroup_names_only_this_organizations_resources(registry, db, org, other_org, people):
    await _course(db, org, 1)
    await _course(db, other_org, 2, group=None)
    await _folder(db, org, 3)
    db.add_all([
        Community(id=1, name="Harbour", description="", public=False, org_id=org.id, community_uuid="community_1", **DATES),
        Media(id=1, name="Chart", media_type=MediaTypeEnum.EMBED, url="https://example.com", public=False, org_id=org.id,
              media_uuid="media_1", **DATES),
        Podcast(id=1, name="Tides", public=False, published=True, org_id=org.id, podcast_uuid="podcast_1", **DATES),
        Podcast(id=2, name="Far away", public=True, published=True, org_id=other_org.id, podcast_uuid="podcast_2", **DATES),
    ])
    for uuid in ("community_1", "media_1", "podcast_1", "course_2", "podcast_2", "course_gone", "board_1", "legacy_thing"):
        db.add(_link(org, uuid))
    await db.commit()

    out, _ = await _run(registry, db, org, people["admin"], "get_usergroup", usergroup_uuid="usergroup_crew")

    assert out["resources"]["items"] == [
        {"kind": "course", "uuid": "course_1", "name": "Course 1", "url": "https://acme.test/course/1"},
        {"kind": "folder", "uuid": "folder_3", "name": "Folder 3", "url": "https://acme.test/library/folder/3"},
        {"kind": "community", "uuid": "community_1", "name": "Harbour", "url": "https://acme.test/community/1"},
        {"kind": "media", "uuid": "media_1", "name": "Chart"},
        {"kind": "podcast", "uuid": "podcast_1", "name": "Tides"},
        # Another organization's, deleted, or not a kind this install has: the id alone.
        {"kind": "course", "uuid": "course_2"},
        {"kind": "podcast", "uuid": "podcast_2"},
        {"kind": "course", "uuid": "course_gone"},
        {"kind": "board", "uuid": "board_1"},
        {"kind": "resource", "uuid": "legacy_thing"},
    ]


# ─── podcasts ────────────────────────────────────────────────────────────────


async def _podcast(db, org, n: int, *, public=False, author: int | None = None):
    db.add(Podcast(id=n, name=f"Show {n}", description="", public=public, published=True, org_id=org.id,
                   podcast_uuid=f"podcast_{n}", creation_date=f"2026-01-{n:02}", update_date=NOW))
    await db.commit()
    for i, published in enumerate((False, True, True)):
        # Stored out of order: the list follows ``order``, not the ids.
        db.add(PodcastEpisode(id=n * 10 + i, title=f"Episode {3 - i}", published=published, order=3 - i, episode_number=3 - i,
                              duration_seconds=600, podcast_id=n, org_id=org.id, episode_uuid=f"episode_{n}_{i}", **DATES))
    if author:
        db.add(_authored(f"podcast_{n}", author))
    await db.commit()


@pytest.mark.parametrize("who", ["admin", "member", "author"])
async def test_podcasts_do_not_grow_with_shows(registry, db, org, people, who):
    async def shows(numbers):
        for n in numbers:
            await _podcast(db, org, n, public=True, author=people["author"].id)

    await shows((1, 2))
    few, few_queries = await _run(registry, db, org, people[who], "list_podcasts")
    await shows(range(3, 11))
    many, many_queries = await _run(registry, db, org, people[who], "list_podcasts")

    assert len(few["items"]) == 2 and len(many["items"]) == 10
    assert many_queries == few_queries


async def test_draft_episodes_are_for_the_shows_author_and_admins(registry, db, org, people):
    await _podcast(db, org, 1, public=True, author=people["author"].id)
    await _podcast(db, org, 2, public=True)

    async def titles(who):
        out, _ = await _run(registry, db, org, people[who], "list_podcasts")
        return {show["uuid"]: [e["title"] for e in show["episodes"]] for show in out["items"]}

    everything, released = ["Episode 1", "Episode 2", "Episode 3"], ["Episode 1", "Episode 2"]
    assert await titles("admin") == {"podcast_1": everything, "podcast_2": everything}
    assert await titles("author") == {"podcast_1": everything, "podcast_2": released}
    assert await titles("member") == {"podcast_1": released, "podcast_2": released}
