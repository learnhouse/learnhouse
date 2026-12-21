from typing import List, Optional
from uuid import uuid4
import json
import logging
from sqlmodel import select, or_, and_, func
from sqlalchemy import true as sa_true
from sqlmodel.ext.asyncio.session import AsyncSession
from src.core.ee_hooks import audit_event
from src.core.ee_hooks import notify_ee_course_content_changed
from src.db.usergroup_resources import UserGroupResource
from src.services.usergroups.windows import ugr_granting, ugu_current
from src.db.usergroup_user import UserGroupUser
from src.db.organizations import Organization
from src.db.organization_config import OrganizationConfig
from src.db.roles import Role
from src.db.user_organizations import UserOrganization
from src.security.features_utils.usage import (
    check_limits_with_usage,
    decrease_feature_usage,
    increase_feature_usage,
)
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.db.users import PublicUser, AnonymousUser, User, UserReadAuthor, APITokenUser
from src.db.courses.courses import (
    Course,
    CourseCompletionConfig,
    CourseCreate,
    CourseRead,
    CourseUpdate,
    FullCourseRead,
    AuthorWithRole,
    ThumbnailType,
)
from src.security.api_token_utils import require_token_right
from src.security.auth import resolve_acting_user_id
from src.services.orgs.auth_policy import viewer_for_org
from src.security.org_auth import require_org_create_permission
from src.security.rbac.rbac import (
    authorization_verify_if_user_is_anon,
    authorization_verify_based_on_org_admin_status,
    authorization_verify_based_on_roles,
)
from src.security.rbac import (
    AccessAction,
    AccessContext,
    check_resource_access,
)
from src.security.rbac.constants import ADMIN_OR_MAINTAINER_ROLE_IDS
from src.security.backoffice import is_user_backoffice_staff
from src.services.ai.rag.queue import enqueue_course, index_course
from src.services.courses.thumbnails import upload_thumbnail
from src.services.search.normalization import LIKE_ESCAPE_CHAR, build_like_patterns
from src.services.webhooks.dispatch import dispatch_webhooks
from src.services.analytics import events as analytics_events
from src.services.analytics.analytics import track
from fastapi import HTTPException, Request, UploadFile, status
from pydantic import ValidationError
from datetime import datetime

logger = logging.getLogger(__name__)


def _validate_course_extra_metadata(meta: dict) -> dict:
    """Validate the keys of a course's extra_metadata that the app renders.

    ``course_end`` drives the learner's completion screen (links included), so
    it goes through the same allowlist as the org-level config: unsafe links
    are a 400, strings are stripped and unknown keys dropped. ``None`` is left
    alone (it clears the key on update). Other keys stay free-form headless
    metadata.
    """
    course_end = meta.get("course_end")
    if course_end is None:
        return meta
    try:
        config = CourseCompletionConfig.model_validate(course_end)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid course_end: {exc.errors()[0]['msg']}",
        )
    return {**meta, "course_end": config.model_dump()}


def _validate_course_seo(seo: dict) -> dict:
    """Validate ``course.seo`` against the shared SEO schema (400 on bad input)."""
    from src.db.seo import clean_seo

    try:
        return clean_seo(seo)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid seo: {exc.errors()[0]['msg']}",
        )


def _is_bare_filename(value: str) -> bool:
    """Thumbnail names are joined onto the course's thumbnails dir, so they
    must be a bare file name: no separators, traversal, NUL or absolute path."""
    if not value or "\x00" in value:
        return False
    if "/" in value or "\\" in value:
        return False
    return value not in (".", "..") and not value.startswith(".")



def _audit_value(value):
    """A course attribute as an audit log diff value (JSON-friendly)."""
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, (str, int, float, bool, dict, list)) or value is None:
        return value
    return str(value)

async def get_course(
    request: Request,
    course_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
):
    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # DASHBOARD context lets authors/admins/usergroup members access unpublished
    # courses; regular users still fall back to public view rules.
    await check_resource_access(
        request,
        db_session,
        current_user,
        course.course_uuid,
        AccessAction.READ,
        context=AccessContext.DASHBOARD,
    )

    # Get course authors with their roles
    authors_statement = (
        select(ResourceAuthor, User)
        .join(User, ResourceAuthor.user_id == User.id) # type: ignore
        .where(ResourceAuthor.resource_uuid == course.course_uuid)
        .order_by(
            ResourceAuthor.id.asc() # type: ignore
        )
    )
    author_results = (await db_session.execute(authors_statement)).all()

    # Convert to AuthorWithRole objects
    authors = [
        AuthorWithRole(
            user=UserReadAuthor.model_validate(user),
            authorship=resource_author.authorship,
            authorship_status=resource_author.authorship_status,
            creation_date=resource_author.creation_date,
            update_date=resource_author.update_date
        )
        for resource_author, user in author_results
    ]

    course = CourseRead(**course.model_dump(), authors=authors)

    return course


async def get_course_by_id(
    request: Request,
    course_id: int,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
):
    statement = select(Course).where(Course.id == course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.READ)

    # Get course authors with their roles
    authors_statement = (
        select(ResourceAuthor, User)
        .join(User, ResourceAuthor.user_id == User.id) # type: ignore
        .where(ResourceAuthor.resource_uuid == course.course_uuid)
        .order_by(
            ResourceAuthor.id.asc() # type: ignore
        )
    )
    author_results = (await db_session.execute(authors_statement)).all()

    # Convert to AuthorWithRole objects
    authors = [
        AuthorWithRole(
            user=UserReadAuthor.model_validate(user),
            authorship=resource_author.authorship,
            authorship_status=resource_author.authorship_status,
            creation_date=resource_author.creation_date,
            update_date=resource_author.update_date
        )
        for resource_author, user in author_results
    ]

    course = CourseRead(**course.model_dump(), authors=authors)

    return course


async def get_course_meta(
    request: Request,
    course_uuid: str,
    with_unpublished_activities: bool,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
    slim: bool = False,
) -> FullCourseRead:
    # Avoid circular import
    from src.services.courses.chapters import get_course_chapters

    # Get course with authors and organization in a single query using joins
    from src.services.courses.translations.learner import (
        has_published_translation,
        note_published_translations,
    )

    # Whether it has a published language version rides along too: the
    # router localizes the read next, and most courses have none.
    course_statement = (
        select(Course, ResourceAuthor, User, Organization, has_published_translation(Course.id))
        .outerjoin(ResourceAuthor, ResourceAuthor.resource_uuid == Course.course_uuid)  # type: ignore
        .outerjoin(User, ResourceAuthor.user_id == User.id)  # type: ignore
        .join(Organization, Organization.id == Course.org_id)  # type: ignore
        .where(Course.course_uuid == course_uuid)
        .order_by(ResourceAuthor.id.asc())  # type: ignore
    )
    results = (await db_session.execute(course_statement)).all()

    if not results:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # Extract course, authors, and organization from results
    course = results[0][0]  # First result's Course
    org = results[0][3]  # First result's Organization
    author_results = [(ra, u) for _, ra, u, _, _ in results if ra is not None and u is not None]
    note_published_translations(db_session, course.id, results[0][4])
    # Every author row of the course came along, which answers the access
    # check's "is the reader an author" too.
    from src.security.rbac.rbac import remember_resource_authors

    remember_resource_authors(
        db_session, course.course_uuid, resolve_acting_user_id(current_user) or 0,
        [ra for _, ra, _, _, _ in results if ra is not None],
    )

    # DASHBOARD context lets authors/admins/usergroup members access unpublished
    # courses; regular users still fall back to public view rules.
    await check_resource_access(
        request,
        db_session,
        current_user,
        course.course_uuid,
        AccessAction.READ,
        context=AccessContext.DASHBOARD,
    )

    # Permission check passed. Try the Redis cache for the heavy data.
    # SECURITY: chapter/activity content is lock-stripped PER USER in
    # _apply_locks_to_chapters (restricted items are blanked for users not in
    # the right usergroup, while admins/members see everything). The meta cache
    # is keyed only by course_uuid+slim and shared across users, so caching an
    # authenticated user's view would leak restricted content to others (or
    # hide it from those who should see it). Only the anonymous view is uniform
    # (always the public, fully-stripped projection), so restrict the shared
    # cache to anonymous readers.
    is_anonymous = isinstance(current_user, AnonymousUser)
    if is_anonymous and course.published and not with_unpublished_activities:
        from src.services.courses.cache import get_cached_course_meta
        cached = get_cached_course_meta(course_uuid, slim)
        if cached is not None:
            return FullCourseRead.model_validate(cached)

    # Get course chapters. Pass the already-loaded course to skip the
    # duplicate SELECT inside get_course_chapters.
    chapters = []
    if course.id is not None:
        chapters = await get_course_chapters(
            request,
            course.id,
            db_session,
            current_user,
            with_unpublished_activities,
            slim=slim,
            course=course,
        )

    # Convert to AuthorWithRole objects
    authors = [
        AuthorWithRole(
            user=UserReadAuthor.model_validate(user),
            authorship=resource_author.authorship,
            authorship_status=resource_author.authorship_status,
            creation_date=resource_author.creation_date,
            update_date=resource_author.update_date
        )
        for resource_author, user in author_results
    ]

    # Create course read model with chapters and org_uuid
    course_read = FullCourseRead(
        **course.model_dump(),
        org_uuid=org.org_uuid,
        authors=authors,
        chapters=chapters
    )

    # Cache only the anonymous (public, uniformly-stripped) view. See the read
    # path above for why per-user views must not populate this shared key.
    if is_anonymous and course.published and not with_unpublished_activities:
        from src.services.courses.cache import set_cached_course_meta
        set_cached_course_meta(course_uuid, slim, course_read.model_dump())

    return course_read


def _require_token_course_listing(current_user: APITokenUser, org_id: int) -> None:
    """API tokens list courses through their own ``courses.action_read`` and
    only in their own org, never through their creator's role."""
    if current_user.org_id != org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API token cannot access resources outside its organization",
        )
    require_token_right(current_user, "courses", "action_read")


async def get_courses_orgslug(
    request: Request,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    org_slug: str,
    db_session: AsyncSession,
    page: int = 1,
    limit: int = 10,
    include_unpublished: bool = False,
    language: Optional[str] = None,
) -> List[CourseRead]:
    # Cap limit to prevent excessive DB reads; never let a caller produce a
    # negative OFFSET or LIMIT (Postgres rejects both).
    limit = max(0, min(limit, 100))
    page = max(1, page)
    from src.services.courses.translations.locales import normalize_locale

    language = normalize_locale(language) if language else None

    # Resolve API tokens to their creator so membership / ResourceAuthor
    # filters run against a real user_id rather than the token id (0).
    acting_user_id = resolve_acting_user_id(current_user)

    # For anonymous users viewing public courses, try Redis cache first
    is_anon = isinstance(current_user, AnonymousUser)
    if is_anon and not include_unpublished and not language:
        from src.services.courses.cache import get_cached_courses_list
        cached = get_cached_courses_list(org_slug, page, limit)
        if cached is not None:
            return [CourseRead.model_validate(c) for c in cached]

    offset = (page - 1) * limit

    # Get organization
    org_statement = select(Organization).where(Organization.slug == org_slug)
    org = (await db_session.execute(org_statement)).scalars().first()
    if not org:
        return []

    is_token = isinstance(current_user, APITokenUser)
    if is_token:
        _require_token_course_listing(current_user, org.id)
    current_user = await viewer_for_org(db_session, current_user, org.id)

    # Check if user can view unpublished courses (must be admin/editor in org)
    can_view_unpublished = False
    if is_token:
        # courses.action_read already lets the token read every course of its
        # org one by one, published or not (check_resource_access).
        can_view_unpublished = include_unpublished
    elif include_unpublished and not isinstance(current_user, AnonymousUser):
        # Backoffice staff can always view unpublished courses
        if await is_user_backoffice_staff(acting_user_id, db_session):
            can_view_unpublished = True
        else:
            # Check if user has admin/editor role in this organization
            role_statement = (
                select(Role)
                .join(UserOrganization)
                .where(UserOrganization.org_id == org.id)
                .where(UserOrganization.user_id == acting_user_id)
            )
            user_roles = (await db_session.execute(role_statement)).scalars().all()
            for role in user_roles:
                if role.id in ADMIN_OR_MAINTAINER_ROLE_IDS:  # Admin role IDs
                    can_view_unpublished = True
                    break

    # Base query
    needs_distinct = False
    query = (
        select(Course)
        .join(Organization)
        .where(Organization.slug == org_slug)
    )

    if isinstance(current_user, AnonymousUser):
        # For anonymous users, only show public AND published courses
        query = query.where(Course.public == True, Course.published == True)
    elif is_token:
        if not can_view_unpublished:
            query = query.where(Course.published == True)
    else:
        # For authenticated users with admin access viewing dashboard, show all courses
        if can_view_unpublished:
            # Admins see all courses in the organization (no additional filter)
            pass
        else:
            # For regular users, show:
            # 1. Published AND public courses
            # 2. Published courses not in any UserGroup
            # 3. Courses (including unpublished) in UserGroups where the user is a member
            # 4. Courses (including unpublished) where the user is a resource author
            #
            # This allows UserGroup members and course authors to see unpublished courses
            # they have access to, while other users only see published courses.
            needs_distinct = True
            query = (
                query
                .outerjoin(UserGroupResource, UserGroupResource.resource_uuid == Course.course_uuid)  # type: ignore
                .outerjoin(UserGroupUser, and_(
                    UserGroupUser.usergroup_id == UserGroupResource.usergroup_id,
                    UserGroupUser.user_id == acting_user_id,
                    ugr_granting(),
                    ugu_current(),
                ))
                .outerjoin(ResourceAuthor, and_(
                    ResourceAuthor.resource_uuid == Course.course_uuid,
                    ResourceAuthor.user_id == acting_user_id,
                    ResourceAuthor.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE
                ))  # type: ignore
                .where(or_(
                    and_(Course.published == True, Course.public == True),  # Published public courses
                    and_(  # Published courses not in any UserGroup: org-wide, so members of its org only
                        Course.published == True,
                        UserGroupResource.resource_uuid.is_(None),
                        select(UserOrganization.id).where(
                            UserOrganization.user_id == acting_user_id,
                            UserOrganization.org_id == Course.org_id,
                        ).exists(),
                    ),
                    UserGroupUser.user_id == acting_user_id,  # Courses in UserGroups where user is a member (including unpublished)
                    ResourceAuthor.user_id.isnot(None)  # Courses where user is an ACTIVE resource author
                ))
            )

    if language:
        # Courses available in that language: written in it, or with a
        # published language version in it (same base language counts).
        from src.services.courses.translations.filters import available_in_language

        query = query.where(available_in_language(language))

    # Apply ordering and pagination; only use DISTINCT when outerjoins may produce duplicates
    query = query.order_by(Course.creation_date.desc()).offset(offset).limit(limit)
    if needs_distinct:
        query = query.distinct()

    courses = (await db_session.execute(query)).scalars().all()

    if not courses:
        return []

    # Get all course UUIDs
    course_uuids = [course.course_uuid for course in courses]

    # Fetch all authors for all courses in a single query
    authors_query = (
        select(ResourceAuthor, User)
        .join(User, ResourceAuthor.user_id == User.id)  # type: ignore
        .where(ResourceAuthor.resource_uuid.in_(course_uuids))  # type: ignore
        .order_by(
            ResourceAuthor.id.asc() # type: ignore
        )
    )

    author_results = (await db_session.execute(authors_query)).all()

    # Create a dictionary mapping course_uuid to list of authors
    course_authors = {}
    for resource_author, user in author_results:
        if resource_author.resource_uuid not in course_authors:
            course_authors[resource_author.resource_uuid] = []
        course_authors[resource_author.resource_uuid].append(
            AuthorWithRole(
                user=UserReadAuthor.model_validate(user),
                authorship=resource_author.authorship,
                authorship_status=resource_author.authorship_status,
                creation_date=resource_author.creation_date,
                update_date=resource_author.update_date
            )
        )

    # Create CourseRead objects with authors
    course_reads = []
    for course in courses:
        course_read = CourseRead.model_validate({
            **course.model_dump(),
            "id": course.id or 0,  # Ensure id is never None
            "authors": course_authors.get(course.course_uuid, []),
        })
        course_reads.append(course_read)

    # Cache the result for anonymous public views
    if is_anon and not include_unpublished and not language and course_reads:
        from src.services.courses.cache import set_cached_courses_list
        set_cached_courses_list(
            org_slug, page, limit,
            [cr.model_dump() for cr in course_reads]
        )

    return course_reads


async def get_courses_count_orgslug(
    request: Request,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    org_slug: str,
    db_session: AsyncSession,
) -> int:
    """
    Get total count of courses for an organization (respecting visibility rules)
    """
    acting_user_id = resolve_acting_user_id(current_user)

    # Base query
    query = (
        select(func.count(Course.id.distinct()))
        .join(Organization)
        .where(Organization.slug == org_slug)
    )

    if isinstance(current_user, AnonymousUser):
        # For anonymous users, only count public AND published courses
        query = query.where(Course.public == True, Course.published == True)
    elif isinstance(current_user, APITokenUser):
        org_id = (await db_session.execute(
            select(Organization.id).where(Organization.slug == org_slug)
        )).scalars().first()
        if org_id is None:
            return 0
        _require_token_course_listing(current_user, org_id)
        query = query.where(Course.published == True)
    elif await is_user_backoffice_staff(acting_user_id, db_session):
        # Backoffice staff see all courses (no additional filter)
        pass
    else:
        # For authenticated users, count:
        # 1. Published AND public courses
        # 2. Published courses not in any UserGroup
        # 3. Courses (including unpublished) in UserGroups where the user is a member
        # 4. Courses (including unpublished) where the user is a resource author
        query = (
            query
            .outerjoin(UserGroupResource, UserGroupResource.resource_uuid == Course.course_uuid)  # type: ignore
            .outerjoin(UserGroupUser, and_(
                UserGroupUser.usergroup_id == UserGroupResource.usergroup_id,
                UserGroupUser.user_id == acting_user_id,
                ugr_granting(),
                ugu_current(),
            ))
            .outerjoin(ResourceAuthor, and_(
                ResourceAuthor.resource_uuid == Course.course_uuid,
                ResourceAuthor.user_id == acting_user_id,
                ResourceAuthor.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE
            ))  # type: ignore
            .where(or_(
                and_(Course.published == True, Course.public == True),  # Published public courses
                and_(  # Published courses not in any UserGroup: org-wide, so members of its org only
                    Course.published == True,
                    UserGroupResource.resource_uuid.is_(None),
                    select(UserOrganization.id).where(
                        UserOrganization.user_id == acting_user_id,
                        UserOrganization.org_id == Course.org_id,
                    ).exists(),
                ),
                UserGroupUser.user_id == acting_user_id,  # Courses in UserGroups where user is a member (including unpublished)
                ResourceAuthor.user_id.isnot(None)  # Courses where user is an ACTIVE resource author
            ))
        )

    count = (await db_session.execute(query)).scalar_one()
    return count


def accessible_courses_filter(
    acting_user_id: int,
    *,
    is_anonymous: bool,
    is_api_token: bool,
    is_backoffice_staff: bool,
):
    """SQL boolean selecting the courses ``acting_user_id`` may see in a listing.

    One definition shared by course search and everything that hangs off a
    course (lesson search), so a lesson can never surface from a course its
    reader could not open. Built from EXISTS subqueries rather than joins so
    it composes into any query without DISTINCT.

    - Anonymous: published and public courses only.
    - API tokens: every published course in their org (the org scope is the
      caller's job).
    - Backoffice staff: everything.
    - Members: published public courses; published courses not attached to
      any usergroup, when they belong to the course's org; published courses
      in a usergroup they are in; and any course (drafts included) they are an
      active author of.
    """
    if is_anonymous:
        return and_(Course.public == True, Course.published == True)  # noqa: E712
    if is_api_token:
        return Course.published == True  # noqa: E712
    if is_backoffice_staff:
        return sa_true()

    in_any_usergroup = (
        select(UserGroupResource.id)
        .where(UserGroupResource.resource_uuid == Course.course_uuid)
        .exists()
    )
    in_users_usergroup = (
        select(UserGroupUser.id)
        .join(
            UserGroupResource,
            UserGroupResource.usergroup_id == UserGroupUser.usergroup_id,  # type: ignore[arg-type]
        )
        .where(
            UserGroupResource.resource_uuid == Course.course_uuid,
            UserGroupUser.user_id == acting_user_id,
            ugr_granting(),
            ugu_current(),
        )
        .exists()
    )
    is_active_author = (
        select(ResourceAuthor.id)
        .where(
            ResourceAuthor.resource_uuid == Course.course_uuid,
            ResourceAuthor.user_id == acting_user_id,
            ResourceAuthor.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE,
        )
        .exists()
    )
    is_org_member = (
        select(UserOrganization.id)
        .where(
            UserOrganization.user_id == acting_user_id,
            UserOrganization.org_id == Course.org_id,
        )
        .exists()
    )
    return or_(
        and_(Course.published == True, Course.public == True),  # noqa: E712
        and_(Course.published == True, ~in_any_usergroup, is_org_member),  # noqa: E712
        and_(Course.published == True, in_users_usergroup),  # noqa: E712
        is_active_author,
    )


async def search_courses(
    request: Request,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    org_slug: str,
    search_query: str,
    db_session: AsyncSession,
    page: int = 1,
    limit: int = 10,
) -> List[CourseRead]:
    """
    Search courses within an organization.

    Every word of the query has to match one of the searched fields (name,
    description, about, learnings, tags), in any order. Pattern matching goes
    through parameterized ``ilike``; there is no string interpolation of user
    input.
    """
    # SECURITY: Enforce maximum limit to prevent data dumping
    limit = min(limit, 100)
    offset = (page - 1) * limit

    patterns = build_like_patterns(search_query)
    searched_columns = [
        Course.name,
        Course.description,
        Course.about,
        Course.learnings,
        Course.tags,
    ]
    # Published language versions are searched too (multilingual courses),
    # so a learner finds a course by its title in their language.
    from src.db.courses.translations import CourseTranslation, TranslationStatus

    translated_columns = [
        CourseTranslation.name, CourseTranslation.description, CourseTranslation.about,
        CourseTranslation.learnings, CourseTranslation.tags,
    ]

    def _translated_match(pattern: str):
        return Course.id.in_(  # type: ignore[union-attr]
            select(CourseTranslation.course_id).where(
                CourseTranslation.status == TranslationStatus.PUBLISHED.value,
                or_(*(c.ilike(pattern, escape=LIKE_ESCAPE_CHAR) for c in translated_columns)),  # type: ignore[union-attr]
            )
        )

    term_filters = [
        or_(
            *(column.ilike(pattern, escape=LIKE_ESCAPE_CHAR) for column in searched_columns),  # type: ignore[attr-defined]
            _translated_match(pattern),
        )
        for pattern in patterns
    ]

    query = (
        select(Course)
        .join(Organization)
        .where(Organization.slug == org_slug)
        .where(*term_filters)
    )

    if not isinstance(current_user, (AnonymousUser, APITokenUser)):
        search_org_id = (await db_session.execute(
            select(Organization.id).where(Organization.slug == org_slug)
        )).scalars().first()
        if search_org_id is not None:
            current_user = await viewer_for_org(db_session, current_user, search_org_id)
    search_acting_user_id = resolve_acting_user_id(current_user)

    is_api_token = isinstance(current_user, APITokenUser)
    is_anonymous = isinstance(current_user, AnonymousUser)
    if is_api_token:
        org_id = (await db_session.execute(
            select(Organization.id).where(Organization.slug == org_slug)
        )).scalars().first()
        if org_id is None:
            return []
        _require_token_course_listing(current_user, org_id)

    is_backoffice_staff = (
        not is_anonymous
        and not is_api_token
        and await is_user_backoffice_staff(search_acting_user_id, db_session)
    )
    query = query.where(
        accessible_courses_filter(
            search_acting_user_id,
            is_anonymous=is_anonymous,
            is_api_token=is_api_token,
            is_backoffice_staff=is_backoffice_staff,
        )
    )

    query = query.order_by(Course.creation_date.desc()).offset(offset).limit(limit)

    courses = (await db_session.execute(query)).scalars().all()

    if not courses:
        return []

    # Fetch all authors for all courses in a single query
    course_uuids = [course.course_uuid for course in courses]
    authors_query = (
        select(ResourceAuthor, User)
        .join(User, ResourceAuthor.user_id == User.id)  # type: ignore
        .where(ResourceAuthor.resource_uuid.in_(course_uuids))  # type: ignore
        .order_by(ResourceAuthor.id.asc())  # type: ignore
    )
    author_results = (await db_session.execute(authors_query)).all()

    # Group authors by course_uuid
    course_authors: dict[str, list[AuthorWithRole]] = {}
    for resource_author, user in author_results:
        course_authors.setdefault(resource_author.resource_uuid, []).append(
            AuthorWithRole(
                user=UserReadAuthor.model_validate(user),
                authorship=resource_author.authorship,
                authorship_status=resource_author.authorship_status,
                creation_date=resource_author.creation_date,
                update_date=resource_author.update_date
            )
        )

    course_reads = []
    for course in courses:
        course_read = CourseRead.model_validate({
            **course.model_dump(),
            "id": course.id or 0,
            "authors": course_authors.get(course.course_uuid, []),
        })
        course_reads.append(course_read)

    return course_reads


async def create_course(
    request: Request,
    org_id: int,
    course_object: CourseCreate,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
    thumbnail_file: UploadFile | None = None,
    thumbnail_type: ThumbnailType = ThumbnailType.IMAGE,
    creation_source: str = "manual",
):
    """
    Create a new course

    SECURITY NOTES:
    - Requires proper permissions to create courses in the organization
    - User becomes the CREATOR of the course automatically
    - For API tokens, the user who created the token becomes the CREATOR
    - Course creation is subject to organization limits and permissions
    """
    course = Course.model_validate(course_object)
    if course.extra_metadata:
        course.extra_metadata = _validate_course_extra_metadata(course.extra_metadata)

    # SECURITY: Check if user has permission to create courses in this organization
    # Since this is a new course, we need to check organization-level permissions
    # For now, we'll use the existing RBAC check but with proper organization context
    await check_resource_access(request, db_session, current_user, "course_x", AccessAction.CREATE)
    # course_x has no org: pin the create right (and membership) to this org.
    await require_org_create_permission(current_user, org_id, db_session, "courses")

    # Usage check
    await check_limits_with_usage("courses", org_id, db_session)

    # Complete course object
    course.org_id = org_id

    # Get org uuid
    org_statement = select(Organization).where(Organization.id == org_id)
    org = (await db_session.execute(org_statement)).scalars().first()

    course.course_uuid = str(f"course_{uuid4()}")
    course.creation_date = str(datetime.now())
    course.update_date = str(datetime.now())

    # Upload thumbnail
    if thumbnail_file and thumbnail_file.filename:
        name_in_disk = await upload_thumbnail(
            thumbnail_file, org.org_uuid, course.course_uuid  # type: ignore
        )
        if thumbnail_type == ThumbnailType.IMAGE:
            course.thumbnail_image = name_in_disk
            course.thumbnail_type = ThumbnailType.IMAGE
        elif thumbnail_type == ThumbnailType.VIDEO:
            course.thumbnail_video = name_in_disk
            course.thumbnail_type = ThumbnailType.VIDEO
    else:
        course.thumbnail_image = ""
        course.thumbnail_video = ""
        course.thumbnail_type = ThumbnailType.IMAGE

    # SECURITY: Make the user the creator of the course
    # For API tokens, use the user who created the token as the author
    if isinstance(current_user, APITokenUser):
        author_user_id = current_user.created_by_user_id
    else:
        author_user_id = current_user.id

    resource_author = ResourceAuthor(
        resource_uuid=course.course_uuid,
        user_id=author_user_id,
        authorship=ResourceAuthorshipEnum.CREATOR,
        authorship_status=ResourceAuthorshipStatusEnum.ACTIVE,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )

    # Insert course and author atomically in a single transaction
    try:
        db_session.add(course)
        await db_session.flush()  # Get the ID without committing
        await db_session.refresh(course)
        db_session.add(resource_author)
        await db_session.commit()  # Single commit for both
        await db_session.refresh(resource_author)
    except Exception:
        await db_session.rollback()
        raise
    index_course(course.id)
    audit_event(
        request, action="course.created", org_id=course.org_id, actor=current_user,
        target_type="course", target_id=course.course_uuid, target_name=course.name,
        details={"published": bool(course.published)},
    )

    # Get course authors with their roles
    authors_statement = (
        select(ResourceAuthor, User)
        .join(User, ResourceAuthor.user_id == User.id) # type: ignore
        .where(ResourceAuthor.resource_uuid == course.course_uuid)
        .order_by(
            ResourceAuthor.id.asc() # type: ignore
        )
    )
    author_results = (await db_session.execute(authors_statement)).all()

    # Convert to AuthorWithRole objects
    authors = [
        AuthorWithRole(
            user=UserReadAuthor.model_validate(user),
            authorship=resource_author.authorship,
            authorship_status=resource_author.authorship_status,
            creation_date=resource_author.creation_date,
            update_date=resource_author.update_date
        )
        for resource_author, user in author_results
    ]

    # Feature usage
    await increase_feature_usage("courses", course.org_id, db_session)

    await track(
        event_name=analytics_events.COURSE_CREATED,
        org_id=course.org_id,
        user_id=author_user_id,
        properties={"course_uuid": course.course_uuid, "source": creation_source},
    )

    await dispatch_webhooks(
        event_name="course_created",
        org_id=course.org_id,
        data={
            "course_uuid": course.course_uuid,
            "name": course.name,
            "org_id": course.org_id,
        },
    )

    course_data = {key: getattr(course, key) for key in course.model_fields}
    return CourseRead.model_validate({**course_data, "authors": authors})


async def update_course_thumbnail(
    request: Request,
    course_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
    thumbnail_file: UploadFile | None = None,
    thumbnail_type: ThumbnailType = ThumbnailType.IMAGE,
):
    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    name_in_disk = None

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.UPDATE)

    # Get org uuid
    org_statement = select(Organization).where(Organization.id == course.org_id)
    org = (await db_session.execute(org_statement)).scalars().first()

    # Upload thumbnail
    if thumbnail_file and thumbnail_file.filename:
        name_in_disk = await upload_thumbnail(
            thumbnail_file, org.org_uuid, course.course_uuid  # type: ignore
        )

    # Update course
    if name_in_disk:
        if thumbnail_type == ThumbnailType.IMAGE:
            course.thumbnail_image = name_in_disk
            course.thumbnail_type = ThumbnailType.IMAGE if not course.thumbnail_video else ThumbnailType.BOTH
        elif thumbnail_type == ThumbnailType.VIDEO:
            course.thumbnail_video = name_in_disk
            course.thumbnail_type = ThumbnailType.VIDEO if not course.thumbnail_image else ThumbnailType.BOTH
    else:
        raise HTTPException(
            status_code=500,
            detail="Issue with thumbnail upload",
        )

    # Complete the course object
    course.update_date = str(datetime.now())

    db_session.add(course)
    await db_session.commit()
    await db_session.refresh(course)
    index_course(course.id)

    # Get course authors with their roles
    authors_statement = (
        select(ResourceAuthor, User)
        .join(User, ResourceAuthor.user_id == User.id) # type: ignore
        .where(ResourceAuthor.resource_uuid == course.course_uuid)
        .order_by(
            ResourceAuthor.id.asc() # type: ignore
        )
    )
    author_results = (await db_session.execute(authors_statement)).all()

    # Convert to AuthorWithRole objects
    authors = [
        AuthorWithRole(
            user=UserReadAuthor.model_validate(user),
            authorship=resource_author.authorship,
            authorship_status=resource_author.authorship_status,
            creation_date=resource_author.creation_date,
            update_date=resource_author.update_date
        )
        for resource_author, user in author_results
    ]

    course = CourseRead(**course.model_dump(), authors=authors)

    return course


async def _enforce_public_course_cap(course: Course, db_session: AsyncSession) -> None:
    """Refuse making ``course`` public when its org already has as many public
    courses as its plan allows (SaaS; the Free plan allows one)."""
    from src.security.features_utils.plan_check import get_org_plan
    from src.security.features_utils.plans import get_plan_limit

    cap = get_plan_limit(await get_org_plan(course.org_id, db_session), "courses")
    if not cap:
        return
    public = (
        await db_session.execute(
            select(func.count(Course.id)).where(
                Course.org_id == course.org_id,
                Course.public == True,  # noqa: E712
                Course.id != course.id,
            )
        )
    ).scalar_one()
    if public >= cap:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "PUBLIC_COURSE_LIMIT",
                "message": (
                    f"Your plan allows {cap} public course{'s' if cap != 1 else ''}. "
                    "Make another course private first, or upgrade to make every course public."
                ),
                "limit": cap,
            },
        )


async def update_course(
    request: Request,
    course_object: CourseUpdate,
    course_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
):
    """
    Update a course
    
    SECURITY NOTES:
    - Requires course ownership (CREATOR, MAINTAINER) or admin role
    - Sensitive fields (public, open_to_contributors) require additional validation
    - Cannot change course access settings without proper permissions
    """
    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # SECURITY: Require course ownership or admin role for updating courses
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.UPDATE)

    # SECURITY: Additional checks for sensitive access control fields
    sensitive_fields_updated = []

    # Check if sensitive fields are being updated
    if course_object.public is not None:
        sensitive_fields_updated.append("public")
    if course_object.open_to_contributors is not None:
        sensitive_fields_updated.append("open_to_contributors")

    # If sensitive fields are being updated, require additional validation
    if sensitive_fields_updated:
        # API tokens carry their own per-resource rights and have already passed
        # the update authorization above via check_resource_access. Resolve the
        # acting user to the token's creator so the ownership / admin checks run
        # against a real user_id rather than the token id (which is 0).
        acting_user_id = resolve_acting_user_id(current_user)

        # SECURITY: For sensitive access control changes, require CREATOR or MAINTAINER role
        # Check if user is course owner (CREATOR or MAINTAINER)
        statement = select(ResourceAuthor).where(
            ResourceAuthor.resource_uuid == course_uuid,
            ResourceAuthor.user_id == acting_user_id
        )
        resource_author = (await db_session.execute(statement)).scalars().first()

        is_course_owner = False
        if resource_author:
            if ((resource_author.authorship == ResourceAuthorshipEnum.CREATOR) or
                (resource_author.authorship == ResourceAuthorshipEnum.MAINTAINER)) and \
                resource_author.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE:
                is_course_owner = True

        # Check if user has admin or maintainer role
        is_admin_or_maintainer = await authorization_verify_based_on_org_admin_status(
            request, acting_user_id, "update", course_uuid, db_session
        )

        # SECURITY: Only course owners (CREATOR, MAINTAINER) or admins can change access settings
        if not (is_course_owner or is_admin_or_maintainer):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"You must be the course owner (CREATOR or MAINTAINER) or have admin role to change access settings: {', '.join(sensitive_fields_updated)}",
            )

    # SECURITY: thumbnail names end up in storage paths (clone copies them);
    # only accept bare file names. Unchanged values are echoed back by the
    # dashboard on every save, so leave those alone.
    for field in ("thumbnail_image", "thumbnail_video"):
        value = getattr(course_object, field)
        if value and value != getattr(course, field) and not _is_bare_filename(value):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid {field}",
            )

    # Validate before touching the row so a bad completion screen config
    # rejects the whole update.
    incoming_metadata = (
        _validate_course_extra_metadata(course_object.extra_metadata)
        if course_object.extra_metadata is not None
        else None
    )
    if course_object.seo is not None:
        course_object.seo = _validate_course_seo(course_object.seo)

    # The Free plan allows one public course; a downgraded org keeps its
    # other courses, privately, until it upgrades.
    if course_object.public and not course.public:
        await _enforce_public_course_cap(course, db_session)

    # Track published state before update for webhook
    old_published = course.published
    audit_fields = [k for k, v in vars(course_object).items() if v is not None]
    course_before = {k: _audit_value(getattr(course, k, None)) for k in audit_fields}

    # Update only the fields that were passed in
    for var, value in vars(course_object).items():
        if value is not None and var != "extra_metadata":
            setattr(course, var, value)

    # extra_metadata is merged key by key so saving one key (say the
    # completion screen) keeps the others. A None value removes its key.
    if incoming_metadata is not None:
        merged = {**(course.extra_metadata or {}), **incoming_metadata}
        course.extra_metadata = {k: v for k, v in merged.items() if v is not None} or None

    # Complete the course object
    course.update_date = str(datetime.now())

    db_session.add(course)
    await db_session.commit()
    await db_session.refresh(course)
    index_course(course.id)
    notify_ee_course_content_changed(course.id)
    publish_changed = course_object.published is not None and course.published != old_published
    audit_event(
        request,
        action=("course.published" if course.published else "course.unpublished") if publish_changed else "course.updated",
        org_id=course.org_id, actor=current_user,
        target_type="course", target_id=course.course_uuid, target_name=course.name,
        before=course_before,
        after={k: _audit_value(getattr(course, k, None)) for k in audit_fields},
    )

    # Dispatch webhook if published state changed
    if course_object.published is not None and course.published != old_published:
        await track(
            event_name=analytics_events.COURSE_PUBLISHED,
            org_id=course.org_id,
            user_id=resolve_acting_user_id(current_user),
            properties={"course_uuid": course.course_uuid, "published": bool(course.published)},
        )
        await dispatch_webhooks(
            event_name="course_published",
            org_id=course.org_id,
            data={
                "course_uuid": course.course_uuid,
                "name": course.name,
                "published": course.published,
            },
        )

    # Get course authors with their roles
    authors_statement = (
        select(ResourceAuthor, User)
        .join(User, ResourceAuthor.user_id == User.id) # type: ignore
        .where(ResourceAuthor.resource_uuid == course.course_uuid)
        .order_by(
            ResourceAuthor.id.asc() # type: ignore
        )
    )
    author_results = (await db_session.execute(authors_statement)).all()

    # Convert to AuthorWithRole objects
    authors = [
        AuthorWithRole(
            user=UserReadAuthor.model_validate(user),
            authorship=resource_author.authorship,
            authorship_status=resource_author.authorship_status,
            creation_date=resource_author.creation_date,
            update_date=resource_author.update_date
        )
        for resource_author, user in author_results
    ]

    course = CourseRead(**course.model_dump(), authors=authors)

    return course


def _strip_course_from_landing(landing: dict, course_uuid: str) -> bool:
    """Drop course_uuid from every featured-courses section. Returns True if anything changed."""
    changed = False
    sections = landing.get("sections") if isinstance(landing, dict) else None
    if not isinstance(sections, list):
        return False
    for section in sections:
        if not isinstance(section, dict) or section.get("type") != "featured-courses":
            continue
        courses = section.get("courses")
        if isinstance(courses, list) and course_uuid in courses:
            section["courses"] = [c for c in courses if c != course_uuid]
            changed = True
    return changed


async def _remove_course_from_org_landing(
    org_id: int, org_slug: str | None, course_uuid: str, db_session: AsyncSession
) -> None:
    """
    Landing pages reference featured courses by uuid inside the org config JSON,
    so nothing cascades when a course is deleted. Left alone, the dead uuid stays
    in the landing forever and the section renders short (or empty) for visitors.
    """
    statement = select(OrganizationConfig).where(OrganizationConfig.org_id == org_id)
    org_config = (await db_session.execute(statement)).scalars().first()
    if org_config is None or not org_config.config:
        return

    # Deep copy so SQLAlchemy detects the JSON change
    updated_config = json.loads(json.dumps(org_config.config))
    is_v2 = str(updated_config.get("config_version", "1.0")).startswith("2")
    landing = (
        (updated_config.get("customization") or {}).get("landing")
        if is_v2
        else updated_config.get("landing")
    )
    if not landing or not _strip_course_from_landing(landing, course_uuid):
        return

    org_config.config = updated_config
    org_config.update_date = str(datetime.now())
    db_session.add(org_config)
    await db_session.commit()

    from src.services.orgs.cache import invalidate_org_cache, invalidate_org_config_cache
    invalidate_org_config_cache(org_id)
    if org_slug:
        invalidate_org_cache(org_slug)


async def _refuse_contributor_course_delete(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    course_uuid: str,
) -> None:
    """A contributor edits a course but may not delete it.

    The generic write check lets any active author through, which includes
    contributors, and the same check guards chapter and activity deletes that
    contributors do need. So deleting the whole course gets this extra step:
    a user whose only claim is a contributor row needs to be an org
    admin/maintainer or hold a role with the general course delete right.
    """
    user_id = getattr(current_user, "id", None)
    if isinstance(current_user, APITokenUser) or not user_id:
        return
    author = (await db_session.execute(
        select(ResourceAuthor).where(
            ResourceAuthor.resource_uuid == course_uuid,
            ResourceAuthor.user_id == user_id,
        )
    )).scalars().first()
    if not (
        author
        and author.authorship == ResourceAuthorshipEnum.CONTRIBUTOR
        and author.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE
    ):
        return
    if await authorization_verify_based_on_org_admin_status(request, user_id, "delete", course_uuid, db_session):
        return
    if await authorization_verify_based_on_roles(
        request, user_id, "delete", course_uuid, db_session, ignore_authorship=True
    ):
        return
    raise HTTPException(
        status_code=403,
        detail="Contributors can't delete a course. Ask its creator or an org admin.",
    )


async def delete_course(
    request: Request,
    course_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
):
    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.DELETE)
    await _refuse_contributor_course_delete(request, db_session, current_user, course.course_uuid)

    # Clean up content files from storage
    org_statement = select(Organization).where(Organization.id == course.org_id)
    org = (await db_session.execute(org_statement)).scalars().first()
    if org:
        from src.services.courses.transfer.storage_utils import delete_storage_directory
        content_path = f"content/orgs/{org.org_uuid}/courses/{course_uuid}"
        delete_storage_directory(content_path)

    course_uuid_val = course.course_uuid
    course_name_val = course.name
    course_org_id = course.org_id
    org_slug_val = org.slug if org else None

    from src.services.courses.activities.removed import forget_course

    await forget_course(course, db_session)
    await db_session.delete(course)
    await db_session.commit()
    audit_event(
        request, action="course.deleted", org_id=course_org_id, actor=current_user,
        target_type="course", target_id=course_uuid_val, target_name=course_name_val,
    )

    # Best effort: the course is already gone, a failed landing cleanup must not
    # turn the delete into a 500.
    try:
        await _remove_course_from_org_landing(
            course_org_id, org_slug_val, course_uuid_val, db_session
        )
    except Exception:
        logger.exception("Failed to remove deleted course %s from org landing", course_uuid_val)
        await db_session.rollback()

    # Feature usage: decrement only AFTER the row is actually gone. The usage
    # counter lives in Redis and is written immediately/irreversibly; doing it
    # before the delete meant a failed delete/commit (or storage error) left the
    # org's course count permanently under-counted, letting them create an extra
    # course past their plan limit.
    await decrease_feature_usage("courses", course_org_id, db_session)

    await dispatch_webhooks(
        event_name="course_deleted",
        org_id=course_org_id,
        data={
            "course_uuid": course_uuid_val,
            "name": course_name_val,
        },
    )

    return {"detail": "Course deleted"}


async def get_user_courses(
    request: Request,
    current_user: PublicUser | AnonymousUser,
    user_id: int,
    db_session: AsyncSession,
    page: int = 1,
    limit: int = 10,
) -> List[CourseRead]:
    # Verify user is not anonymous
    await authorization_verify_if_user_is_anon(current_user.id)

    # SECURITY: This endpoint takes an arbitrary target user_id. Without a
    # visibility filter, any logged-in user could enumerate another user's
    # UNPUBLISHED / private courses just by passing their id (IDOR / content
    # disclosure). A caller may only see another user's unpublished courses if
    # they are that user or a backoffice staff member; everyone else is limited to the
    # published + public courses that user authored.
    can_see_unpublished = (
        int(current_user.id) == int(user_id)
        or await is_user_backoffice_staff(int(current_user.id), db_session)
    )

    # Fetch courses the user has authored using a single JOIN query with pagination
    statement = (
        select(Course)
        .join(ResourceAuthor, ResourceAuthor.resource_uuid == Course.course_uuid)  # type: ignore
        .where(
            ResourceAuthor.user_id == user_id,
            ResourceAuthor.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE,
        )
    )
    if not can_see_unpublished:
        statement = statement.where(Course.published == True, Course.public == True)
    statement = (
        statement
        .offset((page - 1) * limit)
        .limit(limit)
    )

    courses = (await db_session.execute(statement)).scalars().all()

    if not courses:
        return []

    # Fetch all authors for all courses in a single query
    course_uuids = [course.course_uuid for course in courses]
    authors_query = (
        select(ResourceAuthor, User)
        .join(User, ResourceAuthor.user_id == User.id)  # type: ignore
        .where(ResourceAuthor.resource_uuid.in_(course_uuids))  # type: ignore
        .order_by(ResourceAuthor.id.asc())  # type: ignore
    )
    author_results = (await db_session.execute(authors_query)).all()

    # Group authors by course_uuid
    course_authors: dict[str, list[AuthorWithRole]] = {}
    for resource_author, user in author_results:
        course_authors.setdefault(resource_author.resource_uuid, []).append(
            AuthorWithRole(
                user=UserReadAuthor.model_validate(user),
                authorship=resource_author.authorship,
                authorship_status=resource_author.authorship_status,
                creation_date=resource_author.creation_date,
                update_date=resource_author.update_date,
            )
        )

    result = []
    for course in courses:
        course_read = CourseRead.model_validate({
            **course.model_dump(),
            "id": course.id or 0,
            "authors": course_authors.get(course.course_uuid, []),
        })
        result.append(course_read)

    return result


def _copy_storage_file(src_path: str, dst_path: str) -> None:
    """Copy a file using S3 or local filesystem."""
    import os
    import shutil
    from src.services.courses.transfer.storage_utils import (
        is_s3_enabled, read_file_content, upload_to_s3,
    )

    if is_s3_enabled():
        content = read_file_content(src_path)
        if content:
            upload_to_s3(dst_path, content)
    else:
        os.makedirs(os.path.dirname(dst_path), exist_ok=True)
        shutil.copy2(src_path, dst_path)


def _delete_storage_file(file_path: str) -> None:
    """Delete a file from S3 or local filesystem."""
    from src.services.courses.transfer.storage_utils import delete_storage_file
    delete_storage_file(file_path)


def _replace_uuids_in_content(content, uuid_map):
    """Recursively replace UUID values in a nested dict/list structure."""
    if isinstance(content, dict):
        return {k: _replace_uuids_in_content(v, uuid_map) for k, v in content.items()}
    elif isinstance(content, list):
        return [_replace_uuids_in_content(item, uuid_map) for item in content]
    elif isinstance(content, str) and content in uuid_map:
        return uuid_map[content]
    return content


def _delete_storage_directory(dir_path: str) -> None:
    """Delete a directory from S3 or local filesystem."""
    from src.services.courses.transfer.storage_utils import delete_storage_directory
    delete_storage_directory(dir_path)


def _copy_storage_directory(src_dir: str, dst_dir: str) -> None:
    """Recursively copy a directory using S3 or local filesystem. Learners'
    uploads (``subs/`` folders) are theirs, not the lesson's: never copied."""
    import os
    import shutil
    from src.services.courses.transfer.storage_utils import (
        is_s3_enabled, get_storage_client, get_s3_bucket_name,
    )

    if is_s3_enabled():
        s3_client = get_storage_client()
        if not s3_client:
            return
        bucket = get_s3_bucket_name()
        prefix = src_dir if src_dir.endswith('/') else src_dir + '/'

        paginator = s3_client.get_paginator('list_objects_v2')
        try:
            for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
                for obj in page.get('Contents', []):
                    old_key = obj['Key']
                    if '/subs/' in old_key[len(src_dir):]:
                        continue
                    # Replace src prefix with dst prefix
                    new_key = dst_dir + old_key[len(src_dir):]
                    # Copy object within S3
                    s3_client.copy_object(
                        Bucket=bucket,
                        CopySource={'Bucket': bucket, 'Key': old_key},
                        Key=new_key,
                    )
        except Exception as e:
            logger.error("Error copying S3 directory %s -> %s: %s", src_dir, dst_dir, e, exc_info=True)
    else:
        if os.path.exists(src_dir):
            shutil.copytree(src_dir, dst_dir, dirs_exist_ok=True, ignore=shutil.ignore_patterns('subs'))


def _storage_directory_exists(dir_path: str) -> bool:
    """Whether anything is stored under ``dir_path`` (S3 or local)."""
    import os
    from src.services.courses.transfer.storage_utils import is_s3_enabled, list_directory

    if is_s3_enabled():
        return bool(list_directory(dir_path))
    return os.path.isdir(dir_path)


async def clone_activity(
    db_session: AsyncSession,
    original_activity,
    original_blocks: list,
    *,
    org_uuid: str,
    org_id: int,
    source_course_path: str,
    new_course_uuid: str,
    new_course_path: str,
    new_course_id: int,
    new_chapter_id: int,
    order: int,
    published: bool | None = None,
):
    """Copy one activity (row, chapter link, files and blocks) into a chapter.

    Used by clone_course and by the agent's copy tool. The activity's files are
    copied under the new activity, and every block uuid, file id and activity
    uuid its content names is pointed at the copies. ``published`` defaults to
    the original's state. Adds to the session without committing.
    """
    from src.services.courses.transfer.storage_utils import (
        list_directory,
        rewrite_sqlite_db_paths,
    )
    from src.services.courses.activities.comment_marks import strip_comment_marks
    from src.db.courses.activities import Activity
    from src.db.courses.blocks import Block
    from src.db.courses.chapter_activities import ChapterActivity

    new_activity_uuid = f"activity_{uuid4()}"

    # Clone activity content (will update file references for blocks)
    # A copy starts without the original's comment threads, so drop their anchors.
    new_content = dict(strip_comment_marks(original_activity.content)) if original_activity.content else {}
    new_details = dict(original_activity.details) if original_activity.details else {}
    # Code blocks keep their SQLite database's full storage key.
    new_content = rewrite_sqlite_db_paths(
        new_content,
        original_activity.activity_uuid,
        f"orgs/{org_uuid}/courses/{new_course_uuid}/activities/{new_activity_uuid}",
    )

    new_activity = Activity(
        name=original_activity.name,
        activity_type=original_activity.activity_type,
        activity_sub_type=original_activity.activity_sub_type,
        content=new_content,
        details=new_details,
        published=original_activity.published if published is None else published,
        org_id=org_id,
        course_id=new_course_id,
        activity_uuid=new_activity_uuid,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
        extra_metadata=original_activity.extra_metadata,
    )

    db_session.add(new_activity)
    await db_session.flush()  # Get new_activity.id without committing

    # Create ChapterActivity link
    new_chapter_activity = ChapterActivity(
        chapter_id=new_chapter_id,
        activity_id=new_activity.id,
        course_id=new_course_id,
        org_id=org_id,
        order=order,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db_session.add(new_chapter_activity)

    # Copy all activity files recursively
    original_activity_path = f"{source_course_path}/activities/{original_activity.activity_uuid}"
    new_activity_path = f"{new_course_path}/activities/{new_activity_uuid}"

    # Copy entire activity directory structure if it exists
    # This handles all activity types: videos, documents, SCORM, assignments, etc.
    _copy_storage_directory(original_activity_path, new_activity_path)

    # A SCORM activity plays a package kept once per course, outside its own
    # folder: a copy into another course takes the package along (once).
    from src.services.courses.transfer.scorm_packages import scorm_package_dir, scorm_package_uuid

    package_uuid = scorm_package_uuid(original_activity.activity_type, original_activity.content)
    if package_uuid and source_course_path != new_course_path:
        target = scorm_package_dir(new_course_path, package_uuid)
        if not _storage_directory_exists(target):
            _copy_storage_directory(scorm_package_dir(source_course_path, package_uuid), target)

    # Identifiers the activity's own content JSON may reference. The
    # editor document embeds each media block's uuid, file id and owning
    # activity uuid, and builds the media URL from them, so every one of
    # them has to point at the copied file or the copy shows no images.
    content_ref_map = {original_activity.activity_uuid: new_activity_uuid}

    # Clone blocks for dynamic activities (use pre-fetched data)
    if original_activity.activity_type.value == "TYPE_DYNAMIC":
        for original_block in original_blocks:
            new_block_uuid = f"block_{uuid4()}"
            content_ref_map[original_block.block_uuid] = new_block_uuid

            # Clone block content and update file references
            new_block_content = dict(original_block.content) if original_block.content else {}

            # Update activity_uuid reference in block content
            if 'activity_uuid' in new_block_content:
                new_block_content['activity_uuid'] = new_activity_uuid

            # Determine block type folder and rename copied folder from old UUID to new UUID
            block_type_folder = ""
            if original_block.block_type.value == "BLOCK_VIDEO":
                block_type_folder = "videoBlock"
            elif original_block.block_type.value == "BLOCK_IMAGE":
                block_type_folder = "imageBlock"
            elif original_block.block_type.value == "BLOCK_DOCUMENT_PDF":
                block_type_folder = "pdfBlock"
            elif original_block.block_type.value == "BLOCK_AUDIO":
                block_type_folder = "audioBlock"

            if block_type_folder:
                # The copy already copied files with old UUIDs, we need to rename folders
                old_copied_block_path = f"{new_activity_path}/dynamic/blocks/{block_type_folder}/{original_block.block_uuid}"
                new_block_path_str = f"{new_activity_path}/dynamic/blocks/{block_type_folder}/{new_block_uuid}"

                # Transcoded HLS renditions live in a sub-folder that the
                # file loop below doesn't see; move them with the block.
                if block_type_folder == "videoBlock":
                    _copy_storage_directory(
                        f"{old_copied_block_path}/hls", f"{new_block_path_str}/hls"
                    )

                # Move files from old block path to new block path (rename folder)
                block_files = list_directory(old_copied_block_path)
                original_file_id = new_block_content.get('file_id')
                file_id_matched = False
                if block_files:
                    for filename in block_files:
                        old_file_key = f"{old_copied_block_path}/{filename}"
                        # Generate new file ID
                        new_file_id = str(uuid4())
                        file_stem, file_ext = (
                            filename.rsplit('.', 1) if '.' in filename else (filename, '')
                        )
                        new_filename = f"block_{new_file_id}.{file_ext}" if file_ext else f"block_{new_file_id}"
                        new_file_key = f"{new_block_path_str}/{new_filename}"

                        # Copy file to new location
                        _copy_storage_file(old_file_key, new_file_key)
                        # Delete old file
                        _delete_storage_file(old_file_key)

                        # Update file reference in block content. A
                        # block folder can hold more than one file, so
                        # only the file the block points at replaces it.
                        if file_stem == original_file_id:
                            new_block_content['file_id'] = f"block_{new_file_id}"
                            file_id_matched = True
                        elif 'file_id' in new_block_content and not file_id_matched:
                            new_block_content['file_id'] = f"block_{new_file_id}"
                        if file_stem:
                            content_ref_map[file_stem] = f"block_{new_file_id}"

                # Nothing references the old block id in the copy; drop
                # what's left under it (emptied folder, HLS renditions).
                _delete_storage_directory(old_copied_block_path)

            new_block = Block(
                block_type=original_block.block_type,
                content=new_block_content,
                org_id=org_id,
                course_id=new_course_id,
                chapter_id=new_chapter_id,
                activity_id=new_activity.id,
                block_uuid=new_block_uuid,
                creation_date=str(datetime.now()),
                update_date=str(datetime.now()),
            )

            db_session.add(new_block)

    # Point the activity content at the copied activity, blocks and files
    if new_content:
        new_activity.content = _replace_uuids_in_content(new_content, content_ref_map)
        db_session.add(new_activity)

    if original_activity.activity_type.value == "TYPE_ASSIGNMENT":
        await _clone_assignment(
            db_session, original_activity, new_activity,
            new_activity_path=new_activity_path, new_course_id=new_course_id, new_chapter_id=new_chapter_id,
            org_id=org_id, published=published,
        )

    return new_activity


async def _clone_assignment(
    db_session: AsyncSession,
    original_activity,
    new_activity,
    *,
    new_activity_path: str,
    new_course_id: int,
    new_chapter_id: int,
    org_id: int,
    published: bool | None,
) -> None:
    """The copy of an assignment activity gets its own assignment and tasks
    (settings, rubric, answer keys and files), never learners' submissions.
    The activity's files were copied already; the folders named after the
    assignment and its tasks are renamed to the copies' ids."""
    from src.db.courses.assignments import Assignment, AssignmentTask

    original = (await db_session.execute(
        select(Assignment).where(Assignment.activity_id == original_activity.id)
    )).scalars().first()
    if original is None:
        return
    now = str(datetime.now())
    new_uuid = f"assignment_{uuid4()}"
    data = original.model_dump(exclude={"id", "assignment_uuid", "creation_date", "update_date"})
    data.update(
        org_id=org_id, course_id=new_course_id, chapter_id=new_chapter_id, activity_id=new_activity.id,
        published=original.published if published is None else published,
    )
    copy = Assignment(**data, assignment_uuid=new_uuid, creation_date=now, update_date=now)
    db_session.add(copy)
    await db_session.flush()

    old_root = f"{new_activity_path}/assignments/{original.assignment_uuid}"
    new_root = f"{new_activity_path}/assignments/{new_uuid}"
    tasks = (await db_session.execute(
        select(AssignmentTask).where(AssignmentTask.assignment_id == original.id)
    )).scalars().all()
    task_ids: dict[str, str] = {}
    for task in tasks:
        new_task_uuid = f"assignmenttask_{uuid4()}"
        task_ids[task.assignment_task_uuid] = new_task_uuid
        values = task.model_dump(exclude={"id", "assignment_task_uuid", "creation_date", "update_date"})
        values.update(
            assignment_id=copy.id, org_id=org_id, course_id=new_course_id,
            chapter_id=new_chapter_id, activity_id=new_activity.id,
        )
        db_session.add(AssignmentTask(**values, assignment_task_uuid=new_task_uuid, creation_date=now, update_date=now))
        _copy_storage_directory(f"{old_root}/tasks/{task.assignment_task_uuid}", f"{new_root}/tasks/{new_task_uuid}")
    _copy_storage_directory(f"{old_root}/solution", f"{new_root}/solution")
    _delete_storage_directory(old_root)
    if copy.ai_grading_task_instructions:
        copy.ai_grading_task_instructions = {
            task_ids.get(k, k): v for k, v in copy.ai_grading_task_instructions.items()
        }
        db_session.add(copy)


async def clone_course(
    request: Request,
    course_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
) -> CourseRead:
    """
    Clone a course with all its chapters, activities, blocks, and files.

    This creates a complete copy of the course including:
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
    """
    import os
    from src.services.courses.transfer.storage_utils import (
        is_s3_enabled,
        file_exists,
    )
    from collections import defaultdict
    from src.db.courses.chapters import Chapter
    from src.db.courses.activities import Activity
    from src.db.courses.blocks import Block
    from src.db.courses.course_chapters import CourseChapter
    from src.db.courses.chapter_activities import ChapterActivity

    # Get the original course
    statement = select(Course).where(Course.course_uuid == course_uuid)
    original_course = (await db_session.execute(statement)).scalars().first()

    if not original_course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # RBAC check - cloning copies drafts, paid/locked content and quiz answers,
    # so require edit rights on the source (same bar as export).
    await check_resource_access(request, db_session, current_user, original_course.course_uuid, AccessAction.UPDATE)

    # Also check if user can create courses
    await check_resource_access(request, db_session, current_user, "course_x", AccessAction.CREATE)

    # SECURITY: The clone is written into the ORIGINAL course's org. READ access
    # to that course can come from it simply being public, and the "course_x"
    # create check is not bound to a concrete org. Without an explicit membership
    # check, a user from org A who can merely view a public course in org B could
    # clone it (with all its content + files) into org B and make themselves its
    # creator. Require membership in the target org, consistent with create_course.
    await require_org_create_permission(current_user, original_course.org_id, db_session, "courses")

    # Usage check for creating new course
    await check_limits_with_usage("courses", original_course.org_id, db_session)

    # Get organization for file operations
    org_statement = select(Organization).where(Organization.id == original_course.org_id)
    org = (await db_session.execute(org_statement)).scalars().first()

    if not org:
        raise HTTPException(
            status_code=404,
            detail="Organization not found",
        )

    # Create new course UUID
    new_course_uuid = str(f"course_{uuid4()}")

    # Create the new course
    new_course = Course(
        org_id=original_course.org_id,
        name=f"{original_course.name} (Copy)",
        description=original_course.description,
        about=original_course.about,
        learnings=original_course.learnings,
        tags=original_course.tags,
        thumbnail_type=original_course.thumbnail_type,
        thumbnail_image="",
        thumbnail_video="",
        public=False,  # Cloned courses start as private
        published=False,  # Cloned courses start as unpublished
        open_to_contributors=False,
        course_uuid=new_course_uuid,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
        seo=original_course.seo,
        extra_metadata=original_course.extra_metadata,
    )

    # Copy thumbnail files if they exist
    content_base = "content/orgs"
    original_course_path = f"{content_base}/{org.org_uuid}/courses/{original_course.course_uuid}"
    new_course_path = f"{content_base}/{org.org_uuid}/courses/{new_course_uuid}"

    # Create new course directory and thumbnails subdirectory (needed for local filesystem)
    if not is_s3_enabled():
        os.makedirs(f"{new_course_path}/thumbnails", exist_ok=True)

    # Copy thumbnail image if exists (thumbnails are in a subdirectory)
    if original_course.thumbnail_image and _is_bare_filename(original_course.thumbnail_image):
        original_thumbnail_path = f"{original_course_path}/thumbnails/{original_course.thumbnail_image}"
        if file_exists(original_thumbnail_path):
            new_thumbnail_name = f"{new_course_uuid}_thumbnail_{uuid4()}.{original_course.thumbnail_image.split('.')[-1]}"
            new_thumbnail_path = f"{new_course_path}/thumbnails/{new_thumbnail_name}"
            _copy_storage_file(original_thumbnail_path, new_thumbnail_path)
            new_course.thumbnail_image = new_thumbnail_name

    # Copy thumbnail video if exists (also in thumbnails subdirectory)
    if original_course.thumbnail_video and _is_bare_filename(original_course.thumbnail_video):
        original_video_path = f"{original_course_path}/thumbnails/{original_course.thumbnail_video}"
        if file_exists(original_video_path):
            new_video_name = f"{new_course_uuid}_thumbnail_{uuid4()}.{original_course.thumbnail_video.split('.')[-1]}"
            new_video_path = f"{new_course_path}/thumbnails/{new_video_name}"
            _copy_storage_file(original_video_path, new_video_path)
            new_course.thumbnail_video = new_video_name

    # Insert new course
    db_session.add(new_course)
    await db_session.flush()  # Get new_course.id without committing
    await db_session.refresh(new_course)

    # Make current user the creator
    if isinstance(current_user, APITokenUser):
        author_user_id = current_user.created_by_user_id
    else:
        author_user_id = current_user.id

    resource_author = ResourceAuthor(
        resource_uuid=new_course.course_uuid,
        user_id=author_user_id,
        authorship=ResourceAuthorshipEnum.CREATOR,
        authorship_status=ResourceAuthorshipStatusEnum.ACTIVE,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db_session.add(resource_author)
    await db_session.flush()

    # Get original chapters with order
    statement = (
        select(Chapter, CourseChapter)
        .join(CourseChapter, Chapter.id == CourseChapter.chapter_id)
        .where(CourseChapter.course_id == original_course.id)
        .order_by(CourseChapter.order)
    )
    chapter_results = (await db_session.execute(statement)).all()

    # Pre-fetch all activities for every chapter in one query to avoid N+1
    _original_chapter_ids = [ch.id for ch, _ in chapter_results]
    _all_act_results = (await db_session.execute(
        select(Activity, ChapterActivity)
        .join(ChapterActivity, Activity.id == ChapterActivity.activity_id)
        .where(ChapterActivity.chapter_id.in_(_original_chapter_ids))
        .order_by(ChapterActivity.order)
    )).all()
    _activities_by_chapter: dict = defaultdict(list)
    for _act, _ca in _all_act_results:
        _activities_by_chapter[_ca.chapter_id].append((_act, _ca))

    # Pre-fetch all blocks for TYPE_DYNAMIC activities in one query to avoid N+1
    _dynamic_activity_ids = [
        _act.id for _act, _ in _all_act_results
        if _act.activity_type.value == "TYPE_DYNAMIC"
    ]
    if _dynamic_activity_ids:
        _all_blocks = (await db_session.execute(
            select(Block).where(Block.activity_id.in_(_dynamic_activity_ids))
        )).scalars().all()
        _blocks_by_activity: dict = defaultdict(list)
        for _blk in _all_blocks:
            _blocks_by_activity[_blk.activity_id].append(_blk)
    else:
        _blocks_by_activity = {}

    # Map old chapter IDs to new chapters
    chapter_id_map = {}

    for original_chapter, course_chapter in chapter_results:
        new_chapter_uuid = f"chapter_{uuid4()}"

        new_chapter = Chapter(
            name=original_chapter.name,
            description=original_chapter.description,
            thumbnail_image=original_chapter.thumbnail_image,
            chapter_uuid=new_chapter_uuid,
            org_id=original_course.org_id,
            course_id=new_course.id,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
            extra_metadata=original_chapter.extra_metadata,
        )

        db_session.add(new_chapter)
        await db_session.flush()  # Get new_chapter.id without committing

        chapter_id_map[original_chapter.id] = new_chapter.id

        # Create CourseChapter link
        new_course_chapter = CourseChapter(
            course_id=new_course.id,
            chapter_id=new_chapter.id,
            org_id=original_course.org_id,
            order=course_chapter.order,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        db_session.add(new_course_chapter)

        # Use pre-fetched activities (already ordered by ChapterActivity.order)
        activity_results = _activities_by_chapter.get(original_chapter.id, [])

        for original_activity, chapter_activity in activity_results:
            await clone_activity(
                db_session,
                original_activity,
                _blocks_by_activity.get(original_activity.id, []),
                org_uuid=org.org_uuid,
                org_id=original_course.org_id,
                source_course_path=original_course_path,
                new_course_uuid=new_course_uuid,
                new_course_path=new_course_path,
                new_course_id=new_course.id,
                new_chapter_id=new_chapter.id,
                order=chapter_activity.order,
            )

    # Single commit for all chapters, activities, blocks, and links
    await db_session.commit()
    await enqueue_course(new_course.id, db_session)

    # Increase feature usage for the new course
    await increase_feature_usage("courses", new_course.org_id, db_session)

    await track(
        event_name=analytics_events.COURSE_CREATED,
        org_id=new_course.org_id,
        user_id=author_user_id,
        properties={"course_uuid": new_course.course_uuid, "source": "clone"},
    )

    # Get course authors with their roles
    authors_statement = (
        select(ResourceAuthor, User)
        .join(User, ResourceAuthor.user_id == User.id)
        .where(ResourceAuthor.resource_uuid == new_course.course_uuid)
        .order_by(ResourceAuthor.id.asc())
    )
    author_results = (await db_session.execute(authors_statement)).all()

    # Convert to AuthorWithRole objects
    authors = [
        AuthorWithRole(
            user=UserReadAuthor.model_validate(user),
            authorship=resource_author.authorship,
            authorship_status=resource_author.authorship_status,
            creation_date=resource_author.creation_date,
            update_date=resource_author.update_date
        )
        for resource_author, user in author_results
    ]

    course_read = CourseRead(**new_course.model_dump(), authors=authors)
    audit_event(
        request, action="course.cloned", org_id=new_course.org_id, actor=current_user,
        target_type="course", target_id=new_course.course_uuid, target_name=new_course.name,
        details={"source_course_uuid": course_uuid},
    )

    return CourseRead.model_validate(course_read)


async def get_course_user_rights(
    request: Request,
    course_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
) -> dict:
    """
    Get detailed user rights for a specific course.
    
    This function returns comprehensive rights information that can be used
    by the UI to enable/disable features based on user permissions.
    
    SECURITY NOTES:
    - Returns rights based on course ownership and user roles
    - Includes both course-level and content-level permissions
    - Safe to expose to UI as it only returns permission information
    """
    # Check if course exists
    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # API tokens report rights under their creator's identity.
    rights_acting_user_id = resolve_acting_user_id(current_user)

    # Initialize rights object
    rights = {
        "course_uuid": course_uuid,
        "user_id": rights_acting_user_id,
        "is_anonymous": rights_acting_user_id == 0,
        "permissions": {
            "read": False,
            "create": False,
            "update": False,
            "delete": False,
            "create_content": False,
            "update_content": False,
            "delete_content": False,
            "manage_contributors": False,
            "manage_access": False,
            "grade_assignments": False,
            "mark_activities_done": False,
            "create_certifications": False,
        },
        "ownership": {
            "is_owner": False,
            "is_creator": False,
            "is_maintainer": False,
            "is_contributor": False,
            "authorship_status": None,
        },
        "roles": {
            "is_admin": False,
            "is_maintainer_role": False,
            "is_instructor": False,
            "is_user": False,
        }
    }

    # Handle anonymous users
    if rights_acting_user_id == 0:
        # Anonymous users can only read public courses
        if course.public:
            rights["permissions"]["read"] = True
        return rights

    # Check course ownership
    statement = select(ResourceAuthor).where(
        ResourceAuthor.resource_uuid == course_uuid,
        ResourceAuthor.user_id == rights_acting_user_id
    )
    resource_author = (await db_session.execute(statement)).scalars().first()

    if resource_author:
        rights["ownership"]["authorship_status"] = resource_author.authorship_status

        if resource_author.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE:
            if resource_author.authorship == ResourceAuthorshipEnum.CREATOR:
                rights["ownership"]["is_creator"] = True
                rights["ownership"]["is_owner"] = True
            elif resource_author.authorship == ResourceAuthorshipEnum.MAINTAINER:
                rights["ownership"]["is_maintainer"] = True
                rights["ownership"]["is_owner"] = True
            elif resource_author.authorship == ResourceAuthorshipEnum.CONTRIBUTOR:
                rights["ownership"]["is_contributor"] = True
                rights["ownership"]["is_owner"] = True

    # Check user roles
    from src.security.rbac.rbac import authorization_verify_based_on_org_admin_status
    from src.security.rbac.rbac import authorization_verify_based_on_roles

    # Check admin/maintainer role
    is_admin_or_maintainer = await authorization_verify_based_on_org_admin_status(
        request, rights_acting_user_id, "update", course_uuid, db_session
    )

    if is_admin_or_maintainer:
        rights["roles"]["is_admin"] = True
        rights["roles"]["is_maintainer_role"] = True

    # Check instructor role
    has_instructor_permissions = await authorization_verify_based_on_roles(
        request, rights_acting_user_id, "create", "course_x", db_session
    )

    if has_instructor_permissions:
        rights["roles"]["is_instructor"] = True

    # Check user role (basic permissions)
    has_user_permissions = await authorization_verify_based_on_roles(
        request, rights_acting_user_id, "read", course_uuid, db_session
    )

    if has_user_permissions:
        rights["roles"]["is_user"] = True

    # Determine permissions based on ownership and roles
    is_course_owner = rights["ownership"]["is_owner"]
    is_admin = rights["roles"]["is_admin"]
    is_maintainer_role = rights["roles"]["is_maintainer_role"]
    is_instructor = rights["roles"]["is_instructor"]

    # READ permissions
    if course.public or is_course_owner or is_admin or is_maintainer_role or is_instructor or has_user_permissions:
        rights["permissions"]["read"] = True

    # CREATE permissions (course creation)
    if is_instructor or is_admin or is_maintainer_role:
        rights["permissions"]["create"] = True

    # UPDATE permissions (course-level updates)
    if is_course_owner or is_admin or is_maintainer_role:
        rights["permissions"]["update"] = True

    # DELETE permissions (course deletion). Contributors edit the course but
    # can't delete it; delete_course refuses them too.
    can_delete_as_author = rights["ownership"]["is_creator"] or rights["ownership"]["is_maintainer"]
    if can_delete_as_author or is_admin or is_maintainer_role:
        rights["permissions"]["delete"] = True

    # CONTENT CREATION permissions (activities, assignments, chapters, etc.)
    if is_course_owner or is_admin or is_maintainer_role:
        rights["permissions"]["create_content"] = True

    # CONTENT UPDATE permissions
    if is_course_owner or is_admin or is_maintainer_role:
        rights["permissions"]["update_content"] = True

    # CONTENT DELETE permissions
    if is_course_owner or is_admin or is_maintainer_role:
        rights["permissions"]["delete_content"] = True

    # CONTRIBUTOR MANAGEMENT permissions
    if is_course_owner or is_admin or is_maintainer_role:
        rights["permissions"]["manage_contributors"] = True

    # ACCESS MANAGEMENT permissions (public, open_to_contributors)
    if (rights["ownership"]["is_creator"] or rights["ownership"]["is_maintainer"] or
        is_admin or is_maintainer_role):
        rights["permissions"]["manage_access"] = True

    # GRADING permissions
    if is_course_owner or is_admin or is_maintainer_role:
        rights["permissions"]["grade_assignments"] = True

    # ACTIVITY MARKING permissions
    if is_course_owner or is_admin or is_maintainer_role:
        rights["permissions"]["mark_activities_done"] = True

    # CERTIFICATION permissions
    if is_course_owner or is_admin or is_maintainer_role:
        rights["permissions"]["create_certifications"] = True

    return rights
