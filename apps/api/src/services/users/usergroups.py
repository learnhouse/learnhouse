from datetime import datetime
import logging
from typing import Literal
from uuid import uuid4
from fastapi import HTTPException, Request
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.core.ee_hooks import audit_event
from src.security.features_utils.usage import (
    check_limits_with_usage,
    increase_feature_usage,
    decrease_feature_usage,
)
from src.security.rbac.rbac import (
    authorization_verify_based_on_roles_and_authorship,
    authorization_verify_based_on_roles_and_authorship_or_api_token,
    authorization_verify_if_user_is_anon,
)
from src.security.org_auth import require_org_role_permission, require_org_membership
from src.security.rbac.config import get_resource_config
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.user_organizations import UserOrganization
from src.db.organizations import Organization
from src.db.usergroups import UserGroup, UserGroupCreate, UserGroupRead, UserGroupUpdate
from src.db.users import AnonymousUser, APITokenUser, InternalUser, PublicUser, User, UserReadPublic
from src.services.usergroups.common import actor_id
from src.services.usergroups.membership import (
    DIRECT_SOURCES,
    add_source,
    recompute_inherited,
    refresh_ancestors,
    remove_sources,
)
from src.services.webhooks.dispatch import dispatch_webhooks
from src.services.security.rate_limiting import enforce_batch_size_limit


async def _validate_resource_exists_and_belongs_to_org(
    resource_uuid: str,
    org_id: int,
    db_session: AsyncSession,
) -> bool:
    """
    Validate that a resource exists and belongs to the specified organization.

    Args:
        resource_uuid: UUID of the resource (course_xxx, podcast_xxx, community_xxx)
        org_id: Organization ID the resource should belong to
        db_session: Database session

    Returns:
        True if resource exists and belongs to org

    Raises:
        HTTPException: If resource doesn't exist or doesn't belong to org
    """
    config = get_resource_config(resource_uuid)
    if not config:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown resource type for UUID: {resource_uuid}",
        )

    # Import the appropriate model based on resource type
    from src.core.ee_hooks import is_ee_available

    resource = None

    if config.resource_type == "courses":
        from src.db.courses.courses import Course
        statement = select(Course).where(Course.course_uuid == resource_uuid)
        resource = (await db_session.execute(statement)).scalars().first()
    elif config.resource_type == "podcasts":
        from src.db.podcasts.podcasts import Podcast
        statement = select(Podcast).where(Podcast.podcast_uuid == resource_uuid)
        resource = (await db_session.execute(statement)).scalars().first()
    elif config.resource_type == "communities":
        from src.db.communities.communities import Community
        statement = select(Community).where(Community.community_uuid == resource_uuid)
        resource = (await db_session.execute(statement)).scalars().first()
    elif config.resource_type == "folders" and is_ee_available():
        from src.db.folders.folders import Folder
        statement = select(Folder).where(Folder.folder_uuid == resource_uuid)
        resource = (await db_session.execute(statement)).scalars().first()
    elif config.resource_type == "media" and is_ee_available():
        from src.db.media.media import Media
        statement = select(Media).where(Media.media_uuid == resource_uuid)
        resource = (await db_session.execute(statement)).scalars().first()
    elif config.resource_type == "boards":
        from src.core.ee_hooks import get_ee_module
        boards = get_ee_module("ee.db.boards")  # Boards are EE-only: unknown without it
        resource = None
        if boards is not None:
            statement = select(boards.Board).where(boards.Board.board_uuid == resource_uuid)
            resource = (await db_session.execute(statement)).scalars().first()
    else:
        raise HTTPException(
            status_code=400,
            detail=f"Resource type '{config.resource_type}' is not supported for UserGroup linking",
        )

    if not resource:
        raise HTTPException(
            status_code=404,
            detail=f"Resource {resource_uuid} not found",
        )

    # Verify resource belongs to the same organization
    # All supported resource types (courses, podcasts, communities, folders, media) have org_id
    if not hasattr(resource, 'org_id'):
        raise HTTPException(
            status_code=500,
            detail=f"Resource {resource_uuid} does not have organization association",
        )

    if resource.org_id != org_id:
        raise HTTPException(
            status_code=403,
            detail=f"Resource {resource_uuid} does not belong to this organization",
        )

    return True


async def create_usergroup(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    usergroup_create: UserGroupCreate,
) -> UserGroupRead:

    from src.security.auth import resolve_acting_user_id

    usergroup = UserGroup.model_validate(usergroup_create)

    # SECURITY: enforce the API-token org boundary. The target org here comes
    # from the request body (usergroup_create.org_id), which neither the global
    # path/query org-boundary net (auth._verify_api_token_org_boundary) nor the
    # RBAC element-org lookup can see: the RBAC check below authorizes against
    # the placeholder "usergroup_X", whose org resolves to None so the boundary
    # check is skipped. Without this, a token whose creator also belongs to
    # another org could create a usergroup in that other org. A token is bound
    # to exactly one org, so refuse any mismatch.
    if isinstance(current_user, APITokenUser) and usergroup_create.org_id != current_user.org_id:
        raise HTTPException(
            status_code=403,
            detail="API token cannot create resources outside its organization",
        )

    await require_org_membership(
        resolve_acting_user_id(current_user), usergroup_create.org_id, db_session
    )
    # Membership is not permission to create (the placeholder check below
    # passes for any signed-in member).
    if not isinstance(current_user, APITokenUser):
        await require_org_role_permission(
            resolve_acting_user_id(current_user), usergroup_create.org_id, db_session,
            "usergroups", "action_create",
        )

    # RBAC check
    await rbac_check(
        request,
        usergroup_uuid="usergroup_X",
        current_user=current_user,
        action="create",
        db_session=db_session,
        org_id=usergroup_create.org_id,
    )

    # Check if Organization exists
    statement = select(Organization).where(Organization.id == usergroup_create.org_id)
    org = (await db_session.execute(statement)).scalars().first()

    if not org or org.id is None:
        raise HTTPException(
            status_code=400,
            detail="Organization does not exist",
        )

    # Plan gate: the router wrapper can't see the org (it's in the body)
    from src.security.features_utils.plan_check import check_org_plan
    await check_org_plan(org.id, "standard", "User Groups", db_session, feature="usergroups")

    # Usage check: this is the usergroups limit, not courses. (Previously
    # keyed "courses", so the usergroups cap was never actually enforced.)
    await check_limits_with_usage("usergroups", org.id, db_session)

    # Complete the object
    usergroup.usergroup_uuid = f"usergroup_{uuid4()}"
    usergroup.creation_date = str(datetime.now())
    usergroup.update_date = str(datetime.now())

    # Save the object
    db_session.add(usergroup)
    await db_session.commit()
    await db_session.refresh(usergroup)
    audit_event(
        request, action="groups.created", org_id=usergroup.org_id, actor=current_user,
        target_type="usergroup", target_id=usergroup.usergroup_uuid, target_name=usergroup.name,
    )

    # Feature usage
    await increase_feature_usage("usergroups", org.id, db_session)

    await dispatch_webhooks(
        event_name="usergroup_created",
        org_id=org.id,
        data={
            "usergroup_uuid": usergroup.usergroup_uuid,
            "name": usergroup.name,
        },
    )

    usergroup = UserGroupRead.model_validate(usergroup)

    return usergroup


async def read_usergroup_by_id(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    usergroup_id: int,
) -> UserGroupRead:

    statement = select(UserGroup).where(UserGroup.id == usergroup_id)
    usergroup = (await db_session.execute(statement)).scalars().first()

    if not usergroup:
        raise HTTPException(
            status_code=404,
            detail="UserGroup not found",
        )

    # RBAC check, scoped to the usergroup's org to prevent cross-org IDOR
    await rbac_check(
        request,
        usergroup_uuid=usergroup.usergroup_uuid,
        current_user=current_user,
        action="read",
        db_session=db_session,
        org_id=usergroup.org_id,
    )

    usergroup = UserGroupRead.model_validate(usergroup)

    return usergroup


async def get_users_linked_to_usergroup(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    usergroup_id: int,
) -> list[UserReadPublic]:

    statement = select(UserGroup).where(UserGroup.id == usergroup_id)
    usergroup = (await db_session.execute(statement)).scalars().first()

    if not usergroup:
        raise HTTPException(
            status_code=404,
            detail="UserGroup not found",
        )

    # RBAC check, scoped to the usergroup's org to prevent cross-org IDOR.
    # The member roster is a management view: learners hold usergroups read
    # by default, so a signed-in user needs usergroups.action_update in the
    # group's org (admins/maintainers have it). API tokens keep their explicit
    # usergroups read grant.
    await rbac_check(
        request,
        usergroup_uuid=usergroup.usergroup_uuid,
        current_user=current_user,
        action="read" if isinstance(current_user, APITokenUser) else "update",
        db_session=db_session,
        org_id=usergroup.org_id,
    )

    # Batch fetch users linked to this usergroup in a single query
    statement = (
        select(User)
        .join(UserGroupUser, UserGroupUser.user_id == User.id)  # type: ignore
        .where(UserGroupUser.usergroup_id == usergroup_id)
    )
    users = (await db_session.execute(statement)).scalars().all()

    # SECURITY: learners hold usergroups read by default, so member lists use
    # the public projection (no email). The router's response_model matches.
    return [UserReadPublic.model_validate(user) for user in users]


async def read_usergroups_by_org_id(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    org_id: int,
) -> list[UserGroupRead]:

    from src.security.auth import resolve_acting_user_id

    await require_org_membership(
        resolve_acting_user_id(current_user), org_id, db_session
    )

    statement = select(UserGroup).where(UserGroup.org_id == org_id).order_by(UserGroup.creation_date.desc())
    usergroups = (await db_session.execute(statement)).scalars().all()

    # RBAC check
    await rbac_check(
        request,
        usergroup_uuid="usergroup_X",
        current_user=current_user,
        action="read",
        db_session=db_session,
        org_id=org_id,
    )

    usergroups = [UserGroupRead.model_validate(usergroup) for usergroup in usergroups]

    return usergroups


async def get_usergroups_by_resource(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    resource_uuid: str,
) -> list[UserGroupRead]:

    statement = select(UserGroupResource).where(
        UserGroupResource.resource_uuid == resource_uuid
    )
    usergroup_resources = (await db_session.execute(statement)).scalars().all()

    from src.security.auth import resolve_acting_user_id

    # Refuse anonymous callers before the empty-result shortcut, so an
    # absent/unlinked resource is not an unauthenticated existence oracle.
    await authorization_verify_if_user_is_anon(resolve_acting_user_id(current_user))

    if not usergroup_resources:
        return []

    target_org_id = usergroup_resources[0].org_id

    # SECURITY: enforce the API-token org boundary. The org is derived from the
    # resource here, not from an org_id path/query param, so the global boundary
    # net cannot see it. Refuse cross-org reads so a token cannot enumerate
    # another org's usergroups via a resource its creator can reach.
    if isinstance(current_user, APITokenUser) and target_org_id != current_user.org_id:
        raise HTTPException(
            status_code=403,
            detail="API token cannot access resources outside its organization",
        )

    await require_org_membership(
        resolve_acting_user_id(current_user), target_org_id, db_session
    )
    await rbac_check(
        request,
        usergroup_uuid="usergroup_X",
        current_user=current_user,
        action="read",
        db_session=db_session,
        org_id=target_org_id,
    )

    # Batch fetch all usergroups in a single query
    usergroup_ids = [ug.usergroup_id for ug in usergroup_resources]

    statement = select(UserGroup).where(UserGroup.id.in_(usergroup_ids))  # type: ignore
    usergroups = (await db_session.execute(statement)).scalars().all()

    return [UserGroupRead.model_validate(ug) for ug in usergroups]


async def get_resources_by_usergroup(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    usergroup_id: int,
) -> list[str]:

    statement = select(UserGroup).where(UserGroup.id == usergroup_id)
    usergroup = (await db_session.execute(statement)).scalars().first()

    if not usergroup:
        raise HTTPException(
            status_code=404,
            detail="UserGroup not found",
        )

    # RBAC check, scoped to the usergroup's org to prevent cross-org IDOR
    await rbac_check(
        request,
        usergroup_uuid=usergroup.usergroup_uuid,
        current_user=current_user,
        action="read",
        db_session=db_session,
        org_id=usergroup.org_id,
    )

    statement = select(UserGroupResource).where(
        UserGroupResource.usergroup_id == usergroup_id
    )
    usergroup_resources = (await db_session.execute(statement)).scalars().all()
    resource_uuids = [ugr.resource_uuid for ugr in usergroup_resources]

    if await _can_manage_usergroups(current_user, usergroup.org_id, db_session):
        return resource_uuids

    # Learners hold usergroups read (the course catalog filters by group), but
    # the links to restricted or draft resources are not theirs to see: only
    # return what they could open anyway.
    from src.security.rbac import AccessAction, check_resource_access

    readable = []
    for resource_uuid in resource_uuids:
        decision = await check_resource_access(
            request, db_session, current_user, resource_uuid, AccessAction.READ,
            raise_on_deny=False,
        )
        if decision.allowed:
            readable.append(resource_uuid)
    return readable


async def _can_manage_usergroups(
    current_user: PublicUser | AnonymousUser | APITokenUser,
    org_id: int,
    db_session: AsyncSession,
) -> bool:
    if isinstance(current_user, (InternalUser, APITokenUser)):
        return True
    try:
        await require_org_role_permission(
            current_user.id, org_id, db_session, "usergroups", "action_update"
        )
    except HTTPException:
        return False
    return True


async def update_usergroup_by_id(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    usergroup_id: int,
    usergroup_update: UserGroupUpdate,
) -> UserGroupRead:

    statement = select(UserGroup).where(UserGroup.id == usergroup_id)
    usergroup = (await db_session.execute(statement)).scalars().first()

    if not usergroup:
        raise HTTPException(
            status_code=404,
            detail="UserGroup not found",
        )

    # RBAC check, scoped to the usergroup's org to prevent cross-org IDOR
    await rbac_check(
        request,
        usergroup_uuid=usergroup.usergroup_uuid,
        current_user=current_user,
        action="update",
        db_session=db_session,
        org_id=usergroup.org_id,
    )

    group_before = {"name": usergroup.name, "description": usergroup.description}
    if usergroup_update.name is not None:
        usergroup.name = usergroup_update.name
    if usergroup_update.description is not None:
        usergroup.description = usergroup_update.description
    usergroup.update_date = str(datetime.now())
    db_session.add(usergroup)
    await db_session.commit()
    audit_event(
        request, action="groups.updated", org_id=usergroup.org_id, actor=current_user,
        target_type="usergroup", target_id=usergroup.usergroup_uuid, target_name=usergroup.name,
        before=group_before, after={"name": usergroup.name, "description": usergroup.description},
    )
    await db_session.refresh(usergroup)

    usergroup = UserGroupRead.model_validate(usergroup)

    return usergroup


async def delete_usergroup_by_id(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    usergroup_id: int,
) -> str:

    statement = select(UserGroup).where(UserGroup.id == usergroup_id)
    usergroup = (await db_session.execute(statement)).scalars().first()

    if not usergroup:
        raise HTTPException(
            status_code=404,
            detail="UserGroup not found",
        )

    # RBAC check, scoped to the usergroup's org to prevent cross-org IDOR
    await rbac_check(
        request,
        usergroup_uuid=usergroup.usergroup_uuid,
        current_user=current_user,
        action="delete",
        db_session=db_session,
        org_id=usergroup.org_id,
    )

    # Feature usage: deleting a usergroup must DECREASE the counter, not increase it.
    await decrease_feature_usage("usergroups", usergroup.org_id, db_session)

    usergroup_uuid_val = usergroup.usergroup_uuid
    usergroup_name_val = usergroup.name
    usergroup_org_id = usergroup.org_id
    parent_id = usergroup.parent_id

    await db_session.delete(usergroup)
    await db_session.commit()
    if parent_id:
        # The parent inherited this group's members: recompute it (and up).
        parent = await db_session.get(UserGroup, parent_id)
        if parent is not None:
            await recompute_inherited(db_session, parent)
            await refresh_ancestors(db_session, parent)
    audit_event(
        request, action="groups.deleted", org_id=usergroup_org_id, actor=current_user,
        target_type="usergroup", target_id=usergroup_uuid_val, target_name=usergroup_name_val,
    )

    await dispatch_webhooks(
        event_name="usergroup_deleted",
        org_id=usergroup_org_id,
        data={
            "usergroup_uuid": usergroup_uuid_val,
            "name": usergroup_name_val,
        },
    )

    return "UserGroup deleted successfully"


async def add_users_to_usergroup(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser | InternalUser,
    usergroup_id: int,
    user_ids: str,
) -> str:

    statement = select(UserGroup).where(UserGroup.id == usergroup_id)
    usergroup = (await db_session.execute(statement)).scalars().first()

    if not usergroup:
        raise HTTPException(
            status_code=404,
            detail="UserGroup not found",
        )

    # RBAC check, scoped to the usergroup's org to prevent cross-org IDOR
    await rbac_check(
        request,
        usergroup_uuid=usergroup.usergroup_uuid,
        current_user=current_user,
        action="create",
        db_session=db_session,
        org_id=usergroup.org_id,
    )
    # Purchases and invitations (internal callers) still add to these groups.
    if usergroup.kind == "smart" and not isinstance(current_user, InternalUser):
        raise HTTPException(
            status_code=409,
            detail="Members of this group come from its rules. Switch it to 'Rules and manual' to add people by hand.",
        )

    try:
        user_ids_array = [int(uid) for uid in user_ids.split(",") if uid.strip() != ""]
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="user_ids must be a comma-separated list of integers",
        )

    enforce_batch_size_limit(len(user_ids_array), "users")

    added_ids: list[int] = []
    changed_ids: list[int] = []
    for user_id in user_ids_array:
        statement = select(User).where(User.id == user_id)
        user = (await db_session.execute(statement)).scalars().first()

        membership_statement = select(UserOrganization).where(
            UserOrganization.user_id == user_id,
            UserOrganization.org_id == usergroup.org_id,
        )
        user_org_membership = (
            await db_session.execute(membership_statement)
        ).scalars().first()

        if not user_org_membership:
            logging.error(
                f"User with id {user_id} is not a member of org {usergroup.org_id}; skipping"
            )
            continue

        if not user:
            logging.error(f"User with id {user_id} not found")
            continue

        result = await add_source(
            db_session, usergroup, user_id, "manual", actor_id=actor_id(current_user)
        )
        if result == "unchanged":
            # Already linked: adding is idempotent.
            logging.info(f"User with id {user_id} already exists in UserGroup")
            continue
        changed_ids.append(user_id)
        if result == "added":
            added_ids.append(user_id)

    await db_session.commit()
    if changed_ids:
        audit_event(
            request, action="groups.members_added", org_id=usergroup.org_id, actor=current_user,
            target_type="usergroup", target_id=usergroup.usergroup_uuid, target_name=usergroup.name,
            details={"user_ids": changed_ids[:100], "count": len(changed_ids)},
        )

    if added_ids:
        await refresh_ancestors(db_session, usergroup)
        await dispatch_webhooks(
            event_name="usergroup_users_added",
            org_id=usergroup.org_id,
            data={
                "usergroup_id": usergroup_id,
                "usergroup_uuid": usergroup.usergroup_uuid,
                "user_ids": added_ids,
            },
        )

    return "Users added to UserGroup successfully"


async def remove_users_from_usergroup(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser | InternalUser,
    usergroup_id: int,
    user_ids: str,
) -> str:

    statement = select(UserGroup).where(UserGroup.id == usergroup_id)
    usergroup = (await db_session.execute(statement)).scalars().first()

    if not usergroup:
        raise HTTPException(
            status_code=404,
            detail="UserGroup not found",
        )

    # RBAC check, scoped to the usergroup's org to prevent cross-org IDOR
    await rbac_check(
        request,
        usergroup_uuid=usergroup.usergroup_uuid,
        current_user=current_user,
        action="delete",
        db_session=db_session,
        org_id=usergroup.org_id,
    )

    try:
        user_ids_array = [int(uid) for uid in user_ids.split(",") if uid.strip() != ""]
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="user_ids must be a comma-separated list of integers",
        )

    enforce_batch_size_limit(len(user_ids_array), "users")

    removed_ids: list[int] = []
    for user_id in user_ids_array:
        # Rules and sub-groups keep who they put there, or the next sync would
        # bring them straight back.
        result = await remove_sources(db_session, usergroup, user_id, DIRECT_SOURCES)
        if result == "removed":
            removed_ids.append(user_id)
        elif result == "absent":
            logging.error(f"User with id {user_id} not found in UserGroup")

    await db_session.commit()
    if removed_ids:
        audit_event(
            request, action="groups.members_removed", org_id=usergroup.org_id, actor=current_user,
            target_type="usergroup", target_id=usergroup.usergroup_uuid, target_name=usergroup.name,
            details={"user_ids": removed_ids[:100], "count": len(removed_ids)},
        )
        await refresh_ancestors(db_session, usergroup)
        await dispatch_webhooks(
            event_name="usergroup_users_removed",
            org_id=usergroup.org_id,
            data={
                "usergroup_id": usergroup_id,
                "usergroup_uuid": usergroup.usergroup_uuid,
                "user_ids": removed_ids,
            },
        )

    return "Users removed from UserGroup successfully"


async def add_resources_to_usergroup(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    usergroup_id: int,
    resources_uuids: str,
) -> str:

    statement = select(UserGroup).where(UserGroup.id == usergroup_id)
    usergroup = (await db_session.execute(statement)).scalars().first()

    if not usergroup:
        raise HTTPException(
            status_code=404,
            detail="UserGroup not found",
        )

    # RBAC check, scoped to the usergroup's org to prevent cross-org IDOR
    await rbac_check(
        request,
        usergroup_uuid=usergroup.usergroup_uuid,
        current_user=current_user,
        action="create",
        db_session=db_session,
        org_id=usergroup.org_id,
    )

    resources_uuids_array = [r for r in resources_uuids.split(",") if r.strip() != ""]

    enforce_batch_size_limit(len(resources_uuids_array), "resources")

    added_uuids: list[str] = []
    for resource_uuid in resources_uuids_array:
        # Check if a link between UserGroup and Resource already exists
        statement = select(UserGroupResource).where(
            UserGroupResource.usergroup_id == usergroup_id,
            UserGroupResource.resource_uuid == resource_uuid,
        )
        usergroup_resource = (await db_session.execute(statement)).scalars().first()

        if usergroup_resource:
            # Already linked: adding is idempotent.
            logging.info(f"Resource {resource_uuid} already exists in UserGroup")
            continue

        # Validate that resource exists and belongs to this organization
        await _validate_resource_exists_and_belongs_to_org(
            resource_uuid, usergroup.org_id, db_session
        )

        usergroup_obj = UserGroupResource(
            usergroup_id=usergroup_id,
            resource_uuid=resource_uuid,
            org_id=usergroup.org_id,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )

        db_session.add(usergroup_obj)
        added_uuids.append(resource_uuid)

    await db_session.commit()

    if added_uuids:
        await dispatch_webhooks(
            event_name="usergroup_resources_added",
            org_id=usergroup.org_id,
            data={
                "usergroup_id": usergroup_id,
                "usergroup_uuid": usergroup.usergroup_uuid,
                "resource_uuids": added_uuids,
            },
        )

    return "Resources added to UserGroup successfully"


async def remove_resources_from_usergroup(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    usergroup_id: int,
    resources_uuids: str,
) -> str:

    statement = select(UserGroup).where(UserGroup.id == usergroup_id)
    usergroup = (await db_session.execute(statement)).scalars().first()

    if not usergroup:
        raise HTTPException(
            status_code=404,
            detail="UserGroup not found",
        )

    # RBAC check, scoped to the usergroup's org to prevent cross-org IDOR
    await rbac_check(
        request,
        usergroup_uuid=usergroup.usergroup_uuid,
        current_user=current_user,
        action="delete",
        db_session=db_session,
        org_id=usergroup.org_id,
    )

    resources_uuids_array = [r for r in resources_uuids.split(",") if r.strip() != ""]

    enforce_batch_size_limit(len(resources_uuids_array), "resources")

    removed_uuids: list[str] = []
    for resource_uuid in resources_uuids_array:
        statement = select(UserGroupResource).where(
            UserGroupResource.resource_uuid == resource_uuid,
            UserGroupResource.usergroup_id == usergroup_id,
        )
        usergroup_resource = (await db_session.execute(statement)).scalars().first()

        if usergroup_resource:
            await db_session.delete(usergroup_resource)
            removed_uuids.append(resource_uuid)
        else:
            logging.error(f"resource with uuid {resource_uuid} not found in UserGroup")

    await db_session.commit()

    if removed_uuids:
        await dispatch_webhooks(
            event_name="usergroup_resources_removed",
            org_id=usergroup.org_id,
            data={
                "usergroup_id": usergroup_id,
                "usergroup_uuid": usergroup.usergroup_uuid,
                "resource_uuids": removed_uuids,
            },
        )

    return "Resources removed from UserGroup successfully"


## 🔒 RBAC Utils ##


_ACTION_PERMISSION_MAP: dict[str, str] = {
    "create": "action_create",
    "read": "action_read",
    "update": "action_update",
    "delete": "action_delete",
}


async def rbac_check(
    request: Request,
    usergroup_uuid: str,
    current_user: PublicUser | AnonymousUser | InternalUser | APITokenUser,
    action: Literal["create", "read", "update", "delete"],
    db_session: AsyncSession,
    org_id: int | None = None,
):
    if isinstance(current_user, InternalUser):
        return True

    # Handle both regular users and API tokens
    if isinstance(current_user, APITokenUser):
        await authorization_verify_based_on_roles_and_authorship_or_api_token(
            request,
            current_user,
            action,
            usergroup_uuid,
            db_session,
        )
    else:
        await authorization_verify_if_user_is_anon(current_user.id)

        if org_id is not None:
            # Scope permission check to the usergroup's own org to prevent cross-org IDOR.
            await require_org_role_permission(
                current_user.id,
                org_id,
                db_session,
                "usergroups",
                _ACTION_PERMISSION_MAP[action],
            )
        else:
            await authorization_verify_based_on_roles_and_authorship(
                request,
                current_user.id,
                action,
                usergroup_uuid,
                db_session,
            )


## 🔒 RBAC Utils ##
