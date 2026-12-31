from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlalchemy import desc
from src.db.courses.activities import Activity
from src.db.courses.activity_versions import ActivityVersion, ActivityVersionRead, ActivityStateRead
from src.db.courses.courses import Course
from src.db.users import User, PublicUser, AnonymousUser
from fastapi import HTTPException, Request
from datetime import datetime, timezone
from typing import List, Optional

from src.security.auth import resolve_acting_user_id
from src.security.rbac import check_resource_access, AccessAction
from src.services.content_index import index_activity
from src.security.features_utils.usage import check_feature_access
from src.services.webhooks.dispatch import dispatch_webhooks
from src.services.courses.activities.collab_notify import notify_collab_content_changed

# Maximum number of versions to keep per activity
# Change this constant to adjust how many saves are stored
MAX_ACTIVITY_VERSIONS = 20


async def create_activity_version(
    activity: Activity,
    user_id: Optional[int],
    db_session: AsyncSession,
) -> ActivityVersion:
    """
    Creates a new version snapshot of the activity content.
    Called before updating an activity to preserve the current state.
    """
    # Create new version
    version = ActivityVersion(
        activity_id=activity.id,
        org_id=activity.org_id,
        version_number=activity.current_version,
        content=activity.content,
        created_by_id=user_id,
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )

    db_session.add(version)
    await db_session.commit()
    await db_session.refresh(version)

    # Cleanup old versions
    await cleanup_old_versions(activity.id, db_session)

    await dispatch_webhooks(
        event_name="activity_version_created",
        org_id=activity.org_id,
        data={
            "activity_id": activity.id,
            "version_number": version.version_number,
            "created_by_id": user_id,
        },
    )

    return version


async def cleanup_old_versions(
    activity_id: int,
    db_session: AsyncSession,
) -> None:
    """
    Removes old versions keeping only the last MAX_ACTIVITY_VERSIONS.
    """
    # Get all versions for this activity ordered by version number descending
    statement = (
        select(ActivityVersion)
        .where(ActivityVersion.activity_id == activity_id)
        .order_by(desc(ActivityVersion.version_number))
    )
    versions = (await db_session.execute(statement)).scalars().all()

    # Delete versions beyond the limit
    if len(versions) > MAX_ACTIVITY_VERSIONS:
        versions_to_delete = versions[MAX_ACTIVITY_VERSIONS:]
        for version in versions_to_delete:
            await db_session.delete(version)
        await db_session.commit()


async def get_activity_versions(
    request: Request,
    activity_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
    limit: int = 20,
    offset: int = 0,
) -> List[ActivityVersionRead]:
    """
    Gets the version history for an activity.
    Returns versions in descending order (newest first).
    """
    # Get activity
    statement = select(Activity).where(Activity.activity_uuid == activity_uuid)
    activity = (await db_session.execute(statement)).scalars().first()

    if not activity:
        raise HTTPException(
            status_code=404,
            detail="Activity not found",
        )

    # Check versioning feature access (requires standard plan or OSS mode)
    await check_feature_access("versioning", activity.org_id, db_session)

    # RBAC check
    statement = select(Course).where(Course.id == activity.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # Version history includes drafts and content later removed, and is only
    # used by the editor: it needs edit rights, not read.
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.UPDATE)

    # Get versions with user info
    statement = (
        select(ActivityVersion, User)
        .outerjoin(User, ActivityVersion.created_by_id == User.id)
        .where(ActivityVersion.activity_id == activity.id)
        .order_by(desc(ActivityVersion.version_number))
        .offset(offset)
        .limit(limit)
    )
    results = (await db_session.execute(statement)).all()

    versions = []
    for version, user in results:
        version_read = ActivityVersionRead(
            id=version.id,
            activity_id=version.activity_id,
            org_id=version.org_id,
            version_number=version.version_number,
            content=version.content,
            created_by_id=version.created_by_id,
            created_at=version.created_at,
            created_by_username=user.username if user else None,
            created_by_avatar=user.avatar_image if user else None,
            label=version.label,
        )
        versions.append(version_read)

    return versions


async def get_activity_version(
    request: Request,
    activity_uuid: str,
    version_number: int,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> ActivityVersionRead:
    """
    Gets a specific version of an activity by version number.
    """
    # Get activity
    statement = select(Activity).where(Activity.activity_uuid == activity_uuid)
    activity = (await db_session.execute(statement)).scalars().first()

    if not activity:
        raise HTTPException(
            status_code=404,
            detail="Activity not found",
        )

    # Check versioning feature access (requires standard plan or OSS mode)
    await check_feature_access("versioning", activity.org_id, db_session)

    # RBAC check
    statement = select(Course).where(Course.id == activity.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.UPDATE)

    # Get specific version with user info
    statement = (
        select(ActivityVersion, User)
        .outerjoin(User, ActivityVersion.created_by_id == User.id)
        .where(
            ActivityVersion.activity_id == activity.id,
            ActivityVersion.version_number == version_number
        )
    )
    result = (await db_session.execute(statement)).first()

    if not result:
        raise HTTPException(
            status_code=404,
            detail="Version not found",
        )

    version, user = result
    return ActivityVersionRead(
        id=version.id,
        activity_id=version.activity_id,
        org_id=version.org_id,
        version_number=version.version_number,
        content=version.content,
        created_by_id=version.created_by_id,
        created_at=version.created_at,
        created_by_username=user.username if user else None,
        created_by_avatar=user.avatar_image if user else None,
        label=version.label,
    )


async def get_activity_state(
    request: Request,
    activity_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> ActivityStateRead:
    """
    Gets the current state of an activity for conflict detection.
    Returns lightweight info: update_date, current_version, last_modified_by.
    Used by frontend to check if remote state has changed.
    """
    # Get activity with last modified user info
    statement = (
        select(Activity, User)
        .outerjoin(User, Activity.last_modified_by_id == User.id)
        .where(Activity.activity_uuid == activity_uuid)
    )
    result = (await db_session.execute(statement)).first()

    if not result:
        raise HTTPException(
            status_code=404,
            detail="Activity not found",
        )

    activity, user = result

    # Check versioning feature access (requires standard plan or OSS mode)
    await check_feature_access("versioning", activity.org_id, db_session)

    # RBAC check
    statement = select(Course).where(Course.id == activity.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # Conflict detection for collaborators editing the activity
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.UPDATE)

    return ActivityStateRead(
        activity_uuid=activity.activity_uuid,
        update_date=activity.update_date,
        current_version=activity.current_version,
        last_modified_by_id=activity.last_modified_by_id,
        last_modified_by_username=user.username if user else None,
    )


async def restore_activity_version(
    request: Request,
    activity_uuid: str,
    version_number: int,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> Activity:
    """
    Restores an activity to a specific version.
    Creates a new version with the restored content.
    """
    # Get activity
    statement = select(Activity).where(Activity.activity_uuid == activity_uuid)
    activity = (await db_session.execute(statement)).scalars().first()

    if not activity:
        raise HTTPException(
            status_code=404,
            detail="Activity not found",
        )

    # Check versioning feature access (requires standard plan or OSS mode)
    await check_feature_access("versioning", activity.org_id, db_session)

    # RBAC check
    statement = select(Course).where(Course.id == activity.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.UPDATE)

    # Get the version to restore
    statement = (
        select(ActivityVersion)
        .where(
            ActivityVersion.activity_id == activity.id,
            ActivityVersion.version_number == version_number
        )
    )
    version = (await db_session.execute(statement)).scalars().first()

    if not version:
        raise HTTPException(
            status_code=404,
            detail="Version not found",
        )

    # Create a version of the current state before restoring. Unwrap API
    # tokens via resolve_acting_user_id, because raw current_user.id is 0 on a
    # token, and created_by_id is an FK to user.id (writing 0 fails).
    user_id = resolve_acting_user_id(current_user)
    await create_activity_version(activity, user_id, db_session)

    # Restore content and update metadata
    activity.content = version.content
    activity.current_version = activity.current_version + 1
    activity.update_date = str(datetime.now())
    activity.last_modified_by_id = user_id

    # Mark content as modified
    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(activity, "content")

    db_session.add(activity)
    await db_session.commit()
    await db_session.refresh(activity)
    index_activity(activity.id)
    notify_collab_content_changed(activity, current_user)

    await dispatch_webhooks(
        event_name="activity_version_restored",
        org_id=activity.org_id,
        data={
            "activity_uuid": activity.activity_uuid,
            "restored_version_number": version_number,
            "new_version_number": activity.current_version,
        },
    )

    return activity
