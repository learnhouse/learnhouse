"""
Unified Resource Access Checker

This module provides a single, unified access checker for courses, podcasts, and communities.
It replaces the duplicated logic in courses_security.py, podcasts_security.py, and
communities_security.py (~1,200 lines) with a single configurable implementation (~300 lines).

Access Rules:
- Dashboard View: Admins/Authors always see all resources
- Public View:
    - Public + Published: Everyone can see
    - Public + Unpublished: Nobody (except dashboard)
    - UserGroup-linked + Published + User in Group: UserGroup members only
    - Not Public + Not in UserGroup: Authenticated users only
    - Author of resource: Always accessible to author
- Communities: Don't have a published field, only use public flag
"""

import logging
from datetime import datetime, timezone
from typing import Union, Optional
from fastapi import HTTPException, Request, status
from sqlalchemy import inspect as sa_inspect
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.core.session_memo import session_memo
from src.db.users import AnonymousUser, PublicUser, APITokenUser, BackofficeAPITokenUser
from src.security.backoffice import backoffice_org_bypass_blocked
from src.db.resource_authors import ResourceAuthor
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.security.rbac.types import AccessAction, AccessContext, AccessDecision, ResourceConfig
from src.security.rbac.config import get_resource_config, RESOURCE_CONFIGS
from src.security.org_scope import get_org_scope
from src.security.rbac.rbac import (
    _is_editing_authorship,
    authorization_verify_based_on_roles,
    authorization_verify_based_on_org_admin_status,
    remember_resource_authors,
)

logger = logging.getLogger(__name__)


def _window_open(starts_at, expires_at, now: datetime) -> bool:
    """Is a group link's access window open? (No dates = always.)"""
    def aware(dt):
        return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    starts_at, expires_at = aware(starts_at), aware(expires_at)
    return (starts_at is None or starts_at <= now) and (expires_at is None or expires_at > now)


def _library_access():
    """The library's folder rules. Imported directly, never None: media and
    folders only resolve where the library exists, and skipping its rules
    would open private folders."""
    import importlib

    return importlib.import_module("ee.services.media.media_access")


class ResourceAccessChecker:
    """
    Unified access checker for courses, podcasts, and communities.

    Usage:
        checker = ResourceAccessChecker(request, db_session, current_user)
        decision = await checker.check_access(
            resource_uuid,
            AccessAction.READ,
            AccessContext.PUBLIC_VIEW
        )

        if not decision.allowed:
            raise HTTPException(status_code=403, detail=decision.reason)
    """

    def __init__(
        self,
        request: Request,
        db_session: AsyncSession,
        current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    ):
        self.request = request
        self.db_session = db_session
        self.current_user = current_user
        # Per-request memoization caches. Within a single request a given course
        # page can trigger check_resource_access 2–3 times; without these caches
        # each call re-runs the same author/admin/usergroup/resource lookups.
        self._resource_cache: dict = {}
        self._author_cache: dict[str, bool] = {}
        self._admin_cache: dict[str, bool] = {}
        self._public_published_cache: dict[str, tuple[bool, bool]] = {}
        self._usergroup_cache: dict[tuple[str, bool], bool] = {}
        self._parent_uuid_cache: dict[str, Optional[str]] = {}
        self._folder_trees: dict = {}
        self._media_folder_ids: dict[str, list[int]] = {}
        self._usergroup_links: dict[str, list[UserGroupResource]] = {}
        self._viewer_folder_grants: Optional[tuple] = None
        # Admin status depends on the org alone, so a listing of one org's
        # items needs it once rather than once per item.
        self._org_admin_cache: dict[int, bool] = {}

    async def prime(self, resources: list, uuid_field: str) -> None:
        """Seed the caches for rows a listing already loaded in bulk.

        A listing checks every item it shows; without this each check refetched
        its row and the caller's authorship of it one item at a time.
        """
        uuids = []
        for resource in resources:
            resource_uuid = getattr(resource, uuid_field)
            self._resource_cache.setdefault(resource_uuid, resource)
            uuids.append(resource_uuid)

        if uuid_field == "media_uuid" and len(uuids) > 1:
            library = _library_access()
            pending_media = [uuid for uuid in uuids if uuid not in self._media_folder_ids]
            self._media_folder_ids.update(await library.media_folder_ids_many(self.db_session, pending_media))

        user_id = self._get_user_id()
        if user_id != 0 and len(uuids) > 1:
            # Which items are restricted to UserGroups, for all of them at once.
            pending_links = [uuid for uuid in uuids if uuid not in self._usergroup_links]
            links: dict[str, list[UserGroupResource]] = {uuid: [] for uuid in pending_links}
            if pending_links:
                for link in (await self.db_session.execute(
                    select(UserGroupResource).where(UserGroupResource.resource_uuid.in_(pending_links))
                )).scalars().all():
                    links[link.resource_uuid].append(link)
            self._usergroup_links.update(links)
            # Each listing asks for the viewer's groups afresh.
            (session_memo(self.db_session) or {}).pop(("listed_groups", user_id), None)

        pending = [u for u in uuids if u not in self._author_cache]
        if user_id == 0 or not pending:
            return

        author_rows: dict[str, list[ResourceAuthor]] = {uuid: [] for uuid in pending}
        for row in (await self.db_session.execute(
            select(ResourceAuthor).where(
                ResourceAuthor.resource_uuid.in_(pending),
                ResourceAuthor.user_id == user_id,
            )
        )).scalars().all():
            author_rows[row.resource_uuid].append(row)
        for resource_uuid, rows in author_rows.items():
            # The role check asks about authorship too, once per resource.
            remember_resource_authors(self.db_session, resource_uuid, user_id, rows)
        authored = {uuid for uuid, rows in author_rows.items() if any(map(_is_editing_authorship, rows))}
        from src.security.org_auth import is_org_member

        # Same rule as _is_resource_author, membership resolved once per org.
        member_by_org: dict[int, bool] = {}
        for resource_uuid in pending:
            if resource_uuid not in authored:
                self._author_cache[resource_uuid] = False
                continue
            org_id = getattr(self._resource_cache.get(resource_uuid), "org_id", None)
            if org_id is None:
                continue
            if org_id not in member_by_org:
                member_by_org[org_id] = await is_org_member(user_id, org_id, self.db_session)
            self._author_cache[resource_uuid] = member_by_org[org_id]

    async def check_access(
        self,
        resource_uuid: str,
        action: AccessAction,
        context: AccessContext = AccessContext.PUBLIC_VIEW,
        require_ownership: bool = False,
    ) -> AccessDecision:
        """
        Main entry point for access checks.

        Args:
            resource_uuid: UUID of the resource to check
            action: The action being performed (read, create, update, delete)
            context: The context (public_view or dashboard)
            require_ownership: If True, requires resource ownership for write operations

        Returns:
            AccessDecision with allowed status and reason
        """
        # Validate input
        if not resource_uuid or not resource_uuid.strip():
            return AccessDecision(
                allowed=False,
                reason="Resource UUID is required",
                resource_uuid=resource_uuid,
                action=action.value,
                context=context.value,
            )

        config = get_resource_config(resource_uuid)
        if not config:
            return AccessDecision(
                allowed=False,
                reason=f"Unknown resource type for UUID: {resource_uuid}",
                resource_uuid=resource_uuid,
                action=action.value,
                context=context.value,
            )

        # Files and rows of the library outlive it (an install that no longer
        # has it). Its rules can't be read there, so nobody gets in: an item
        # whose owner is unknown would otherwise be open to anyone signed in.
        if config.resource_type in ("folders", "media") and _resource_model(config.resource_type) is None:
            return AccessDecision(
                allowed=False,
                reason="The library is not available",
                resource_uuid=resource_uuid,
                action=action.value,
                context=context.value,
            )

        # A caller bound to one organization (an app connected over MCP, the
        # in-app agent) never reaches another organization's resources, even
        # when the member behind it belongs there too. Checked before every
        # bypass below: the boundary is the caller's, not the member's.
        scope = get_org_scope()
        if scope is not None:
            owner = await self._resource_org_id(resource_uuid, config)
            if owner is not None and owner != scope:
                return AccessDecision(
                    allowed=False,
                    reason="This resource belongs to another organization",
                    resource_uuid=resource_uuid,
                    action=action.value,
                    context=context.value,
                )

        # Backoffice bypass: platform admins act on any tenant without an org
        # membership row. The flag is loaded onto PublicUser by get_current_user
        # so this is a free attribute read, no DB hit. API tokens and anonymous
        # users carry no backoffice flag and continue through the normal path.
        if (
            isinstance(self.current_user, PublicUser)
            and self.current_user.is_backoffice_staff
            and not backoffice_org_bypass_blocked(self.current_user.id)
        ):
            return AccessDecision(
                allowed=True,
                reason="Backoffice access",
                via_admin=True,
                resource_uuid=resource_uuid,
                user_id=self.current_user.id,
                action=action.value,
                context=context.value,
            )

        # Backoffice API tokens are cross-org by design and re-check at auth
        # time that their minter is still a backoffice staff member. Their id is the token
        # row id, so they must never fall through to the user-id based checks
        # below, where that id would be read as some unrelated user's.
        if isinstance(self.current_user, BackofficeAPITokenUser):
            return AccessDecision(
                allowed=True,
                reason="Backoffice API token access",
                via_admin=True,
                resource_uuid=resource_uuid,
                user_id=self.current_user.created_by_user_id,
                action=action.value,
                context=context.value,
            )

        # For child resources, delegate access check to the parent resource
        # This handles chapters -> courses, episodes -> podcasts, etc.
        if config.parent_resource_type:
            parent_uuid = await self._resolve_parent_resource_uuid(resource_uuid, config)
            if not parent_uuid:
                return AccessDecision(
                    allowed=False,
                    reason=f"Could not find parent resource for {config.resource_type}",
                    resource_uuid=resource_uuid,
                    action=action.value,
                    context=context.value,
                )
            # Recursively check access on the parent
            # The original resource_uuid is preserved in the decision for audit
            decision = await self.check_access(parent_uuid, action, context, require_ownership)
            # Update the decision to reflect the original resource
            decision.resource_uuid = resource_uuid
            return decision

        # Handle API token users separately
        if isinstance(self.current_user, APITokenUser):
            return await self._check_api_token_access(resource_uuid, action, config)

        # Org-wide "require two-factor" policy. Applies only to real signed-in
        # users: anonymous public browsing is unaffected, backoffice staff bypassed
        # above, and API tokens are a separate credential class handled above.
        # Raises rather than returning a denial so the structured error code
        # survives to the client; the UI needs to tell "enable 2FA" apart from
        # "you don't have permission", which a plain reason string cannot do.
        await self._enforce_org_mfa_policy(resource_uuid, config)

        # Route to appropriate check based on action
        if action == AccessAction.READ:
            return await self._check_read_access(resource_uuid, context, config)
        else:
            return await self._check_write_access(resource_uuid, action, config, require_ownership)

    async def _check_read_access(
        self,
        resource_uuid: str,
        context: AccessContext,
        config: ResourceConfig,
    ) -> AccessDecision:
        """Handle read access checks based on context."""
        user_id = self._get_user_id()

        # Anonymous user
        if user_id == 0:
            return await self._check_anonymous_read_access(resource_uuid, config)

        # Dashboard context: admins/authors see everything
        if context == AccessContext.DASHBOARD:
            return await self._check_dashboard_read_access(resource_uuid, config)

        # Public view context
        return await self._check_public_view_read_access(resource_uuid, config)

    async def _check_anonymous_read_access(
        self,
        resource_uuid: str,
        config: ResourceConfig,
    ) -> AccessDecision:
        """Check if anonymous user can read the resource."""
        is_public, is_published = await self._is_public_and_published(resource_uuid, config)

        # For resources with published field, both must be true
        if config.has_published_field:
            if is_public and is_published:
                return AccessDecision(
                    allowed=True,
                    reason="Resource is public and published",
                    via_public=True,
                    resource_uuid=resource_uuid,
                    user_id=0,
                    action="read",
                )
            return AccessDecision(
                allowed=False,
                reason="Resource is not public or not published",
                resource_uuid=resource_uuid,
                user_id=0,
                action="read",
            )

        # For resources without published field (communities), only check public
        if is_public:
            return AccessDecision(
                allowed=True,
                reason="Resource is public",
                via_public=True,
                resource_uuid=resource_uuid,
                user_id=0,
                action="read",
            )
        return AccessDecision(
            allowed=False,
            reason="Resource is not public",
            resource_uuid=resource_uuid,
            user_id=0,
            action="read",
        )

    async def _check_dashboard_read_access(
        self,
        resource_uuid: str,
        config: ResourceConfig,
    ) -> AccessDecision:
        """Check dashboard read access - admins/authors see everything."""
        user_id = self._get_user_id()

        # Check admin/maintainer status first
        is_admin = await self._is_admin_or_maintainer(resource_uuid)
        if is_admin:
            return AccessDecision(
                allowed=True,
                reason="User is admin/maintainer",
                via_admin=True,
                resource_uuid=resource_uuid,
                user_id=user_id,
                action="read",
                context="dashboard",
            )

        # Check authorship if supported
        if config.supports_authorship:
            is_author = await self._is_resource_author(resource_uuid)
            if is_author:
                return AccessDecision(
                    allowed=True,
                    reason="User is resource author",
                    via_authorship=True,
                    resource_uuid=resource_uuid,
                    user_id=user_id,
                    action="read",
                    context="dashboard",
                )

        # Fall through to public view rules. Note: public_view's usergroup rule
        # requires is_published=True, so usergroup members on unpublished
        # resources still get denied here, which is the intended behavior.
        return await self._check_public_view_read_access(resource_uuid, config)

    async def _check_public_view_read_access(
        self,
        resource_uuid: str,
        config: ResourceConfig,
    ) -> AccessDecision:
        """Check public view read access with full rule chain."""
        user_id = self._get_user_id()
        is_public, is_published = await self._is_public_and_published(resource_uuid, config)

        logger.debug("[ACCESS_CHECK] resource_uuid=%s, user_id=%s, is_public=%s, is_published=%s", resource_uuid, user_id, is_public, is_published)

        # Rule 1: Public + published = OK for everyone
        if config.has_published_field:
            if is_public and is_published:
                return AccessDecision(
                    allowed=True,
                    reason="Resource is public and published",
                    via_public=True,
                    resource_uuid=resource_uuid,
                    user_id=user_id,
                    action="read",
                )
        else:
            # No published field (communities) - just check public
            if is_public:
                return AccessDecision(
                    allowed=True,
                    reason="Resource is public",
                    via_public=True,
                    resource_uuid=resource_uuid,
                    user_id=user_id,
                    action="read",
                )

        # Rule 2: Check authorship (if supported)
        if config.supports_authorship:
            is_author = await self._is_resource_author(resource_uuid)
            logger.debug("[ACCESS_CHECK] Rule 2 - is_author=%s", is_author)
            if is_author:
                return AccessDecision(
                    allowed=True,
                    reason="User is resource author",
                    via_authorship=True,
                    resource_uuid=resource_uuid,
                    user_id=user_id,
                    action="read",
                )

        # Rule 3: Admin/maintainer always has access
        is_admin = await self._is_admin_or_maintainer(resource_uuid)
        if is_admin:
            return AccessDecision(
                allowed=True,
                reason="User is admin/maintainer",
                via_admin=True,
                resource_uuid=resource_uuid,
                user_id=user_id,
                action="read",
            )

        # Rule 4: Check role-based permissions (only for public resources)
        # Non-public resources should only be accessible via authorship, admin, or usergroup membership
        if is_public:
            # A draft (public but unpublished) is only for people who can edit
            # it: every member role carries the read right, so reading a draft
            # takes the role's update right instead.
            role_action = "update" if config.has_published_field and not is_published else "read"
            has_role_permission = await authorization_verify_based_on_roles(
                self.request, user_id, role_action, resource_uuid, self.db_session
            )
            if has_role_permission:
                return AccessDecision(
                    allowed=True,
                    reason="User has role permission",
                    via_role=True,
                    resource_uuid=resource_uuid,
                    user_id=user_id,
                    action="read",
                )

        # Rule 5: Check UserGroup membership (if supported)
        if config.supports_usergroups:
            has_usergroup_access = await self._check_usergroup_membership(resource_uuid, is_public)
            if has_usergroup_access and await self._blocked_by_enclosing_folder(resource_uuid, config):
                has_usergroup_access = False
            logger.debug("[ACCESS_CHECK] Rule 5 - has_usergroup_access=%s, is_published=%s", has_usergroup_access, is_published)

            # For resources with published field, UserGroup access requires published=True
            if config.has_published_field:
                if has_usergroup_access and is_published:
                    return AccessDecision(
                        allowed=True,
                        reason="User is member of linked UserGroup and resource is published",
                        via_usergroup=True,
                        resource_uuid=resource_uuid,
                        user_id=user_id,
                        action="read",
                    )
            else:
                # No published field - UserGroup access is sufficient
                if has_usergroup_access:
                    return AccessDecision(
                        allowed=True,
                        reason="User is member of linked UserGroup",
                        via_usergroup=True,
                        resource_uuid=resource_uuid,
                        user_id=user_id,
                        action="read",
                    )

        # All checks failed
        return AccessDecision(
            allowed=False,
            reason="User does not have access to this resource",
            resource_uuid=resource_uuid,
            user_id=user_id,
            action="read",
        )

    async def _check_write_access(
        self,
        resource_uuid: str,
        action: AccessAction,
        config: ResourceConfig,
        require_ownership: bool,
    ) -> AccessDecision:
        """Handle write access checks (create, update, delete)."""
        user_id = self._get_user_id()

        # Anonymous users cannot write
        if user_id == 0:
            return AccessDecision(
                allowed=False,
                reason="You must be logged in to perform this action",
                resource_uuid=resource_uuid,
                user_id=0,
                action=action.value,
            )

        # Special handling for NEW resource creation (e.g., "course_x", "podcast_x")
        # These are top-level resource creations that only need role permissions
        if action == AccessAction.CREATE and resource_uuid.endswith("_x"):
            return await self._check_create_permission(resource_uuid, config)

        # SECURITY: For CREATE actions on existing resources (content creation),
        # require ownership. This prevents users from creating activities/chapters
        # in courses they don't own, even if they have general "create" permission.
        # For update/delete, always check ownership requirements.
        if require_ownership or action in [AccessAction.CREATE, AccessAction.UPDATE, AccessAction.DELETE]:
            return await self._check_ownership_access(resource_uuid, action, config)

        # Default: check role-based permissions
        has_role_permission = await authorization_verify_based_on_roles(
            self.request, user_id, action.value, resource_uuid, self.db_session
        )
        if has_role_permission:
            return AccessDecision(
                allowed=True,
                reason="User has role permission",
                via_role=True,
                resource_uuid=resource_uuid,
                user_id=user_id,
                action=action.value,
            )

        return AccessDecision(
            allowed=False,
            reason=f"User does not have permission to {action.value} this resource",
            resource_uuid=resource_uuid,
            user_id=user_id,
            action=action.value,
        )

    async def _check_create_permission(
        self,
        resource_uuid: str,
        config: ResourceConfig,
    ) -> AccessDecision:
        """Check if user can create new resources of this type."""
        user_id = self._get_user_id()

        # Check role-based create permission
        has_create_permission = await authorization_verify_based_on_roles(
            self.request, user_id, "create", resource_uuid, self.db_session
        )
        if has_create_permission:
            return AccessDecision(
                allowed=True,
                reason="User has create permission via role",
                via_role=True,
                resource_uuid=resource_uuid,
                user_id=user_id,
                action="create",
            )

        # Check admin/maintainer status
        # For creation, we check against a placeholder - need org context
        is_admin = await authorization_verify_based_on_org_admin_status(
            self.request, user_id, "create", resource_uuid, self.db_session
        )
        if is_admin:
            return AccessDecision(
                allowed=True,
                reason="User is admin/maintainer",
                via_admin=True,
                resource_uuid=resource_uuid,
                user_id=user_id,
                action="create",
            )

        return AccessDecision(
            allowed=False,
            reason=f"User does not have permission to create {config.resource_type}",
            resource_uuid=resource_uuid,
            user_id=user_id,
            action="create",
        )

    async def _check_ownership_access(
        self,
        resource_uuid: str,
        action: AccessAction,
        config: ResourceConfig,
    ) -> AccessDecision:
        """Check write access requiring ownership."""
        user_id = self._get_user_id()

        # Check authorship if supported
        if config.supports_authorship:
            is_author = await self._is_resource_author(resource_uuid)
            if is_author:
                return AccessDecision(
                    allowed=True,
                    reason=f"User is resource author and can {action.value}",
                    via_authorship=True,
                    resource_uuid=resource_uuid,
                    user_id=user_id,
                    action=action.value,
                )

        # Check admin/maintainer status
        is_admin = await self._is_admin_or_maintainer(resource_uuid)
        if is_admin:
            return AccessDecision(
                allowed=True,
                reason="User is admin/maintainer",
                via_admin=True,
                resource_uuid=resource_uuid,
                user_id=user_id,
                action=action.value,
            )

        # Check role-based permissions. Adding content to an existing resource
        # changes that resource, so it needs the role's update right (any, or
        # own via authorship). The role's create right only covers making new
        # top-level resources, which every instructor has.
        role_action = "update" if action == AccessAction.CREATE else action.value
        has_role_permission = await authorization_verify_based_on_roles(
            self.request, user_id, role_action, resource_uuid, self.db_session
        )
        if has_role_permission:
            return AccessDecision(
                allowed=True,
                reason="User has role permission",
                via_role=True,
                resource_uuid=resource_uuid,
                user_id=user_id,
                action=action.value,
            )

        return AccessDecision(
            allowed=False,
            reason=f"You must be the resource owner or have admin/maintainer role to {action.value} this resource",
            resource_uuid=resource_uuid,
            user_id=user_id,
            action=action.value,
        )

    async def _check_api_token_access(
        self,
        resource_uuid: str,
        action: AccessAction,
        config: ResourceConfig,
    ) -> AccessDecision:
        """Check API token permissions with org boundary enforcement."""
        api_token_user = self.current_user

        # For creation, check if token has create permission
        if action == AccessAction.CREATE and resource_uuid.endswith("_x"):
            if not api_token_user.rights:
                return AccessDecision(
                    allowed=False,
                    reason="API token has no permissions configured",
                    resource_uuid=resource_uuid,
                    action=action.value,
                )

            rights = api_token_user.rights
            if isinstance(rights, dict):
                resource_rights = rights.get(config.resource_type, {})
                has_permission = resource_rights.get("action_create", False)
            else:
                resource_rights = getattr(rights, config.resource_type, None)
                has_permission = getattr(resource_rights, "action_create", False) if resource_rights else False

            if has_permission:
                return AccessDecision(
                    allowed=True,
                    reason="API token has create permission",
                    resource_uuid=resource_uuid,
                    action=action.value,
                )
            return AccessDecision(
                allowed=False,
                reason=f"API token does not have permission to create {config.resource_type}",
                resource_uuid=resource_uuid,
                action=action.value,
            )

        # For existing resources, verify org boundary
        resource = await self._get_resource(resource_uuid, config)
        if not resource:
            return AccessDecision(
                allowed=False,
                reason="Resource not found",
                resource_uuid=resource_uuid,
                action=action.value,
            )

        # CRITICAL: Verify resource belongs to token's organization
        if hasattr(resource, 'org_id') and resource.org_id != api_token_user.org_id:
            return AccessDecision(
                allowed=False,
                reason="API token cannot access resources outside its organization",
                resource_uuid=resource_uuid,
                action=action.value,
            )

        # Check token's rights for this action
        if not api_token_user.rights:
            return AccessDecision(
                allowed=False,
                reason="API token has no permissions configured",
                resource_uuid=resource_uuid,
                action=action.value,
            )

        # Adding content to an existing resource changes it, so it takes the
        # token's update right, same as the user path; action_create only
        # covers new top-level resources (handled above).
        right_action = "update" if action == AccessAction.CREATE else action.value
        rights = api_token_user.rights
        if isinstance(rights, dict):
            resource_rights = rights.get(config.resource_type, {})
            has_permission = resource_rights.get(f"action_{right_action}", False)
        else:
            resource_rights = getattr(rights, config.resource_type, None)
            has_permission = getattr(resource_rights, f"action_{right_action}", False) if resource_rights else False

        if has_permission:
            return AccessDecision(
                allowed=True,
                reason=f"API token has {action.value} permission",
                resource_uuid=resource_uuid,
                action=action.value,
            )
        return AccessDecision(
            allowed=False,
            reason=f"API token does not have '{action.value}' permission for {config.resource_type}",
            resource_uuid=resource_uuid,
            action=action.value,
        )

    # Helper methods

    def _get_user_id(self) -> int:
        """Get the current user's ID."""
        if isinstance(self.current_user, (APITokenUser, BackofficeAPITokenUser)):
            return 0  # token ids are not user ids
        return self.current_user.id if self.current_user else 0

    async def _resolve_parent_resource_uuid(
        self,
        resource_uuid: str,
        config: ResourceConfig,
    ) -> Optional[str]:
        """
        Resolve the parent resource UUID for child resources.

        For example:
        - chapter_xxx -> course_yyy
        - activity_xxx -> chapter_yyy -> course_zzz
        - episode_xxx -> podcast_yyy

        Args:
            resource_uuid: UUID of the child resource
            config: Configuration for the child resource type

        Returns:
            The parent resource's UUID, or None if not found
        """
        if not config.parent_resource_type or not config.parent_id_field:
            return None

        if resource_uuid in self._parent_uuid_cache:
            return self._parent_uuid_cache[resource_uuid]

        # Get the child resource
        resource = await self._get_resource(resource_uuid, config)
        if not resource:
            logger.warning(f"Child resource not found: {resource_uuid}")
            return None

        # Get the parent ID from the child resource
        parent_id = getattr(resource, config.parent_id_field, None)
        if not parent_id:
            logger.warning(f"Parent ID field '{config.parent_id_field}' not found on {resource_uuid}")
            return None

        # Get the parent config to determine how to look up the parent
        parent_config = RESOURCE_CONFIGS.get(config.parent_resource_type)
        if not parent_config:
            logger.error(f"Parent resource type '{config.parent_resource_type}' not found in config")
            return None

        # Look up the parent resource to get its UUID
        parent_uuid = await self._get_parent_uuid_by_id(parent_id, parent_config)
        self._parent_uuid_cache[resource_uuid] = parent_uuid
        return parent_uuid

    async def _get_parent_uuid_by_id(
        self,
        parent_id: int,
        parent_config: ResourceConfig,
    ) -> Optional[str]:
        """Look up parent resource UUID by its ID."""
        if parent_config.resource_type == "courses":
            from src.db.courses.courses import Course
            statement = select(Course).where(Course.id == parent_id)
            parent = (await self.db_session.execute(statement)).scalars().first()
            return parent.course_uuid if parent else None

        elif parent_config.resource_type == "podcasts":
            from src.db.podcasts.podcasts import Podcast
            statement = select(Podcast).where(Podcast.id == parent_id)
            parent = (await self.db_session.execute(statement)).scalars().first()
            return parent.podcast_uuid if parent else None

        elif parent_config.resource_type == "communities":
            from src.db.communities.communities import Community
            statement = select(Community).where(Community.id == parent_id)
            parent = (await self.db_session.execute(statement)).scalars().first()
            return parent.community_uuid if parent else None

        elif parent_config.resource_type == "coursechapters":
            from src.db.courses.chapters import Chapter
            statement = select(Chapter).where(Chapter.id == parent_id)
            parent = (await self.db_session.execute(statement)).scalars().first()
            return parent.chapter_uuid if parent else None

        return None

    async def _is_public_and_published(
        self,
        resource_uuid: str,
        config: ResourceConfig,
    ) -> tuple[bool, bool]:
        """Check if resource is public and published."""
        cached = self._public_published_cache.get(resource_uuid)
        if cached is not None:
            return cached

        resource = await self._get_resource(resource_uuid, config)
        if not resource:
            result = (False, False)
        else:
            is_public = getattr(resource, 'public', False)
            is_published = getattr(resource, 'published', True) if config.has_published_field else True
            # Library privacy is folder-aware: a media or folder below ANY
            # private folder, at any depth, is private even if its own `public`
            # flag is True (most-restrictive wins). This makes a direct read
            # deny for every caller of check_access.
            if is_public and config.resource_type in ("media", "folders"):
                enclosing = await self._enclosing_folders(resource, config)
                if enclosing and enclosing[0].any_private(enclosing[1]):
                    is_public = False
            result = (is_public, is_published)

        self._public_published_cache[resource_uuid] = result
        return result

    async def _enclosing_folders(self, resource, config: ResourceConfig):
        """(org folder tree, folder ids directly holding ``resource``) for a
        media or folder, or None when it sits at the library root."""
        library = _library_access()
        if config.resource_type == "media":
            folder_ids = self._media_folder_ids.get(resource.media_uuid)
            if folder_ids is None:
                folder_ids = await library.media_folder_ids(self.db_session, resource.media_uuid)
        elif config.resource_type == "folders" and resource.parent_folder_id is not None:
            folder_ids = [resource.parent_folder_id]
        else:
            return None
        if not folder_ids:
            return None
        tree = self._folder_trees.get(resource.org_id)
        if tree is None:
            tree = await library.load_folder_tree(self.db_session, resource.org_id)
            self._folder_trees[resource.org_id] = tree
        return tree, folder_ids

    async def _blocked_by_enclosing_folder(self, resource_uuid: str, config: ResourceConfig) -> bool:
        """True if a private folder above this media/folder is restricted to
        UserGroups the caller is not in: the restriction covers its content."""
        if config.resource_type not in ("media", "folders"):
            return False
        resource = await self._get_resource(resource_uuid, config)
        enclosing = await self._enclosing_folders(resource, config) if resource else None
        if not enclosing:
            return False
        if self._viewer_folder_grants is None:
            self._viewer_folder_grants = await _library_access().viewer_folder_grants(
                self.db_session, self._get_user_id()
            )
        groups, authored = self._viewer_folder_grants
        tree, folder_ids = enclosing
        return tree.blocks(folder_ids, groups, authored)

    async def _is_resource_author(self, resource_uuid: str) -> bool:
        """Check if current user is the author of the resource."""
        user_id = self._get_user_id()
        if user_id == 0:
            return False

        cached = self._author_cache.get(resource_uuid)
        if cached is not None:
            return cached

        # Shared with the paywall's manager check and the role fallback.
        from src.security.rbac.rbac import user_is_active_author

        is_valid = await user_is_active_author(user_id, resource_uuid, self.db_session)
        # Authorship is an org-scoped grant: someone removed from the org must
        # not keep editing its content through a leftover author row.
        if is_valid:
            is_valid = await self._is_member_of_resource_org(resource_uuid, user_id)
        self._author_cache[resource_uuid] = is_valid
        return is_valid

    async def _enforce_org_mfa_policy(self, resource_uuid: str, config: ResourceConfig) -> None:
        """Block a signed-in user who is past their org's two-factor deadline.

        The resource lookup is memoized and every downstream check fetches it
        anyway, so on the common path (no policy configured) this costs one
        cached read plus one org-config read per request.
        """
        user_id = self._get_user_id()
        if user_id == 0:
            return

        try:
            resource = await self._get_resource(resource_uuid, config)
            org_id = getattr(resource, "org_id", None) if resource is not None else None
        except Exception:
            # Failing to resolve the resource here must not deny access: the
            # normal RBAC checks below do their own lookup and will reject
            # properly if the resource is genuinely unreachable. This policy is
            # an extra restriction on top, never the only thing standing
            # between a stranger and the data.
            logger.debug("MFA policy: could not resolve resource org", exc_info=True)
            return

        if not org_id:
            return

        from src.services.orgs.mfa_policy import enforce_org_mfa_policy
        from src.services.orgs.auth_policy import enforce_org_auth_policy

        await enforce_org_mfa_policy(self.db_session, user_id, org_id)
        await enforce_org_auth_policy(self.db_session, user_id, org_id)

    async def _is_admin_or_maintainer(self, resource_uuid: str) -> bool:
        """Check if current user is admin/maintainer in the resource's organization."""
        user_id = self._get_user_id()
        if user_id == 0:
            return False

        cached = self._admin_cache.get(resource_uuid)
        if cached is not None:
            return cached

        org_id = getattr(self._resource_cache.get(resource_uuid), "org_id", None)
        if org_id is not None and org_id in self._org_admin_cache:
            result = self._org_admin_cache[org_id]
        else:
            result = await authorization_verify_based_on_org_admin_status(
                self.request, user_id, "read", resource_uuid, self.db_session
            )
            if org_id is not None:
                self._org_admin_cache[org_id] = result
        self._admin_cache[resource_uuid] = result
        return result

    async def _check_usergroup_membership(self, resource_uuid: str, is_public: bool = False) -> bool:
        """Check if user has access via UserGroup membership."""
        user_id = self._get_user_id()
        if user_id == 0:
            return False

        cache_key = (resource_uuid, is_public)
        cached = self._usergroup_cache.get(cache_key)
        if cached is not None:
            return cached

        # Check if resource has any UserGroups linked
        usergroup_resources = self._usergroup_links.get(resource_uuid)
        if usergroup_resources is None:
            usergroup_stmt = select(UserGroupResource).where(
                UserGroupResource.resource_uuid == resource_uuid
            )
            usergroup_resources = (await self.db_session.execute(usergroup_stmt)).scalars().all()

        # If no UserGroups linked, resource is accessible to any authenticated
        # MEMBER OF ITS ORGANIZATION.
        #
        # UsersOnly semantics: public=false + no linked group = signed-in users
        # only; the anonymous branch short-circuits above via user_id == 0.
        # "Signed-in" alone is not enough: this returned True for any account on
        # the deployment, so an admin who set a course, folder, media item, board
        # or community to "Users Only" was in fact publishing it to every user of
        # every other tenant. Membership in the owning org is what the setting is
        # understood to mean.
        if not usergroup_resources:
            allowed = await self._is_member_of_resource_org(resource_uuid, user_id)
            self._usergroup_cache[cache_key] = allowed
            return allowed

        # Check if user is a member of any linked UserGroup. Every link keeps
        # the resource restricted, but only links whose access window is open
        # grant access, and only to memberships that have not expired.
        now = datetime.now(timezone.utc)
        usergroup_ids = [
            ugr.usergroup_id for ugr in usergroup_resources
            if _window_open(getattr(ugr, "starts_at", None), getattr(ugr, "expires_at", None), now)
        ]
        in_group = bool(usergroup_ids) and not (
            await self._current_groups_among(user_id, usergroup_ids, resource_uuid in self._usergroup_links, now)
        ).isdisjoint(usergroup_ids)

        result = in_group and await self._is_member_of_resource_org(
            resource_uuid, user_id
        )
        self._usergroup_cache[cache_key] = result
        return result

    async def _current_groups_among(
        self, user_id: int, usergroup_ids: list[int], listed: bool, now: datetime
    ) -> set[int]:
        """The groups the user is in, among those of one resource. For a
        ``listed`` (primed) one, among those of the whole listing: asked once,
        kept in the session memo, which any write drops."""
        from src.services.usergroups.windows import ugu_current

        memo = session_memo(self.db_session) if listed else None
        key = ("listed_groups", user_id)
        asked = set(usergroup_ids)
        if memo is not None:
            known, joined = memo.get(key, (set(), set()))
            if asked <= known:
                return joined
            asked.update(link.usergroup_id for links in self._usergroup_links.values() for link in links)
        joined = set((await self.db_session.execute(
            select(UserGroupUser.usergroup_id).where(
                UserGroupUser.usergroup_id.in_(asked),
                UserGroupUser.user_id == user_id,
                ugu_current(now),
            )
        )).scalars().all())
        if memo is not None:
            memo[key] = (asked, joined)
        return joined

    async def _is_member_of_resource_org(self, resource_uuid: str, user_id: int) -> bool:
        """Is the caller a member of the organization that owns this resource?

        Used by the "signed-in users only" fallback, which must not treat an
        account on another tenant as an authorized reader. Resources that carry
        no org (or whose org cannot be resolved) fall back to the previous
        signed-in-only behaviour rather than denying access, so this cannot
        lock anyone out of a resource type it does not understand.
        """
        config = get_resource_config(resource_uuid)
        if not config:
            return True

        org_id = await self._resource_org_id(resource_uuid, config)
        if org_id is None:
            return True

        from src.security.org_auth import is_org_member

        return await is_org_member(user_id, org_id, self.db_session)

    async def _resource_org_id(self, resource_uuid: str, config: ResourceConfig) -> Optional[int]:
        """The organization that owns a resource, or None when unknown."""
        resource = await self._get_resource(resource_uuid, config)
        org_id = getattr(resource, "org_id", None) if resource else None

        # Nested resources (chapters, activities…) carry no org_id of their own;
        # resolve it from the parent the same way the rest of the checker does.
        if org_id is None and resource is not None:
            parent_uuid = await self._resolve_parent_resource_uuid(resource_uuid, config)
            if parent_uuid:
                parent_config = get_resource_config(parent_uuid)
                if parent_config:
                    parent = await self._get_resource(parent_uuid, parent_config)
                    org_id = getattr(parent, "org_id", None) if parent else None
        return org_id

    async def _get_resource(self, resource_uuid: str, config: ResourceConfig):
        """Get the resource from the database with caching."""
        if resource_uuid in self._resource_cache:
            return self._resource_cache[resource_uuid]

        resource = None
        located = _resource_model(config.resource_type)
        if located is not None:
            model, uuid_field = located
            # Endpoints usually load the row before checking access to it.
            # Selecting it again would return that same instance anyway, so
            # take it from the session and save the round trip.
            resource = _loaded_in_session(self.db_session, model, uuid_field, resource_uuid)
            if resource is None:
                statement = select(model).where(getattr(model, uuid_field) == resource_uuid)
                resource = (await self.db_session.execute(statement)).scalars().first()

        self._resource_cache[resource_uuid] = resource
        return resource


def _resource_model(resource_type: str):
    """The model and uuid column for an RBAC resource type, or None."""
    if resource_type == "courses":
        from src.db.courses.courses import Course
        return Course, "course_uuid"
    if resource_type == "podcasts":
        from src.db.podcasts.podcasts import Podcast
        return Podcast, "podcast_uuid"
    if resource_type == "communities":
        from src.db.communities.communities import Community
        return Community, "community_uuid"
    if resource_type in ("folders", "media"):
        from src.core.ee_hooks import is_ee_available
        if not is_ee_available():  # The library is EE-only
            return None
    if resource_type == "folders":
        from src.db.folders.folders import Folder
        return Folder, "folder_uuid"
    if resource_type == "media":
        from src.db.media.media import Media
        return Media, "media_uuid"
    if resource_type == "boards":
        from src.core.ee_hooks import get_ee_module
        boards = get_ee_module("ee.db.boards")  # Boards are EE-only
        return (boards.Board, "board_uuid") if boards is not None else None
    if resource_type == "playgrounds":
        from src.core.ee_hooks import get_ee_module
        playgrounds = get_ee_module("ee.db.playgrounds")  # Plays are EE-only
        return (playgrounds.Playground, "playground_uuid") if playgrounds is not None else None
    # Child resources
    if resource_type == "coursechapters":
        from src.db.courses.chapters import Chapter
        return Chapter, "chapter_uuid"
    if resource_type == "activities":
        from src.db.courses.activities import Activity
        return Activity, "activity_uuid"
    if resource_type == "episodes":
        from src.db.podcasts.episodes import PodcastEpisode
        return PodcastEpisode, "episode_uuid"
    if resource_type == "discussions":
        from src.db.communities.discussions import Discussion
        return Discussion, "discussion_uuid"
    return None


def _loaded_in_session(db_session, model, uuid_field: str, resource_uuid: str):
    """A live, fully loaded ``model`` row with that uuid already in the session.

    Only rows whose attributes are all loaded qualify: touching an expired
    attribute would lazy-load it, which async sessions can't do.
    """
    try:
        candidates = list(db_session.sync_session.identity_map.values())
        # Deleted in this session but not flushed yet: a SELECT would flush
        # the delete first and find nothing.
        pending_deletes = db_session.sync_session.deleted
    except Exception:
        # Not a real AsyncSession (e.g. a test double); just query.
        return None
    columns = None
    for obj in candidates:
        if type(obj) is not model:
            continue
        if columns is None:
            columns = {attr.key for attr in sa_inspect(model).column_attrs}
        state = sa_inspect(obj)
        if (
            state.deleted
            or state.was_deleted
            or obj in pending_deletes
            or columns & (state.unloaded | state.expired_attributes)
        ):
            continue
        if state.dict.get(uuid_field) == resource_uuid:
            return obj
    return None


# Convenience functions for quick access checks

def _get_request_checker(
    request: Request,
    db_session: AsyncSession,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
) -> "ResourceAccessChecker":
    """
    Return a ResourceAccessChecker scoped to the current request, reusing the
    same instance (and its memoization caches) across every RBAC call within
    that request. This collapses what was previously 2–3× redundant author /
    admin / usergroup / resource lookups per course endpoint.
    """
    # Service helpers are sometimes called without a live request (tests,
    # background tasks); only memoize when there is one.
    existing = getattr(getattr(request, "state", None), "rbac_checker", None)
    if (
        existing is not None
        and existing.db_session is db_session
        and existing.current_user is current_user
    ):
        return existing

    checker = ResourceAccessChecker(request, db_session, current_user)
    try:
        request.state.rbac_checker = checker
    except Exception:
        # request.state may be unavailable in non-HTTP contexts (tests, tasks)
        pass
    return checker


async def prime_resource_access(
    request: Request,
    db_session: AsyncSession,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    resources: list,
    uuid_field: str,
) -> None:
    """Seed this request's access checks with rows a listing loaded in bulk."""
    await _get_request_checker(request, db_session, current_user).prime(resources, uuid_field)


async def check_resource_access(
    request: Request,
    db_session: AsyncSession,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    resource_uuid: str,
    action: AccessAction,
    context: AccessContext = AccessContext.PUBLIC_VIEW,
    require_ownership: bool = False,
    raise_on_deny: bool = True,
) -> AccessDecision:
    """
    Convenience function for checking resource access.

    Args:
        request: FastAPI request object
        db_session: Database session
        current_user: Current user
        resource_uuid: UUID of the resource
        action: Action to perform
        context: Access context
        require_ownership: Whether ownership is required for write operations
        raise_on_deny: If True, raises HTTPException on denial

    Returns:
        AccessDecision

    Raises:
        HTTPException: If access denied and raise_on_deny is True
    """
    checker = _get_request_checker(request, db_session, current_user)
    decision = await checker.check_access(resource_uuid, action, context, require_ownership)

    if not decision.allowed and raise_on_deny:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=decision.reason,
        )

    return decision
