from typing import List, Union
from uuid import uuid4
from datetime import datetime
from sqlmodel import select, and_, or_
from sqlmodel.ext.asyncio.session import AsyncSession
from fastapi import HTTPException, Request

from src.db.users import PublicUser, AnonymousUser, APITokenUser
from src.security.auth import resolve_acting_user_id
from src.db.organizations import Organization
from src.db.user_organizations import UserOrganization
from src.db.courses.courses import Course
from src.security.org_auth import require_org_create_permission, require_org_role_permission
from src.security.backoffice import is_user_backoffice_staff
from src.db.communities.communities import (
    PUBLIC_POSTING_DEFAULTS,
    Community,
    CommunityCreate,
    CommunityRead,
    CommunityUpdate,
)
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.services.communities.access import require_community_participant
from src.security.api_token_utils import require_token_content_read
from src.security.rbac import (
    check_resource_access,
    AccessAction,
    authorization_verify_if_user_is_anon,
    authorization_verify_based_on_org_admin_status,
    authorization_verify_based_on_roles,
)


def community_read(community: Community, include_moderation_words: bool = False) -> CommunityRead:
    """Serialize a community for a reader. ``moderation_words`` is the
    moderators' blocklist and is left empty unless the caller moderates."""
    read = CommunityRead.model_validate(community.model_dump())
    if not include_moderation_words:
        read.moderation_words = []
    return read


async def create_community(
    request: Request,
    org_id: int,
    community_object: CommunityCreate,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> CommunityRead:
    """
    Create a new community in an organization.

    Requires admin/maintainer role in the organization.
    """
    # Verify user is not anonymous
    await authorization_verify_if_user_is_anon(current_user.id)

    # Verify org exists
    org_statement = select(Organization).where(Organization.id == org_id)
    org = (await db_session.execute(org_statement)).scalars().first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    # The placeholder carries the token's communities.action_create check;
    # it resolves to no org, so the org-scoped role check follows.
    await check_resource_access(request, db_session, current_user, "community_x", AccessAction.CREATE)
    # communities.action_create in this org. A "community_<org_uuid>" uuid
    # resolves to no org, which would accept a role held in any org.
    await require_org_create_permission(current_user, org.id, db_session, "communities")

    # Linking a course changes who can reach the community from that course,
    # so it takes the right to edit the course, not only to create communities.
    if community_object.course_id is not None:
        course = await db_session.get(Course, community_object.course_id)
        if not course or course.org_id != org.id:
            raise HTTPException(status_code=404, detail="Course not found")
        await check_resource_access(
            request, db_session, current_user, course.course_uuid, AccessAction.UPDATE
        )

    # Create community
    community = Community(
        name=community_object.name,
        description=community_object.description,
        public=community_object.public,
        moderation_settings=PUBLIC_POSTING_DEFAULTS.copy() if community_object.public else None,
        org_id=org_id,
        course_id=community_object.course_id,
        community_uuid=f"community_{uuid4()}",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )

    db_session.add(community)
    await db_session.commit()
    await db_session.refresh(community)

    return CommunityRead.model_validate(community.model_dump())


async def get_community(
    request: Request,
    community_uuid: str,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> CommunityRead:
    """
    Get a community by UUID.
    """
    # Get community
    statement = select(Community).where(Community.community_uuid == community_uuid)
    community = (await db_session.execute(statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    # RBAC check
    await check_resource_access(request, db_session, current_user, community_uuid, AccessAction.READ)

    # Only the people who can edit the community (its moderators) get the
    # word list; anyone else could read it to word around the filter.
    try:
        can_moderate = (await check_resource_access(
            request, db_session, current_user, community_uuid, AccessAction.UPDATE,
            raise_on_deny=False,
        )).allowed
    except HTTPException:
        can_moderate = False
    return community_read(community, include_moderation_words=can_moderate)


async def can_read_all_communities(
    request: Request,
    org: Organization,
    acting_user_id: int,
    db_session: AsyncSession,
) -> bool:
    """True when the user may see every community of ``org`` (community
    managers via ``communities.action_update``, or org admins/maintainers)."""
    try:
        await require_org_role_permission(
            acting_user_id, org.id, db_session, "communities", "action_update"
        )
        return True
    except HTTPException:
        pass
    # ``org.org_uuid`` already carries the "org_" prefix expected by the RBAC
    # org resolver, so it is passed through unchanged.
    return await authorization_verify_based_on_org_admin_status(
        request, acting_user_id, "read", org.org_uuid, db_session
    )


def accessible_community_ids_select(org_id: int, acting_user_id: int):
    """IDs of the communities of ``org_id`` a signed-in, non-admin user may see:
    public ones, org-wide ones (no UserGroup link) for members of the org, and
    ones linked to a UserGroup the user belongs to. Shared by the listing and
    search so they apply the same visibility."""
    return (
        select(Community.id)
        .where(Community.org_id == org_id)
        .outerjoin(UserGroupResource, UserGroupResource.resource_uuid == Community.community_uuid)
        .outerjoin(UserGroupUser, and_(
            UserGroupUser.usergroup_id == UserGroupResource.usergroup_id,
            UserGroupUser.user_id == acting_user_id
        ))
        .where(or_(
            Community.public == True,
            and_(  # Not in any UserGroup: org-wide, so members of this org only
                UserGroupResource.resource_uuid.is_(None),
                select(UserOrganization.id).where(
                    UserOrganization.user_id == acting_user_id,
                    UserOrganization.org_id == Community.org_id,
                ).exists(),
            ),
            UserGroupUser.user_id == acting_user_id,  # User in linked UserGroup
        ))
        .distinct()
    )


async def get_communities_by_org(
    request: Request,
    org_id: int,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
    page: int = 1,
    limit: int = 10,
) -> List[CommunityRead]:
    """
    Get paginated list of communities for an organization.

    SECURITY: Maximum limit enforced to prevent data dumping.
    """
    # SECURITY: Enforce maximum limit
    limit = min(limit, 50)
    page = max(page, 1)
    offset = (page - 1) * limit

    # API tokens list through their own rights in their own org (the same
    # outcome check_resource_access gives them per community), never through
    # their creator's role.
    if isinstance(current_user, APITokenUser):
        if current_user.org_id != org_id:
            raise HTTPException(
                status_code=403,
                detail="API token cannot access resources outside its organization",
            )
        require_token_content_read(current_user, "communities")
        query = select(Community).where(Community.org_id == org_id)
        query = query.order_by(Community.creation_date.desc()).offset(offset).limit(limit)  # type: ignore
        communities = (await db_session.execute(query)).scalars().all()
        return [community_read(c) for c in communities]

    acting_user_id = resolve_acting_user_id(current_user)

    # For anonymous users, only show public communities
    if isinstance(current_user, AnonymousUser) or acting_user_id == 0:
        query = select(Community).where(
            Community.org_id == org_id,
            Community.public == True
        )
        query = query.order_by(Community.creation_date.desc()).offset(offset).limit(limit)  # type: ignore
        communities = (await db_session.execute(query)).scalars().all()
        return [community_read(c) for c in communities]

    # Backoffice staff bypass the admin check; they can see all communities
    if await is_user_backoffice_staff(acting_user_id, db_session):
        query = select(Community).where(Community.org_id == org_id)
        query = query.order_by(Community.creation_date.desc()).offset(offset).limit(limit)  # type: ignore
        communities = (await db_session.execute(query)).scalars().all()
        return [CommunityRead.model_validate(c.model_dump()) for c in communities]

    # Check if user has admin-level permissions (can read all communities)
    # First check role-based permissions, then fall back to org admin status.
    # NOTE: the RBAC helpers resolve the target org by UUID, so we must pass the
    # organization's org_uuid (e.g. "org_<uuid>"), not the numeric org_id.
    # Passing "org_<int>"/"community_<int>" never resolves an org, which made
    # both checks silently return False and dropped org admins/moderators into
    # the restricted member view (they could not see private communities).
    org_lookup = (
        await db_session.execute(select(Organization).where(Organization.id == org_id))
    ).scalars().first()
    if not org_lookup:
        raise HTTPException(status_code=404, detail="Organization not found")

    is_admin_or_maintainer = await can_read_all_communities(
        request, org_lookup, acting_user_id, db_session
    )

    if is_admin_or_maintainer:
        # Admins see all communities
        query = select(Community).where(Community.org_id == org_id)
        query = query.order_by(Community.creation_date.desc()).offset(offset).limit(limit)  # type: ignore
        communities = (await db_session.execute(query)).scalars().all()
        return [CommunityRead.model_validate(c.model_dump()) for c in communities]

    # For regular users, use a subquery approach to avoid DISTINCT with JSON columns
    # Get IDs of communities the user has access to
    accessible_community_ids_query = accessible_community_ids_select(org_id, acting_user_id)

    # Now select full communities using the IDs
    query = (
        select(Community)
        .where(Community.id.in_(accessible_community_ids_query))
        .order_by(Community.creation_date.desc())
        .offset(offset)
        .limit(limit)
    )

    communities = (await db_session.execute(query)).scalars().all()
    return [community_read(c) for c in communities]


async def get_community_by_course(
    request: Request,
    course_uuid: str,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> CommunityRead | None:
    """
    Get the community linked to a specific course.
    """
    # Get the course first
    course_statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(course_statement)).scalars().first()

    if not course:
        raise HTTPException(status_code=404, detail="Course not found")

    # Find community linked to this course
    community_statement = select(Community).where(Community.course_id == course.id)
    community = (await db_session.execute(community_statement)).scalars().first()

    if not community:
        return None

    # Check if user can read the community
    await check_resource_access(
        request, db_session, current_user, community.community_uuid, AccessAction.READ
    )

    return community_read(community)


async def update_community(
    request: Request,
    community_uuid: str,
    community_object: CommunityUpdate,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> CommunityRead:
    """
    Update a community.

    Requires admin/maintainer role.
    """
    # Get community
    statement = select(Community).where(Community.community_uuid == community_uuid)
    community = (await db_session.execute(statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    # RBAC check
    await check_resource_access(request, db_session, current_user, community_uuid, AccessAction.UPDATE)

    # Update fields
    if community_object.name is not None:
        community.name = community_object.name
    if community_object.description is not None:
        community.description = community_object.description
    if community_object.public is not None:
        community.public = community_object.public
    if community_object.moderation_words is not None:
        community.moderation_words = community_object.moderation_words
    if community_object.moderation_settings is not None:
        community.moderation_settings = community_object.moderation_settings

    community.update_date = str(datetime.now())

    db_session.add(community)
    await db_session.commit()
    await db_session.refresh(community)

    return CommunityRead.model_validate(community.model_dump())


async def delete_community(
    request: Request,
    community_uuid: str,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> dict:
    """
    Delete a community.

    Requires admin/maintainer role.
    """
    # Get community
    statement = select(Community).where(Community.community_uuid == community_uuid)
    community = (await db_session.execute(statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    # RBAC check
    await check_resource_access(request, db_session, current_user, community_uuid, AccessAction.DELETE)

    from src.services.folders.folders import remove_from_folders

    await remove_from_folders(db_session, [community.community_uuid])
    await db_session.delete(community)
    await db_session.commit()

    return {"detail": "Community deleted"}


async def link_community_to_course(
    request: Request,
    community_uuid: str,
    course_uuid: str,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> CommunityRead:
    """
    Link a community to a course.

    Requires admin/maintainer role.
    """
    # Get community
    statement = select(Community).where(Community.community_uuid == community_uuid)
    community = (await db_session.execute(statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    # RBAC check
    await check_resource_access(request, db_session, current_user, community_uuid, AccessAction.UPDATE)

    # Get the course
    course_statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(course_statement)).scalars().first()

    if not course:
        raise HTTPException(status_code=404, detail="Course not found")

    # Check if course belongs to same org
    if course.org_id != community.org_id:
        raise HTTPException(
            status_code=400,
            detail="Course must belong to the same organization as the community",
        )

    # Editing the community is not enough: the link also changes the course.
    await check_resource_access(request, db_session, current_user, course.course_uuid, AccessAction.UPDATE)

    # Check if another community is already linked to this course
    existing_statement = select(Community).where(
        Community.course_id == course.id,
        Community.id != community.id
    )
    existing = (await db_session.execute(existing_statement)).scalars().first()

    if existing:
        raise HTTPException(
            status_code=400,
            detail="This course already has a linked community",
        )

    community.course_id = course.id
    community.update_date = str(datetime.now())

    db_session.add(community)
    await db_session.commit()
    await db_session.refresh(community)

    return CommunityRead.model_validate(community.model_dump())


async def unlink_community_from_course(
    request: Request,
    community_uuid: str,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> CommunityRead:
    """
    Unlink a community from its course.

    Requires admin/maintainer role.
    """
    # Get community
    statement = select(Community).where(Community.community_uuid == community_uuid)
    community = (await db_session.execute(statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    # RBAC check
    await check_resource_access(request, db_session, current_user, community_uuid, AccessAction.UPDATE)

    community.course_id = None
    community.update_date = str(datetime.now())

    db_session.add(community)
    await db_session.commit()
    await db_session.refresh(community)

    return CommunityRead.model_validate(community.model_dump())


async def get_community_user_rights(
    request: Request,
    community_uuid: str,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> dict:
    """
    Get detailed user rights for a specific community.

    Returns comprehensive rights information for UI feature toggling.
    """
    # Check if community exists
    statement = select(Community).where(Community.community_uuid == community_uuid)
    community = (await db_session.execute(statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    # API tokens report rights under their creator's identity.
    acting_user_id = resolve_acting_user_id(current_user)

    # Initialize rights object
    rights = {
        "community_uuid": community_uuid,
        "user_id": acting_user_id,
        "is_anonymous": acting_user_id == 0,
        "permissions": {
            "read": False,
            "create": False,
            "update": False,
            "delete": False,
            "create_discussion": False,
        },
        "ownership": {
            "is_admin": False,
            "is_maintainer_role": False,
        },
        "access": {
            "via_public": False,
            "via_usergroups": [],
            "has_usergroup_restriction": False,
        },
    }

    # Handle anonymous users
    if acting_user_id == 0:
        if community.public:
            rights["permissions"]["read"] = True
            rights["access"]["via_public"] = True
        return rights

    # Check community access method
    rights["access"]["via_public"] = community.public

    # Check UserGroups access
    usergroup_stmt = select(UserGroupResource).where(
        UserGroupResource.resource_uuid == community_uuid
    )
    usergroup_resources = (await db_session.execute(usergroup_stmt)).scalars().all()

    if usergroup_resources:
        rights["access"]["has_usergroup_restriction"] = True
        usergroup_ids = [ugr.usergroup_id for ugr in usergroup_resources]

        membership_stmt = select(UserGroupUser).where(
            UserGroupUser.usergroup_id.in_(usergroup_ids),
            UserGroupUser.user_id == acting_user_id
        )
        user_memberships = (await db_session.execute(membership_stmt)).scalars().all()
        rights["access"]["via_usergroups"] = [m.usergroup_id for m in user_memberships]

    # Check admin/maintainer role using role-based permissions
    has_update_permission = await authorization_verify_based_on_roles(
        request, acting_user_id, "update", community_uuid, db_session
    )
    is_admin_or_maintainer = has_update_permission or await authorization_verify_based_on_org_admin_status(
        request, acting_user_id, "update", community_uuid, db_session
    )

    # Check if user has access via public, UserGroups, or admin status
    has_access = (
        community.public or
        not rights["access"]["has_usergroup_restriction"] or
        len(rights["access"]["via_usergroups"]) > 0 or
        is_admin_or_maintainer
    )

    if has_access:
        rights["permissions"]["read"] = True
        # Posting is for members of the org whose role allows it.
        try:
            await require_community_participant(current_user, community, db_session)
            rights["permissions"]["create_discussion"] = True
        except HTTPException:
            pass

    if is_admin_or_maintainer:
        rights["ownership"]["is_admin"] = True
        rights["ownership"]["is_maintainer_role"] = True
        rights["permissions"]["create"] = True
        rights["permissions"]["update"] = True
        rights["permissions"]["delete"] = True

    return rights
