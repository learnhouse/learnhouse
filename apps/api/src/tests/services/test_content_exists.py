"""content_exists (filesystem and S3, cached) and course cover status."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from botocore.exceptions import BotoCoreError, ClientError

import src.services.utils.upload_content as uc
from src.services.courses.thumbnails import thumbnail_status, thumbnail_statuses


def _config(kind: str):
    return SimpleNamespace(
        hosting_config=SimpleNamespace(
            content_delivery=SimpleNamespace(
                type=kind, s3api=SimpleNamespace(bucket_name="bucket", endpoint_url="https://s3.test")
            )
        )
    )


@pytest.fixture(autouse=True)
def fresh_cache():
    uc._exists_cache.clear()
    yield
    uc._exists_cache.clear()


# ─── content_exists ──────────────────────────────────────────────────────────


async def test_filesystem_found_missing_and_cached(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "content" / "orgs" / "org_x" / "courses" / "c1" / "thumbnails"
    folder.mkdir(parents=True)
    (folder / "a.png").write_bytes(b"x")
    with patch.object(uc, "get_learnhouse_config", return_value=_config("filesystem")):
        assert await uc.content_exists("courses/c1/thumbnails", "orgs", "org_x", "a.png") is True
        assert await uc.content_exists("courses/c1/thumbnails", "orgs", "org_x", "b.png") is False
        (folder / "a.png").unlink()
        # Still cached as present for a short while.
        assert await uc.content_exists("courses/c1/thumbnails", "orgs", "org_x", "a.png") is True


@pytest.mark.parametrize("name", ["", "../x.png", "a/b.png", "a\\b.png", "a\x00.png"])
async def test_bad_names_are_never_there(name):
    assert await uc.content_exists("courses/c1/thumbnails", "orgs", "org_x", name) is False


async def test_traversal_in_directory_is_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with patch.object(uc, "get_learnhouse_config", return_value=_config("filesystem")):
        assert await uc.content_exists("../../etc", "orgs", "org_x", "passwd") is False


async def test_cache_is_bounded(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(uc, "_EXISTS_MAX_ENTRIES", 2)
    with patch.object(uc, "get_learnhouse_config", return_value=_config("filesystem")):
        for n in range(3):
            await uc.content_exists("d", "orgs", "org_x", f"{n}.png")
    assert len(uc._exists_cache) == 1


def _client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "x"}}, "HeadObject")


async def test_s3_found_and_missing():
    s3 = MagicMock()
    with patch.object(uc, "get_learnhouse_config", return_value=_config("s3api")), patch.object(
        uc.boto3, "client", return_value=s3
    ):
        assert await uc.content_exists("d", "orgs", "org_x", "here.png") is True
        s3.head_object.assert_called_with(Bucket="bucket", Key="content/orgs/org_x/d/here.png")
        s3.head_object.side_effect = _client_error("404")
        assert await uc.content_exists("d", "orgs", "org_x", "gone.png") is False


async def test_s3_unknown_answers_count_as_present():
    s3 = MagicMock()
    with patch.object(uc, "get_learnhouse_config", return_value=_config("s3api")), patch.object(
        uc.boto3, "client", return_value=s3
    ):
        s3.head_object.side_effect = _client_error("403")
        assert await uc.content_exists("d", "orgs", "org_x", "a.png") is True
        s3.head_object.side_effect = BotoCoreError()
        assert await uc.content_exists("d", "orgs", "org_x", "b.png") is True
    assert uc._exists_cache == {}  # unknown answers are not kept


# ─── thumbnail status ────────────────────────────────────────────────────────


def _course(uuid="course_1", image=None, video=None):
    return SimpleNamespace(course_uuid=uuid, thumbnail_image=image, thumbnail_video=video)


async def test_thumbnail_status_cases():
    exists = AsyncMock(side_effect=lambda d, t, u, name: name == "ok.png")
    with patch("src.services.courses.thumbnails.content_exists", new=exists):
        assert await thumbnail_status("org_x", _course()) == "missing"
        assert await thumbnail_status("org_x", _course(image="  ")) == "missing"
        assert await thumbnail_status("org_x", _course(image="https://cdn/x.png")) == "ok"
        assert await thumbnail_status("org_x", _course(image="ok.png")) == "ok"
        assert await thumbnail_status("org_x", _course(image="gone.png")) == "broken"
        assert await thumbnail_status("org_x", _course(video="ok.png")) == "ok"
        exists.assert_awaited_with("courses/course_1/thumbnails", "orgs", "org_x", "ok.png")
        many = await thumbnail_statuses("org_x", [_course("a", image="ok.png"), _course("b", image="no.png")])
    assert many == {"a": "ok", "b": "broken"}
