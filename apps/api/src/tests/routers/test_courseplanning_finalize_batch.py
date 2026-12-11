"""finalize_course_plan writes the whole outline in one transaction.

It used to commit (and refresh) every chapter, activity and link one by one:
about 75 database round trips for a 5x4 plan, and a failure half way left a
half-built course behind.
"""
from datetime import datetime
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from sqlmodel import select

from src.db.courses.activities import Activity
from src.db.courses.chapter_activities import ChapterActivity
from src.db.courses.chapters import Chapter
from src.db.courses.course_chapters import CourseChapter
from src.db.organization_config import OrganizationConfig
from src.routers.ai import courseplanning as cp
from src.services.ai.schemas.courseplanning import (
    ActivityPlan,
    ChapterPlan,
    CoursePlan,
    CoursePlanningSessionData,
    FinalizeCoursePlanRequest,
)


def _plan(chapters=3, activities=2) -> CoursePlan:
    return CoursePlan(
        name="Batch", description="d", learnings="l", tags=["t"],
        chapters=[
            ChapterPlan(
                name=f"Chapter {c}", description=f"cd{c}",
                activities=[
                    ActivityPlan(name=f"Act {c}.{a}", description=f"ad{c}.{a}", suggested_blocks=["paragraph"])
                    for a in range(activities)
                ],
            )
            for c in range(chapters)
        ],
    )


async def test_finalize_builds_the_outline_in_order_with_one_commit(db, org, admin_role, admin_user, mock_request):
    db.add(OrganizationConfig(
        org_id=org.id, config={"config_version": "2.0", "plan": "free"},
        creation_date=str(datetime.now()), update_date=str(datetime.now()),
    ))
    await db.commit()
    session = CoursePlanningSessionData(session_uuid=f"cp_{uuid4()}", org_id=org.id)

    commits = []
    real_commit = db.commit

    async def counting_commit():
        commits.append(1)
        return await real_commit()

    with patch.object(cp, "get_course_planning_session", return_value=session), \
         patch.object(cp, "save_course_planning_session") as saved, \
         patch.object(cp, "check_limits_with_usage", new=AsyncMock()), \
         patch.object(cp, "increase_feature_usage", new=AsyncMock()), \
         patch.object(cp, "track", new=AsyncMock()), \
         patch.object(db, "commit", new=counting_commit):
        result = await cp.finalize_course_plan(
            mock_request, FinalizeCoursePlanRequest(session_uuid=session.session_uuid, plan=_plan()),
            admin_user, db,
        )

    # Course, its creator, then the whole outline: 3 commits whatever the size
    # (it was 2 + 2 per chapter + 2 per activity = 20 here).
    assert len(commits) == 3
    assert [c["name"] for c in result.chapters] == ["Chapter 0", "Chapter 1", "Chapter 2"]
    assert [a["name"] for a in result.chapters[1]["activities"]] == ["Act 1.0", "Act 1.1"]
    assert result.chapters[0]["activities"][0]["suggested_blocks"] == ["paragraph"]
    assert all(c["chapter_id"] and all(a["activity_id"] for a in c["activities"]) for c in result.chapters)
    assert saved.call_args.args[0].course_id == result.course_id

    links = (await db.execute(
        select(CourseChapter).where(CourseChapter.course_id == result.course_id).order_by(CourseChapter.order)
    )).scalars().all()
    assert [link.chapter_id for link in links] == [c["chapter_id"] for c in result.chapters]
    chapters = (await db.execute(select(Chapter).where(Chapter.course_id == result.course_id))).scalars().all()
    assert len(chapters) == 3

    for chapter in result.chapters:
        rows = (await db.execute(
            select(ChapterActivity).where(ChapterActivity.chapter_id == chapter["chapter_id"])
            .order_by(ChapterActivity.order)
        )).scalars().all()
        assert [r.activity_id for r in rows] == [a["activity_id"] for a in chapter["activities"]]
        assert [r.order for r in rows] == [0, 1]

    activity = (await db.execute(
        select(Activity).where(Activity.id == result.chapters[2]["activities"][1]["activity_id"])
    )).scalars().one()
    assert activity.name == "Act 2.1"
    assert activity.details == {"description": "ad2.1"}
    assert activity.content == {}
    assert activity.published is False
