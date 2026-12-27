"""Video activity thumbnails.

A thumbnail is the image an author picks to stand for a video: the player's
poster, the card in lesson navigation, the image in search and link previews.
It works the same for every kind of video activity (uploaded, YouTube, Vimeo,
Loom).

The choice lives in ``extra_metadata["thumbnail"] = {"filename": ...}``. That
key is server-owned (see ``keep_server_owned_metadata``), so only these
endpoints can set it, and rewriting a video's details or content keeps it.
The file sits in the activity's ``thumbnails/`` folder, which is served
publicly like course thumbnails, so outlines and link previews can show it
to people who can't open the lesson yet.
"""

import asyncio
from datetime import datetime

from fastapi import HTTPException, Request, UploadFile
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.courses.activities import Activity, ActivityRead, ActivityTypeEnum
from src.db.courses.courses import Course
from src.db.organizations import Organization
from src.db.users import AnonymousUser, PublicUser
from src.security.rbac import AccessAction, check_resource_access
from src.services.ai.rag.formats import is_safe_file_name
from src.services.utils.upload_content import upload_file

# Posters are shown at player size; anything bigger is wasted bandwidth.
THUMBNAIL_MAX_BYTES = 10 * 1024 * 1024


def thumbnail_directory(course_uuid: str, activity_uuid: str) -> str:
    """The thumbnail folder, relative to the org's content folder."""
    return f"courses/{course_uuid}/activities/{activity_uuid}/thumbnails"


def thumbnail_filename(activity: Activity) -> str | None:
    """The activity's thumbnail file name, if it has one."""
    meta = activity.extra_metadata if isinstance(activity.extra_metadata, dict) else {}
    thumb = meta.get("thumbnail")
    # A bare file name only: it is joined to the thumbnails folder and the old
    # file is deleted, so a stored path must never lead anywhere else.
    if isinstance(thumb, dict) and is_safe_file_name(thumb.get("filename")):
        return thumb["filename"]
    return None


async def _load_video_for_edit(
    request: Request,
    activity_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> tuple[Activity, Course]:
    """The video activity and its course, after checking UPDATE rights."""
    activity = (
        await db_session.execute(select(Activity).where(Activity.activity_uuid == activity_uuid))
    ).scalars().first()
    if not activity:
        raise HTTPException(status_code=404, detail="Activity not found")
    course = (
        await db_session.execute(select(Course).where(Course.id == activity.course_id))
    ).scalars().first()
    if not course:
        raise HTTPException(status_code=404, detail="Course not found")
    await check_resource_access(
        request, db_session, current_user, course.course_uuid, AccessAction.UPDATE
    )
    if activity.activity_type != ActivityTypeEnum.TYPE_VIDEO:
        raise HTTPException(status_code=400, detail="Only video activities have a thumbnail")
    return activity, course


def _delete_file(org_uuid: str, course_uuid: str, activity_uuid: str, filename: str) -> None:
    from src.services.courses.transfer.storage_utils import delete_storage_file

    # Best effort: delete_storage_file logs and swallows storage errors.
    delete_storage_file(
        f"content/orgs/{org_uuid}/{thumbnail_directory(course_uuid, activity_uuid)}/{filename}"
    )


async def _save(
    activity: Activity,
    db_session: AsyncSession,
    thumbnail: dict | None,
) -> ActivityRead:
    meta = dict(activity.extra_metadata or {})
    if thumbnail is None:
        meta.pop("thumbnail", None)
    else:
        meta["thumbnail"] = thumbnail
    activity.extra_metadata = meta
    flag_modified(activity, "extra_metadata")
    activity.update_date = str(datetime.now())
    db_session.add(activity)
    await db_session.commit()
    await db_session.refresh(activity)
    return ActivityRead.model_validate(activity)


async def set_video_thumbnail(
    request: Request,
    activity_uuid: str,
    thumbnail_file: UploadFile,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> ActivityRead:
    """Upload an image and make it the video's thumbnail, replacing any old one."""
    activity, course = await _load_video_for_edit(request, activity_uuid, current_user, db_session)
    if not thumbnail_file or not thumbnail_file.filename:
        raise HTTPException(status_code=400, detail="No thumbnail file provided")

    org = (
        await db_session.execute(select(Organization).where(Organization.id == activity.org_id))
    ).scalars().first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    previous = thumbnail_filename(activity)
    filename = await upload_file(
        file=thumbnail_file,
        directory=thumbnail_directory(course.course_uuid, activity.activity_uuid),
        type_of_dir="orgs",
        uuid=org.org_uuid,
        allowed_types=["image"],
        filename_prefix="thumbnail",
        max_size=THUMBNAIL_MAX_BYTES,
    )
    result = await _save(
        activity,
        db_session,
        {"filename": filename, "updated_at": str(datetime.now())},
    )
    if previous and previous != filename:
        await asyncio.to_thread(
            _delete_file, org.org_uuid, course.course_uuid, activity.activity_uuid, previous
        )
    return result


async def remove_video_thumbnail(
    request: Request,
    activity_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> ActivityRead:
    """Drop the video's thumbnail; players fall back to their default image."""
    activity, course = await _load_video_for_edit(request, activity_uuid, current_user, db_session)
    previous = thumbnail_filename(activity)
    result = await _save(activity, db_session, None)
    if previous:
        org = (
            await db_session.execute(select(Organization).where(Organization.id == activity.org_id))
        ).scalars().first()
        if org:
            await asyncio.to_thread(
                _delete_file, org.org_uuid, course.course_uuid, activity.activity_uuid, previous
            )
    return result
