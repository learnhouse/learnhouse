from typing import Annotated, List, Optional
import json
import os
from fastapi import APIRouter, Depends, HTTPException, UploadFile, Form, Request, Path, Query, BackgroundTasks
from fastapi.responses import FileResponse
from pydantic import BaseModel, field_validator

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.core.events.database import get_db_session
from src.db.courses.course_updates import (
    CourseUpdateCreate,
    CourseUpdateRead,
    CourseUpdateUpdate,
)
from src.db.users import PublicUser
from src.db.courses.courses import (
    Course,
    CourseCreate,
    CourseRead,
    CourseUpdate,
    FullCourseRead,
    ThumbnailType,
)
from src.security.auth import get_current_user
from src.security.features_utils.dependencies import require_courses_feature
from src.security.rbac import check_resource_access, AccessAction
from src.services.courses.courses import (
    create_course,
    get_course,
    get_course_by_id,
    get_course_meta,
    get_courses_orgslug,
    get_courses_count_orgslug,
    update_course,
    delete_course,
    update_course_thumbnail,
    search_courses,
    get_course_user_rights,
    clone_course,
)
from src.db.courses.drip import DripScheduleRead, DripScheduleUpdate
from src.services.courses.drip import get_drip_schedule, update_drip_schedule
from src.services.courses.updates import (
    create_update,
    delete_update,
    get_updates_by_course_uuid,
    update_update,
)
from src.services.courses.contributors import (
    apply_course_contributor,
    update_course_contributor,
    get_course_contributors,
    add_bulk_course_contributors,
    remove_bulk_course_contributors,
)
from src.db.resource_authors import ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.services.courses.lms_import.sources import SOURCE_MODULES as LMS_SOURCE_KEYS
from src.services.courses.transfer.lms_import_service import (
    LmsImportStatus,
    LmsImportSources,
    get_lms_import_status,
    list_sources,
    start_lms_import_request,
)
from src.services.courses.transfer import (
    export_course,
    export_courses_batch,
    analyze_import_package,
    import_courses,
    ImportOptions,
    ImportAnalysisResponse,
    ImportResult,
)
from src.services.courses.translations.learner import localize_course, localize_course_list


# Request models for batch operations
class BatchExportRequest(BaseModel):
    """
    Request model for batch course export.

    SECURITY: Limited to 20 courses per request to prevent resource exhaustion.
    """
    course_uuids: List[str]

    @field_validator('course_uuids')
    @classmethod
    def validate_course_uuids(cls, v):
        if len(v) > 20:
            raise ValueError('Maximum 20 courses can be exported at once')
        if len(v) == 0:
            raise ValueError('At least one course UUID is required')
        return v


class ImportRequest(BaseModel):
    """
    Request model for course import.

    SECURITY: Limited to 20 courses per import request.
    """
    temp_id: str
    course_uuids: List[str]
    name_prefix: str | None = None
    set_private: bool = True
    set_unpublished: bool = True

    @field_validator('course_uuids')
    @classmethod
    def validate_course_uuids(cls, v):
        if len(v) > 20:
            raise ValueError('Maximum 20 courses can be imported at once')
        if len(v) == 0:
            raise ValueError('At least one course UUID is required')
        return v


router = APIRouter(dependencies=[Depends(require_courses_feature)])


def _validated_export_path(zip_path: str) -> str:
    """Confirm an export archive path stays within the system temp directory
    before it is streamed back. The export service builds the file with
    ``tempfile.mkstemp`` (server-controlled), so this is defense-in-depth that
    also keeps the value reaching FileResponse a checked one."""
    import tempfile

    base_real = os.path.realpath(tempfile.gettempdir())
    full_real = os.path.realpath(zip_path)
    if full_real != base_real and os.path.commonpath([base_real, full_real]) != base_real:
        raise HTTPException(status_code=400, detail="Invalid export path")
    return full_real


# Static routes must come before dynamic /{course_uuid} routes
@router.post(
    "/export/batch",
    summary="Export multiple courses as ZIP",
    description=(
        "Export multiple courses (up to 20 per request) as a single ZIP archive. "
        "All specified courses must belong to the same organization and the caller "
        "must have read access to each course."
    ),
    responses={
        200: {"description": "ZIP archive containing the exported courses", "content": {"application/zip": {}}},
        403: {"description": "User lacks read permission on one of the courses"},
        404: {"description": "One or more of the requested courses was not found"},
        422: {"description": "Validation error (empty list or more than 20 courses requested)"},
    },
)
async def api_export_courses_batch(
    request: Request,
    batch_request: BatchExportRequest,
    background_tasks: BackgroundTasks,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
):
    """
    Export multiple courses as a single ZIP file.

    **Request Body:**
    ```json
    {
        "course_uuids": ["course_uuid_1", "course_uuid_2", ...]
    }
    ```

    **Required Permissions:**
    - Read access to all specified courses
    - All courses must belong to the same organization
    """
    from datetime import datetime

    zip_path = await export_courses_batch(
        request, batch_request.course_uuids, current_user, db_session
    )

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"learnhouse-export-batch-{timestamp}.zip"

    # Clean up the temp file after the response is sent
    background_tasks.add_task(os.unlink, zip_path)

    return FileResponse(
        path=_validated_export_path(zip_path),
        media_type="application/zip",
        filename=filename,
    )


@router.post(
    "/import/analyze",
    response_model=ImportAnalysisResponse,
    summary="Analyze a course import package",
    description=(
        "Upload and analyze a LearnHouse course export ZIP. Validates the package, "
        "extracts its contents, and returns a list of courses available for import "
        "along with a temp_id to use with the subsequent import endpoint."
    ),
    responses={
        200: {"description": "Package analyzed successfully", "model": ImportAnalysisResponse},
        400: {"description": "Invalid or malformed export package"},
        403: {"description": "User lacks permission to create courses in the organization"},
        404: {"description": "Organization not found"},
    },
)
async def api_analyze_import_package(
    request: Request,
    org_id: int,
    zip_file: UploadFile,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> ImportAnalysisResponse:
    """
    Analyze a LearnHouse course export package for import.

    Upload a ZIP file containing exported courses. The endpoint will:
    1. Validate the package format
    2. Extract and analyze the contents
    3. Return a list of courses available for import
    4. Store the package temporarily for subsequent import

    The returned `temp_id` should be used when calling the import endpoint.
    Temporary packages are automatically cleaned up after 30 minutes.

    **Required Permissions:**
    - Create permission for courses in the organization
    """
    return await analyze_import_package(
        request, zip_file, org_id, current_user, db_session
    )


@router.get(
    "/import/lms/sources",
    response_model=LmsImportSources,
    summary="List the LMS export formats that can be imported, and the upload size limit",
)
async def api_list_lms_import_sources() -> LmsImportSources:
    return list_sources()


@router.post(
    "/import/lms/analyze",
    response_model=LmsImportStatus,
    summary="Upload a course exported from another LMS",
    description=(
        "Upload a course export from Moodle (.mbz), Canvas (.imscc), Blackboard Learn (.zip), "
        "D2L Brightspace (.zip), Open edX (.tar.gz) or any IMS Common Cartridge. The export is "
        "converted into LearnHouse content in the background: poll "
        "`GET /courses/import/lms/analyze/{temp_id}` until `status` is `ready`, then import the "
        "listed courses with `POST /courses/import` and the same `temp_id`."
    ),
    responses={
        200: {"description": "Upload accepted, conversion started", "model": LmsImportStatus},
        400: {"description": "Unknown source, invalid quiz_mode or empty file"},
        403: {"description": "User lacks permission to create courses in the organization"},
        404: {"description": "Organization not found"},
        411: {"description": "The request has no Content-Length"},
        413: {"description": "Export larger than the configured limit"},
        429: {"description": "Too many conversions running, for this user or on this server"},
    },
    # The file is read by hand after authorization and a size check, so it is
    # not a parameter here; this keeps it in the API schema
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["package"],
                        "properties": {"package": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
async def api_start_lms_import(
    request: Request,
    org_id: int,
    source: str = Query("auto", description="auto, " + ", ".join(LMS_SOURCE_KEYS)),
    quiz_mode: str = Query(
        "assignment",
        description="assignment: quizzes become graded assignments; page: quizzes become pages with quiz blocks",
    ),
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> LmsImportStatus:
    return await start_lms_import_request(request, org_id, source, quiz_mode, current_user, db_session)


@router.get(
    "/import/lms/analyze/{temp_id}",
    response_model=LmsImportStatus,
    summary="Status of an LMS export conversion",
    responses={
        200: {"description": "Conversion status, with the courses and report once ready", "model": LmsImportStatus},
        404: {"description": "Unknown temp_id, or one uploaded by someone else"},
    },
)
async def api_get_lms_import_status(
    request: Request,
    org_id: int,
    temp_id: str,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> LmsImportStatus:
    return await get_lms_import_status(request, temp_id, org_id, current_user, db_session)


@router.post(
    "/import",
    response_model=ImportResult,
    summary="Import courses from an analyzed package",
    description=(
        "Import previously analyzed courses into an organization. Uses the temp_id "
        "returned by the analyze step along with the list of course UUIDs to import. "
        "Up to 20 courses can be imported per request."
    ),
    responses={
        200: {"description": "Courses imported successfully", "model": ImportResult},
        400: {"description": "Invalid temp_id or course_uuids not present in the package"},
        403: {"description": "User lacks permission to create courses in the organization"},
        404: {"description": "Organization or temporary package not found"},
        422: {"description": "Validation error (empty list or more than 20 courses)"},
    },
)
async def api_import_courses(
    request: Request,
    org_id: int,
    import_request: ImportRequest,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> ImportResult:
    """
    Import courses from an analyzed package.

    **Request Body:**
    ```json
    {
        "temp_id": "uuid-from-analyze-step",
        "course_uuids": ["course_uuid_1", "course_uuid_2"],
        "name_prefix": "Imported",
        "set_private": true,
        "set_unpublished": true
    }
    ```

    **Options:**
    - `course_uuids`: Which courses to import from the package
    - `name_prefix`: Optional prefix to add to imported course names
    - `set_private`: Make imported courses private (default: true)
    - `set_unpublished`: Make imported courses unpublished (default: true)

    **Required Permissions:**
    - Create permission for courses in the organization
    """
    options = ImportOptions(
        course_uuids=import_request.course_uuids,
        name_prefix=import_request.name_prefix,
        set_private=import_request.set_private,
        set_unpublished=import_request.set_unpublished,
    )

    return await import_courses(
        request, import_request.temp_id, org_id, options, current_user, db_session
    )


@router.post(
    "/",
    response_model=CourseRead,
    summary="Create course",
    description=(
        "Create a new course in the specified organization. Accepts multipart form "
        "data with course metadata and an optional thumbnail image or video."
    ),
    responses={
        200: {"description": "Course created successfully", "model": CourseRead},
        403: {"description": "User lacks permission to create courses in the organization"},
        404: {"description": "Organization not found"},
        422: {"description": "Invalid form data"},
    },
)
async def api_create_course(
    request: Request,
    org_id: int,
    name: str = Form(),
    description: str = Form(),
    public: bool = Form(),
    learnings: str = Form(None),
    tags: str = Form(None),
    about: str = Form(),
    thumbnail_type: ThumbnailType = Form(default=ThumbnailType.IMAGE),
    extra_metadata: Optional[str] = Form(default=None),
    current_user: PublicUser = Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
    thumbnail: UploadFile | None = None,
) -> CourseRead:
    """
    Create new Course
    """
    parsed_metadata: Optional[dict] = None
    if extra_metadata:
        try:
            parsed_metadata = json.loads(extra_metadata)
        except json.JSONDecodeError:
            raise HTTPException(status_code=422, detail="extra_metadata must be a JSON object")
        if not isinstance(parsed_metadata, dict):
            raise HTTPException(status_code=422, detail="extra_metadata must be a JSON object")

    course = CourseCreate(
        name=name,
        description=description,
        org_id=org_id,
        public=public,
        thumbnail_type=thumbnail_type,
        thumbnail_image="",
        thumbnail_video="",
        about=about,
        learnings=learnings,
        tags=tags,
        open_to_contributors=False,
        extra_metadata=parsed_metadata,
    )
    return await create_course(
        request, org_id, course, current_user, db_session, thumbnail, thumbnail_type
    )


@router.put(
    "/{course_uuid}/thumbnail",
    response_model=CourseRead,
    summary="Update course thumbnail",
    description="Replace the thumbnail image or video for an existing course.",
    responses={
        200: {"description": "Thumbnail updated successfully", "model": CourseRead},
        403: {"description": "User lacks permission to update the course"},
        404: {"description": "Course not found"},
        422: {"description": "Invalid thumbnail file"},
    },
)
async def api_create_course_thumbnail(
    request: Request,
    course_uuid: str,
    thumbnail_type: ThumbnailType = Form(default=ThumbnailType.IMAGE),
    thumbnail: UploadFile | None = None,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> CourseRead:
    """
    Update Course Thumbnail (Image or Video)
    """
    return await update_course_thumbnail(
        request, course_uuid, current_user, db_session, thumbnail, thumbnail_type
    )


@router.get(
    "/{course_uuid}",
    response_model=CourseRead,
    summary="Get course by UUID",
    description="Retrieve a single course by its UUID.",
    responses={
        200: {"description": "Course retrieved successfully", "model": CourseRead},
        403: {"description": "User lacks read access to this course"},
        404: {"description": "Course not found"},
    },
)
async def api_get_course(
    request: Request,
    course_uuid: str,
    lang: Optional[str] = Query(None, max_length=200, description="Preferred languages, most preferred first (e.g. fr,en). Serves published translations."),
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> CourseRead:
    """
    Get single Course by course_uuid
    """
    course = await get_course(
        request, course_uuid, current_user=current_user, db_session=db_session
    )
    return await localize_course(
        db_session, course, course_id=course.id, default_locale=course.default_locale, lang=lang, chapters=[]
    )


@router.get(
    "/id/{course_id}",
    response_model=CourseRead,
    summary="Get course by ID",
    description="Retrieve a single course by its numeric database ID.",
    responses={
        200: {"description": "Course retrieved successfully", "model": CourseRead},
        403: {"description": "User lacks read access to this course"},
        404: {"description": "Course not found"},
    },
)
async def api_get_course_by_id(
    request: Request,
    course_id: int,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> CourseRead:
    """
    Get single Course by id
    """
    return await get_course_by_id(
        request, course_id, current_user=current_user, db_session=db_session
    )


@router.get(
    "/{course_uuid}/meta",
    response_model=FullCourseRead,
    summary="Get course metadata",
    description=(
        "Retrieve full course metadata including chapters and activities. "
        "Use slim=true to exclude heavy activity content/details, useful for "
        "navigation menus."
    ),
    responses={
        200: {"description": "Course metadata retrieved successfully", "model": FullCourseRead},
        403: {"description": "User lacks read access to this course"},
        404: {"description": "Course not found"},
    },
)
async def api_get_course_meta(
    request: Request,
    course_uuid: str,
    with_unpublished_activities: bool = False,
    slim: bool = False,
    lang: Optional[str] = Query(None, max_length=200, description="Preferred languages, most preferred first (e.g. fr,en). Serves published translations."),
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> FullCourseRead:
    """
    Get single Course Metadata (chapters, activities) by course_uuid.
    Use slim=true to exclude heavy activity content/details (useful for navigation).
    """
    # SECURITY: with_unpublished_activities is client-controlled and is passed
    # straight through to the data layer without any privilege gating. Only
    # users who can edit the course (authors/admins) should be able to see
    # unpublished/draft activities; otherwise any reader of a public course
    # could leak drafts via ?with_unpublished_activities=true. Downgrade the
    # flag to False for callers without UPDATE access.
    if with_unpublished_activities:
        decision = await check_resource_access(
            request,
            db_session,
            current_user,
            course_uuid,
            AccessAction.UPDATE,
            raise_on_deny=False,
        )
        if not decision.allowed:
            with_unpublished_activities = False

    course = await get_course_meta(
        request, course_uuid, with_unpublished_activities, current_user=current_user, db_session=db_session, slim=slim
    )
    return await localize_course(
        db_session, course, course_id=course.id, default_locale=course.default_locale, lang=lang
    )


@router.get(
    "/{course_uuid}/drip",
    response_model=DripScheduleRead,
    summary="Get the drip content schedule",
    description=(
        "Return the course's drip content settings and the release rule of "
        "every chapter, in course order. Requires permission to edit the course."
    ),
    responses={
        200: {"description": "Drip schedule", "model": DripScheduleRead},
        403: {"description": "User lacks permission to update the course"},
        404: {"description": "Course not found"},
    },
)
async def api_get_course_drip_schedule(
    request: Request,
    course_uuid: str,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> DripScheduleRead:
    return await get_drip_schedule(request, course_uuid, current_user, db_session)


@router.put(
    "/{course_uuid}/drip",
    response_model=DripScheduleRead,
    summary="Update the drip content schedule",
    description=(
        "Turn drip content on or off for a course and set when each chapter is "
        "released: right away, a number of days after the learner enrolls (or "
        "after the cohort start date), or on a fixed date, optionally once the "
        "previous chapter is completed. Chapters left out keep their rule. "
        "Turning drip content on requires the Standard plan or higher."
    ),
    responses={
        200: {"description": "Drip schedule updated", "model": DripScheduleRead},
        400: {"description": "A chapter does not belong to this course"},
        403: {"description": "User lacks permission, or the plan does not include drip content"},
        404: {"description": "Course not found"},
    },
)
async def api_update_course_drip_schedule(
    request: Request,
    course_uuid: str,
    schedule: DripScheduleUpdate,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> DripScheduleRead:
    return await update_drip_schedule(request, course_uuid, schedule, current_user, db_session)


@router.get(
    "/org_slug/{org_slug}/page/{page}/limit/{limit}",
    response_model=List[CourseRead],
    summary="List courses for an organization",
    description=(
        "Paginated list of courses for an organization identified by slug. "
        "Set include_unpublished=true to include unpublished courses (requires "
        "update permission on the organization)."
    ),
    responses={
        200: {"description": "Paginated list of courses", "model": List[CourseRead]},
        403: {"description": "User lacks permission to list unpublished courses"},
        404: {"description": "Organization not found"},
    },
)
async def api_get_course_by_orgslug(
    request: Request,
    # page < 1 or a negative limit made a negative SQL OFFSET/LIMIT and a 500.
    page: Annotated[int, Path(ge=1, description="Page number (1-based)")],
    limit: Annotated[int, Path(ge=0, description="Items per page (capped at 100)")],
    org_slug: str,
    include_unpublished: bool = False,
    lang: Optional[str] = Query(None, max_length=200, description="Preferred languages, most preferred first (e.g. fr,en). Serves published translations."),
    language: Optional[str] = Query(None, max_length=20, description="Only courses available in this language (default or published translation)."),
    assigned_only: Annotated[bool, Query(
        description=(
            "For dashboards: only what the caller works on, meaning the courses they author and "
            "published ones shared with a user group they are in. Roles that can edit every "
            "course still get all of them. No effect for API tokens."
        ),
    )] = False,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> List[CourseRead]:
    """
    Get courses by page and limit
    """
    courses = await get_courses_orgslug(
        request, current_user, org_slug, db_session, page, limit, include_unpublished,
        language=language, assigned_only=assigned_only,
    )
    return await localize_course_list(db_session, courses, lang)


@router.get(
    "/org_slug/{org_slug}/count",
    summary="Count courses in an organization",
    description="Return the total number of courses for the organization identified by slug.",
    responses={
        200: {"description": "Total course count"},
        404: {"description": "Organization not found"},
    },
)
async def api_get_courses_count(
    request: Request,
    org_slug: str,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> int:
    """
    Get total count of courses for an organization
    """
    return await get_courses_count_orgslug(
        request, current_user, org_slug, db_session
    )


@router.get(
    "/org_slug/{org_slug}/search",
    response_model=List[CourseRead],
    summary="Search courses",
    description=(
        "Full-text search courses by title and description within an organization. "
        "Query length is capped at 200 characters and results are paginated with a "
        "maximum page size of 50 to prevent data dumping."
    ),
    responses={
        200: {"description": "Paginated list of matching courses", "model": List[CourseRead]},
        404: {"description": "Organization not found"},
        422: {"description": "Invalid query or pagination parameters"},
    },
)
async def api_search_courses(
    request: Request,
    org_slug: str,
    query: str = Query(..., min_length=1, max_length=200, description="Search query"),
    page: int = Query(default=1, ge=1, description="Page number"),
    limit: int = Query(default=10, ge=1, le=50, description="Items per page (max 50)"),
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> List[CourseRead]:
    """
    Search courses by title and description.

    SECURITY:
    - Maximum limit is 50 to prevent data dumping
    - Query length limited to 200 characters
    - Uses parameterized SQL queries (SQL injection protected)
    """
    return await search_courses(
        request, current_user, org_slug, query, db_session, page, limit
    )


@router.put(
    "/{course_uuid}",
    response_model=CourseRead,
    summary="Update course",
    description="Update course metadata (name, description, about, tags, visibility, etc.) by UUID.",
    responses={
        200: {"description": "Course updated successfully", "model": CourseRead},
        403: {"description": "User lacks permission to update the course"},
        404: {"description": "Course not found"},
        422: {"description": "Invalid update payload"},
    },
)
async def api_update_course(
    request: Request,
    course_object: CourseUpdate,
    course_uuid: str,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> CourseRead:
    """
    Update Course by course_uuid
    """
    return await update_course(
        request, course_object, course_uuid, current_user, db_session
    )


@router.delete(
    "/{course_uuid}",
    summary="Delete course",
    description="Permanently delete a course and all of its content by UUID.",
    responses={
        200: {"description": "Course deleted successfully"},
        403: {"description": "User lacks permission to delete the course"},
        404: {"description": "Course not found"},
    },
)
async def api_delete_course(
    request: Request,
    course_uuid: str,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
):
    """
    Delete Course by ID
    """

    return await delete_course(request, course_uuid, current_user, db_session)


@router.post(
    "/{course_uuid}/clone",
    response_model=CourseRead,
    summary="Clone course",
    description=(
        "Create a complete copy of a course including chapters, activities, blocks "
        "and all associated files. The cloned course gets a new UUID, is set to "
        "private by default, and has the current user as the creator."
    ),
    responses={
        200: {"description": "Cloned course", "model": CourseRead},
        403: {"description": "User lacks read access to the source course or cannot create courses"},
        404: {"description": "Source course not found"},
    },
)
async def api_clone_course(
    request: Request,
    course_uuid: str,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> CourseRead:
    """
    Clone a course with all its chapters, activities, blocks, and files.

    Creates a complete copy of the course including:
    - Course metadata (name, description, about, learnings, tags, SEO, etc.)
    - Thumbnail files
    - Chapters with their ordering
    - Activities with their files (videos, documents, PDFs)
    - Dynamic activity blocks with their files (images, videos, PDFs)

    The cloned course will:
    - Have a new course_uuid
    - Have "(Copy)" appended to the name
    - Be set to private (public=False) by default
    - Have the current user as the creator

    **Required Permissions:**
    - Read access to the source course
    - Create permission for courses in the organization
    """
    return await clone_course(request, course_uuid, current_user, db_session)


@router.get(
    "/{course_uuid}/export",
    summary="Export course as ZIP",
    description=(
        "Export a single course and all its content (chapters, activities, blocks, "
        "and files) as a ZIP archive following the LearnHouse export format."
    ),
    responses={
        200: {"description": "ZIP archive containing the exported course", "content": {"application/zip": {}}},
        403: {"description": "User lacks read access to the course"},
        404: {"description": "Course not found"},
    },
)
async def api_export_course(
    request: Request,
    course_uuid: str,
    background_tasks: BackgroundTasks,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
):
    """
    Export a single course as a ZIP file.

    The exported package contains:
    - Course metadata (name, description, about, learnings, tags, SEO, etc.)
    - Thumbnail files
    - Chapters with their ordering
    - Activities with their files (videos, documents, PDFs)
    - Dynamic activity blocks with their files (images, videos, PDFs)

    The ZIP file follows the LearnHouse export format and can be imported
    into any LearnHouse instance.

    **Required Permissions:**
    - Read access to the course
    """
    from datetime import datetime

    zip_path = await export_course(request, course_uuid, current_user, db_session)
    from src.core.ee_hooks import audit_event
    from src.services.audit.org_log import course_ref

    course_org_id, course_name = await course_ref(db_session, course_uuid)
    audit_event(
        request, action="data.exported", org_id=course_org_id, actor=current_user,
        target_type="course", target_id=course_uuid, target_name=course_name,
        details={"export": "course", "format": "zip"},
    )

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"learnhouse-export-{course_uuid}-{timestamp}.zip"

    # Clean up the temp file after the response is sent
    background_tasks.add_task(os.unlink, zip_path)

    return FileResponse(
        path=_validated_export_path(zip_path),
        media_type="application/zip",
        filename=filename,
    )


@router.post(
    "/{course_uuid}/apply-contributor",
    summary="Apply as course contributor",
    description="Submit an application for the current user to become a contributor on the given course.",
    responses={
        200: {"description": "Application submitted"},
        403: {"description": "Course is not open to contributors"},
        404: {"description": "Course not found"},
    },
)
async def api_apply_course_contributor(
    request: Request,
    course_uuid: str,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
):
    """
    Apply to be a contributor for a course
    """
    # SECURITY: Respect the course owner's "open_to_contributors" setting. The
    # underlying service never checks this flag, so without this guard any
    # authenticated user could submit contributor applications to courses whose
    # owners have explicitly closed them to outside contributors.
    course = (
        await db_session.execute(
            select(Course).where(Course.course_uuid == course_uuid)
        )
    ).scalars().first()
    if not course:
        raise HTTPException(status_code=404, detail="Course not found")
    if not course.open_to_contributors:
        raise HTTPException(
            status_code=403, detail="This course is not open to contributors"
        )

    return await apply_course_contributor(request, course_uuid, current_user, db_session)


@router.get(
    "/{course_uuid}/updates",
    response_model=List[CourseUpdateRead],
    summary="List course updates",
    description="Return all course update posts for a given course.",
    responses={
        200: {"description": "List of course update posts", "model": List[CourseUpdateRead]},
        403: {"description": "User lacks read access to the course"},
        404: {"description": "Course not found"},
    },
)
async def api_get_course_updates(
    request: Request,
    course_uuid: str,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> List[CourseUpdateRead]:
    """
    Get Course Updates by course_uuid
    """

    # SECURITY: Enforce read access on the parent course before returning its
    # updates. The underlying service only checks course existence, so without
    # this guard any user (including anonymous) could read updates of private /
    # unpublished courses.
    await check_resource_access(
        request, db_session, current_user, course_uuid, AccessAction.READ
    )

    return await get_updates_by_course_uuid(
        request, course_uuid, current_user, db_session
    )


@router.post(
    "/{course_uuid}/updates",
    response_model=CourseUpdateRead,
    summary="Create course update",
    description="Create a new course update post associated with the given course.",
    responses={
        200: {"description": "Course update created", "model": CourseUpdateRead},
        403: {"description": "User lacks permission to create updates for this course"},
        404: {"description": "Course not found"},
        422: {"description": "Invalid update payload"},
    },
)
async def api_create_course_update(
    request: Request,
    course_uuid: str,
    update_object: CourseUpdateCreate,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> CourseUpdateRead:
    """
    Create new Course Update
    """

    return await create_update(
        request, course_uuid, update_object, current_user, db_session
    )


@router.put(
    "/{course_uuid}/update/{courseupdate_uuid}",
    response_model=CourseUpdateRead,
    summary="Update course update",
    description="Edit an existing course update post identified by its UUID.",
    responses={
        200: {"description": "Course update modified", "model": CourseUpdateRead},
        403: {"description": "User lacks permission to modify updates on this course"},
        404: {"description": "Course or course update not found"},
        422: {"description": "Invalid update payload"},
    },
)
async def api_update_course_update(
    request: Request,
    course_uuid: str,
    courseupdate_uuid: str,
    update_object: CourseUpdateUpdate,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> CourseUpdateRead:
    """
    Update Course Update by courseupdate_uuid
    """

    return await update_update(
        request, courseupdate_uuid, update_object, current_user, db_session,
        course_uuid=course_uuid,
    )


@router.delete(
    "/{course_uuid}/update/{courseupdate_uuid}",
    summary="Delete course update",
    description="Delete a course update post by its UUID.",
    responses={
        200: {"description": "Course update deleted"},
        403: {"description": "User lacks permission to delete updates on this course"},
        404: {"description": "Course or course update not found"},
    },
)
async def api_delete_course_update(
    request: Request,
    course_uuid: str,
    courseupdate_uuid: str,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
):
    """
    Delete Course Update by courseupdate_uuid
    """

    return await delete_update(
        request, courseupdate_uuid, current_user, db_session, course_uuid=course_uuid
    )


@router.get(
    "/{course_uuid}/contributors",
    summary="List course contributors",
    description="Return all contributors attached to a given course along with their authorship role and status.",
    responses={
        200: {"description": "List of course contributors"},
        403: {"description": "User lacks permission to view contributors"},
        404: {"description": "Course not found"},
    },
)
async def api_get_course_contributors(
    request: Request,
    course_uuid: str,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
):
    """
    Get all contributors for a course
    """
    return await get_course_contributors(request, course_uuid, current_user, db_session)


@router.put(
    "/{course_uuid}/contributors/{contributor_user_id}",
    summary="Update course contributor",
    description=(
        "Update a course contributor's authorship role and status. Only course "
        "administrators or maintainers can perform this action."
    ),
    responses={
        200: {"description": "Contributor updated"},
        403: {"description": "User lacks permission to manage contributors"},
        404: {"description": "Course or contributor not found"},
        422: {"description": "Invalid authorship or status value"},
    },
)
async def api_update_course_contributor(
    request: Request,
    course_uuid: str,
    contributor_user_id: int,
    authorship: ResourceAuthorshipEnum,
    authorship_status: ResourceAuthorshipStatusEnum,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
):
    """
    Update a course contributor's role and status
    Only administrators can perform this action
    """
    return await update_course_contributor(
        request,
        course_uuid,
        contributor_user_id,
        authorship,
        authorship_status,
        current_user,
        db_session
    )


@router.post(
    "/{course_uuid}/bulk-add-contributors",
    summary="Bulk add course contributors",
    description=(
        "Add multiple contributors to a course by their usernames in a single call. "
        "Only course administrators can perform this action."
    ),
    responses={
        200: {"description": "Contributors added"},
        403: {"description": "User lacks permission to manage contributors"},
        404: {"description": "Course or one of the specified users not found"},
    },
)
async def api_add_bulk_course_contributors(
    request: Request,
    course_uuid: str,
    usernames: List[str],
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
):
    """
    Add multiple contributors to a course by their usernames
    Only administrators can perform this action
    """
    return await add_bulk_course_contributors(
        request,
        course_uuid,
        usernames,
        current_user,
        db_session
    )


@router.put(
    "/{course_uuid}/bulk-remove-contributors",
    summary="Bulk remove course contributors",
    description="Remove multiple contributors from a course by their usernames in a single call.",
    responses={
        200: {"description": "Contributors removed"},
        403: {"description": "User lacks permission to manage contributors"},
        404: {"description": "Course or one of the specified users not found"},
    },
)
async def api_remove_bulk_course_contributors(
    request: Request,
    course_uuid: str,
    usernames: List[str],
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
):
    """
    Remove multiple contributors from a course by their usernames
    """
    return await remove_bulk_course_contributors(
        request, course_uuid, usernames, current_user, db_session
    )


@router.get(
    "/{course_uuid}/rights",
    summary="Get course user rights",
    description=(
        "Return the current user's detailed rights on a course (permissions, "
        "ownership, roles). Intended for UI-level feature gating; anonymous "
        "users only see rights for public courses."
    ),
    responses={
        200: {"description": "Rights object describing permissions, ownership and roles"},
        404: {"description": "Course not found"},
    },
)
async def api_get_course_user_rights(
    request: Request,
    course_uuid: str,
    db_session: AsyncSession = Depends(get_db_session),
    current_user: PublicUser = Depends(get_current_user),
) -> dict:
    """
    Get detailed user rights for a specific course.
    
    This endpoint returns comprehensive rights information that can be used
    by the UI to enable/disable features based on user permissions.
    
    
    
    **Response Structure:**
    ```json
    {
        "course_uuid": "course_123",
        "user_id": 456,
        "is_anonymous": false,
        "permissions": {
            "read": true,
            "create": false,
            "update": true,
            "delete": false,
            "create_content": true,
            "update_content": true,
            "delete_content": true,
            "manage_contributors": true,
            "manage_access": true,
            "grade_assignments": true,
            "mark_activities_done": true,
            "create_certifications": true
        },
        "ownership": {
            "is_owner": true,
            "is_creator": true,
            "is_maintainer": false,
            "is_contributor": false,
            "authorship_status": "ACTIVE"
        },
        "roles": {
            "is_admin": false,
            "is_maintainer_role": false,
            "is_instructor": true,
            "is_user": true
        }
    }
    ```
    
    **Permissions Explained:**
    - `read`: Can read the course content
    - `create`: Can create new courses (instructor role or higher)
    - `update`: Can update course settings (title, description, etc.)
    - `delete`: Can delete the course
    - `create_content`: Can create activities, assignments, chapters, etc.
    - `update_content`: Can update course content
    - `delete_content`: Can delete course content
    - `manage_contributors`: Can add/remove contributors
    - `manage_access`: Can change course access settings (public, open_to_contributors)
    - `grade_assignments`: Can grade student assignments
    - `mark_activities_done`: Can mark activities as done for other users
    - `create_certifications`: Can create course certifications
    
    **Ownership Information:**
    - `is_owner`: Is course owner (CREATOR, MAINTAINER, or CONTRIBUTOR)
    - `is_creator`: Is course creator
    - `is_maintainer`: Is course maintainer
    - `is_contributor`: Is course contributor
    - `authorship_status`: Current authorship status (ACTIVE, PENDING, INACTIVE)
    
    **Role Information:**
    - `is_admin`: Has admin role (role 1)
    - `is_maintainer_role`: Has maintainer role (role 2)
    - `is_instructor`: Has instructor role (role 3)
    - `is_user`: Has basic user role (role 4)
    
    **Security Notes:**
    - Returns rights based on course ownership and user roles
    - Safe to expose to UI as it only returns permission information
    - Anonymous users can only read public courses
    - All permissions are calculated based on current user context
    """
    return await get_course_user_rights(request, course_uuid, current_user, db_session)
