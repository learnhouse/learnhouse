"""The organizations hub and the learners of a path cost the same number of
queries whatever the number of organizations or learners, and give each one
the answer it had when it was asked about alone."""

import threading
from datetime import datetime, timedelta, timezone

import fakeredis
import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.communities.communities import Community
from src.db.courses.activities import Activity, ActivitySubTypeEnum, ActivityTypeEnum
from src.db.courses.assignments import (
    Assignment,
    AssignmentTask,
    AssignmentTaskTypeEnum,
    AssignmentUserSubmission,
    AssignmentUserSubmissionStatus as Status,
    GradingTypeEnum,
)
from src.db.courses.courses import Course
from src.db.landing_pages import LandingPage
from src.db.org_invitations import OrgInvitation
from src.db.organizations import Organization
from src.db.paths import Path, PathEnrollment
from src.db.usergroups import UserGroup
from src.services.onboarding import hub, state
from src.services.paths import paths
from src.tests.services.test_library_query_batching import _statements
from src.tests.services.test_onboarding_service import _now_str, add_member, add_user, redis
from src.tests.services.test_paths_service import _complete, _course, _path


def _fresh_session(db) -> AsyncSession:
    """A session of its own, as a real request has."""
    return async_sessionmaker(db.bind, class_=AsyncSession, expire_on_commit=False)()


class ScanCounter(fakeredis.FakeRedis):
    """Records each keyspace scan and whether it blocked the event loop."""

    def __init__(self):
        super().__init__()
        self.scans: list[bool] = []

    def scan_iter(self, *args, **kwargs):
        self.scans.append(threading.current_thread() is threading.main_thread())
        return super().scan_iter(*args, **kwargs)


# ─── the hub ─────────────────────────────────────────────────────────────────


async def _orgs(db, ids, *members: tuple[int, int]) -> list[Organization]:
    """New organizations, each with ``members`` as (user id, role id)."""
    orgs = [
        Organization(id=i, name=f"Org {i}", slug=f"org-{i}", email="a@b.c", org_uuid=f"org_{i}",
                     creation_date=_now_str(), update_date=_now_str())
        for i in ids
    ]
    db.add_all(orgs)
    await db.commit()
    for org in orgs:
        for user_id, role_id in members:
            await add_member(db, org.id, user_id, role_id)
    return orgs


def _dates() -> dict:
    return {"creation_date": _now_str(), "update_date": _now_str()}


def _new_course(org_id: int, published: bool = False) -> Course:
    return Course(name="c", description="", public=False, published=published, open_to_contributors=False,
                  org_id=org_id, course_uuid=f"course_o{org_id}", **_dates())


def _invitation(org_id: int, **fields) -> OrgInvitation:
    now = datetime.now(timezone.utc)
    return OrgInvitation(**{
        "invitation_uuid": f"invitation_{org_id}", "org_id": org_id, "email": f"guest{org_id}@x.com",
        "status": "pending", "token_hash": f"hash{org_id}", "expires_at": now + timedelta(days=3), "created_at": now, "updated_at": now, **fields,
    })


async def _hub(db, user_id: int):
    """The hub of a user, its number of queries, and its scans of Redis."""
    with redis(ScanCounter()) as fake:
        async with _fresh_session(db) as session:
            with _statements(db) as seen:
                out = await hub.hub_summary(session, user_id)
        return out, len(seen), fake.scans


async def test_hub_queries_do_not_grow_with_organizations(db, admin_role):
    await add_user(db, 20, "runs-two@x.com")
    await add_user(db, 21, "runs-ten@x.com")
    await _orgs(db, range(100, 102), (20, 1))
    await _orgs(db, range(200, 210), (21, 1))

    two, two_queries, two_scans = await _hub(db, 20)
    ten, ten_queries, ten_scans = await _hub(db, 21)

    assert [len([o for o in out["orgs"] if o["setup"]]) for out in (two, ten)] == [2, 10]
    assert ten_queries == two_queries
    # One look for the organizations' pending invitations, one for the user's own.
    assert len(ten_scans) == len(two_scans) == 2
    assert not any(ten_scans), "Redis was read on the event loop"


async def test_hub_only_shows_setup_to_the_people_who_run_the_organization(db, admin_role, user_role):
    for uid in (20, 21, 22):
        await add_user(db, uid, f"u{uid}@x.com")
    await _orgs(db, (100,), (20, 1), (21, 4))
    await _orgs(db, (101,), (21, 2))

    assert {o["org_id"]: bool(o["setup"]) for o in (await _hub(db, 20))[0]["orgs"]} == {100: True}
    assert {o["org_id"]: bool(o["setup"]) for o in (await _hub(db, 21))[0]["orgs"]} == {100: False, 101: True}
    assert (await _hub(db, 22))[0]["orgs"] == []


async def test_each_organization_keeps_its_own_signals(db, user_role):
    for uid in (30, 31):
        await add_user(db, uid, f"u{uid}@x.com")
    past = datetime.now(timezone.utc) - timedelta(days=1)
    orgs = {org.id: org for org in await _orgs(db, range(100, 114), (30, 4))}
    orgs[104].logo_image = "logo.png"
    db.add_all([
        orgs[104],
        _new_course(101),
        _new_course(102, published=True),
        Activity(name="a", activity_type=ActivityTypeEnum.TYPE_DYNAMIC, content={}, org_id=103, activity_uuid="activity_o103",
                 activity_sub_type=ActivitySubTypeEnum.SUBTYPE_DYNAMIC_PAGE, published=False, **_dates()),
        Community(name="m", description="", public=False, org_id=105, community_uuid="community_o105", **_dates()),
        UserGroup(name="g", description="", org_id=106, usergroup_uuid="usergroup_o106", **_dates()),
        LandingPage(page_uuid="page_o107", org_id=107, slug="", published_version=1),
        # A draft homepage or another page is not a published homepage.
        LandingPage(page_uuid="page_o108", org_id=108, slug="", published_version=0),
        LandingPage(page_uuid="page_o108b", org_id=108, slug="about", published_version=2),
        _invitation(110),
        _invitation(111, expires_at=past),
        _invitation(112, status="revoked"),
    ])
    await db.commit()
    await add_member(db, 109, 31)

    with redis(ScanCounter()) as fake:
        fake.set("invited_user:guest@x.com:org:org_113", "{}")
        fake.set("invited_user:guest@x.com:org:org_999", "{}")
        signals = await state.data_signals_by_org(db, list(orgs.values()))
        assert len(fake.scans) == 1
        assert await state.data_signals(db, orgs[113]) == {"invite_learners"}
        # Every organization already has someone else: nothing to look up.
        assert await state.data_signals(db, orgs[109]) == {"invite_learners"}
        assert await state.data_signals_by_org(db, []) == {}
        assert len(fake.scans) == 2

    assert signals == {
        100: set(),
        101: {"create_course"},
        102: {"create_course", "publish_course"},
        103: {"add_content"},
        104: {"brand_school"},
        105: {"build_community"},
        106: {"create_group"},
        107: {"share_grow"},
        108: set(),
        109: {"invite_learners"},
        110: {"invite_learners"},
        111: set(),
        112: set(),
        113: {"invite_learners"},
    }


# ─── the learners of a path ──────────────────────────────────────────────────


async def _exam(db, org, course, *, ungraded: bool = False) -> int:
    """A 100 point assignment on the course's page, passed from 60 points."""
    assignment = Assignment(
        title="Exam", description="", due_date="", published=True, ungraded=ungraded, grading_type=GradingTypeEnum.PERCENTAGE,
        pass_threshold_percentage=60, org_id=org.id, course_id=course.id, chapter_id=1, activity_id=course.id,
        assignment_uuid=f"assignment_{course.id}", **_dates(),
    )
    db.add(assignment)
    await db.commit()
    db.add(AssignmentTask(
        title="Q1", description="", hint="", assignment_type=AssignmentTaskTypeEnum.QUIZ, contents={}, max_grade_value=100,
        assignment_id=assignment.id, org_id=org.id, course_id=course.id, chapter_id=1, activity_id=course.id,
        assignment_task_uuid=f"assignmenttask_{course.id}", **_dates(),
    ))
    await db.commit()
    return assignment.id


async def _hand_in(db, assignment_id: int, user_id: int, status: Status, grade: int = 0) -> None:
    db.add(AssignmentUserSubmission(
        submission_status=status, grade=grade, user_id=user_id, assignment_id=assignment_id,
        assignmentusersubmission_uuid=f"submission_{assignment_id}_{user_id}", **_dates(),
    ))
    await db.commit()


async def _learners(db, path_uuid: str, user):
    async with _fresh_session(db) as session:
        with _statements(db) as seen:
            learners = await paths.get_path_learners(None, path_uuid, user, session)
        return {learner.user["id"]: learner for learner in learners}, len(seen)


@pytest.fixture
async def path_with_exams(db, org, admin_user):
    """A path of two courses: one with a graded exam, one with an ungraded."""
    first, second = await _course(db, org, 1), await _course(db, org, 2)
    graded, handed_in = await _exam(db, org, first), await _exam(db, org, second, ungraded=True)
    path = await _path(db, org, admin_user, [(first, True), (second, True)])
    return path, (first, second), (graded, handed_in)


async def _enroll(db, org, path, uid: int, courses=()):
    await add_user(db, uid, f"u{uid}@x.com")
    path_id = (await db.execute(select(Path.id).where(Path.path_uuid == path.path_uuid))).scalar_one()
    db.add(PathEnrollment(path_id=path_id, user_id=uid, enrolled_at=_now_str()))
    await db.commit()
    for course in courses:
        await _complete(db, org, course, uid)


async def test_path_learners_queries_do_not_grow_with_learners(db, org, admin_user, path_with_exams):
    path, courses, (graded, handed_in) = path_with_exams

    async def learners(ids):
        for uid in ids:
            await _enroll(db, org, path, uid, courses)
            await _hand_in(db, graded, uid, Status.GRADED, 80)
            await _hand_in(db, handed_in, uid, Status.SUBMITTED)

    await learners((50, 51))
    two, two_queries = await _learners(db, path.path_uuid, admin_user)
    await learners(range(52, 60))
    ten, ten_queries = await _learners(db, path.path_uuid, admin_user)

    assert (len(two), len(ten)) == (2, 10)
    assert {learner.percent for learner in ten.values()} == {100}
    assert ten_queries == two_queries


async def test_each_learner_keeps_their_own_progress(db, org, admin_user, path_with_exams):
    path, (first, second), (graded, handed_in) = path_with_exams
    both = (first, second)
    for uid, courses in ((50, ()), (51, both), (52, both), (53, both), (54, both), (55, (second,)), (56, ())):
        await _enroll(db, org, path, uid, courses)
    await _hand_in(db, graded, 52, Status.GRADED, 59)
    await _hand_in(db, handed_in, 52, Status.PENDING)
    await _hand_in(db, graded, 53, Status.SUBMITTED, 100)
    await _hand_in(db, handed_in, 53, Status.SUBMITTED)
    await _hand_in(db, graded, 54, Status.GRADED, 60)
    await _hand_in(db, handed_in, 54, Status.LATE)
    await _hand_in(db, handed_in, 55, Status.GRADED)
    # Passed the exam, but never went through the course.
    await _hand_in(db, graded, 56, Status.GRADED, 100)

    learners, _ = await _learners(db, path.path_uuid, admin_user)

    # Nothing done; done but nothing handed in; failed and not handed in; waiting
    # for a grade; passed; only the second course; an exam without its course.
    assert {uid: learner.courses_done for uid, learner in learners.items()} == {
        50: 0, 51: 0, 52: 0, 53: 1, 54: 2, 55: 1, 56: 0,
    }


async def test_only_managers_list_the_learners(db, org, other_org, regular_user, path_with_exams):
    path, _, _ = path_with_exams
    chief = await add_user(db, 60, "chief@x.com")
    await add_member(db, other_org.id, chief.id, 1)
    for user in (regular_user, chief):
        with pytest.raises(HTTPException) as refused:
            await _learners(db, path.path_uuid, user)
        assert refused.value.status_code == 403
