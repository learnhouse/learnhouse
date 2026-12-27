from typing import List, Sequence
from uuid import uuid4
from sqlmodel import or_, select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.core.ee_hooks import require_ee_resource_paid_access
from src.db.organizations import Organization
from src.db.roles import Role
from src.db.user_organizations import UserOrganization
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipStatusEnum
from src.db.users import PublicUser, AnonymousUser, APITokenUser
from src.security.auth import resolve_acting_user_id
from src.db.podcasts.podcasts import Podcast, PodcastRead
from src.db.podcasts.episodes import (
    PodcastEpisode,
    PodcastEpisodeCreate,
    PodcastEpisodeRead,
    PodcastEpisodeUpdate,
)
from src.services.podcasts.thumbnails import upload_episode_thumbnail, upload_episode_audio
from fastapi import HTTPException, Request, UploadFile
from datetime import datetime
from src.security.rbac import check_resource_access, AccessAction
from src.security.rbac.constants import ADMIN_OR_MAINTAINER_ROLE_IDS
from src.security.features_utils.usage import check_feature_access
from src.services.webhooks.dispatch import dispatch_webhooks
from src.services.analytics import events as analytics_events
from src.services.analytics.analytics import track
from src.security.backoffice import is_user_backoffice_staff


async def _user_can_view_unpublished_episode(
    request: Request,
    episode: PodcastEpisode,
    podcast: Podcast,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
) -> bool:
    """
    Check if the user has permission to view an unpublished episode.
    """
    if isinstance(current_user, AnonymousUser):
        return False

    acting_user_id = resolve_acting_user_id(current_user)

    # Backoffice staff can view everything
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
        if role.id in ADMIN_OR_MAINTAINER_ROLE_IDS:
            return True

    return False


async def _podcasts_enabled(org_id: int, db_session: AsyncSession) -> bool:
    """Episodes follow the podcast feature (off, or not in the plan after a
    move to Free, means not found). An org without a config row has never had
    one taken away, so it isn't blocked here."""
    from src.db.organization_config import OrganizationConfig
    from src.security.features_utils.resolve import resolve_feature

    row = (
        await db_session.execute(select(OrganizationConfig).where(OrganizationConfig.org_id == org_id))
    ).scalars().first()
    if row is None:
        return True
    return bool(resolve_feature("podcasts", row.config or {}, org_id)["enabled"])


async def get_episode(
    request: Request,
    episode_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> PodcastEpisodeRead:
    statement = select(PodcastEpisode).where(PodcastEpisode.episode_uuid == episode_uuid)
    episode = (await db_session.execute(statement)).scalars().first()

    if not episode:
        raise HTTPException(
            status_code=404,
            detail="Episode not found",
        )

    # Get the podcast
    podcast_statement = select(Podcast).where(Podcast.id == episode.podcast_id)
    podcast = (await db_session.execute(podcast_statement)).scalars().first()

    if not podcast or not await _podcasts_enabled(podcast.org_id, db_session):
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, podcast.podcast_uuid, AccessAction.READ)
    await require_ee_resource_paid_access(request, db_session, current_user, podcast.podcast_uuid)

    # Check if episode is published
    if not episode.published:
        can_view_unpublished = await _user_can_view_unpublished_episode(
            request, episode, podcast, current_user, db_session
        )
        if not can_view_unpublished:
            raise HTTPException(
                status_code=404,
                detail="Episode not found",
            )

    return PodcastEpisodeRead(**episode.model_dump())


async def _podcasts_with_visible_drafts(
    podcasts: Sequence[Podcast | PodcastRead],
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
) -> set[int]:
    """Ids of the podcasts whose unpublished episodes the user may list: the
    ones they are an author of, and those of an organization they run."""
    if isinstance(current_user, AnonymousUser):
        return set()
    # Resolve API-token callers to their creator (tokens have id=0) so the
    # author / org-role checks run against a real user_id instead of 0.
    acting_user_id = resolve_acting_user_id(current_user)

    author_statement = select(ResourceAuthor.resource_uuid).where(
        ResourceAuthor.resource_uuid.in_([p.podcast_uuid for p in podcasts]),
        ResourceAuthor.user_id == acting_user_id,
        ResourceAuthor.authorship_status == ResourceAuthorshipStatusEnum.ACTIVE
    )
    authored = set((await db_session.execute(author_statement)).scalars().all())
    visible = {p.id for p in podcasts if p.podcast_uuid in authored}

    org_ids = {p.org_id for p in podcasts if p.id not in visible}
    if org_ids:
        role_statement = (
            select(UserOrganization.org_id)
            .join(Role)
            .where(
                UserOrganization.org_id.in_(org_ids),
                UserOrganization.user_id == acting_user_id,
                Role.id.in_(ADMIN_OR_MAINTAINER_ROLE_IDS),
            )
        )
        run_by_user = set((await db_session.execute(role_statement)).scalars().all())
        visible |= {p.id for p in podcasts if p.org_id in run_by_user}
    return visible


async def get_episode_titles(
    podcasts: Sequence[Podcast | PodcastRead],
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> dict[int, list]:
    """What a list of podcasts shows of their episodes, in order, by podcast
    id: title, number, length and whether it is published. Never the audio,
    which a sold podcast holds back (see ``get_episodes_by_podcast``)."""
    titles: dict[int, list] = {p.id: [] for p in podcasts}
    for org_id in {p.org_id for p in podcasts}:
        if not await _podcasts_enabled(org_id, db_session):
            raise HTTPException(status_code=404, detail="Podcast not found")
    if not titles:
        return titles
    with_drafts = await _podcasts_with_visible_drafts(podcasts, current_user, db_session)
    rows = (await db_session.execute(
        select(
            PodcastEpisode.podcast_id,
            PodcastEpisode.title,
            PodcastEpisode.episode_number,
            PodcastEpisode.duration_seconds,
            PodcastEpisode.published,
        )
        .where(
            PodcastEpisode.podcast_id.in_(list(titles)),
            or_(PodcastEpisode.published == True, PodcastEpisode.podcast_id.in_(with_drafts)),
        )
        .order_by(PodcastEpisode.order.asc())
    )).all()
    for row in rows:
        titles[row.podcast_id].append(row)
    return titles


async def get_episodes_by_podcast(
    request: Request,
    podcast_id: int,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    include_unpublished: bool = False,
) -> List[PodcastEpisodeRead]:
    # Get the podcast first
    podcast_statement = select(Podcast).where(Podcast.id == podcast_id)
    podcast = (await db_session.execute(podcast_statement)).scalars().first()

    if not podcast:
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )
    # Same rule as the podcast itself: off (or not in the plan), not found.
    if not await _podcasts_enabled(podcast.org_id, db_session):
        raise HTTPException(status_code=404, detail="Podcast not found")

    # Check if user can view unpublished episodes
    can_view_unpublished = include_unpublished and bool(
        await _podcasts_with_visible_drafts([podcast], current_user, db_session)
    )

    # Query episodes
    query = select(PodcastEpisode).where(PodcastEpisode.podcast_id == podcast_id)

    if not can_view_unpublished:
        query = query.where(PodcastEpisode.published == True)

    query = query.order_by(PodcastEpisode.order.asc())

    episodes = (await db_session.execute(query)).scalars().all()

    # A sold podcast still lists its episodes to people who have not bought
    # it (that is what they are buying), just without the audio.
    from src.core.ee_hooks import is_ee_resource_locked
    locked = await is_ee_resource_locked(request, db_session, current_user, podcast.podcast_uuid)
    return [
        PodcastEpisodeRead(**{**episode.model_dump(), **({"audio_file": ""} if locked else {})})
        for episode in episodes
    ]


async def _track_episode_published(
    podcast: Podcast,
    episode: PodcastEpisode,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> None:
    await track(
        event_name=analytics_events.PODCAST_EPISODE_PUBLISHED,
        org_id=podcast.org_id,
        user_id=resolve_acting_user_id(current_user),
        properties={
            "podcast_uuid": podcast.podcast_uuid,
            "episode_uuid": episode.episode_uuid,
        },
    )


async def create_episode(
    request: Request,
    podcast_uuid: str,
    episode_object: PodcastEpisodeCreate,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
    audio_file: UploadFile | None = None,
    thumbnail_file: UploadFile | None = None,
) -> PodcastEpisodeRead:
    # Get the podcast
    podcast_statement = select(Podcast).where(Podcast.podcast_uuid == podcast_uuid)
    podcast = (await db_session.execute(podcast_statement)).scalars().first()

    if not podcast:
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, podcast.podcast_uuid, AccessAction.CREATE)

    # Plan access check (podcasts require standard+ plan). Without this, an org
    # whose plan no longer includes podcasts could keep adding episodes to
    # existing podcasts, bypassing the plan gate enforced on podcast creation.
    await check_feature_access("podcasts", podcast.org_id, db_session)

    # Get organization
    org_statement = select(Organization).where(Organization.id == podcast.org_id)
    org = (await db_session.execute(org_statement)).scalars().first()

    # Create episode with required fields
    episode_data = episode_object.model_dump()
    episode_data['podcast_id'] = podcast.id
    episode_data['org_id'] = podcast.org_id
    episode_data['episode_uuid'] = str(f"episode_{uuid4()}")
    episode_data['creation_date'] = str(datetime.now())
    episode_data['update_date'] = str(datetime.now())

    episode = PodcastEpisode.model_validate(episode_data)

    # Get the next order number
    max_order_query = select(PodcastEpisode).where(PodcastEpisode.podcast_id == podcast.id).order_by(PodcastEpisode.order.desc())
    max_order_episode = (await db_session.execute(max_order_query)).scalars().first()
    episode.order = (max_order_episode.order + 1) if max_order_episode else 0

    # Get the next episode number
    max_number_query = select(PodcastEpisode).where(PodcastEpisode.podcast_id == podcast.id).order_by(PodcastEpisode.episode_number.desc())
    max_number_episode = (await db_session.execute(max_number_query)).scalars().first()
    episode.episode_number = (max_number_episode.episode_number + 1) if max_number_episode else 1

    # Upload audio file
    if audio_file and audio_file.filename:
        name_in_disk = await upload_episode_audio(
            audio_file, org.org_uuid, podcast.podcast_uuid, episode.episode_uuid
        )
        episode.audio_file = name_in_disk

    # Upload thumbnail
    if thumbnail_file and thumbnail_file.filename:
        name_in_disk = await upload_episode_thumbnail(
            thumbnail_file, org.org_uuid, podcast.podcast_uuid, episode.episode_uuid
        )
        episode.thumbnail_image = name_in_disk

    # Insert episode
    db_session.add(episode)
    await db_session.commit()
    await db_session.refresh(episode)

    if episode.published:
        await _track_episode_published(podcast, episode, current_user)

    await dispatch_webhooks(
        event_name="podcast_episode_created",
        org_id=podcast.org_id,
        data={
            "episode_uuid": episode.episode_uuid,
            "podcast_uuid": podcast.podcast_uuid,
            "title": episode.title if hasattr(episode, "title") else None,
            "episode_number": episode.episode_number,
        },
    )

    return PodcastEpisodeRead(**episode.model_dump())


async def update_episode(
    request: Request,
    episode_uuid: str,
    episode_object: PodcastEpisodeUpdate,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> PodcastEpisodeRead:
    statement = select(PodcastEpisode).where(PodcastEpisode.episode_uuid == episode_uuid)
    episode = (await db_session.execute(statement)).scalars().first()

    if not episode:
        raise HTTPException(
            status_code=404,
            detail="Episode not found",
        )

    # Get the podcast
    podcast_statement = select(Podcast).where(Podcast.id == episode.podcast_id)
    podcast = (await db_session.execute(podcast_statement)).scalars().first()

    if not podcast:
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, podcast.podcast_uuid, AccessAction.UPDATE)
    # Same plan gate as adding an episode
    await check_feature_access("podcasts", podcast.org_id, db_session)

    was_published = bool(episode.published)

    # Update only the fields that were passed in
    # Skip empty strings for file fields to prevent accidental clearing
    file_fields = {'audio_file', 'thumbnail_image'}
    for var, value in vars(episode_object).items():
        if value is not None:
            # Don't overwrite file fields with empty strings
            if var in file_fields and value == "":
                continue
            setattr(episode, var, value)

    episode.update_date = str(datetime.now())

    db_session.add(episode)
    await db_session.commit()
    await db_session.refresh(episode)

    if episode.published and not was_published:
        await _track_episode_published(podcast, episode, current_user)

    return PodcastEpisodeRead(**episode.model_dump())


async def delete_episode(
    request: Request,
    episode_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
):
    statement = select(PodcastEpisode).where(PodcastEpisode.episode_uuid == episode_uuid)
    episode = (await db_session.execute(statement)).scalars().first()

    if not episode:
        raise HTTPException(
            status_code=404,
            detail="Episode not found",
        )

    # Get the podcast
    podcast_statement = select(Podcast).where(Podcast.id == episode.podcast_id)
    podcast = (await db_session.execute(podcast_statement)).scalars().first()

    if not podcast:
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, podcast.podcast_uuid, AccessAction.DELETE)

    # Clean up content files from storage
    from src.db.organizations import Organization
    org_statement = select(Organization).where(Organization.id == podcast.org_id)
    org = (await db_session.execute(org_statement)).scalars().first()
    if org:
        from src.services.courses.transfer.storage_utils import delete_storage_directory
        content_path = f"content/orgs/{org.org_uuid}/podcasts/{podcast.podcast_uuid}/episodes/{episode_uuid}"
        delete_storage_directory(content_path)

    await db_session.delete(episode)
    await db_session.commit()

    return {"detail": "Episode deleted"}


async def upload_episode_audio_file(
    request: Request,
    episode_uuid: str,
    audio_file: UploadFile,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> PodcastEpisodeRead:
    statement = select(PodcastEpisode).where(PodcastEpisode.episode_uuid == episode_uuid)
    episode = (await db_session.execute(statement)).scalars().first()

    if not episode:
        raise HTTPException(
            status_code=404,
            detail="Episode not found",
        )

    # Get the podcast
    podcast_statement = select(Podcast).where(Podcast.id == episode.podcast_id)
    podcast = (await db_session.execute(podcast_statement)).scalars().first()

    if not podcast:
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, podcast.podcast_uuid, AccessAction.UPDATE)
    # Same plan gate as adding an episode
    await check_feature_access("podcasts", podcast.org_id, db_session)

    # Get organization
    org_statement = select(Organization).where(Organization.id == podcast.org_id)
    org = (await db_session.execute(org_statement)).scalars().first()

    # Upload audio file
    if audio_file and audio_file.filename:
        name_in_disk = await upload_episode_audio(
            audio_file, org.org_uuid, podcast.podcast_uuid, episode.episode_uuid
        )
        episode.audio_file = name_in_disk
    else:
        raise HTTPException(
            status_code=400,
            detail="No audio file provided",
        )

    episode.update_date = str(datetime.now())

    db_session.add(episode)
    await db_session.commit()
    await db_session.refresh(episode)

    return PodcastEpisodeRead(**episode.model_dump())


async def upload_episode_thumbnail_file(
    request: Request,
    episode_uuid: str,
    thumbnail_file: UploadFile,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> PodcastEpisodeRead:
    statement = select(PodcastEpisode).where(PodcastEpisode.episode_uuid == episode_uuid)
    episode = (await db_session.execute(statement)).scalars().first()

    if not episode:
        raise HTTPException(
            status_code=404,
            detail="Episode not found",
        )

    # Get the podcast
    podcast_statement = select(Podcast).where(Podcast.id == episode.podcast_id)
    podcast = (await db_session.execute(podcast_statement)).scalars().first()

    if not podcast:
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, podcast.podcast_uuid, AccessAction.UPDATE)
    # Same plan gate as adding an episode
    await check_feature_access("podcasts", podcast.org_id, db_session)

    # Get organization
    org_statement = select(Organization).where(Organization.id == podcast.org_id)
    org = (await db_session.execute(org_statement)).scalars().first()

    # Upload thumbnail
    if thumbnail_file and thumbnail_file.filename:
        name_in_disk = await upload_episode_thumbnail(
            thumbnail_file, org.org_uuid, podcast.podcast_uuid, episode.episode_uuid
        )
        episode.thumbnail_image = name_in_disk
    else:
        raise HTTPException(
            status_code=400,
            detail="No thumbnail file provided",
        )

    episode.update_date = str(datetime.now())

    db_session.add(episode)
    await db_session.commit()
    await db_session.refresh(episode)

    return PodcastEpisodeRead(**episode.model_dump())


async def reorder_episodes(
    request: Request,
    podcast_uuid: str,
    episode_orders: List[dict],  # [{"episode_uuid": "...", "order": 0}, ...]
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> List[PodcastEpisodeRead]:
    # Get the podcast
    podcast_statement = select(Podcast).where(Podcast.podcast_uuid == podcast_uuid)
    podcast = (await db_session.execute(podcast_statement)).scalars().first()

    if not podcast:
        raise HTTPException(
            status_code=404,
            detail="Podcast not found",
        )

    # RBAC check
    await check_resource_access(request, db_session, current_user, podcast.podcast_uuid, AccessAction.UPDATE)
    # Same plan gate as adding an episode
    await check_feature_access("podcasts", podcast.org_id, db_session)

    # Update episode orders
    for item in episode_orders:
        episode_uuid = item.get("episode_uuid")
        new_order = item.get("order")

        if episode_uuid is None or new_order is None:
            continue

        statement = select(PodcastEpisode).where(
            PodcastEpisode.episode_uuid == episode_uuid,
            PodcastEpisode.podcast_id == podcast.id
        )
        episode = (await db_session.execute(statement)).scalars().first()

        if episode:
            episode.order = new_order
            episode.update_date = str(datetime.now())
            db_session.add(episode)

    await db_session.commit()

    # Return updated episodes
    return await get_episodes_by_podcast(request, podcast.id, db_session, current_user, include_unpublished=True)
