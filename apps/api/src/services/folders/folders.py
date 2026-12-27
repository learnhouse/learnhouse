from datetime import datetime
from typing import Any, List, Optional
from uuid import uuid4

from fastapi import HTTPException, Request
from sqlalchemy import delete
from sqlmodel import and_, or_, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.users import AnonymousUser, APITokenUser, PublicUser
from src.db.folders.folders import (
    Folder,
    FolderBreadcrumb,
    FolderContentItem,
    FolderCreate,
    FolderRead,
    FolderUpdate,
    FolderUpdateOrder,
)
from src.db.folders.folder_content import FolderContent
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.resource_authors import (
    ResourceAuthor,
    ResourceAuthorshipEnum,
    ResourceAuthorshipStatusEnum,
)
from src.security.api_token_utils import require_token_right
from src.security.auth import resolve_acting_user_id
from src.security.org_auth import (
    is_org_member,
    require_org_create_permission,
    require_org_role_permission,
)
from src.security.rbac import check_resource_access, AccessAction
from src.security.rbac.resource_access import prime_resource_access
from src.services.webhooks.dispatch import dispatch_webhooks


# ----------------------------------------------------------------------------
# Folder ordering: org-scoped, admin-controlled sort mode
# ----------------------------------------------------------------------------

VALID_SORT_MODES = ("name_asc", "name_desc", "newest", "oldest", "manual")


async def _get_folders_sort_mode(db_session: AsyncSession, org_id: int) -> str:
    """Read the org's library folders.sort_mode from organization_config.

    Stored at config["general"]["folders"]["sort_mode"]. Falls back to the v1
    features.folders location, then to the deterministic default "name_asc".
    """
    from src.services.orgs.org_config_lookup import get_session_org_config

    org_config = await get_session_org_config(db_session, org_id)
    if org_config is None:
        return "name_asc"

    config = org_config.config or {}
    mode = (
        (config.get("general", {}) or {}).get("folders", {}) or {}
    ).get("sort_mode")
    if not mode:
        mode = (
            (config.get("features", {}) or {}).get("folders", {}) or {}
        ).get("sort_mode")
    if mode not in VALID_SORT_MODES:
        return "name_asc"
    return mode


def _apply_folder_sort(statement, sort_mode: str):
    """Append the ORDER BY for the given sort mode to a Folder select."""
    if sort_mode == "name_desc":
        return statement.order_by(Folder.name.desc())
    if sort_mode == "newest":
        return statement.order_by(Folder.creation_date.desc())
    if sort_mode == "oldest":
        return statement.order_by(Folder.creation_date.asc())
    if sort_mode == "manual":
        return statement.order_by(Folder.order.asc(), Folder.id.asc())
    # name_asc (default)
    return statement.order_by(Folder.name.asc())


def _item_name(item: FolderContentItem) -> str:
    """Display name of a resolved item. Courses/media expose `name`, some
    resources only carry a `title`. Lowercased to match the client comparator."""
    resource = item.resource or {}
    return str(resource.get("name") or resource.get("title") or "").lower()


def _item_date(item: FolderContentItem) -> str:
    """Creation timestamp of a resolved item, in the same fallback order the
    client comparator uses (creation_date -> created_at -> update_date).
    'newest'/'oldest' mean creation date on both sides; every course carries a
    non-empty update_date, so preferring it would put the API and the browser in
    permanent disagreement. Timestamps are stored as sortable strings."""
    resource = item.resource or {}
    return str(
        resource.get("creation_date")
        or resource.get("created_at")
        or resource.get("update_date")
        or ""
    )


def _sort_items(
    items: List[FolderContentItem], sort_mode: str
) -> List[FolderContentItem]:
    """Order a folder's CONTENT items by the org's sort mode, mirroring
    _apply_folder_sort so folders and their content agree.

    FolderContent.position is applied first and Python's sort is stable, so the
    admin's drag order stays the tiebreaker for the name modes, and is the only
    key in 'manual' mode. The date modes break ties by name instead, the way the
    client comparator does (`_dateOf(b) - _dateOf(a) || byName(a, b)`).
    """
    items.sort(key=lambda i: i.position)
    if sort_mode == "manual":
        return items
    if sort_mode == "name_desc":
        items.sort(key=_item_name, reverse=True)
    elif sort_mode == "newest":
        items.sort(key=_item_name)
        items.sort(key=_item_date, reverse=True)
    elif sort_mode == "oldest":
        items.sort(key=_item_name)
        items.sort(key=_item_date)
    else:  # name_asc (default)
        items.sort(key=_item_name)
    return items


# ----------------------------------------------------------------------------
# Resource resolution: folders are polymorphic containers
# ----------------------------------------------------------------------------

def _resource_registry():
    """prefix -> (resource_type label, model, uuid_field). Lazy to avoid cycles."""
    from src.db.courses.courses import Course
    from src.db.podcasts.podcasts import Podcast
    from src.db.communities.communities import Community
    from src.db.media.media import Media
    from src.core.ee_hooks import get_ee_module

    registry = {
        "course_": ("courses", Course, "course_uuid"),
        "podcast_": ("podcasts", Podcast, "podcast_uuid"),
        "community_": ("communities", Community, "community_uuid"),
        "media_": ("media", Media, "media_uuid"),
    }
    # Boards are an EE feature: without EE a board_ uuid is unknown.
    boards = get_ee_module("ee.db.boards")
    if boards is not None:
        registry["board_"] = ("boards", boards.Board, "board_uuid")
    # Plays are an EE feature: without EE a playground_ uuid is unknown.
    playgrounds = get_ee_module("ee.db.playgrounds")
    if playgrounds is not None:
        registry["playground_"] = ("playgrounds", playgrounds.Playground, "playground_uuid")
    return registry


def _public_resource_dump(resource) -> dict:
    """Serialize a resolved resource for the client.

    Media rows must go through MediaRead: dumping the table model would ship
    `file_id` and `storage_key`, and the whole point of the randomized storage
    key is that the client can never derive a storage path (bytes are only
    reachable via GET /media/{uuid}/file).
    """
    from src.core.ee_hooks import get_ee_module
    from src.db.communities.communities import Community
    from src.db.media.media import Media, MediaRead
    from src.services.communities.communities import community_read

    if isinstance(resource, Media):
        return MediaRead.model_validate(resource, from_attributes=True).model_dump()
    boards = get_ee_module("ee.db.boards")  # only an EE install has boards
    if boards is not None and isinstance(resource, boards.Board):
        # The table row carries the raw collaborative document (ydoc_state).
        return boards.BoardRead.model_validate(resource, from_attributes=True).model_dump()
    if isinstance(resource, Community):
        # The moderators' word list is not for readers.
        return community_read(resource).model_dump()
    return resource.model_dump()


# Resource types gated by their own RBAC rules (usergroup links, folder-aware
# media privacy); filtered per item through check_resource_access.
_RBAC_GATED_RESOURCE_TYPES = ("boards", "communities", "media")


async def _can_read(request, current_user, db_session: AsyncSession, resource_uuid: str) -> bool:
    try:
        decision = await check_resource_access(
            request, db_session, current_user, resource_uuid, AccessAction.READ,
            raise_on_deny=False,
        )
    except HTTPException:
        # Org two-factor/auth policies raise even with raise_on_deny=False;
        # in a listing that just means the item is not shown.
        return False
    return bool(decision.allowed)


async def _can_read_item(
    request, current_user, db_session: AsyncSession, resource_type: str, resource, resource_uuid: str
) -> bool:
    """Per-item read for the RBAC-gated types. Boards go through the boards
    service's own rule, which also keeps private boards with no linked
    UserGroup to their members."""
    if resource_type == "boards":
        from src.core.ee_hooks import get_ee_module

        # Boards only resolve with EE (see _resource_registry), so its
        # boards service is there whenever a board reaches this point.
        board_service = get_ee_module("ee.services.boards.boards")
        try:
            return await board_service._check_board_read(
                request, resource, current_user, db_session, raise_on_deny=False
            )
        except HTTPException:
            return False
    return await _can_read(request, current_user, db_session, resource_uuid)


# Resource types whose rows carry draft / usergroup restrictions of their own.
_GATED_RESOURCE_TYPES = ("courses", "podcasts")


async def _hidden_gated_uuids(
    db_session: AsyncSession,
    gated: list,
    include_private: bool,
    viewer_id: Optional[int],
) -> set[str]:
    """UUIDs of courses/podcasts in ``gated`` the viewer may not see.

    Mirrors the course/podcast listings: anonymous and non-member viewers get
    public + published only; members also see published org-wide items (not
    linked to a UserGroup), plus items linked to a UserGroup they belong to or
    that they actively author (drafts included); org admins see everything.
    ``viewer_id=None`` means a caller that already proved edit rights on the
    folder and is shown its full content.
    """
    if not gated:
        return set()
    if not include_private:
        return {
            r_uuid for resource, r_uuid in gated
            if not (getattr(resource, "public", False) and getattr(resource, "published", False))
        }
    if viewer_id is None:
        return set()

    from src.db.usergroup_resources import UserGroupResource
    from src.security.org_auth import is_org_admin
    from src.services.courses.locks import batch_accessible_restricted_uuids

    org_ids = {resource.org_id for resource, _ in gated}
    if len(org_ids) == 1 and viewer_id and await is_org_admin(viewer_id, org_ids.pop(), db_session):
        return set()

    uuids = [r_uuid for _, r_uuid in gated]
    linked = set(
        (await db_session.execute(
            select(UserGroupResource.resource_uuid).where(
                UserGroupResource.resource_uuid.in_(uuids)
            )
        )).scalars().all()
    )
    granted: set[str] = set()
    if viewer_id:
        granted = await batch_accessible_restricted_uuids(viewer_id, uuids, db_session)
        granted |= set(
            (await db_session.execute(
                select(ResourceAuthor.resource_uuid).where(
                    ResourceAuthor.resource_uuid.in_(uuids),
                    ResourceAuthor.user_id == viewer_id,
                    ResourceAuthor.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE,
                )
            )).scalars().all()
        )

    hidden: set[str] = set()
    for resource, r_uuid in gated:
        published = getattr(resource, "published", False)
        org_wide = getattr(resource, "public", False) or r_uuid not in linked
        if published and org_wide:
            continue
        if r_uuid in granted:
            continue
        hidden.add(r_uuid)
    return hidden


async def _resolve_items(
    db_session: AsyncSession,
    content_rows: list[FolderContent],
    include_private: bool,
    sort_mode: str = "manual",
    viewer_id: Optional[int] = None,
    request: Optional[Request] = None,
    current_user=None,
) -> List[FolderContentItem]:
    """Resolve FolderContent rows into typed items, batching per resource type.

    The resolved items are ordered by the org's sort mode, the same mode the
    sibling folders are ordered by; otherwise a folder's content would render
    in a different order than the dashboard shows.

    Courses and podcasts the viewer can't read (drafts, usergroup-restricted)
    are left out, so a folder can't leak their metadata; see
    ``_hidden_gated_uuids`` for ``viewer_id``. Boards, communities and media
    are checked through RBAC for the ``current_user`` when one is given.
    """
    visible = await _visible_resources(
        db_session, content_rows, include_private, viewer_id, request, current_user
    )
    return _assemble_items(content_rows, visible, sort_mode)


async def _visible_resources(
    db_session: AsyncSession,
    content_rows: list[FolderContent],
    include_private: bool,
    viewer_id: Optional[int] = None,
    request: Optional[Request] = None,
    current_user=None,
) -> dict[str, tuple[str, int, Any]]:
    """{resource_uuid: (resource_type, rank, resource)} for the resources of
    ``content_rows`` the viewer may see, one query per resource type however
    many folders the rows come from. ``rank`` keeps the order the database
    returned them in."""
    registry = _resource_registry()

    by_prefix: dict[str, list[str]] = {}
    for row in content_rows:
        for prefix in registry:
            if row.resource_uuid.startswith(prefix):
                by_prefix.setdefault(prefix, []).append(row.resource_uuid)
                break

    visible: dict[str, tuple[str, int, Any]] = {}
    for prefix, uuids in by_prefix.items():
        resource_type, model, uuid_field = registry[prefix]
        uuid_col = getattr(model, uuid_field)
        rows = (
            await db_session.execute(select(model).where(uuid_col.in_(uuids)))
        ).scalars().all()
        hidden: set[str] = set()
        if resource_type in _GATED_RESOURCE_TYPES:
            hidden = await _hidden_gated_uuids(
                db_session,
                [(resource, getattr(resource, uuid_field)) for resource in rows],
                include_private,
                viewer_id,
            )
        if current_user is not None and viewer_id is not None and resource_type in _RBAC_GATED_RESOURCE_TYPES:
            # The per-item checks below reuse these rows and one authorship query.
            await prime_resource_access(request, db_session, current_user, rows, uuid_field)
        for rank, resource in enumerate(rows):
            if not include_private and not getattr(resource, "public", False):
                continue
            r_uuid = getattr(resource, uuid_field)
            if r_uuid in hidden:
                continue
            if (
                current_user is not None
                and viewer_id is not None
                and resource_type in _RBAC_GATED_RESOURCE_TYPES
                and not await _can_read_item(
                    request, current_user, db_session, resource_type, resource, r_uuid
                )
            ):
                continue
            visible[r_uuid] = (resource_type, rank, resource)
    return visible


def _assemble_items(
    content_rows: list[FolderContent], visible: dict[str, tuple[str, int, Any]], sort_mode: str
) -> List[FolderContentItem]:
    """One folder's items from its rows and the resolved resources: grouped by
    type in the order the rows first name each type, then in database order,
    before the sort mode applies."""
    position_map: dict[str, int] = {}
    types_order: dict[str, None] = {}
    for row in content_rows:
        position_map[row.resource_uuid] = row.position
        found = visible.get(row.resource_uuid)
        if found is not None:
            types_order.setdefault(found[0], None)
    type_rank = {resource_type: i for i, resource_type in enumerate(types_order)}
    shown = sorted(
        (visible[uuid] + (uuid,) for uuid in position_map if uuid in visible),
        key=lambda entry: (type_rank[entry[0]], entry[1]),
    )
    items = [
        FolderContentItem(
            resource_uuid=r_uuid,
            resource_type=resource_type,
            position=position_map.get(r_uuid, 0),
            resource=_public_resource_dump(resource),
        )
        for resource_type, _rank, resource, r_uuid in shown
    ]
    return _sort_items(items, sort_mode)


async def _build_breadcrumbs(
    db_session: AsyncSession, folder: Folder, known: Optional[dict[int, Optional[Folder]]] = None
) -> List[FolderBreadcrumb]:
    """Walk parent_folder_id up to the root. ``known`` holds folders already
    loaded (by id), so sibling folders share the walk above them."""
    if known is None:
        known = {}
    crumbs: List[FolderBreadcrumb] = []
    current: Optional[Folder] = folder
    seen: set[int] = set()
    while current is not None:
        if current.id in seen:  # guard against cycles
            break
        seen.add(current.id)
        crumbs.append(FolderBreadcrumb(folder_uuid=current.folder_uuid, name=current.name))
        parent_id = current.parent_folder_id
        if parent_id is None:
            break
        if parent_id not in known:
            known[parent_id] = (
                await db_session.execute(select(Folder).where(Folder.id == parent_id))
            ).scalars().first()
        current = known[parent_id]
    crumbs.reverse()
    return crumbs


def _content_resource_exists():
    """Condition on FolderContent: the resource the row names still exists.
    resource_uuid is no foreign key, so a row can outlive its resource."""
    return or_(*(
        and_(
            FolderContent.resource_uuid.startswith(prefix, autoescape=True),
            select(model.id).where(getattr(model, uuid_field) == FolderContent.resource_uuid).exists(),
        )
        for prefix, (_, model, uuid_field) in _resource_registry().items()
    ))


async def _item_counts(db_session: AsyncSession, folder_ids: List[int]) -> dict[int, int]:
    """Sub-folders + leaf content per folder, in one grouped query per kind
    (not two COUNTs per folder). Folders with nothing map to 0."""
    from sqlalchemy import func

    counts = {folder_id: 0 for folder_id in folder_ids}
    if not folder_ids:
        return counts
    for column, *conditions in (
        (Folder.parent_folder_id,),
        (FolderContent.folder_id, _content_resource_exists()),
    ):
        rows = (
            await db_session.execute(
                select(column, func.count()).where(column.in_(folder_ids), *conditions).group_by(column)
            )
        ).all()
        for folder_id, count in rows:
            counts[folder_id] += int(count)
    return counts


def _folder_summary(folder: Folder, total_items: int) -> FolderRead:
    """A folder card without its children (a sub-folder in a listing)."""
    return FolderRead(**folder.model_dump(), subfolders=[], items=[], breadcrumbs=[], total_items=total_items)


async def _folder_to_read(
    db_session: AsyncSession,
    folder: Folder,
    include_private: bool,
    viewer_id: Optional[int] = None,
    request: Optional[Request] = None,
    current_user=None,
) -> FolderRead:
    return (
        await _folders_to_read(
            db_session, [folder], include_private, viewer_id, request=request, current_user=current_user
        )
    )[0]


async def _folders_to_read(
    db_session: AsyncSession,
    folders: List[Folder],
    include_private: bool,
    viewer_id: Optional[int] = None,
    request: Optional[Request] = None,
    current_user=None,
    sort_modes: Optional[dict[int, str]] = None,
) -> List[FolderRead]:
    """Folders with their sub-folders, items and breadcrumbs: one query per
    kind for the whole list, not a round of queries per folder.

    Every folder carries a lightweight total count (sub-folders + leaf
    content) so cards show the right number even for nested folders rendered
    without their children loaded.
    """
    if not folders:
        return []
    sort_modes = dict(sort_modes or {})
    for org_id in {folder.org_id for folder in folders}:
        if org_id not in sort_modes:
            sort_modes[org_id] = await _get_folders_sort_mode(db_session, org_id)
    ids = [folder.id for folder in folders]
    totals = await _item_counts(db_session, ids)

    # Sub-folders, in each org's sort order.
    sub_rows: list[Folder] = []
    for org_id in sorted({folder.org_id for folder in folders}):
        parent_ids = [folder.id for folder in folders if folder.org_id == org_id]
        sub_rows += (
            await db_session.execute(
                _apply_folder_sort(select(Folder).where(Folder.parent_folder_id.in_(parent_ids)), sort_modes[org_id])
            )
        ).scalars().all()
    if current_user is not None and viewer_id is not None:
        await prime_resource_access(request, db_session, current_user, sub_rows, "folder_uuid")
    visible_subs = []
    for sub in sub_rows:
        if not include_private and not sub.public:
            continue
        if (
            current_user is not None
            and viewer_id is not None
            and not await _can_read(request, current_user, db_session, sub.folder_uuid)
        ):
            continue
        visible_subs.append(sub)
    sub_counts = await _item_counts(db_session, [sub.id for sub in visible_subs])
    subs_by_parent: dict[int, List[FolderRead]] = {folder_id: [] for folder_id in ids}
    for sub in visible_subs:
        subs_by_parent[sub.parent_folder_id].append(_folder_summary(sub, sub_counts[sub.id]))

    content_rows = (
        await db_session.execute(
            select(FolderContent).where(FolderContent.folder_id.in_(ids)).order_by(FolderContent.id)
        )
    ).scalars().all()
    rows_by_folder: dict[int, list[FolderContent]] = {folder_id: [] for folder_id in ids}
    for row in content_rows:
        rows_by_folder[row.folder_id].append(row)
    visible = await _visible_resources(
        db_session, list(content_rows), include_private, viewer_id, request=request, current_user=current_user,
    )

    known: dict[int, Optional[Folder]] = {folder.id: folder for folder in folders}
    result = []
    for folder in folders:
        result.append(
            FolderRead(
                **folder.model_dump(),
                subfolders=subs_by_parent[folder.id],
                items=_assemble_items(rows_by_folder[folder.id], visible, sort_modes[folder.org_id]),
                breadcrumbs=await _build_breadcrumbs(db_session, folder, known),
                total_items=totals[folder.id],
            )
        )
    return result


def accessible_folder_ids_select(org_id: int, acting_user_id: int):
    """IDs of the folders of ``org_id`` a signed-in, non-admin user may read.

    Same rules as the folder RBAC read check the listing applies per folder:
    public folders; private folders not linked to any UserGroup, for members
    of the org; folders linked to a UserGroup the user belongs to; folders the
    user actively authors. Lets search filter in SQL and keep its totals right.
    """
    is_member = select(UserOrganization.id).where(
        UserOrganization.user_id == acting_user_id,
        UserOrganization.org_id == Folder.org_id,
    ).exists()
    return (
        select(Folder.id)
        .where(Folder.org_id == org_id)
        .outerjoin(UserGroupResource, UserGroupResource.resource_uuid == Folder.folder_uuid)
        .outerjoin(UserGroupUser, and_(
            UserGroupUser.usergroup_id == UserGroupResource.usergroup_id,
            UserGroupUser.user_id == acting_user_id,
        ))
        .outerjoin(ResourceAuthor, and_(
            ResourceAuthor.resource_uuid == Folder.folder_uuid,
            ResourceAuthor.user_id == acting_user_id,
            ResourceAuthor.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE,
        ))
        .where(or_(
            Folder.public == True,  # noqa: E712
            and_(UserGroupResource.resource_uuid.is_(None), is_member),
            and_(UserGroupUser.user_id == acting_user_id, is_member),
            ResourceAuthor.user_id == acting_user_id,
        ))
        .distinct()
    )


def _is_anonymous(current_user) -> bool:
    return resolve_acting_user_id(current_user) == 0


async def _may_see_private(current_user, org_id: int, db_session: AsyncSession) -> bool:
    """Whether the caller may see this org's private folders and resources.

    The org-scoped listing endpoints take `org_id` straight from the path, so
    being signed in *somewhere* must not unlock another tenant's library. Only
    membership in the requested org does; a signed-in non-member is served
    exactly what an anonymous visitor is served (public items only), which keeps
    the public org library browsable without leaking private rows.
    """
    user_id = resolve_acting_user_id(current_user)
    if not user_id:
        return False
    return await is_org_member(user_id, org_id, db_session)


def _add_creator_author(db_session: AsyncSession, resource_uuid: str, user_id: int):
    db_session.add(
        ResourceAuthor(
            resource_uuid=resource_uuid,
            user_id=user_id,
            authorship=ResourceAuthorshipEnum.CREATOR,
            authorship_status=ResourceAuthorshipStatusEnum.ACTIVE,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
    )


# ----------------------------------------------------------------------------
# CRUD
# ----------------------------------------------------------------------------

async def create_folder(
    request: Request,
    folder_object: FolderCreate,
    current_user: PublicUser,
    db_session: AsyncSession,
) -> FolderRead:
    await check_resource_access(
        request, db_session, current_user, "folder_x", AccessAction.CREATE
    )
    # The "folder_x" placeholder has no organization of its own, so the RBAC
    # check above accepts any role the caller holds in ANY org. The target org
    # comes from the request body, so gate it explicitly.
    await require_org_create_permission(current_user, folder_object.org_id, db_session, "folders")

    parent_folder_id = None
    if folder_object.parent_folder_uuid:
        parent = (
            await db_session.execute(
                select(Folder).where(Folder.folder_uuid == folder_object.parent_folder_uuid)
            )
        ).scalars().first()
        if not parent:
            raise HTTPException(status_code=404, detail="Parent folder not found")
        if parent.org_id != folder_object.org_id:
            raise HTTPException(status_code=400, detail="Parent folder is in another organization")
        # A sub-folder changes its parent, so it takes the right to edit it.
        await check_resource_access(
            request, db_session, current_user, parent.folder_uuid, AccessAction.UPDATE
        )
        parent_folder_id = parent.id

    folder = Folder(
        name=folder_object.name,
        public=folder_object.public,
        description=folder_object.description or "",
        thumbnail_image=folder_object.thumbnail_image or "",
        color=folder_object.color or "violet",
        org_id=folder_object.org_id,
        parent_folder_id=parent_folder_id,
        folder_uuid=f"folder_{uuid4()}",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )

    db_session.add(folder)
    await db_session.commit()
    await db_session.refresh(folder)

    user_id = resolve_acting_user_id(current_user)
    if user_id:
        _add_creator_author(db_session, folder.folder_uuid, user_id)
        await db_session.commit()
        await db_session.refresh(folder)

    await dispatch_webhooks(
        event_name="folder_created",
        org_id=folder.org_id,
        data={"folder_uuid": folder.folder_uuid, "name": folder.name},
    )

    return await _folder_to_read(db_session, folder, include_private=True)


async def get_folder(
    request: Request,
    folder_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> FolderRead:
    folder = (
        await db_session.execute(select(Folder).where(Folder.folder_uuid == folder_uuid))
    ).scalars().first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder does not exist")

    await check_resource_access(
        request, db_session, current_user, folder.folder_uuid, AccessAction.READ
    )

    include_private = await _may_see_private(current_user, folder.org_id, db_session)
    return await _folder_to_read(
        db_session, folder, include_private=include_private,
        viewer_id=resolve_acting_user_id(current_user),
        request=request, current_user=current_user,
    )


async def update_folder(
    request: Request,
    folder_object: FolderUpdate,
    folder_uuid: str,
    current_user: PublicUser,
    db_session: AsyncSession,
) -> FolderRead:
    folder = (
        await db_session.execute(select(Folder).where(Folder.folder_uuid == folder_uuid))
    ).scalars().first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder does not exist")

    await check_resource_access(
        request, db_session, current_user, folder.folder_uuid, AccessAction.UPDATE
    )

    data = folder_object.model_dump(exclude_unset=True)

    if "parent_folder_uuid" in data:
        new_parent_uuid = data.pop("parent_folder_uuid")
        if not new_parent_uuid or new_parent_uuid in ("root", ""):
            folder.parent_folder_id = None
        else:
            parent = (
                await db_session.execute(
                    select(Folder).where(Folder.folder_uuid == new_parent_uuid)
                )
            ).scalars().first()
            if not parent:
                raise HTTPException(status_code=404, detail="Parent folder not found")
            if parent.org_id != folder.org_id:
                raise HTTPException(status_code=400, detail="Parent folder is in another organization")
            if parent.id == folder.id:
                raise HTTPException(status_code=400, detail="A folder cannot be its own parent")
            if await _would_create_cycle(db_session, folder.id, parent.id):
                raise HTTPException(status_code=400, detail="Cannot move a folder into its own descendant")
            await check_resource_access(
                request, db_session, current_user, parent.folder_uuid, AccessAction.UPDATE
            )
            folder.parent_folder_id = parent.id

    for key, value in data.items():
        if value is not None:
            setattr(folder, key, value)

    folder.update_date = str(datetime.now())
    db_session.add(folder)
    await db_session.commit()
    await db_session.refresh(folder)

    await dispatch_webhooks(
        event_name="folder_updated",
        org_id=folder.org_id,
        data={"folder_uuid": folder.folder_uuid, "name": folder.name},
    )

    return await _folder_to_read(db_session, folder, include_private=True)


async def upload_folder_thumbnail(
    request: Request,
    folder_uuid: str,
    thumbnail_file,
    current_user: PublicUser,
    db_session: AsyncSession,
) -> FolderRead:
    from src.db.organizations import Organization
    from src.services.utils.upload_content import upload_file

    folder = (
        await db_session.execute(select(Folder).where(Folder.folder_uuid == folder_uuid))
    ).scalars().first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder does not exist")

    await check_resource_access(
        request, db_session, current_user, folder.folder_uuid, AccessAction.UPDATE
    )

    org = (
        await db_session.execute(select(Organization).where(Organization.id == folder.org_id))
    ).scalars().first()

    filename = await upload_file(
        file=thumbnail_file,
        directory=f"folders/{folder.folder_uuid}/thumbnails",
        type_of_dir="orgs",
        uuid=org.org_uuid,
        allowed_types=["image"],
        filename_prefix="thumbnail",
    )
    folder.thumbnail_image = filename
    folder.update_date = str(datetime.now())
    db_session.add(folder)
    await db_session.commit()
    await db_session.refresh(folder)
    return await _folder_to_read(db_session, folder, include_private=True)


async def delete_folder(
    request: Request,
    folder_uuid: str,
    current_user: PublicUser,
    db_session: AsyncSession,
):
    folder = (
        await db_session.execute(select(Folder).where(Folder.folder_uuid == folder_uuid))
    ).scalars().first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found")

    await check_resource_access(
        request, db_session, current_user, folder.folder_uuid, AccessAction.DELETE
    )

    name = folder.name
    org_id = folder.org_id

    # Sub-folders and FolderContent rows cascade via FK ON DELETE CASCADE.
    await db_session.delete(folder)
    await db_session.commit()

    await dispatch_webhooks(
        event_name="folder_deleted",
        org_id=org_id,
        data={"folder_uuid": folder_uuid, "name": name},
    )

    return {"detail": "Folder deleted"}


# ----------------------------------------------------------------------------
# Listing
# ----------------------------------------------------------------------------

async def get_folders(
    request: Request,
    org_id: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
    parent_folder_uuid: Optional[str] = None,
    page: int = 1,
    limit: int = 50,
) -> List[FolderRead]:
    """List folders for an org. Lists root folders by default; pass
    parent_folder_uuid to list a folder's direct sub-folders."""
    page = max(1, int(page if page is not None else 1))
    limit = min(max(1, int(limit if limit is not None else 50)), 100)
    parent_id = None
    if parent_folder_uuid:
        parent = (
            await db_session.execute(
                select(Folder).where(Folder.folder_uuid == parent_folder_uuid)
            )
        ).scalars().first()
        if not parent:
            raise HTTPException(status_code=404, detail="Parent folder not found")
        # A folder's sub-folders are its content: listing them takes READ on
        # the folder (and so on every folder above it).
        await check_resource_access(
            request, db_session, current_user, parent.folder_uuid, AccessAction.READ
        )
        parent_id = parent.id

    include_private = await _may_see_private(current_user, int(org_id), db_session)

    statement = select(Folder).where(
        Folder.org_id == int(org_id),
        Folder.parent_folder_id == parent_id,
    )
    if not include_private:
        statement = statement.where(Folder.public == True)  # noqa: E712

    sort_mode = await _get_folders_sort_mode(db_session, int(org_id))
    statement = _apply_folder_sort(statement, sort_mode)
    statement = statement.offset((page - 1) * limit).limit(limit)
    folders = (await db_session.execute(statement)).scalars().all()

    viewer_id = resolve_acting_user_id(current_user)
    if include_private:
        # Private folders can be restricted to UserGroups; membership in the
        # org alone doesn't grant READ on those.
        await prime_resource_access(request, db_session, current_user, folders, "folder_uuid")
        folders = [
            folder for folder in folders
            if await _can_read(request, current_user, db_session, folder.folder_uuid)
        ]
    return await _folders_to_read(
        db_session, list(folders), include_private, viewer_id,
        request=request, current_user=current_user, sort_modes={int(org_id): sort_mode},
    )


async def reorder_folders(
    request: Request,
    org_id: int,
    order: FolderUpdateOrder,
    current_user: PublicUser,
    db_session: AsyncSession,
    parent_folder_uuid: Optional[str] = None,
) -> dict:
    """Persist the manual (admin drag) ordering of sibling folders.

    Scoped to a single parent: pass parent_folder_uuid to reorder a folder's
    direct sub-folders, or omit it to reorder root folders. Only reindexes the
    rows matching that scope so a drag in one subfolder never reshuffles
    siblings elsewhere. Position is derived from the array index.
    """
    from src.db.organizations import Organization
    from src.services.orgs.orgs import rbac_check

    org = (
        await db_session.execute(select(Organization).where(Organization.id == org_id))
    ).scalars().first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    # Admin gate (403 for non-admins), same helper the org config writes use.
    await rbac_check(request, org.org_uuid, current_user, "update", db_session)

    parent_id = None
    if parent_folder_uuid:
        parent = (
            await db_session.execute(
                select(Folder).where(Folder.folder_uuid == parent_folder_uuid)
            )
        ).scalars().first()
        if not parent:
            raise HTTPException(status_code=404, detail="Parent folder not found")
        parent_id = parent.id

    folders = (
        await db_session.execute(
            select(Folder).where(
                Folder.org_id == org_id,
                Folder.parent_folder_id == parent_id,
            )
        )
    ).scalars().all()
    folders_by_id = {folder.id: folder for folder in folders}

    for fo in order.folder_order_by_ids:
        if fo.folder_id not in folders_by_id:
            raise HTTPException(
                status_code=400,
                detail=f"Folder {fo.folder_id} is not in this organization/parent scope",
            )

    for index, fo in enumerate(order.folder_order_by_ids):
        folder = folders_by_id[fo.folder_id]
        folder.order = index
        db_session.add(folder)

    await db_session.commit()

    return {"detail": "Folder order updated"}


async def reorder_folder_content(
    request: Request,
    folder_uuid: str,
    resource_uuids: list[str],
    current_user: PublicUser,
    db_session: AsyncSession,
) -> dict:
    """Persist the manual (admin drag) ordering of a folder's CONTENT items
    (courses, media, …). Position is derived from the array index, matching how
    `_sort_items` orders items by FolderContent.position in 'manual' mode (and
    uses it as the tiebreaker in every other mode). Admin only.
    """
    from src.db.organizations import Organization
    from src.services.orgs.orgs import rbac_check

    folder = (
        await db_session.execute(
            select(Folder).where(Folder.folder_uuid == folder_uuid)
        )
    ).scalars().first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found")

    org = (
        await db_session.execute(
            select(Organization).where(Organization.id == folder.org_id)
        )
    ).scalars().first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    # Admin gate (403 for non-admins), same helper folder reordering uses.
    await rbac_check(request, org.org_uuid, current_user, "update", db_session)

    rows = (
        await db_session.execute(
            select(FolderContent).where(FolderContent.folder_id == folder.id)
        )
    ).scalars().all()
    rows_by_uuid = {row.resource_uuid: row for row in rows}

    for resource_uuid in resource_uuids:
        if resource_uuid not in rows_by_uuid:
            raise HTTPException(
                status_code=400,
                detail=f"Resource {resource_uuid} is not in this folder",
            )

    for index, resource_uuid in enumerate(resource_uuids):
        row = rows_by_uuid[resource_uuid]
        row.position = index
        db_session.add(row)

    await db_session.commit()

    return {"detail": "Folder content order updated"}


# ----------------------------------------------------------------------------
# Content management
# ----------------------------------------------------------------------------

async def _require_resource_in_org(
    db_session: AsyncSession, resource_uuid: str, org_id: int
) -> None:
    """A folder may only hold resources of its own org. Read access alone isn't
    enough: another tenant's public course is readable by anyone, and filing it
    here would surface it in this org's library."""
    registry = _resource_registry()
    for prefix, (_, model, uuid_field) in registry.items():
        if resource_uuid.startswith(prefix):
            resource_org_id = (
                await db_session.execute(
                    select(model.org_id).where(getattr(model, uuid_field) == resource_uuid)
                )
            ).scalars().first()
            if resource_org_id is None:
                raise HTTPException(status_code=404, detail="Resource not found")
            if resource_org_id != org_id:
                raise HTTPException(status_code=400, detail="Resource is in another organization")
            return
    raise HTTPException(status_code=400, detail="Unsupported resource type")


async def add_folder_content(
    request: Request,
    folder_uuid: str,
    resource_uuid: str,
    current_user: PublicUser,
    db_session: AsyncSession,
    position: int = 0,
) -> FolderRead:
    folder = (
        await db_session.execute(select(Folder).where(Folder.folder_uuid == folder_uuid))
    ).scalars().first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found")

    await check_resource_access(
        request, db_session, current_user, folder.folder_uuid, AccessAction.UPDATE
    )
    await check_resource_access(
        request, db_session, current_user, resource_uuid, AccessAction.READ
    )
    await _require_resource_in_org(db_session, resource_uuid, folder.org_id)

    existing = (
        await db_session.execute(
            select(FolderContent).where(
                FolderContent.folder_id == folder.id,
                FolderContent.resource_uuid == resource_uuid,
            )
        )
    ).scalars().first()
    if not existing:
        db_session.add(
            FolderContent(
                folder_id=folder.id,
                resource_uuid=resource_uuid,
                org_id=folder.org_id,
                position=position,
                creation_date=str(datetime.now()),
                update_date=str(datetime.now()),
            )
        )
        await db_session.commit()

    await db_session.refresh(folder)
    return await _folder_to_read(db_session, folder, include_private=True)


async def remove_folder_content(
    request: Request,
    folder_uuid: str,
    resource_uuid: str,
    current_user: PublicUser,
    db_session: AsyncSession,
) -> FolderRead:
    folder = (
        await db_session.execute(select(Folder).where(Folder.folder_uuid == folder_uuid))
    ).scalars().first()
    if not folder:
        raise HTTPException(status_code=404, detail="Folder not found")

    await check_resource_access(
        request, db_session, current_user, folder.folder_uuid, AccessAction.UPDATE
    )

    rows = (
        await db_session.execute(
            select(FolderContent).where(
                FolderContent.folder_id == folder.id,
                FolderContent.resource_uuid == resource_uuid,
            )
        )
    ).scalars().all()
    for row in rows:
        await db_session.delete(row)
    await db_session.commit()
    await db_session.refresh(folder)
    return await _folder_to_read(db_session, folder, include_private=True)


async def remove_from_folders(db_session: AsyncSession, resource_uuids: list[str]) -> None:
    """Take deleted resources out of every folder and the library root.
    The caller commits, together with the delete itself."""
    await db_session.execute(
        delete(FolderContent).where(FolderContent.resource_uuid.in_(resource_uuids))
    )


async def move_folder_content(
    request: Request,
    source_folder_uuid: str,
    target_folder_uuid: str,
    resource_uuid: str,
    current_user: PublicUser,
    db_session: AsyncSession,
) -> FolderRead:
    """Move a leaf item from one folder to another."""
    source = (
        await db_session.execute(select(Folder).where(Folder.folder_uuid == source_folder_uuid))
    ).scalars().first()
    target = (
        await db_session.execute(select(Folder).where(Folder.folder_uuid == target_folder_uuid))
    ).scalars().first()
    if not source or not target:
        raise HTTPException(status_code=404, detail="Folder not found")
    if source.org_id != target.org_id:
        raise HTTPException(status_code=400, detail="Target folder is in another organization")

    await check_resource_access(
        request, db_session, current_user, source.folder_uuid, AccessAction.UPDATE
    )
    await check_resource_access(
        request, db_session, current_user, target.folder_uuid, AccessAction.UPDATE
    )

    row = (
        await db_session.execute(
            select(FolderContent).where(
                FolderContent.folder_id == source.id,
                FolderContent.resource_uuid == resource_uuid,
            )
        )
    ).scalars().first()
    if not row:
        raise HTTPException(status_code=404, detail="Item not found in source folder")

    dup = (
        await db_session.execute(
            select(FolderContent).where(
                FolderContent.folder_id == target.id,
                FolderContent.resource_uuid == resource_uuid,
            )
        )
    ).scalars().first()
    if dup:
        await db_session.delete(row)
    else:
        row.folder_id = target.id
        row.update_date = str(datetime.now())
        db_session.add(row)
    await db_session.commit()
    await db_session.refresh(target)
    return await _folder_to_read(db_session, target, include_private=True)


# ----------------------------------------------------------------------------
# Library search: across the WHOLE tree, with folder-path context per result
# ----------------------------------------------------------------------------

LIBRARY_SEARCH_MAX_QUERY = 200
LIBRARY_SEARCH_MAX_RESULTS = 50


async def search_library(
    request: Request,
    org_id: str,
    q: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
) -> dict:
    from sqlalchemy import func
    from src.services.search.normalization import (
        LIKE_ESCAPE_CHAR,
        build_like_pattern,
        normalize_search_term,
    )

    query = normalize_search_term(q)[:LIBRARY_SEARCH_MAX_QUERY]
    if not query:
        return {"folders": [], "items": []}

    include_private = await _may_see_private(current_user, int(org_id), db_session)
    viewer_id = resolve_acting_user_id(current_user)
    like = build_like_pattern(query.lower())

    # Cache folder paths (full breadcrumb chain) by folder id
    path_cache: dict[int, list] = {}

    async def folder_path(folder_id: Optional[int]) -> list:
        if folder_id is None:
            return []
        if folder_id in path_cache:
            return path_cache[folder_id]
        fobj = (
            await db_session.execute(select(Folder).where(Folder.id == folder_id))
        ).scalars().first()
        crumbs = await _build_breadcrumbs(db_session, fobj) if fobj else []
        path = [c.model_dump() for c in crumbs]
        path_cache[folder_id] = path
        return path

    # --- Folders matching by name ---
    fstmt = select(Folder).where(
        Folder.org_id == int(org_id),
        func.lower(Folder.name).like(like, escape=LIKE_ESCAPE_CHAR),
    )
    if not include_private:
        fstmt = fstmt.where(Folder.public == True)  # noqa: E712
    # Each hit costs breadcrumb + count queries, so bound the result set
    fstmt = fstmt.order_by(Folder.id).limit(LIBRARY_SEARCH_MAX_RESULTS)
    folder_rows = (await db_session.execute(fstmt)).scalars().all()

    folder_results = []
    for f in folder_rows:
        # Also for public-only viewers: a public folder below a private one is
        # private (folder rules reach down the tree).
        if not await _can_read(request, current_user, db_session, f.folder_uuid):
            continue
        crumbs = await _build_breadcrumbs(db_session, f)
        d = f.model_dump()
        # parent path = breadcrumb chain excluding the folder itself
        d["path"] = [c.model_dump() for c in crumbs[:-1]]
        # lightweight count
        d["total_items"] = (await _item_counts(db_session, [f.id]))[f.id]
        folder_results.append(d)

    # --- Content items matching by resource name (any folder, any depth + root) ---
    registry = _resource_registry()
    rows = (await db_session.execute(
        select(FolderContent).where(FolderContent.org_id == int(org_id))
    )).scalars().all()

    by_prefix: dict[str, list] = {}
    for r in rows:
        for prefix in registry:
            if r.resource_uuid.startswith(prefix):
                by_prefix.setdefault(prefix, []).append(r)
                break

    items: list = []
    seen: set[str] = set()
    for prefix, rrows in by_prefix.items():
        rtype, model, uuid_field = registry[prefix]
        uuid_col = getattr(model, uuid_field)
        uuids = list({r.resource_uuid for r in rrows})
        resources = (await db_session.execute(select(model).where(uuid_col.in_(uuids)))).scalars().all()
        rmap = {getattr(x, uuid_field): x for x in resources}
        # Same visibility rules as browsing the folders (see _resolve_items)
        hidden: set[str] = set()
        if rtype in _GATED_RESOURCE_TYPES:
            hidden = await _hidden_gated_uuids(
                db_session,
                [(x, getattr(x, uuid_field)) for x in resources],
                include_private,
                viewer_id,
            )
        for r in rrows:
            if len(items) >= LIBRARY_SEARCH_MAX_RESULTS:
                break
            if r.resource_uuid in seen:
                continue
            res = rmap.get(r.resource_uuid)
            if not res:
                continue
            if not include_private and not getattr(res, "public", False):
                continue
            if r.resource_uuid in hidden:
                continue
            name = (getattr(res, "name", None) or getattr(res, "title", "") or "")
            if query.lower() not in name.lower():
                continue
            if (
                rtype in _RBAC_GATED_RESOURCE_TYPES
                and not await _can_read_item(
                    request, current_user, db_session, rtype, res, r.resource_uuid
                )
            ):
                continue
            seen.add(r.resource_uuid)
            items.append({
                "resource_uuid": r.resource_uuid,
                "resource_type": rtype,
                "position": r.position,
                "resource": _public_resource_dump(res),
                "path": await folder_path(r.folder_id),
            })

    return {"folders": folder_results, "items": items}


# ----------------------------------------------------------------------------
# Root (Drive-like): content placed directly at the org library root (folder_id NULL)
# ----------------------------------------------------------------------------

async def get_org_root_items(
    request: Request,
    org_id: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
) -> List[FolderContentItem]:
    """Resolve the items that live at the org library root (no parent folder)."""
    include_private = await _may_see_private(current_user, int(org_id), db_session)
    content_rows = (
        await db_session.execute(
            select(FolderContent).where(
                FolderContent.org_id == int(org_id),
                FolderContent.folder_id.is_(None),
            )
        )
    ).scalars().all()
    sort_mode = await _get_folders_sort_mode(db_session, int(org_id))
    return await _resolve_items(
        db_session, list(content_rows), include_private=include_private, sort_mode=sort_mode,
        viewer_id=resolve_acting_user_id(current_user),
        request=request, current_user=current_user,
    )


async def add_org_root_content(
    request: Request,
    org_id: int,
    resource_uuid: str,
    current_user: PublicUser,
    db_session: AsyncSession,
    position: int = 0,
) -> FolderContentItem | None:
    """Place a resource at the org library root (folder_id NULL)."""
    await check_resource_access(
        request, db_session, current_user, "folder_x", AccessAction.CREATE
    )
    # "folder_x" carries no organization, so the check above is satisfied by any
    # role the caller holds anywhere. org_id is caller-supplied, so gate it.
    await require_org_create_permission(current_user, int(org_id), db_session, "folders")
    # The library root is the org's own top-level folder: pinning someone
    # else's item to it edits the whole library, so it takes the org-wide
    # folder update right, the same one removing from the root needs. Authors
    # may still pin their own items (e.g. an instructor's fresh upload).
    if isinstance(current_user, APITokenUser):
        require_token_right(current_user, "folders", "action_update")
    elif not await _authors_item(request, current_user, db_session, resource_uuid):
        await require_org_role_permission(
            current_user.id, int(org_id), db_session, "folders", "action_update"
        )
    await check_resource_access(
        request, db_session, current_user, resource_uuid, AccessAction.READ
    )
    await _require_resource_in_org(db_session, resource_uuid, int(org_id))

    existing = (
        await db_session.execute(
            select(FolderContent).where(
                FolderContent.org_id == int(org_id),
                FolderContent.folder_id.is_(None),
                FolderContent.resource_uuid == resource_uuid,
            )
        )
    ).scalars().first()
    if not existing:
        existing = FolderContent(
            folder_id=None,
            resource_uuid=resource_uuid,
            org_id=int(org_id),
            position=position,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        db_session.add(existing)
        await db_session.commit()

    # Resolve only the placed item: resolving the whole root ran an access
    # check for every item in the library on each upload.
    include_private = await _may_see_private(current_user, int(org_id), db_session)
    items = await _resolve_items(
        db_session, [existing], include_private=include_private,
        viewer_id=resolve_acting_user_id(current_user),
        request=request, current_user=current_user,
    )
    return items[0] if items else None


async def _authors_item(request, current_user, db_session: AsyncSession, resource_uuid: str) -> bool:
    """Whether the caller may edit this item as its active author."""
    try:
        decision = await check_resource_access(
            request, db_session, current_user, resource_uuid, AccessAction.UPDATE,
            raise_on_deny=False,
        )
    except HTTPException:
        return False
    return bool(decision.allowed and decision.via_authorship)


async def remove_org_root_content(
    request: Request,
    org_id: int,
    resource_uuid: str,
    current_user: PublicUser,
    db_session: AsyncSession,
):
    await check_resource_access(
        request, db_session, current_user, "folder_x", AccessAction.UPDATE
    )
    # Same "folder_x" placeholder caveat as add_org_root_content: the target org
    # is only ever checked here.
    await require_org_role_permission(
        resolve_acting_user_id(current_user), int(org_id), db_session,
        "folders", "action_update",
    )
    rows = (
        await db_session.execute(
            select(FolderContent).where(
                FolderContent.org_id == int(org_id),
                FolderContent.folder_id.is_(None),
                FolderContent.resource_uuid == resource_uuid,
            )
        )
    ).scalars().all()
    for row in rows:
        await db_session.delete(row)
    await db_session.commit()
    return {"detail": "Removed from library root"}


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------

async def _would_create_cycle(db_session: AsyncSession, folder_id: int, new_parent_id: int) -> bool:
    """Return True if making new_parent_id the parent of folder_id creates a cycle."""
    current_id: Optional[int] = new_parent_id
    seen: set[int] = set()
    while current_id is not None:
        if current_id == folder_id:
            return True
        if current_id in seen:
            return False
        seen.add(current_id)
        parent = (
            await db_session.execute(
                select(Folder.parent_folder_id).where(Folder.id == current_id)
            )
        ).scalars().first()
        current_id = parent
    return False
