from collections import Counter
from datetime import datetime
from typing import List
from uuid import uuid4
from sqlalchemy import func
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.core.ee_hooks import audit_event
from src.db.users import AnonymousUser, APITokenUser, PublicUser
from src.security.auth import resolve_acting_user_id
from src.db.courses.course_chapters import CourseChapter
from src.db.courses.activities import Activity, ActivityRead
from src.db.courses.chapter_activities import ChapterActivity
from src.db.courses.chapters import (
    Chapter,
    ChapterCreate,
    ChapterRead,
    ChapterUpdate,
    ChapterUpdateOrder,
)
from src.db.courses.courses import Course
from src.db.organizations import Organization
from fastapi import HTTPException, status, Request
from src.core.ee_hooks import (
    check_ee_activity_paid_access,
    get_ee_paid_locked_activity_ids,
    notify_ee_course_content_changed,
)
from src.security.rbac import check_resource_access, AccessAction
from src.services.ai.rag.queue import enqueue_course, index_course
from src.services.courses.drip import apply_drip_to_chapters
from src.services.courses.emojis import emoji_of
from src.services.courses.locks import (
    batch_accessible_restricted_uuids,
    is_locked_for_user,
    is_org_admin,
)


####################################################
# CRUD
####################################################


async def create_chapter(
    request: Request,
    chapter_object: ChapterCreate,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> ChapterRead:
    chapter = Chapter.model_validate(chapter_object)

    # Get COurse
    statement = select(Course).where(Course.id == chapter_object.course_id)

    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.CREATE)

    # complete chapter object
    chapter.course_id = chapter_object.course_id
    chapter.chapter_uuid = f"chapter_{uuid4()}"
    chapter.creation_date = str(datetime.now())
    chapter.update_date = str(datetime.now())
    chapter.org_id = course.org_id

    # Determine insertion order atomically to prevent duplicate order values
    # under concurrent chapter creation for the same course
    max_order = (await db_session.execute(
        select(func.max(CourseChapter.order)).where(
            CourseChapter.course_id == chapter.course_id
        )
    )).scalars().first()
    to_be_used_order = (max_order or 0) + 1

    # Flush to get the DB-assigned ID without committing yet
    db_session.add(chapter)
    await db_session.flush()

    chapter_read = ChapterRead(**chapter.model_dump(), activities=[])

    # Create CourseChapter link atomically with the chapter insert
    course_chapter = CourseChapter(
        course_id=chapter.course_id,
        chapter_id=chapter.id,
        org_id=chapter.org_id,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
        order=to_be_used_order,
    )

    # Single atomic commit for both Chapter and CourseChapter
    db_session.add(course_chapter)
    await db_session.commit()
    index_course(course.id)
    audit_event(
        request, action="chapter.created", org_id=chapter.org_id, actor=current_user,
        target_type="chapter", target_id=chapter.chapter_uuid, target_name=chapter.name,
        details={"course_uuid": course.course_uuid, "course_name": course.name},
    )

    return chapter_read


async def get_chapter(
    request: Request,
    chapter_id: int,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> ChapterRead:
    # Fetch Chapter and Course in one query to avoid two sequential round-trips
    statement = (
        select(Chapter, Course)
        .outerjoin(Course, Course.id == Chapter.course_id)
        .where(Chapter.id == chapter_id)
    )
    result = (await db_session.execute(statement)).first()

    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Chapter does not exist"
        )

    chapter, course = result

    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Course does not exist"
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.READ)

    # Unpublished activities are for people who can edit the course.
    can_edit = (await check_resource_access(
        request, db_session, current_user, course.course_uuid, AccessAction.UPDATE,
        raise_on_deny=False,
    )).allowed

    # Get activities for this chapter
    statement = (
        select(Activity)
        .join(ChapterActivity, Activity.id == ChapterActivity.activity_id) # type: ignore
        .where(ChapterActivity.chapter_id == chapter_id)
        .distinct(Activity.id) # type: ignore
    )
    if not can_edit:
        statement = statement.where(Activity.published == True)

    activities = (await db_session.execute(statement)).scalars().all()

    chapter = ChapterRead(
        **chapter.model_dump(),
        activities=[ActivityRead(**activity.model_dump()) for activity in activities],
    )

    await _apply_locks_to_chapters([chapter], course, current_user, db_session, request)

    return chapter


async def update_chapter(
    request: Request,
    chapter_object: ChapterUpdate,
    chapter_id: int,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> ChapterRead:
    statement = select(Chapter).where(Chapter.id == chapter_id)
    chapter = (await db_session.execute(statement)).scalars().first()

    if not chapter:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Chapter does not exist"
        )

    # RBAC check: use course_uuid (not chapter_uuid) to be consistent with create/get
    statement = select(Course).where(Course.id == chapter.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Course does not exist"
        )

    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.UPDATE)

    chapter_fields = [k for k, v in vars(chapter_object).items() if v is not None and k not in ("org_id", "course_id")]
    chapter_before = {k: getattr(chapter, k, None) for k in chapter_fields}
    # Update only the fields that were passed in
    for var, value in vars(chapter_object).items():
        if var in ("org_id", "course_id", "extra_metadata"):
            continue
        if value is not None:
            setattr(chapter, var, value)

    # extra_metadata is merged key by key so a client that sets one key (say
    # the chapter emoji) keeps the others. A key sent as null is removed.
    if chapter_object.extra_metadata is not None:
        merged = {**(chapter.extra_metadata or {}), **chapter_object.extra_metadata}
        # A new dict, so SQLAlchemy sees the JSONB column change.
        chapter.extra_metadata = {k: v for k, v in merged.items() if v is not None} or None

    chapter.update_date = str(datetime.now())

    await db_session.commit()
    await db_session.refresh(chapter)
    audit_event(
        request, action="chapter.updated", org_id=chapter.org_id, actor=current_user,
        target_type="chapter", target_id=chapter.chapter_uuid, target_name=chapter.name,
        before=chapter_before, after={k: getattr(chapter, k, None) for k in chapter_fields},
        details={"course_uuid": course.course_uuid, "course_name": course.name},
    )
    # Activities carry their chapter's name, so a rename re-indexes them too.
    await enqueue_course(chapter.course_id, db_session)

    if chapter:
        chapter = await get_chapter(
            request, chapter.id, current_user, db_session  # type: ignore
        )

    return chapter


async def delete_chapter(
    request: Request,
    chapter_id: int,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
    holding: set[int] | None = None,
):
    """Delete a chapter with its activities. With `holding`, the activities the
    caller knows it has, one it does not know refuses the whole deletion."""
    statement = select(Chapter).where(Chapter.id == chapter_id)
    chapter = (await db_session.execute(statement)).scalars().first()

    if not chapter:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Chapter does not exist"
        )

    # RBAC check: permissions are held at the course level, not the chapter level
    statement = select(Course).where(Course.id == chapter.course_id).with_for_update(key_share=True)
    course = (await db_session.execute(statement)).scalars().first()
    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Course not found"
        )
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.DELETE)

    # Held until the end, so nothing is moved or added into it meanwhile.
    await db_session.execute(select(Chapter.id).where(Chapter.id == chapter.id).with_for_update())

    # Remove all linked chapter activities
    statement = select(ChapterActivity).where(ChapterActivity.chapter_id == chapter.id)
    chapter_activities = (await db_session.execute(statement)).scalars().all()
    if holding is not None and any(ca.activity_id not in holding for ca in chapter_activities):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This chapter has activities you haven't seen yet. Nothing was deleted.",
        )

    # The activities go with their chapter, the same way delete_activity
    # removes one (content files, then the row). Only unlinking them left them
    # readable by uuid with the chapter's lock gone. An activity still linked
    # from another chapter is kept.
    activity_ids = {ca.activity_id for ca in chapter_activities}
    if activity_ids:
        still_linked = set((await db_session.execute(
            select(ChapterActivity.activity_id).where(
                ChapterActivity.activity_id.in_(activity_ids),  # type: ignore[attr-defined]
                ChapterActivity.chapter_id != chapter.id,
            )
        )).scalars().all())
        activities = (await db_session.execute(
            select(Activity).where(
                Activity.id.in_(activity_ids - still_linked),  # type: ignore[union-attr]
                Activity.course_id == course.id,
            )
        )).scalars().all()
        org = (await db_session.execute(
            select(Organization).where(Organization.id == course.org_id)
        )).scalars().first()
        from src.services.courses.transfer.storage_utils import delete_storage_directory
        for activity in activities:
            if org:
                delete_storage_directory(
                    f"content/orgs/{org.org_uuid}/courses/{course.course_uuid}"
                    f"/activities/{activity.activity_uuid}"
                )
            await db_session.delete(activity)

    for chapter_activity in chapter_activities:
        await db_session.delete(chapter_activity)

    # Delete the chapter
    deleted_chapter = (chapter.org_id, chapter.chapter_uuid, chapter.name)
    await db_session.delete(chapter)
    await db_session.commit()
    audit_event(
        request, action="chapter.deleted", org_id=deleted_chapter[0], actor=current_user,
        target_type="chapter", target_id=deleted_chapter[1], target_name=deleted_chapter[2],
        details={"course_uuid": course.course_uuid, "course_name": course.name},
    )
    await enqueue_course(course.id, db_session)
    notify_ee_course_content_changed(course.id)

    return {"detail": "chapter deleted"}



def _slim_extra_metadata(meta: dict | None) -> dict | None:
    """The slice of an activity's metadata the slim course tree keeps: a video's
    thumbnail, and its HLS status and storyboard, so navigation can preview
    neighbouring videos; and the emoji shown next to the activity's name."""
    if not isinstance(meta, dict):
        return None
    slim: dict = {}
    thumb = meta.get("thumbnail")
    if isinstance(thumb, dict) and isinstance(thumb.get("filename"), str) and thumb["filename"]:
        slim["thumbnail"] = {"filename": thumb["filename"]}
    hls = meta.get("hls")
    if isinstance(hls, dict) and hls.get("status") == "ready" and hls.get("thumbnails"):
        slim["hls"] = {"status": "ready", "thumbnails": hls["thumbnails"]}
    emoji = emoji_of(meta)
    if emoji:
        slim["emoji"] = emoji
    return slim or None

async def get_course_chapters(
    request: Request,
    course_id: int,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    with_unpublished_activities: bool,
    page: int = 1,
    limit: int = 10,
    slim: bool = False,
    course: "Course | None" = None,
) -> List[ChapterRead]:

    # Skip the duplicate Course lookup when the caller (e.g. get_course_meta)
    # already has the course in hand.
    if course is None:
        statement = select(Course).where(Course.id == course_id)
        course = (await db_session.execute(statement)).scalars().first()

    # A non-existent course_id (e.g. from the public
    # /chapters/course/{course_id}/page/... endpoint) must return a clean 404.
    # Without this guard the RBAC check below dereferences course.course_uuid
    # on None and the request 500s instead.
    if course is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Course does not exist"
        )

    statement = (
        select(Chapter)
        .join(CourseChapter, Chapter.id == CourseChapter.chapter_id) # type: ignore
        .where(CourseChapter.course_id == course_id)
        .where(Chapter.course_id == course_id)
        .order_by(CourseChapter.order) # type: ignore
        .group_by(Chapter.id, CourseChapter.order) # type: ignore
    )
    chapters = (await db_session.execute(statement)).scalars().all()

    chapters = [ChapterRead(**chapter.model_dump(), activities=[]) for chapter in chapters]

    # RBAC check. Cheap when the caller already ran it on this request
    # (the checker is memoized on request.state).
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.READ)  # type: ignore

    chapter_ids = [chapter.id for chapter in chapters]
    if chapter_ids:
        if slim:
            # SQL-level slim: project only the navigation columns. Activity.content
            # (TipTap JSON) and Activity.details can be very large; excluding them
            # from the SELECT is the biggest single win for course-tree payload.
            activity_statement = (
                select(
                    ChapterActivity.chapter_id,
                    Activity.id,
                    Activity.org_id,
                    Activity.course_id,
                    Activity.name,
                    Activity.activity_type,
                    Activity.activity_sub_type,
                    Activity.activity_uuid,
                    Activity.published,
                    Activity.creation_date,
                    Activity.update_date,
                    Activity.current_version,
                    Activity.last_modified_by_id,
                    Activity.lock_type,
                    Activity.extra_metadata,
                    ChapterActivity.order,
                )
                .join(Activity, Activity.id == ChapterActivity.activity_id)  # type: ignore
                .where(ChapterActivity.chapter_id.in_(chapter_ids))  # type: ignore
                .order_by(ChapterActivity.chapter_id, ChapterActivity.order)  # type: ignore
            )
            if not with_unpublished_activities:
                activity_statement = activity_statement.where(Activity.published == True)

            rows = (await db_session.execute(activity_statement)).all()

            chapter_activities_map: dict[int, list[ActivityRead]] = {}
            seen: set[tuple[int, int]] = set()
            for row in rows:
                (
                    chapter_id_val,
                    a_id,
                    a_org_id,
                    a_course_id,
                    a_name,
                    a_type,
                    a_sub_type,
                    a_uuid,
                    a_published,
                    a_creation,
                    a_update,
                    a_version,
                    a_last_modified_by,
                    a_lock_type,
                    a_extra_metadata,
                    _order,
                ) = row
                key = (chapter_id_val, a_id)
                if key in seen:
                    continue
                seen.add(key)
                chapter_activities_map.setdefault(chapter_id_val, []).append(
                    ActivityRead(
                        id=a_id,
                        org_id=a_org_id,
                        course_id=a_course_id,
                        name=a_name,
                        activity_type=a_type,
                        activity_sub_type=a_sub_type,
                        content={},
                        details=None,
                        published=a_published,
                        activity_uuid=a_uuid,
                        creation_date=a_creation,
                        update_date=a_update,
                        current_version=a_version,
                        last_modified_by_id=a_last_modified_by,
                        lock_type=a_lock_type,
                        extra_metadata=_slim_extra_metadata(a_extra_metadata),
                    )
                )
        else:
            activity_statement = (
                select(ChapterActivity, Activity)
                .join(Activity, Activity.id == ChapterActivity.activity_id)  # type: ignore
                .where(ChapterActivity.chapter_id.in_(chapter_ids))  # type: ignore
                .order_by(ChapterActivity.chapter_id, ChapterActivity.order)  # type: ignore
            )
            if not with_unpublished_activities:
                activity_statement = activity_statement.where(Activity.published == True)

            activity_results = (await db_session.execute(activity_statement)).all()

            chapter_activities_map = {}
            seen = set()
            for chapter_activity, activity in activity_results:
                key = (chapter_activity.chapter_id, activity.id)
                if key in seen:
                    continue
                seen.add(key)
                chapter_activities_map.setdefault(chapter_activity.chapter_id, []).append(
                    ActivityRead(**activity.model_dump())
                )

        for chapter in chapters:
            chapter.activities = chapter_activities_map.get(chapter.id, [])

    await _apply_locks_to_chapters(chapters, course, current_user, db_session, request)

    return chapters


async def _apply_locks_to_chapters(
    chapters: List[ChapterRead],
    course: "Course | None",
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
    request: Request | None = None,
) -> None:
    """Compute is_locked for each chapter + activity and strip content for locked items.

    Admins/maintainers bypass all locks (still see the lock_type so they can edit
    it in the dashboard). A locked chapter cascades: all its activities become
    locked regardless of their own lock_type. A usergroup attached at the COURSE
    level also grants access to all restricted chapters/activities inside that
    course (same table, keyed on ``course_uuid``), so admins don't have to
    re-assign the same group on every chapter.
    """
    if not chapters or course is None:
        return

    is_anon = isinstance(current_user, AnonymousUser)
    acting_user_id = resolve_acting_user_id(current_user)
    admin = False if is_anon else await is_org_admin(acting_user_id, course.org_id, db_session)

    # Admins see everything, no stripping.
    if admin:
        return

    # Paywall: the tree carries activity content, so sold lessons must not be
    # handed to someone who hasn't bought them. A course, a chapter or a single
    # lesson can be sold, and some lessons can be free previews; EE says which
    # lessons stay locked (and lets authors and admins through).
    locked_ids = await get_ee_paid_locked_activity_ids(request, course.id, current_user, db_session)
    if locked_ids is None:
        first_activity = next((a for c in chapters for a in c.activities), None)
        locked_all = first_activity is not None and not await check_ee_activity_paid_access(
            request, first_activity.id, current_user, db_session
        )
        locked_ids = {a.id for c in chapters for a in c.activities} if locked_all else set()
    for chapter in chapters:
        for activity in chapter.activities:
            if activity.id in locked_ids:
                activity.content = {"paid_access": False}
                activity.details = None

    # Collect the uuids we need to check access on, in a single batch query:
    # course_uuid (parent grant) + every restricted chapter_uuid + activity_uuid.
    check_uuids: list[str] = [course.course_uuid]
    for chapter in chapters:
        if (chapter.lock_type or "public") == "restricted":
            check_uuids.append(chapter.chapter_uuid)
        for activity in chapter.activities:
            if (activity.lock_type or "public") == "restricted":
                check_uuids.append(activity.activity_uuid)

    accessible: set[str] = set()
    if not is_anon:
        accessible = await batch_accessible_restricted_uuids(
            acting_user_id, check_uuids, db_session
        )

    # Course-level usergroup membership unlocks everything below it.
    course_grants_access = course.course_uuid in accessible

    for chapter in chapters:
        chapter_locked = False if course_grants_access else await is_locked_for_user(
            chapter.lock_type,
            chapter.chapter_uuid,
            course.org_id,
            current_user,
            db_session,
            accessible_restricted_uuids=accessible,
            is_admin=admin,
        )
        chapter.is_locked = chapter_locked
        if chapter_locked:
            chapter.description = ""
            chapter.thumbnail_image = ""

        for activity in chapter.activities:
            if chapter_locked:
                activity_locked = True
            elif course_grants_access:
                activity_locked = False
            else:
                activity_locked = await is_locked_for_user(
                    activity.lock_type,
                    activity.activity_uuid,
                    course.org_id,
                    current_user,
                    db_session,
                    accessible_restricted_uuids=accessible,
                    is_admin=admin,
                )
            activity.is_locked = activity_locked
            if activity_locked:
                activity.content = {}
                activity.details = None

    # Drip content: chapters not released yet for this reader are held back
    # the same way, on top of the locks above.
    await apply_drip_to_chapters(chapters, course, current_user, db_session, request)

    await _render_dynamic_chapter_content(chapters, course, current_user, db_session, request)


async def _render_dynamic_chapter_content(
    chapters: List[ChapterRead],
    course: "Course",
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
    request: Request | None,
) -> None:
    """The full tree carries activity content, so conditional blocks resolve
    here too (see dynamic_content), and editor comment marks are dropped. One
    context serves the whole course."""
    from src.services.courses.activities.access import can_edit_course
    from src.services.courses.activities.comment_marks import has_comment_marks
    from src.services.courses.activities.dynamic_content import has_dynamic_content
    from src.services.courses.activities.dynamic_context import (
        build_render_context,
        render_for_reader,
    )

    dynamic = [
        activity
        for chapter in chapters
        for activity in chapter.activities
        if not activity.is_locked
        and (has_dynamic_content(activity.content) or has_comment_marks(activity.content))
    ]
    if not dynamic:
        return
    if request is not None and await can_edit_course(
        request, course.course_uuid, current_user, db_session
    ):
        return
    context = await build_render_context(request, current_user, course, db_session)
    for activity in dynamic:
        activity.content = await render_for_reader(
            request, activity.content, course=course, current_user=current_user,
            db_session=db_session, activity_name=activity.name, activity_uuid=activity.activity_uuid,
            is_editor=False, context=context,
        )


# Important Note : this is legacy code that has been used because
# the frontend is still not adapted for the new data structure, this implementation is absolutely not the best one
# and should not be used for future features
async def DEPRECEATED_get_course_chapters(
    request: Request,
    course_uuid: str,
    current_user: PublicUser,
    db_session: AsyncSession,
):
    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Course does not exist"
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.READ)

    # Everything below comes from this course's own chapters, through the same
    # path (published activities, locks applied) as the supported meta endpoint.
    chapters_in_db = await get_course_chapters(
        request, course.id, db_session, current_user,  # type: ignore[arg-type]
        with_unpublished_activities=False, course=course,
    )

    chapters = {}
    activities_list = {}
    chapterOrder = []

    for chapter in chapters_in_db:
        chapterOrder.append(chapter.chapter_uuid)
        chapter_activityIds = []

        for activity in chapter.activities:
            chapter_activityIds.append(activity.activity_uuid)
            activities_list[activity.activity_uuid] = {
                "uuid": activity.activity_uuid,
                "id": activity.id,
                "name": activity.name,
                "type": activity.activity_type,
                "content": activity.content,
            }

        chapters[chapter.chapter_uuid] = {
            "uuid": chapter.chapter_uuid,
            "id": chapter.id,
            "name": chapter.name,
            "activityIds": chapter_activityIds,
        }

    final = {
        "chapters": chapters,
        "chapterOrder": chapterOrder,
        "activities": activities_list,
    }

    return final


async def reorder_chapters_and_activities(
    request: Request,
    course_uuid: str,
    chapters_order: ChapterUpdateOrder,
    current_user: PublicUser,
    db_session: AsyncSession,
):
    # One order at a time, chapters and activities together: two saves that
    # cross must not leave the chapters of one with the activities of the other.
    statement = select(Course).where(Course.course_uuid == course_uuid).with_for_update(key_share=True)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Course does not exist"
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.UPDATE)

    ###########
    # Chapters
    ###########

    # Get all existing course chapters
    statement = select(CourseChapter).where(
        CourseChapter.course_id == course.id,
        CourseChapter.org_id == course.org_id
    )
    existing_course_chapters = (await db_session.execute(statement)).scalars().all()

    # Create a map of existing chapters for faster lookup
    existing_chapter_map = {cc.chapter_id: cc for cc in existing_course_chapters}

    unlinked_chapter_ids = [
        co.chapter_id
        for co in chapters_order.chapter_order_by_ids
        if co.chapter_id not in existing_chapter_map
    ]
    chapter_owner_map = {}
    if unlinked_chapter_ids:
        rows = (await db_session.execute(
            select(Chapter).where(Chapter.id.in_(unlinked_chapter_ids))  # type: ignore
        )).scalars().all()
        chapter_owner_map = {c.id: c for c in rows}

    # The list is often older than the course: someone may have added or deleted
    # a chapter or an activity since it was read. So it only moves things. What
    # it leaves out stays in the course, after what it names, and what is gone
    # is skipped.
    gone_chapter_ids = {i for i in unlinked_chapter_ids if i not in chapter_owner_map}

    # Update or create course chapters based on new order
    for index, chapter_order in enumerate(chapters_order.chapter_order_by_ids):
        if chapter_order.chapter_id in gone_chapter_ids:
            continue
        if chapter_order.chapter_id in existing_chapter_map:
            # Update existing chapter order
            course_chapter = existing_chapter_map[chapter_order.chapter_id]
            course_chapter.order = index
            db_session.add(course_chapter)
        else:
            owner = chapter_owner_map[chapter_order.chapter_id]
            if owner.course_id != course.id or owner.org_id != course.org_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Chapter {chapter_order.chapter_id} is not part of this course",
                )
            # Create new course chapter
            course_chapter = CourseChapter(
                chapter_id=chapter_order.chapter_id,
                course_id=course.id, # type: ignore
                org_id=course.org_id,
                creation_date=str(datetime.now()),
                update_date=str(datetime.now()),
                order=index,
            )
            db_session.add(course_chapter)

    # Chapters the list does not name go after the ones it does
    listed_chapter_ids = {co.chapter_id for co in chapters_order.chapter_order_by_ids}
    left_out = sorted(
        (cc for cc in existing_course_chapters if cc.chapter_id not in listed_chapter_ids), key=lambda cc: cc.order
    )
    for index, cc in enumerate(left_out, start=len(chapters_order.chapter_order_by_ids)):
        cc.order = index
        db_session.add(cc)
    await db_session.flush()

    ###########
    # Activities
    ###########

    # Get all existing chapter activities
    statement = select(ChapterActivity).where(
        ChapterActivity.course_id == course.id,
        ChapterActivity.org_id == course.org_id
    )
    existing_chapter_activities = (await db_session.execute(statement)).scalars().all()

    # Create a map for faster lookup
    existing_activity_map = {
        (ca.chapter_id, ca.activity_id): ca
        for ca in existing_chapter_activities
    }

    requested_activity_ids = {
        ao.activity_id
        for co in chapters_order.chapter_order_by_ids
        for ao in co.activities_order_by_ids
    }
    activity_owner_map = {}
    if requested_activity_ids:
        rows = (await db_session.execute(
            select(Activity).where(Activity.id.in_(requested_activity_ids))  # type: ignore
        )).scalars().all()
        activity_owner_map = {a.id: a for a in rows}

    made_from = {
        (co.chapter_id, ao.activity_id) for co in chapters_order.base or [] for ao in co.activities_order_by_ids
    }

    # Track which activities we want to keep, the ones put in another chapter,
    # and the next free place in each chapter
    activities_to_keep = set()
    moved_ids = set()
    place: Counter = Counter()

    # Update or create chapter activities based on new order
    for chapter_order in chapters_order.chapter_order_by_ids:
        if chapter_order.chapter_id in gone_chapter_ids:
            continue
        for activity_order in chapter_order.activities_order_by_ids:
            activity_key = (chapter_order.chapter_id, activity_order.activity_id)
            index = place[chapter_order.chapter_id]

            if activity_key in existing_activity_map:
                activities_to_keep.add(activity_key)
                # Update existing activity order
                chapter_activity = existing_activity_map[activity_key]
                chapter_activity.order = index
                db_session.add(chapter_activity)
            else:
                if activity_key in made_from:
                    continue  # not moved by this order: someone else moved it, or took it out
                owner = activity_owner_map.get(activity_order.activity_id)
                if owner is None or (owner.course_id is None and owner.org_id == course.org_id):
                    continue  # deleted, or taken out of the course, since
                if owner.course_id != course.id or owner.org_id != course.org_id:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=(
                            f"Activity {activity_order.activity_id} or chapter "
                            f"{chapter_order.chapter_id} is not part of this course"
                        ),
                    )
                activities_to_keep.add(activity_key)
                moved_ids.add(activity_order.activity_id)
                # Create new chapter activity
                chapter_activity = ChapterActivity(
                    chapter_id=chapter_order.chapter_id,
                    activity_id=activity_order.activity_id,
                    org_id=course.org_id,
                    course_id=course.id, # type: ignore
                    creation_date=str(datetime.now()),
                    update_date=str(datetime.now()),
                    order=index,
                )
                db_session.add(chapter_activity)
            place[chapter_order.chapter_id] += 1

    # An activity put in another chapter leaves the one it was in. Anything else
    # the list does not name stays in its chapter, after the ones it does.
    for ca in sorted(existing_chapter_activities, key=lambda ca: ca.order):
        if (ca.chapter_id, ca.activity_id) in activities_to_keep:
            continue
        if ca.activity_id in moved_ids:
            await db_session.delete(ca)
            continue
        ca.order = place[ca.chapter_id]
        place[ca.chapter_id] += 1
        db_session.add(ca)
    await db_session.commit()
    audit_event(
        request, action="content.reordered", org_id=course.org_id, actor=current_user,
        target_type="course", target_id=course.course_uuid, target_name=course.name,
        details={"chapters": len(chapters_order.chapter_order_by_ids)},
    )
    await enqueue_course(course.id, db_session)

    return {"detail": "Chapters and activities reordered successfully"}
