from typing import List
from uuid import uuid4
from sqlmodel import select, or_, and_, func
from sqlmodel.ext.asyncio.session import AsyncSession
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.organizations import Organization
from src.db.roles import Role
from src.db.user_organizations import UserOrganization
from src.security.features_utils.usage import (
    check_limits_with_usage,
    check_feature_access,
    decrease_feature_usage,
    increase_feature_usage,
)
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.db.users import PublicUser, AnonymousUser, User, UserReadAuthor, APITokenUser
from src.security.api_token_utils import require_token_content_read
from src.security.auth import resolve_acting_user_id
from src.security.org_auth import require_org_create_permission
from src.db.podcasts.podcasts import (
    Podcast,
    PodcastCreate,
    PodcastRead,
    PodcastUpdate,
    PodcastReadWithEpisodeCount,
    AuthorWithRole,
)
from src.db.podcasts.episodes import PodcastEpisode
from src.security.rbac.rbac import (
    authorization_verify_based_on_org_admin_status,
)
from src.security.rbac import (
    check_resource_access,
    AccessAction,
)
from src.security.rbac.constants import ADMIN_OR_MAINTAINER_ROLE_IDS
from src.security.rbac.listing import assigned_items_clause
from src.security.backoffice import is_user_backoffice_staff
from src.services.podcasts.thumbnails import upload_podcast_thumbnail
from fastapi import HTTPException, Request, UploadFile, status
from datetime import datetime


async def _is_podcasts_feature_enabled(org_id: int, db_session: AsyncSession) -> bool:
    """Check if podcasts feature is enabled for the organization."""
    from src.security.features_utils.resolve import resolve_feature

    from src.services.orgs.org_config_lookup import get_session_org_config

    org_config = await get_session_org_config(db_session, org_id)

    if org_config is None:
        return False

    resolved = resolve_feature("podcasts", org_config.config or {}, org_id)
    return resolved["enabled"]


async def _user_can_view_unpublished_podcast(
    request: Request,
    podcast: Podcast,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
) -> bool:
    """
    Check if the user has permission to view an unpublished podcast.

    Users can view unpublished podcasts if they are:
    1. A resource author (creator, maintainer, or contributor) of the podcast
    2. An admin or maintainer in the organization
    3. A member of a UserGroup that has access to the podcast
    """
    # Anonymous users cannot view unpublished podcasts
    if isinstance(current_user, AnonymousUser):
        return False

    acting_user_id = resolve_acting_user_id(current_user)

    # Backoffice staff can always view unpublished podcasts
    if await is_user_backoffice_staff(acting_user_id, db_session):
        return True

    # Check if user is a resource author of this podcast
    author_statement = select(ResourceAuthor).where(
        ResourceAuthor.resource_uuid == podcast.podcast_uuid,
        ResourceAuthor.user_id == acting_user_id,
        ResourceAuthor.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE
    )
    is_author = (await db_session.execute(author_statement)).scalars().first()
    if is_author:
        return True

    # Check if user has admin/maintainer role in the organization
    role_statement = (
        select(Role)
        .join(UserOrganization)
        .where(UserOrganization.org_id == podcast.org_id)
        .where(UserOrganization.user_id == acting_user_id)
    )
    user_roles = (await db_session.execute(role_statement)).scalars().all()
    for role in user_roles:
        if role.id in ADMIN_OR_MAINTAINER_ROLE_IDS:  # Admin or Maintainer role IDs
            return True

    # Check if user is a member of a UserGroup that has access to this podcast
    usergroup_stmt = select(UserGroupResource).where(
        UserGroupResource.resource_uuid == podcast.podcast_uuid
    )
    usergroup_resources = (await db_session.execute(usergroup_stmt)).scalars().all()

    if usergroup_resources:
        usergroup_ids = [ugr.usergroup_id for ugr in usergroup_resources]
        membership_stmt = select(UserGroupUser).where(
            UserGroupUser.usergroup_id.in_(usergroup_ids),
            UserGroupUser.user_id == acting_user_id
        )
        membership = (await db_session.execute(membership_stmt)).scalars().first()
        if membership:
            return True

    return False


async def get_podcast(
    request: Request,
    podcast_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
):
    statement = select(Podcast).where(Podcast.podcast_uuid == podcast_uuid)
    podcast = (await db_session.execute(statement)).scalars().first()

    if not podcast:
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # Check if podcasts feature is enabled for this organization
    if not await _is_podcasts_feature_enabled(podcast.org_id, db_session):
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, podcast.podcast_uuid, AccessAction.READ)

    # Check if podcast is published - unpublished podcasts require special permission
    if not podcast.published:
        can_view_unpublished = await _user_can_view_unpublished_podcast(
            request, podcast, current_user, db_session
        )
        if not can_view_unpublished:
            raise HTTPException(
                status_code=404,
                detail="Podcast not found",
            )

    # Get podcast authors with their roles
    authors_statement = (
        select(ResourceAuthor, User)
        .join(User, ResourceAuthor.user_id == User.id)
        .where(ResourceAuthor.resource_uuid == podcast.podcast_uuid)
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

    podcast = PodcastRead(**podcast.model_dump(), authors=authors)

    return podcast


async def get_podcast_meta(
    request: Request,
    podcast_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> dict:
    """Get podcast with episodes list."""
    from src.services.podcasts.episodes import get_episodes_by_podcast

    # Get podcast with authors in a single query using joins
    podcast_statement = (
        select(Podcast, ResourceAuthor, User)
        .outerjoin(ResourceAuthor, ResourceAuthor.resource_uuid == Podcast.podcast_uuid)
        .outerjoin(User, ResourceAuthor.user_id == User.id)
        .where(Podcast.podcast_uuid == podcast_uuid)
        .order_by(ResourceAuthor.id.asc())
    )
    results = (await db_session.execute(podcast_statement)).all()

    if not results:
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # Extract podcast and authors from results
    podcast = results[0][0]  # First result's Podcast
    author_results = [(ra, u) for _, ra, u in results if ra is not None and u is not None]

    # Check if podcasts feature is enabled for this organization
    if not await _is_podcasts_feature_enabled(podcast.org_id, db_session):
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, podcast.podcast_uuid, AccessAction.READ)

    # Check if user can view unpublished content
    can_view_unpublished = await _user_can_view_unpublished_podcast(
        request, podcast, current_user, db_session
    )

    # Check if podcast is published - unpublished podcasts require special permission
    if not podcast.published and not can_view_unpublished:
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # Get podcast episodes (include unpublished for authorized users)
    episodes = await get_episodes_by_podcast(
        request, podcast.id, db_session, current_user, include_unpublished=can_view_unpublished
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

    # Create response
    podcast_read = PodcastRead(
        **podcast.model_dump(),
        authors=authors,
    )

    return {
        "podcast": podcast_read,
        "episodes": episodes
    }


def accessible_podcast_ids_query(acting_user_id: int):
    """IDs of the podcasts a signed-in, non-admin user may see in a listing.

    Shared by the podcast list/count endpoints and search so the three can't
    drift apart. A podcast is visible when it is:
    1. published and public;
    2. published, not linked to any UserGroup, and the user is a member of
       its org (org-wide content);
    3. published and linked to a UserGroup the user belongs to;
    4. authored by the user with an ACTIVE authorship (including unpublished).
       Pending or inactive authorships grant nothing.
    """
    return (
        select(Podcast.id)
        .outerjoin(UserGroupResource, UserGroupResource.resource_uuid == Podcast.podcast_uuid)
        .outerjoin(UserGroupUser, and_(
            UserGroupUser.usergroup_id == UserGroupResource.usergroup_id,
            UserGroupUser.user_id == acting_user_id
        ))
        .outerjoin(ResourceAuthor, and_(
            ResourceAuthor.resource_uuid == Podcast.podcast_uuid,
            ResourceAuthor.user_id == acting_user_id,
            ResourceAuthor.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE,
        ))
        .where(or_(
            and_(Podcast.published == True, Podcast.public == True),
            and_(
                Podcast.published == True,
                UserGroupResource.resource_uuid.is_(None),
                select(UserOrganization.id).where(
                    UserOrganization.user_id == acting_user_id,
                    UserOrganization.org_id == Podcast.org_id,
                ).exists(),
            ),
            # Drafts stay with authors and admins: the RBAC read check only
            # lets UserGroup members open a podcast once it is published.
            and_(Podcast.published == True, UserGroupUser.user_id == acting_user_id),
            ResourceAuthor.user_id == acting_user_id,
        ))
    )


def _require_token_podcast_listing(current_user: APITokenUser, org_id: int) -> None:
    """API tokens list podcasts through their own ``podcasts.action_read`` and
    only in their own org, never through their creator's role."""
    if current_user.org_id != org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API token cannot access resources outside its organization",
        )
    require_token_content_read(current_user, "podcasts")


async def get_podcasts_orgslug(
    request: Request,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    org_slug: str,
    db_session: AsyncSession,
    page: int = 1,
    limit: int = 10,
    include_unpublished: bool = False,
    assigned_only: bool = False,
) -> List[PodcastReadWithEpisodeCount]:
    offset = (page - 1) * limit

    # Get organization
    org_statement = select(Organization).where(Organization.slug == org_slug)
    org = (await db_session.execute(org_statement)).scalars().first()
    if not org:
        return []

    # Check if podcasts feature is enabled for this organization
    if not await _is_podcasts_feature_enabled(org.id, db_session):
        return []

    acting_user_id = resolve_acting_user_id(current_user)
    is_token = isinstance(current_user, APITokenUser)
    if is_token:
        _require_token_podcast_listing(current_user, org.id)

    # Check if user can view unpublished podcasts (must be admin/editor in org)
    can_view_unpublished = False
    if is_token:
        # podcasts.action_read already reads every podcast of the token's org.
        can_view_unpublished = include_unpublished
    elif include_unpublished and not isinstance(current_user, AnonymousUser):
        # Backoffice staff can always view unpublished podcasts
        if await is_user_backoffice_staff(acting_user_id, db_session):
            can_view_unpublished = True
        else:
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
    query = (
        select(Podcast)
        .join(Organization)
        .where(Organization.slug == org_slug)
    )

    if isinstance(current_user, AnonymousUser):
        # For anonymous users, only show public AND published podcasts
        query = query.where(Podcast.public == True, Podcast.published == True)
    elif is_token:
        if not can_view_unpublished:
            query = query.where(Podcast.published == True)
    else:
        # For authenticated users with admin access viewing dashboard, show all podcasts
        if can_view_unpublished:
            pass
        else:
            query = query.where(Podcast.id.in_(accessible_podcast_ids_query(acting_user_id)))

    # A token acts through its own rights and is never assigned anything.
    if assigned_only and not is_token:
        if isinstance(current_user, AnonymousUser):
            return []
        assigned = await assigned_items_clause(
            acting_user_id, org.id, "podcasts", Podcast.podcast_uuid, Podcast.published, db_session
        )
        if assigned is not None:
            query = query.where(assigned)

    # Apply ordering and pagination
    query = query.order_by(Podcast.creation_date.desc()).offset(offset).limit(limit).distinct()

    podcasts = (await db_session.execute(query)).scalars().all()

    if not podcasts:
        return []

    # Get all podcast UUIDs
    podcast_uuids = [podcast.podcast_uuid for podcast in podcasts]
    podcast_ids = [podcast.id for podcast in podcasts]

    # Fetch all authors for all podcasts in a single query
    authors_query = (
        select(ResourceAuthor, User)
        .join(User, ResourceAuthor.user_id == User.id)
        .where(ResourceAuthor.resource_uuid.in_(podcast_uuids))
        .order_by(ResourceAuthor.id.asc())
    )

    author_results = (await db_session.execute(authors_query)).all()

    # Create a dictionary mapping podcast_uuid to list of authors
    podcast_authors = {}
    for resource_author, user in author_results:
        if resource_author.resource_uuid not in podcast_authors:
            podcast_authors[resource_author.resource_uuid] = []
        podcast_authors[resource_author.resource_uuid].append(
            AuthorWithRole(
                user=UserReadAuthor.model_validate(user),
                authorship=resource_author.authorship,
                authorship_status=resource_author.authorship_status,
                creation_date=resource_author.creation_date,
                update_date=resource_author.update_date
            )
        )

    # Get episode counts for all podcasts
    episode_count_query = (
        select(PodcastEpisode.podcast_id, func.count(PodcastEpisode.id))
        .where(PodcastEpisode.podcast_id.in_(podcast_ids))
        .group_by(PodcastEpisode.podcast_id)
    )
    episode_counts = {podcast_id: count for podcast_id, count in (await db_session.execute(episode_count_query)).all()}

    # Create PodcastReadWithEpisodeCount objects with authors
    podcast_reads = []
    for podcast in podcasts:
        podcast_read = PodcastReadWithEpisodeCount.model_validate({
            "id": podcast.id or 0,
            "org_id": podcast.org_id,
            "name": podcast.name,
            "description": podcast.description or "",
            "about": podcast.about or "",
            "tags": podcast.tags or "",
            "thumbnail_image": podcast.thumbnail_image or "",
            "public": podcast.public,
            "published": podcast.published,
            "podcast_uuid": podcast.podcast_uuid,
            "creation_date": podcast.creation_date,
            "update_date": podcast.update_date,
            "authors": podcast_authors.get(podcast.podcast_uuid, []),
            "episode_count": episode_counts.get(podcast.id, 0)
        })
        podcast_reads.append(podcast_read)

    return podcast_reads


async def get_podcasts_count_orgslug(
    request: Request,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    org_slug: str,
    db_session: AsyncSession,
) -> int:
    """Get total count of podcasts for an organization (respecting visibility rules)"""
    count_acting_user_id = resolve_acting_user_id(current_user)

    query = (
        select(func.count(Podcast.id.distinct()))
        .join(Organization)
        .where(Organization.slug == org_slug)
    )

    if isinstance(current_user, AnonymousUser):
        # For anonymous users, only count public AND published podcasts
        query = query.where(Podcast.public == True, Podcast.published == True)
    elif isinstance(current_user, APITokenUser):
        org_id = (await db_session.execute(
            select(Organization.id).where(Organization.slug == org_slug)
        )).scalars().first()
        if org_id is None:
            return 0
        _require_token_podcast_listing(current_user, org_id)
        query = query.where(Podcast.published == True)
    elif await is_user_backoffice_staff(count_acting_user_id, db_session):
        # Backoffice staff see all podcasts (no additional filter)
        pass
    else:
        query = query.where(Podcast.id.in_(accessible_podcast_ids_query(count_acting_user_id)))

    count = (await db_session.execute(query)).scalar_one()
    return count


async def create_podcast(
    request: Request,
    org_id: int,
    podcast_object: PodcastCreate,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
    thumbnail_file: UploadFile | None = None,
):
    """Create a new podcast"""
    podcast = Podcast.model_validate(podcast_object)

    # SECURITY: Check if user has permission to create podcasts
    await check_resource_access(request, db_session, current_user, "podcast_x", AccessAction.CREATE)
    await require_org_create_permission(current_user, org_id, db_session, "podcasts")

    # Check plan access (podcasts require standard+ plan)
    await check_feature_access("podcasts", org_id, db_session)

    # Usage check (also checks if feature is enabled)
    await check_limits_with_usage("podcasts", org_id, db_session)

    # Complete podcast object
    podcast.org_id = org_id

    # Get org uuid
    org_statement = select(Organization).where(Organization.id == org_id)
    org = (await db_session.execute(org_statement)).scalars().first()

    podcast.podcast_uuid = str(f"podcast_{uuid4()}")
    podcast.creation_date = str(datetime.now())
    podcast.update_date = str(datetime.now())

    # Upload thumbnail
    if thumbnail_file and thumbnail_file.filename:
        name_in_disk = await upload_podcast_thumbnail(
            thumbnail_file, org.org_uuid, podcast.podcast_uuid
        )
        podcast.thumbnail_image = name_in_disk
    else:
        podcast.thumbnail_image = ""

    # Insert podcast
    db_session.add(podcast)
    await db_session.commit()
    await db_session.refresh(podcast)

    # SECURITY: Make the user the creator of the podcast
    if isinstance(current_user, APITokenUser):
        author_user_id = current_user.created_by_user_id
    else:
        author_user_id = current_user.id

    resource_author = ResourceAuthor(
        resource_uuid=podcast.podcast_uuid,
        user_id=author_user_id,
        authorship=ResourceAuthorshipEnum.CREATOR,
        authorship_status=ResourceAuthorshipStatusEnum.ACTIVE,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )

    # Insert podcast author
    db_session.add(resource_author)
    await db_session.commit()
    await db_session.refresh(resource_author)

    # Get podcast authors with their roles
    authors_statement = (
        select(ResourceAuthor, User)
        .join(User, ResourceAuthor.user_id == User.id)
        .where(ResourceAuthor.resource_uuid == podcast.podcast_uuid)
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

    # Feature usage
    await increase_feature_usage("podcasts", podcast.org_id, db_session)

    podcast_data = {key: getattr(podcast, key) for key in podcast.model_fields}
    return PodcastRead.model_validate({**podcast_data, "authors": authors})


async def update_podcast_thumbnail(
    request: Request,
    podcast_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
    thumbnail_file: UploadFile | None = None,
):
    statement = select(Podcast).where(Podcast.podcast_uuid == podcast_uuid)
    podcast = (await db_session.execute(statement)).scalars().first()

    name_in_disk = None

    if not podcast:
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, podcast.podcast_uuid, AccessAction.UPDATE)
    # Same plan gate as creating a podcast
    await check_feature_access("podcasts", podcast.org_id, db_session)

    # Get org uuid
    org_statement = select(Organization).where(Organization.id == podcast.org_id)
    org = (await db_session.execute(org_statement)).scalars().first()

    # Upload thumbnail
    if thumbnail_file and thumbnail_file.filename:
        name_in_disk = await upload_podcast_thumbnail(
            thumbnail_file, org.org_uuid, podcast.podcast_uuid
        )

    # Update podcast
    if name_in_disk:
        podcast.thumbnail_image = name_in_disk
    else:
        raise HTTPException(
            status_code=500,
            detail="Issue with thumbnail upload",
        )

    # Complete the podcast object
    podcast.update_date = str(datetime.now())

    db_session.add(podcast)
    await db_session.commit()
    await db_session.refresh(podcast)

    # Get podcast authors with their roles
    authors_statement = (
        select(ResourceAuthor, User)
        .join(User, ResourceAuthor.user_id == User.id)
        .where(ResourceAuthor.resource_uuid == podcast.podcast_uuid)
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

    podcast = PodcastRead(**podcast.model_dump(), authors=authors)

    return podcast


async def update_podcast(
    request: Request,
    podcast_object: PodcastUpdate,
    podcast_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
):
    """Update a podcast"""
    statement = select(Podcast).where(Podcast.podcast_uuid == podcast_uuid)
    podcast = (await db_session.execute(statement)).scalars().first()

    if not podcast:
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # SECURITY: Require podcast ownership or admin role for updating podcasts
    await check_resource_access(request, db_session, current_user, podcast.podcast_uuid, AccessAction.UPDATE)
    # Same plan gate as creating a podcast
    await check_feature_access("podcasts", podcast.org_id, db_session)

    # SECURITY: Additional checks for sensitive access control fields
    sensitive_fields_updated = []

    if podcast_object.public is not None:
        sensitive_fields_updated.append("public")
    if podcast_object.published is not None:
        sensitive_fields_updated.append("published")

    if sensitive_fields_updated:
        # Resolve to the token's creator for API-token callers so ownership /
        # admin checks run against a real user_id (tokens have id=0).
        acting_user_id = resolve_acting_user_id(current_user)

        statement = select(ResourceAuthor).where(
            ResourceAuthor.resource_uuid == podcast_uuid,
            ResourceAuthor.user_id == acting_user_id
        )
        resource_author = (await db_session.execute(statement)).scalars().first()

        is_podcast_owner = False
        if resource_author:
            if ((resource_author.authorship == ResourceAuthorshipEnum.CREATOR) or
                (resource_author.authorship == ResourceAuthorshipEnum.MAINTAINER)) and \
                resource_author.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE:
                is_podcast_owner = True

        is_admin_or_maintainer = await authorization_verify_based_on_org_admin_status(
            request, acting_user_id, "update", podcast_uuid, db_session
        )

        if not (is_podcast_owner or is_admin_or_maintainer):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"You must be the podcast owner (CREATOR or MAINTAINER) or have admin role to change access settings: {', '.join(sensitive_fields_updated)}",
            )

    # Update only the fields that were passed in
    # Skip empty strings for the thumbnail field to prevent accidental clearing
    # (PodcastUpdate.thumbnail_image defaults to "", not None, so an unchanged
    # value would otherwise wipe the existing thumbnail on every partial update).
    file_fields = {"thumbnail_image"}
    for var, value in vars(podcast_object).items():
        if value is not None:
            if var in file_fields and value == "":
                continue
            setattr(podcast, var, value)

    # Complete the podcast object
    podcast.update_date = str(datetime.now())

    db_session.add(podcast)
    await db_session.commit()
    await db_session.refresh(podcast)

    # Get podcast authors with their roles
    authors_statement = (
        select(ResourceAuthor, User)
        .join(User, ResourceAuthor.user_id == User.id)
        .where(ResourceAuthor.resource_uuid == podcast.podcast_uuid)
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

    podcast = PodcastRead(**podcast.model_dump(), authors=authors)

    return podcast


async def delete_podcast(
    request: Request,
    podcast_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
):
    statement = select(Podcast).where(Podcast.podcast_uuid == podcast_uuid)
    podcast = (await db_session.execute(statement)).scalars().first()

    if not podcast:
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, podcast.podcast_uuid, AccessAction.DELETE)

    # Feature usage
    await decrease_feature_usage("podcasts", podcast.org_id, db_session)

    # Clean up content files from storage
    from src.db.organizations import Organization
    org_statement = select(Organization).where(Organization.id == podcast.org_id)
    org = (await db_session.execute(org_statement)).scalars().first()
    if org:
        from src.services.courses.transfer.storage_utils import delete_storage_directory
        content_path = f"content/orgs/{org.org_uuid}/podcasts/{podcast_uuid}"
        delete_storage_directory(content_path)

    from src.services.folders.folders import remove_from_folders

    await remove_from_folders(db_session, [podcast.podcast_uuid])
    await db_session.delete(podcast)
    await db_session.commit()

    return {"detail": "Podcast deleted"}


async def get_podcast_user_rights(
    request: Request,
    podcast_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
) -> dict:
    """Get detailed user rights for a specific podcast."""
    statement = select(Podcast).where(Podcast.podcast_uuid == podcast_uuid)
    podcast = (await db_session.execute(statement)).scalars().first()

    if not podcast:
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # API tokens report rights under their creator's identity.
    acting_user_id = resolve_acting_user_id(current_user)

    rights = {
        "podcast_uuid": podcast_uuid,
        "user_id": acting_user_id,
        "is_anonymous": acting_user_id == 0,
        "permissions": {
            "read": False,
            "create": False,
            "update": False,
            "delete": False,
            "create_episodes": False,
            "update_episodes": False,
            "delete_episodes": False,
            "manage_access": False,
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
    if acting_user_id == 0:
        if podcast.public:
            rights["permissions"]["read"] = True
        return rights

    # Check podcast ownership
    statement = select(ResourceAuthor).where(
        ResourceAuthor.resource_uuid == podcast_uuid,
        ResourceAuthor.user_id == acting_user_id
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
    from src.security.rbac.rbac import authorization_verify_based_on_roles

    is_admin_or_maintainer = await authorization_verify_based_on_org_admin_status(
        request, acting_user_id, "update", podcast_uuid, db_session
    )

    if is_admin_or_maintainer:
        rights["roles"]["is_admin"] = True
        rights["roles"]["is_maintainer_role"] = True

    has_instructor_permissions = await authorization_verify_based_on_roles(
        request, acting_user_id, "create", "podcast_x", db_session
    )

    if has_instructor_permissions:
        rights["roles"]["is_instructor"] = True

    has_user_permissions = await authorization_verify_based_on_roles(
        request, acting_user_id, "read", podcast_uuid, db_session
    )

    if has_user_permissions:
        rights["roles"]["is_user"] = True

    # Determine permissions based on ownership and roles
    is_podcast_owner = rights["ownership"]["is_owner"]
    is_admin = rights["roles"]["is_admin"]
    is_maintainer_role = rights["roles"]["is_maintainer_role"]
    is_instructor = rights["roles"]["is_instructor"]

    # READ permissions
    if podcast.public or is_podcast_owner or is_admin or is_maintainer_role or is_instructor or has_user_permissions:
        rights["permissions"]["read"] = True

    # CREATE permissions (podcast creation)
    if is_instructor or is_admin or is_maintainer_role:
        rights["permissions"]["create"] = True

    # UPDATE permissions
    if is_podcast_owner or is_admin or is_maintainer_role:
        rights["permissions"]["update"] = True

    # DELETE permissions
    if is_podcast_owner or is_admin or is_maintainer_role:
        rights["permissions"]["delete"] = True

    # EPISODE permissions
    if is_podcast_owner or is_admin or is_maintainer_role:
        rights["permissions"]["create_episodes"] = True
        rights["permissions"]["update_episodes"] = True
        rights["permissions"]["delete_episodes"] = True

    # ACCESS MANAGEMENT permissions
    if (rights["ownership"]["is_creator"] or rights["ownership"]["is_maintainer"] or
        is_admin or is_maintainer_role):
        rights["permissions"]["manage_access"] = True

    return rights
