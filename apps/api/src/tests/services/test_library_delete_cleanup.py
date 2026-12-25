"""Deleting something the Library holds: its file, its folder rows, the counts."""

from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest
from sqlmodel import select

from src.db.communities.communities import Community
from src.db.folders.folder_content import FolderContent
from src.db.folders.folders import Folder
from src.db.media.media import Media, MediaTypeEnum
from src.db.podcasts.podcasts import Podcast
from src.services.communities.communities import delete_community
from src.services.courses.courses import delete_course
from src.services.courses.transfer import storage_utils
from src.services.folders.folders import _item_counts, search_library
from src.services.media.media import delete_media, get_media_list
from src.services.orgs.orgs import wipe_org_content
from src.services.podcasts.podcasts import delete_podcast

NOW = str(datetime.now())


@pytest.fixture(autouse=True)
def _no_side_effects():
    with (
        patch("src.services.media.media.check_resource_access", new_callable=AsyncMock),
        patch("src.services.courses.courses.check_resource_access", new_callable=AsyncMock),
        patch("src.services.courses.courses.dispatch_webhooks", new_callable=AsyncMock),
        patch("src.services.courses.courses.decrease_feature_usage", new_callable=AsyncMock),
        patch("src.services.podcasts.podcasts.check_resource_access", new_callable=AsyncMock),
        patch("src.services.podcasts.podcasts.decrease_feature_usage", new_callable=AsyncMock),
        patch("src.services.communities.communities.check_resource_access", new_callable=AsyncMock),
        patch("src.services.orgs.orgs.rbac_check", new_callable=AsyncMock),
        patch("src.services.orgs.orgs.require_org_destroy_right", new_callable=AsyncMock),
        patch("src.security.features_utils.usage.decrease_feature_usage", new_callable=AsyncMock),
    ):
        yield


@pytest.fixture
def disk(tmp_path, monkeypatch):
    """Local-disk storage rooted in a temporary folder."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(storage_utils, "get_content_delivery_type", lambda: "filesystem")
    return tmp_path


@pytest.fixture
def bucket(tmp_path, monkeypatch):
    """S3 storage behind a fake client."""
    client = Mock()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(storage_utils, "get_content_delivery_type", lambda: "s3api")
    monkeypatch.setattr(storage_utils, "get_storage_client", lambda: client)
    monkeypatch.setattr(storage_utils, "get_s3_bucket_name", lambda: "bucket")
    return client


async def _media(db, org, uuid, *, storage_key="", file_id="", media_type=MediaTypeEnum.UPLOAD, created=NOW):
    media = Media(
        name=uuid, media_type=media_type, org_id=org.id, media_uuid=uuid, file_id=file_id,
        storage_key=storage_key, creation_date=created, update_date=created,
    )
    db.add(media)
    await db.commit()
    return media


def _store(key: str) -> Path:
    path = Path("content") / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"file")
    return path


async def _folder(db, org, *resource_uuids) -> Folder:
    folder = Folder(name="Shelf", org_id=org.id, folder_uuid="folder_shelf", creation_date=NOW, update_date=NOW)
    db.add(folder)
    await db.commit()
    await db.refresh(folder)
    for uuid in resource_uuids:
        # Once in the folder and once at the library root
        for folder_id in (folder.id, None):
            db.add(FolderContent(folder_id=folder_id, resource_uuid=uuid, org_id=org.id))
    await db.commit()
    return folder


async def _placed(db) -> list[str]:
    return list((await db.execute(select(FolderContent.resource_uuid))).scalars().all())


async def _exists(db, uuid) -> bool:
    return (await db.execute(select(Media.id).where(Media.media_uuid == uuid))).first() is not None


class TestDeletedMediaFile:
    @pytest.mark.asyncio
    async def test_file_goes_with_the_item(self, disk, db, org, admin_user, mock_request):
        key = f"orgs/{org.org_uuid}/media/random/file.pdf"
        path, other = _store(key), _store(f"orgs/{org.org_uuid}/media/other/file.pdf")
        await _media(db, org, "media_a", storage_key=key, file_id="file.pdf")

        assert await delete_media(mock_request, "media_a", admin_user, db) == {"detail": "Media deleted"}

        assert not await _exists(db, "media_a")
        assert not path.exists()
        assert other.exists()

    @pytest.mark.asyncio
    async def test_file_of_an_older_item_without_a_stored_key(self, disk, db, org, admin_user, mock_request):
        path = _store(f"orgs/{org.org_uuid}/media/media_old/file.pdf")
        await _media(db, org, "media_old", file_id="file.pdf")

        await delete_media(mock_request, "media_old", admin_user, db)

        assert not path.exists()

    @pytest.mark.asyncio
    async def test_s3_object_goes_with_the_item(self, bucket, db, org, admin_user, mock_request):
        await _media(db, org, "media_a", storage_key="orgs/o/media/random/file.pdf", file_id="file.pdf")

        await delete_media(mock_request, "media_a", admin_user, db)

        bucket.delete_object.assert_called_once_with(
            Bucket="bucket", Key="content/orgs/o/media/random/file.pdf"
        )

    @pytest.mark.asyncio
    async def test_file_another_item_uses_is_kept(self, disk, db, org, other_org, admin_user, mock_request):
        key = f"orgs/{org.org_uuid}/media/random/file.pdf"
        path = _store(key)
        await _media(db, org, "media_a", storage_key=key, file_id="file.pdf")
        await _media(db, other_org, "media_b", storage_key=key, file_id="file.pdf")

        await delete_media(mock_request, "media_a", admin_user, db)
        assert path.exists()

        # The last item using it takes the file along
        await delete_media(mock_request, "media_b", admin_user, db)
        assert not path.exists()

    @pytest.mark.asyncio
    async def test_embed_has_no_file(self, bucket, db, org, admin_user, mock_request):
        await _media(db, org, "media_embed", media_type=MediaTypeEnum.EMBED)

        await delete_media(mock_request, "media_embed", admin_user, db)

        assert not await _exists(db, "media_embed")
        bucket.delete_object.assert_not_called()

    @pytest.mark.asyncio
    async def test_storage_error_does_not_fail_the_delete(
        self, bucket, db, org, admin_user, mock_request, caplog
    ):
        bucket.delete_object.side_effect = RuntimeError("storage is down")
        await _media(db, org, "media_a", storage_key="orgs/o/media/random/file.pdf", file_id="file.pdf")

        assert await delete_media(mock_request, "media_a", admin_user, db) == {"detail": "Media deleted"}

        assert not await _exists(db, "media_a")
        assert "content/orgs/o/media/random/file.pdf" in caplog.text

    @pytest.mark.asyncio
    async def test_storage_client_error_does_not_fail_the_delete(
        self, bucket, db, org, admin_user, mock_request, monkeypatch, caplog
    ):
        monkeypatch.setattr(storage_utils, "get_storage_client", Mock(side_effect=ValueError("bad endpoint")))
        await _media(db, org, "media_a", storage_key="orgs/o/media/random/file.pdf", file_id="file.pdf")

        await delete_media(mock_request, "media_a", admin_user, db)

        assert not await _exists(db, "media_a")
        assert "media_a" in caplog.text

    @pytest.mark.asyncio
    async def test_locked_local_file_is_logged(self, disk, db, org, admin_user, mock_request, caplog):
        key = f"orgs/{org.org_uuid}/media/random/file.pdf"
        _store(key)
        await _media(db, org, "media_a", storage_key=key, file_id="file.pdf")

        with patch.object(storage_utils.os, "remove", side_effect=PermissionError("locked")):
            await delete_media(mock_request, "media_a", admin_user, db)

        assert not await _exists(db, "media_a")
        assert f"content/{key}" in caplog.text

    @pytest.mark.asyncio
    async def test_file_is_kept_when_the_item_could_not_be_deleted(
        self, disk, db, org, admin_user, mock_request
    ):
        key = f"orgs/{org.org_uuid}/media/random/file.pdf"
        path = _store(key)
        await _media(db, org, "media_a", storage_key=key, file_id="file.pdf")

        with patch.object(db, "commit", new=AsyncMock(side_effect=RuntimeError("database is down"))):
            with pytest.raises(RuntimeError):
                await delete_media(mock_request, "media_a", admin_user, db)

        assert path.exists()


class TestMediaListOrder:
    @pytest.mark.asyncio
    async def test_newest_first_and_every_item_on_one_page(self, db, org, admin_user, mock_request):
        await _media(db, org, "media_new", created="2026-03-01 10:00:00")
        await _media(db, org, "media_old", created="2026-01-01 10:00:00")
        for n in range(3):
            await _media(db, org, f"media_same_{n}", created="2026-02-01 10:00:00")

        seen = []
        for page in (1, 2, 3):
            rows = await get_media_list(mock_request, str(org.id), admin_user, db, page=page, limit=2)
            seen += [m.media_uuid for m in rows]

        assert seen == ["media_new", "media_same_2", "media_same_1", "media_same_0", "media_old"]


class TestDeletedItemsLeaveTheirFolders:
    @pytest.mark.asyncio
    async def test_course(self, disk, db, org, course, admin_user, mock_request):
        folder = await _folder(db, org, course.course_uuid, "course_other")

        await delete_course(mock_request, course.course_uuid, admin_user, db)

        assert await _placed(db) == ["course_other"] * 2
        assert await _item_counts(db, [folder.id]) == {folder.id: 0}

    @pytest.mark.asyncio
    async def test_podcast(self, disk, db, org, admin_user, mock_request):
        db.add(Podcast(name="P", public=True, org_id=org.id, podcast_uuid="podcast_a", creation_date=NOW, update_date=NOW))
        await _folder(db, org, "podcast_a", "podcast_other")

        await delete_podcast(mock_request, "podcast_a", admin_user, db)

        assert await _placed(db) == ["podcast_other"] * 2

    @pytest.mark.asyncio
    async def test_community(self, db, org, admin_user, mock_request):
        db.add(Community(name="C", public=True, org_id=org.id, community_uuid="community_a", creation_date=NOW, update_date=NOW))
        await _folder(db, org, "community_a", "community_other")

        await delete_community(mock_request, "community_a", admin_user, db)

        assert await _placed(db) == ["community_other"] * 2

    @pytest.mark.asyncio
    async def test_every_course_of_an_organization(self, disk, db, org, course, admin_user, mock_request):
        await _folder(db, org, course.course_uuid, "community_other")

        await wipe_org_content(mock_request, org.id, admin_user, db)

        assert await _placed(db) == ["community_other"] * 2


class TestLeftoverRowsAreNotCounted:
    @pytest.mark.asyncio
    async def test_counts_only_what_still_exists(self, db, org, course, admin_user, mock_request):
        await _media(db, org, "media_a")
        folder = await _folder(
            db, org, course.course_uuid, "media_a", "course_gone", "media_gone", "podcast_gone", "unknown_kind"
        )
        db.add(Folder(name="Sub", org_id=org.id, folder_uuid="folder_sub", parent_folder_id=folder.id))
        await db.commit()

        assert await _item_counts(db, [folder.id]) == {folder.id: 3}
        with patch("src.services.folders.folders._can_read", new=AsyncMock(return_value=True)):
            found = await search_library(mock_request, str(org.id), "shelf", admin_user, db)
        assert [f["total_items"] for f in found["folders"]] == [3]
