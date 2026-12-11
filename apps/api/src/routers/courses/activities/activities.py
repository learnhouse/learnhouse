from typing import List, Optional
import json
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, Form, Request, Query
from pydantic import BaseModel
from src.db.courses.activities import ActivityCreate, ActivityRead, ActivityUpdate
from src.db.courses.activity_versions import ActivityVersionRead, ActivityStateRead
from src.db.users import PublicUser
from src.core.events.database import get_db_session
from src.services.courses.activities.activities import (
    create_activity,
    get_activity,
    get_activities,
    get_activityby_id,
    update_activity,
    delete_activity,
    get_editor_bootstrap,
    get_dynamic_preview,
    get_dynamic_reach,
    get_dynamic_options,
    list_dynamic_learners,
    EditorBootstrapResponse,
)
from src.services.courses.activities.dynamic_context import (
    DynamicLearner,
    DynamicOptions,
    DynamicPreviewRequest,
    DynamicPreviewResponse,
    DynamicReachResponse,
)
from src.services.courses.activities.versioning import (
    get_activity_versions,
    get_activity_version,
    get_activity_state,
    restore_activity_version,
)
from src.security.auth import get_current_user
from src.services.courses.activities.pdf import (
    create_documentpdf_activity,
    update_documentpdf_activity,
)
from src.services.courses.activities.video import (
    CaptionsConfigIn,
    ChaptersIn,
    ExternalVideo,
    ExternalVideoType,
    configure_captions,
    request_chapters_generation,
    save_chapters,
    create_external_video_activity,
    create_video_activity,
    update_video_activity,
    update_external_video_activity,
)
from src.services.courses.activities.video_thumbnails import (
    remove_video_thumbnail,
    set_video_thumbnail,
)
from src.services.courses.lock_usergroups import (
    add_usergroup_to_activity,
    get_activity_usergroups,
    remove_usergroup_from_activity,
)

router = APIRouter()


class ExternalVideoUpdateBody(BaseModel):
    name: Optional[str] = None
    uri: Optional[str] = None
    # Set when the new link is from another service than the old one.
    type: Optional[ExternalVideoType] = None
    startTime: Optional[int] = None
    endTime: Optional[int] = None
    autoplay: Optional[bool] = None
    muted: Optional[bool] = None


def _parse_extra_metadata(raw: Optional[str]) -> Optional[dict]:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=422, detail="extra_metadata must be a JSON object"
        )
    if not isinstance(parsed, dict):
        raise HTTPException(
            status_code=422, detail="extra_metadata must be a JSON object"
        )
    return parsed


def _validate_details(raw: str) -> str:
    """Validate that a ``details`` form field is a JSON object before it is
    handed to the service layer (which calls ``json.loads`` unguarded). Without
    this, malformed JSON would surface as an unhandled 500 instead of a 422."""
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=422, detail="details must be a JSON object"
        )
    if not isinstance(parsed, dict):
        raise HTTPException(
            status_code=422, detail="details must be a JSON object"
        )
    return raw


@router.post(
    "/",
    response_model=ActivityRead,
    summary="Create activity",
    description="Create a new activity inside a chapter. The authenticated user must have permission to edit the parent course.",
    responses={
        200: {"description": "Activity created and returned.", "model": ActivityRead},
        401: {"description": "Authentication required"},
        403: {
            "description": "User lacks permission to create activities in this chapter"
        },
        404: {"description": "Parent chapter or course not found"},
    },
)
async def api_create_activity(
    request: Request,
    activity_object: ActivityCreate,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> ActivityRead:
    """
    Create new activity
    """
    return await create_activity(request, activity_object, current_user, db_session)


# Versioning endpoints - MUST be before /{activity_uuid} catch-all routes


@router.get(
    "/{activity_uuid}/versions",
    response_model=List[ActivityVersionRead],
    summary="List activity versions",
    description="Get the version history for an activity, ordered newest first. Supports pagination via limit and offset.",
    responses={
        200: {
            "description": "List of activity versions.",
            "model": List[ActivityVersionRead],
        },
        401: {"description": "Authentication required"},
        403: {"description": "User lacks permission to view this activity's versions"},
        404: {"description": "Activity not found"},
    },
)
async def api_get_activity_versions(
    request: Request,
    activity_uuid: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> List[ActivityVersionRead]:
    """
    Get version history for an activity.
    Returns versions in descending order (newest first).
    """
    return await get_activity_versions(
        request, activity_uuid, current_user, db_session, limit, offset
    )


@router.get(
    "/{activity_uuid}/versions/{version_number}",
    response_model=ActivityVersionRead,
    summary="Get activity version",
    description="Get a specific historical version of an activity by its version number.",
    responses={
        200: {
            "description": "Activity version returned.",
            "model": ActivityVersionRead,
        },
        401: {"description": "Authentication required"},
        403: {"description": "User lacks permission to view this activity version"},
        404: {"description": "Activity or version not found"},
    },
)
async def api_get_activity_version(
    request: Request,
    activity_uuid: str,
    version_number: int,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> ActivityVersionRead:
    """
    Get a specific version of an activity.
    """
    return await get_activity_version(
        request, activity_uuid, version_number, current_user, db_session
    )


@router.get(
    "/{activity_uuid}/state",
    response_model=ActivityStateRead,
    summary="Get activity state",
    description="Get the current state of an activity for conflict detection. Returns lightweight info (update_date, current_version, last_modified_by) used by the frontend to detect remote changes.",
    responses={
        200: {"description": "Current activity state.", "model": ActivityStateRead},
        401: {"description": "Authentication required"},
        403: {"description": "User lacks permission to view this activity"},
        404: {"description": "Activity not found"},
    },
)
async def api_get_activity_state(
    request: Request,
    activity_uuid: str,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> ActivityStateRead:
    """
    Get the current state of an activity for conflict detection.
    Returns lightweight info: update_date, current_version, last_modified_by.
    Used by frontend to check if remote state has changed.
    """
    return await get_activity_state(request, activity_uuid, current_user, db_session)


@router.post(
    "/{activity_uuid}/versions/{version_number}/restore",
    response_model=ActivityRead,
    summary="Restore activity version",
    description="Restore an activity to a previous version. Creates a new version with the restored content rather than rewriting history.",
    responses={
        200: {
            "description": "Activity restored; returns the updated activity.",
            "model": ActivityRead,
        },
        401: {"description": "Authentication required"},
        403: {"description": "User lacks permission to restore this activity"},
        404: {"description": "Activity or version not found"},
    },
)
async def api_restore_activity_version(
    request: Request,
    activity_uuid: str,
    version_number: int,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> ActivityRead:
    """
    Restore an activity to a specific version.
    Creates a new version with the restored content.
    """
    return await restore_activity_version(
        request, activity_uuid, version_number, current_user, db_session
    )


# Activity CRUD endpoints


@router.get(
    "/{activity_uuid}/editor-bootstrap",
    response_model=EditorBootstrapResponse,
    summary="Editor bootstrap payload",
    description="Single-roundtrip payload for the activity editor: activity + minimal course + org with resolved features.",
)
async def api_get_editor_bootstrap(
    request: Request,
    activity_uuid: str,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> EditorBootstrapResponse:
    return await get_editor_bootstrap(
        request, activity_uuid, current_user=current_user, db_session=db_session
    )


@router.post(
    "/{activity_uuid}/dynamic-preview",
    response_model=DynamicPreviewResponse,
    summary="Preview dynamic content as a persona",
    description=(
        "Render the activity (or an unsaved document) with conditional blocks and "
        "variables resolved for a simulated reader. Requires edit rights on the course."
    ),
    responses={
        200: {"description": "Rendered document.", "model": DynamicPreviewResponse},
        403: {"description": "User cannot edit this course"},
        404: {"description": "Activity not found"},
        413: {"description": "Content too large"},
    },
)
async def api_get_dynamic_preview(
    request: Request,
    activity_uuid: str,
    preview: DynamicPreviewRequest,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> DynamicPreviewResponse:
    return await get_dynamic_preview(
        request, activity_uuid, preview, current_user=current_user, db_session=db_session
    )


class DynamicReachRequest(BaseModel):
    content: Optional[dict] = None


@router.post(
    "/{activity_uuid}/dynamic-reach",
    response_model=DynamicReachResponse,
    summary="Count learners who see each conditional block",
    description=(
        "For the activity (or an unsaved document), how many of the course's enrolled "
        "learners each conditional block reaches, in document order. Requires edit rights."
    ),
)
async def api_get_dynamic_reach(
    request: Request,
    activity_uuid: str,
    body: DynamicReachRequest,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> DynamicReachResponse:
    return await get_dynamic_reach(
        request, activity_uuid, body.content, current_user=current_user, db_session=db_session
    )


@router.get(
    "/{activity_uuid}/dynamic-options",
    response_model=DynamicOptions,
    summary="Options for dynamic content rules",
    description="The course's assignments, for rules about submissions. Requires edit rights.",
)
async def api_get_dynamic_options(
    request: Request,
    activity_uuid: str,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> DynamicOptions:
    return await get_dynamic_options(request, activity_uuid, current_user=current_user, db_session=db_session)


@router.get(
    "/{activity_uuid}/dynamic-learners",
    response_model=List[DynamicLearner],
    summary="Search enrolled learners to preview as",
    description="Up to 20 learners enrolled in the activity's course. Requires edit rights.",
)
async def api_list_dynamic_learners(
    request: Request,
    activity_uuid: str,
    q: str = Query(default="", max_length=64),
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> List[DynamicLearner]:
    return await list_dynamic_learners(
        request, activity_uuid, q, current_user=current_user, db_session=db_session
    )


@router.get(
    "/{activity_uuid}",
    response_model=ActivityRead,
    summary="Get activity by UUID",
    description="Get a single activity by its UUID.",
    responses={
        200: {"description": "Activity returned.", "model": ActivityRead},
        401: {"description": "Authentication required"},
        403: {"description": "User lacks permission to view this activity"},
        404: {"description": "Activity not found"},
    },
)
async def api_get_activity(
    request: Request,
    activity_uuid: str,
    lang: Optional[str] = Query(None, max_length=200, description="Preferred languages, most preferred first (e.g. fr,en). Serves the published translation."),
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> ActivityRead:
    """
    Get single activity by activity_id
    """
    return await get_activity(
        request, activity_uuid, current_user=current_user, db_session=db_session, lang=lang
    )


@router.get(
    "/id/{activity_id}",
    response_model=ActivityRead,
    summary="Get activity by ID",
    description="Get a single activity by its numeric database ID.",
    responses={
        200: {"description": "Activity returned.", "model": ActivityRead},
        401: {"description": "Authentication required"},
        403: {"description": "User lacks permission to view this activity"},
        404: {"description": "Activity not found"},
    },
)
async def api_get_activityby_id(
    request: Request,
    activity_id: int,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> ActivityRead:
    """
    Get single activity by activity_id
    """
    return await get_activityby_id(
        request, activity_id, current_user=current_user, db_session=db_session
    )


@router.get(
    "/chapter/{chapter_id}",
    response_model=List[ActivityRead],
    summary="List chapter activities",
    description="Get all activities that belong to the given chapter, in their configured order.",
    responses={
        200: {
            "description": "List of activities for the chapter.",
            "model": List[ActivityRead],
        },
        401: {"description": "Authentication required"},
        403: {"description": "User lacks permission to view this chapter"},
        404: {"description": "Chapter not found"},
    },
)
async def api_get_chapter_activities(
    request: Request,
    chapter_id: int,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> List[ActivityRead]:
    """
    Get Activities for a chapter
    """
    return await get_activities(request, chapter_id, current_user, db_session)


@router.put(
    "/{activity_uuid}",
    response_model=ActivityRead,
    summary="Update activity",
    description="Update an activity's fields by its UUID. Creates a new version when content changes.",
    responses={
        200: {"description": "Activity updated and returned.", "model": ActivityRead},
        401: {"description": "Authentication required"},
        403: {"description": "User lacks permission to update this activity"},
        404: {"description": "Activity not found"},
    },
)
async def api_update_activity(
    request: Request,
    activity_object: ActivityUpdate,
    activity_uuid: str,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> ActivityRead:
    """
    Update activity by activity_id
    """
    return await update_activity(
        request, activity_object, activity_uuid, current_user, db_session
    )


@router.delete(
    "/{activity_uuid}",
    summary="Delete activity",
    description="Delete an activity by its UUID. The authenticated user must have permission to edit the parent course.",
    responses={
        200: {"description": "Activity deleted."},
        401: {"description": "Authentication required"},
        403: {"description": "User lacks permission to delete this activity"},
        404: {"description": "Activity not found"},
    },
)
async def api_delete_activity(
    request: Request,
    activity_uuid: str,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
):
    """
    Delete activity by activity_id
    """
    return await delete_activity(request, activity_uuid, current_user, db_session)


# Video activity


@router.post(
    "/video",
    response_model=ActivityRead,
    summary="Create video activity",
    description="Create a new video activity by uploading a video file. The video is stored and attached to the given chapter.",
    responses={
        200: {
            "description": "Video activity created and returned.",
            "model": ActivityRead,
        },
        401: {"description": "Authentication required"},
        403: {
            "description": "User lacks permission to create activities in this chapter"
        },
        404: {"description": "Chapter not found"},
    },
)
async def api_create_video_activity(
    request: Request,
    name: str = Form(),
    chapter_id: int = Form(),
    details: str = Form(default="{}"),
    extra_metadata: Optional[str] = Form(default=None),
    current_user: PublicUser = Depends(get_current_user),
    video_file: UploadFile | None = None,
    db_session=Depends(get_db_session),
) -> ActivityRead:
    """
    Create new activity
    """
    return await create_video_activity(
        request,
        name,
        chapter_id,
        current_user,
        db_session,
        video_file,
        _validate_details(details),
        extra_metadata=_parse_extra_metadata(extra_metadata),
    )


@router.post(
    "/external_video",
    response_model=ActivityRead,
    summary="Create external video activity",
    description="Create a new activity that embeds an externally hosted video (e.g. YouTube, Vimeo) instead of uploading a file.",
    responses={
        200: {
            "description": "External video activity created and returned.",
            "model": ActivityRead,
        },
        401: {"description": "Authentication required"},
        403: {
            "description": "User lacks permission to create activities in this chapter"
        },
        404: {"description": "Chapter not found"},
    },
)
async def api_create_external_video_activity(
    request: Request,
    external_video: ExternalVideo,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> ActivityRead:
    """
    Create new activity
    """
    return await create_external_video_activity(
        request, current_user, external_video, db_session
    )


@router.post(
    "/documentpdf",
    response_model=ActivityRead,
    summary="Create PDF document activity",
    description="Create a new activity by uploading a PDF document. The file is stored and attached to the given chapter.",
    responses={
        200: {
            "description": "PDF activity created and returned.",
            "model": ActivityRead,
        },
        401: {"description": "Authentication required"},
        403: {
            "description": "User lacks permission to create activities in this chapter"
        },
        404: {"description": "Chapter not found"},
    },
)
async def api_create_documentpdf_activity(
    request: Request,
    name: str = Form(),
    chapter_id: int = Form(),
    extra_metadata: Optional[str] = Form(default=None),
    current_user: PublicUser = Depends(get_current_user),
    pdf_file: UploadFile | None = None,
    db_session=Depends(get_db_session),
) -> ActivityRead:
    """
    Create new activity
    """
    return await create_documentpdf_activity(
        request,
        name,
        chapter_id,
        current_user,
        db_session,
        pdf_file,
        extra_metadata=_parse_extra_metadata(extra_metadata),
    )


@router.put(
    "/video/{activity_uuid}",
    response_model=ActivityRead,
    summary="Update hosted video activity",
)
async def api_update_video_activity(
    request: Request,
    activity_uuid: str,
    name: Optional[str] = Form(default=None),
    start_time: Optional[int] = Form(default=None),
    end_time: Optional[int] = Form(default=None),
    autoplay: Optional[str] = Form(default=None),
    muted: Optional[str] = Form(default=None),
    current_user: PublicUser = Depends(get_current_user),
    video_file: UploadFile | None = None,
    db_session=Depends(get_db_session),
) -> ActivityRead:
    details_dict: dict = {}
    if start_time is not None:
        details_dict["startTime"] = start_time
    if end_time is not None:
        details_dict["endTime"] = end_time
    if autoplay is not None:
        details_dict["autoplay"] = autoplay.strip().lower() in ("true", "1", "yes", "on")
    if muted is not None:
        details_dict["muted"] = muted.strip().lower() in ("true", "1", "yes", "on")
    details_str = json.dumps(details_dict) if details_dict else None
    return await update_video_activity(
        request, activity_uuid, current_user, db_session, name, video_file, details_str
    )


@router.put(
    "/video/{activity_uuid}/thumbnail",
    response_model=ActivityRead,
    summary="Set a video activity's thumbnail",
    description=(
        "Upload an image (multipart field `thumbnail`) to stand for the video: the "
        "player's poster, its card in lesson navigation and its image in search and "
        "link previews. Works for uploaded and external videos and replaces any "
        "previous thumbnail. The file name is returned in "
        "`extra_metadata.thumbnail.filename`."
    ),
)
async def api_set_video_thumbnail(
    request: Request,
    activity_uuid: str,
    thumbnail: UploadFile,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> ActivityRead:
    return await set_video_thumbnail(request, activity_uuid, thumbnail, current_user, db_session)


@router.delete(
    "/video/{activity_uuid}/thumbnail",
    response_model=ActivityRead,
    summary="Remove a video activity's thumbnail",
    description="Drop the video's thumbnail; players go back to their default image.",
)
async def api_remove_video_thumbnail(
    request: Request,
    activity_uuid: str,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> ActivityRead:
    return await remove_video_thumbnail(request, activity_uuid, current_user, db_session)


@router.post(
    "/video/{activity_uuid}/captions",
    summary="Configure AI closed captions for a hosted video activity",
    description=(
        "Enable/disable AI-generated captions and choose the target languages "
        "(any of the platform's languages, or custom BCP-47 codes). When enabled, "
        "queues generation on the AI captions pipeline (metered against the org's "
        "AI credits). Returns the stored captions metadata."
    ),
)
async def api_configure_video_captions(
    request: Request,
    activity_uuid: str,
    config: CaptionsConfigIn,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> dict:
    return await configure_captions(request, activity_uuid, current_user, db_session, config)


@router.post(
    "/video/{activity_uuid}/chapters",
    summary="Generate AI chapters for a hosted video activity",
    description=(
        "Generate chapters from the video's ready captions with the fast AI model "
        "tier (one AI credit). Runs in the background; poll the activity's "
        "`extra_metadata.chapters.status`. Returns the stored chapters metadata."
    ),
)
async def api_generate_video_chapters(
    request: Request,
    activity_uuid: str,
    background_tasks: BackgroundTasks,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> dict:
    from src.services.utils.chapter_jobs import generate_activity_chapters

    chapters = await request_chapters_generation(request, activity_uuid, current_user, db_session)
    background_tasks.add_task(generate_activity_chapters, activity_uuid, force=True)
    return chapters


@router.put(
    "/video/{activity_uuid}/chapters",
    summary="Save edited chapters for a hosted video activity",
    description="Replace the video's chapters with an edited list. An empty list clears them.",
)
async def api_save_video_chapters(
    request: Request,
    activity_uuid: str,
    payload: ChaptersIn,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> dict:
    return await save_chapters(request, activity_uuid, current_user, db_session, payload)


@router.put(
    "/external_video/{activity_uuid}",
    response_model=ActivityRead,
    summary="Update external video activity",
)
async def api_update_external_video_activity(
    request: Request,
    activity_uuid: str,
    body: ExternalVideoUpdateBody,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
) -> ActivityRead:  # noqa: F811
    details_dict = {}
    if body.startTime is not None:
        details_dict["startTime"] = body.startTime
    if body.endTime is not None:
        details_dict["endTime"] = body.endTime
    if body.autoplay is not None:
        details_dict["autoplay"] = body.autoplay
    if body.muted is not None:
        details_dict["muted"] = body.muted
    details_str = json.dumps(details_dict) if details_dict else None
    return await update_external_video_activity(
        request,
        activity_uuid,
        current_user,
        db_session,
        body.uri,
        body.name,
        details_str,
        body.type,
    )


@router.put(
    "/documentpdf/{activity_uuid}",
    response_model=ActivityRead,
    summary="Update PDF document activity",
)
async def api_update_documentpdf_activity(
    request: Request,
    activity_uuid: str,
    name: Optional[str] = Form(default=None),
    current_user: PublicUser = Depends(get_current_user),
    pdf_file: UploadFile | None = None,
    db_session=Depends(get_db_session),
) -> ActivityRead:
    return await update_documentpdf_activity(
        request, activity_uuid, current_user, db_session, name, pdf_file
    )


@router.get(
    "/{activity_uuid}/usergroups",
    summary="List user groups assigned to a locked activity",
    description="Return the user groups that can access this activity when lock_type is 'restricted'.",
)
async def api_list_activity_usergroups(
    request: Request,
    activity_uuid: str,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
):
    return await get_activity_usergroups(
        request, activity_uuid, current_user, db_session
    )


@router.post(
    "/{activity_uuid}/usergroups/{usergroup_uuid}",
    summary="Grant a user group access to a locked activity",
    description="Associate a user group with this activity so its members can access it when lock_type is 'restricted'.",
)
async def api_add_activity_usergroup(
    request: Request,
    activity_uuid: str,
    usergroup_uuid: str,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
):
    return await add_usergroup_to_activity(
        request, activity_uuid, usergroup_uuid, current_user, db_session
    )


@router.delete(
    "/{activity_uuid}/usergroups/{usergroup_uuid}",
    summary="Revoke a user group's access to a locked activity",
    description="Remove the association between a user group and this activity.",
)
async def api_remove_activity_usergroup(
    request: Request,
    activity_uuid: str,
    usergroup_uuid: str,
    current_user: PublicUser = Depends(get_current_user),
    db_session=Depends(get_db_session),
):
    return await remove_usergroup_from_activity(
        request, activity_uuid, usergroup_uuid, current_user, db_session
    )
