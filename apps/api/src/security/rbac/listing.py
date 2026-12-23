"""Which items a dashboard list shows a member of staff.

A catalog lists everything its reader may open. A dashboard list is for
managing content, so for a role that only manages its own content (Instructor)
it is narrower: the items they author, plus published ones shared with a user
group they are in. Roles that manage everybody's content see everything.
"""

from sqlalchemy import false as sa_false
from sqlmodel import and_, or_, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipStatusEnum
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.security.org_auth import is_org_member
from src.security.rbac.rbac import (
    _EDITING_AUTHORSHIPS,
    _load_applicable_roles,
    authorization_verify_org_admin_by_id,
)
from src.services.usergroups.windows import ugr_granting, ugu_current


async def manages_every_item(
    user_id: int, org_id: int, resource_type: str, db_session: AsyncSession
) -> bool:
    """Whether the user's role covers every ``resource_type`` item of the org,
    not only their own: admins, maintainers, backoffice staff, and custom roles
    holding the general update right."""
    if await authorization_verify_org_admin_by_id(user_id, org_id, db_session):
        return True
    for role in await _load_applicable_roles(db_session, user_id, org_id):
        rights = role.rights if isinstance(role.rights, dict) else (
            role.rights.model_dump() if role.rights else {}
        )
        if (rights.get(resource_type) or {}).get("action_update"):
            return True
    return False


async def assigned_items_clause(
    user_id: int,
    org_id: int,
    resource_type: str,
    uuid_column,
    published_column,
    db_session: AsyncSession,
):
    """SQL condition keeping the items assigned to the user, or None when their
    role manages every item and nothing has to be left out.

    Pass ``published_column=None`` for a resource type that has no drafts."""
    if await manages_every_item(user_id, org_id, resource_type, db_session):
        return None
    # An author row left behind by someone removed from the org grants nothing.
    if not await is_org_member(user_id, org_id, db_session):
        return sa_false()

    # Reporters are credited but may not edit, nor open a draft.
    is_author = (
        select(ResourceAuthor.id)
        .where(
            ResourceAuthor.resource_uuid == uuid_column,
            ResourceAuthor.user_id == user_id,
            ResourceAuthor.authorship.in_(_EDITING_AUTHORSHIPS),  # type: ignore[attr-defined]
            ResourceAuthor.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE,
        )
        .exists()
    )
    shared_with_their_group = (
        select(UserGroupUser.id)
        .join(
            UserGroupResource,
            UserGroupResource.usergroup_id == UserGroupUser.usergroup_id,  # type: ignore[arg-type]
        )
        .where(
            UserGroupResource.resource_uuid == uuid_column,
            UserGroupUser.user_id == user_id,
            ugr_granting(),
            ugu_current(),
        )
        .exists()
    )
    if published_column is not None:
        shared_with_their_group = and_(published_column == True, shared_with_their_group)  # noqa: E712
    return or_(is_author, shared_with_their_group)
