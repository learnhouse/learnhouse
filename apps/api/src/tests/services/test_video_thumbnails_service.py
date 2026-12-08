"""Video activity thumbnails: setting, replacing and removing one, who may do
it, and where the file is served from."""

from datetime import datetime

import pytest
from fastapi import HTTPException, UploadFile

from src.db.courses.activities import Activity, ActivitySubTypeEnum, ActivityTypeEnum
from src.db.courses.courses import Course
from src.services.courses.activities import video_thumbnails as mod
from src.services.courses.activities.activities import keep_server_owned_metadata
from src.services.courses.activities.video_thumbnails import (
    remove_video_thumbnail,
    set_video_thumbnail,
    thumbnail_directory,
    thumbnail_filename,
)


async def _add_activity(
    db, org, course, uuid, *, meta=None, activity_type=ActivityTypeEnum.TYPE_VIDEO,
    sub_type=ActivitySubTypeEnum.SUBTYPE_VIDEO_HOSTED, course_id=None, org_id=None,
):
    a = Activity(
        name="V",
        activity_type=activity_type,
        activity_sub_type=sub_type,
        content={"filename": "v.mp4"},
        published=True,
        org_id=org_id if org_id is not None else org.id,
        course_id=course_id if course_id is not None else course.id,
        activity_uuid=uuid,
        extra_metadata=meta,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(a)
    await db.commit()
    return a


class _Recorder:
    def __init__(self, filenames):
        self.filenames = list(filenames)
        self.uploads = []
        self.deleted = []


@pytest.fixture
def storage(monkeypatch):
    rec = _Recorder(["new_thumbnail.png"])

    async def _access(*a, **k):
        return True

    async def _upload(**kwargs):
        rec.uploads.append(kwargs)
        return rec.filenames.pop(0)

    import src.services.courses.transfer.storage_utils as storage_utils

    monkeypatch.setattr(mod, "check_resource_access", _access)
    monkeypatch.setattr(mod, "upload_file", _upload)
    monkeypatch.setattr(storage_utils, "delete_storage_file", lambda path: rec.deleted.append(path) or True)
    return rec


def _file(name="poster.png"):
    import io

    return UploadFile(file=io.BytesIO(b"img"), filename=name)


async def test_set_stores_the_file_in_the_activity_thumbnail_folder(db, org, course, storage):
    await _add_activity(db, org, course, "v1", meta={"hls": {"status": "ready"}})

    out = await set_video_thumbnail(None, "v1", _file(), None, db)

    assert out.extra_metadata["thumbnail"]["filename"] == "new_thumbnail.png"
    assert out.extra_metadata["thumbnail"]["updated_at"]
    assert out.extra_metadata["hls"] == {"status": "ready"}
    upload = storage.uploads[0]
    assert upload["directory"] == "courses/course_test/activities/v1/thumbnails"
    assert upload["uuid"] == "org_test"
    assert upload["allowed_types"] == ["image"]
    assert upload["max_size"] == mod.THUMBNAIL_MAX_BYTES
    assert storage.deleted == []


async def test_replacing_deletes_the_old_file(db, org, course, storage):
    await _add_activity(db, org, course, "v2", meta={"thumbnail": {"filename": "old.png"}})

    out = await set_video_thumbnail(None, "v2", _file(), None, db)

    assert out.extra_metadata["thumbnail"]["filename"] == "new_thumbnail.png"
    assert storage.deleted == ["content/orgs/org_test/courses/course_test/activities/v2/thumbnails/old.png"]


async def test_same_file_name_is_not_deleted(db, org, course, storage):
    storage.filenames = ["same.png"]
    await _add_activity(db, org, course, "v3", meta={"thumbnail": {"filename": "same.png"}})

    await set_video_thumbnail(None, "v3", _file(), None, db)

    assert storage.deleted == []


async def test_external_videos_take_a_thumbnail_too(db, org, course, storage):
    await _add_activity(db, org, course, "yt", sub_type=ActivitySubTypeEnum.SUBTYPE_VIDEO_YOUTUBE)
    out = await set_video_thumbnail(None, "yt", _file(), None, db)
    assert out.extra_metadata["thumbnail"]["filename"] == "new_thumbnail.png"


async def test_set_refuses_bad_requests(db, org, course, storage):
    await _add_activity(db, org, course, "v4")
    await _add_activity(
        db, org, course, "doc", activity_type=ActivityTypeEnum.TYPE_DYNAMIC,
        sub_type=ActivitySubTypeEnum.SUBTYPE_DYNAMIC_PAGE,
    )
    await _add_activity(db, org, course, "nocourse", course_id=999)

    cases = [
        ("missing", _file(), 404, "Activity not found"),
        ("nocourse", _file(), 404, "Course not found"),
        ("doc", _file(), 400, "Only video activities have a thumbnail"),
        ("v4", None, 400, "No thumbnail file provided"),
        ("v4", _file(""), 400, "No thumbnail file provided"),
    ]
    for uuid, upload, code, detail in cases:
        with pytest.raises(HTTPException) as exc:
            await set_video_thumbnail(None, uuid, upload, None, db)
        assert (exc.value.status_code, exc.value.detail) == (code, detail)
    assert storage.uploads == []


async def test_set_needs_the_org(db, org, course, storage):
    await _add_activity(db, org, course, "orphan", org_id=999)
    with pytest.raises(HTTPException) as exc:
        await set_video_thumbnail(None, "orphan", _file(), None, db)
    assert exc.value.status_code == 404
    assert exc.value.detail == "Organization not found"


async def test_set_checks_update_rights(db, org, course, storage, monkeypatch):
    await _add_activity(db, org, course, "v5")
    seen = []

    async def _deny(request, db_session, user, resource_uuid, action):
        seen.append((resource_uuid, action))
        raise HTTPException(status_code=403, detail="nope")

    monkeypatch.setattr(mod, "check_resource_access", _deny)
    with pytest.raises(HTTPException) as exc:
        await set_video_thumbnail(None, "v5", _file(), None, db)
    assert exc.value.status_code == 403
    assert seen == [("course_test", mod.AccessAction.UPDATE)]


async def test_remove_drops_the_key_and_the_file(db, org, course, storage):
    await _add_activity(db, org, course, "r1", meta={"thumbnail": {"filename": "old.png"}, "hls": {"status": "ready"}})

    out = await remove_video_thumbnail(None, "r1", None, db)

    assert "thumbnail" not in out.extra_metadata
    assert out.extra_metadata["hls"] == {"status": "ready"}
    assert storage.deleted == ["content/orgs/org_test/courses/course_test/activities/r1/thumbnails/old.png"]


async def test_remove_without_a_thumbnail_deletes_nothing(db, org, course, storage):
    await _add_activity(db, org, course, "r2")
    out = await remove_video_thumbnail(None, "r2", None, db)
    assert "thumbnail" not in (out.extra_metadata or {})
    assert storage.deleted == []


async def test_remove_with_a_missing_org_still_clears_the_key(db, org, course, storage):
    await _add_activity(db, org, course, "r3", meta={"thumbnail": {"filename": "old.png"}}, org_id=999)
    out = await remove_video_thumbnail(None, "r3", None, db)
    assert "thumbnail" not in out.extra_metadata
    assert storage.deleted == []


def test_thumbnail_filename_reads_only_a_real_file_name():
    def act(meta):
        return Activity(name="x", activity_type=ActivityTypeEnum.TYPE_VIDEO, extra_metadata=meta)

    assert thumbnail_filename(act({"thumbnail": {"filename": "a.png"}})) == "a.png"
    assert thumbnail_filename(act({"thumbnail": {"filename": ""}})) is None
    assert thumbnail_filename(act({"thumbnail": {"filename": 3}})) is None
    assert thumbnail_filename(act({"thumbnail": "a.png"})) is None
    assert thumbnail_filename(act(None)) is None
    assert thumbnail_directory("c", "a") == "courses/c/activities/a/thumbnails"


def test_clients_cannot_forge_or_drop_the_thumbnail():
    current = {"thumbnail": {"filename": "real.png"}}
    assert keep_server_owned_metadata({"thumbnail": {"filename": "forged.png"}}, current)["thumbnail"] == {
        "filename": "real.png"
    }
    assert keep_server_owned_metadata({}, current)["thumbnail"] == {"filename": "real.png"}
    assert "thumbnail" not in keep_server_owned_metadata({"thumbnail": {"filename": "x.png"}}, {})


def test_slim_tree_keeps_the_thumbnail():
    from src.services.courses.chapters import _slim_extra_metadata

    thumbs = {"url": "thumbnails/sprite.jpg"}
    assert _slim_extra_metadata({"thumbnail": {"filename": "a.png", "updated_at": "x"}, "captions": {}}) == {
        "thumbnail": {"filename": "a.png"}
    }
    assert _slim_extra_metadata(
        {"thumbnail": {"filename": "a.png"}, "hls": {"status": "ready", "thumbnails": thumbs}}
    ) == {"thumbnail": {"filename": "a.png"}, "hls": {"status": "ready", "thumbnails": thumbs}}
    assert _slim_extra_metadata({"thumbnail": {"filename": ""}}) is None
    assert _slim_extra_metadata({"thumbnail": "a.png"}) is None


# ── Serving the file ──────────────────────────────────────────────────────


def test_thumbnail_paths():
    from src.security.submission_file_access import is_activity_thumbnail_file, split_content_path

    ok = split_content_path("orgs/o/courses/c/activities/a/thumbnails/t.png")
    assert is_activity_thumbnail_file(ok)
    assert is_activity_thumbnail_file(split_content_path("orgs/o/courses/c/Activities/a/THUMBNAILS/t.png"))
    for path in (
        "orgs/o/courses/c/activities/a/thumbnails/",
        "orgs/o/courses/c/activities/a/thumbnails/x/t.png",
        "orgs/o/courses/c/activities/a/video/t.png",
        "orgs/o/courses/c/thumbnails/t.png",
        "users/o/courses/c/activities/a/thumbnails/t.png",
    ):
        assert not is_activity_thumbnail_file(split_content_path(path)), path


@pytest.mark.parametrize("router_module", ["src.routers.local_content", "src.routers.content_files"])
async def test_thumbnail_is_public_even_on_a_private_course(router_module, db, org, other_org, anonymous_user):
    import importlib

    router = importlib.import_module(router_module)
    db.add(Course(
        id=60, name="Private", description="d", public=False, published=True,
        open_to_contributors=False, org_id=org.id, course_uuid="course_private_thumb",
        creation_date="2024-01-01", update_date="2024-01-01",
    ))
    await db.commit()

    base = "orgs/org_test/courses/course_private_thumb/activities/activity_x"
    assert await router._check_content_access(f"{base}/thumbnails/t.png", anonymous_user, db) is True

    # The org in the path must be the course's org.
    with pytest.raises(HTTPException) as exc:
        await router._check_content_access(
            f"orgs/{other_org.org_uuid}/courses/course_private_thumb/activities/activity_x/thumbnails/t.png",
            anonymous_user, db,
        )
    assert exc.value.status_code == 404

    # Anything deeper is the lesson's own content and keeps the lesson's gate.
    with pytest.raises(HTTPException):
        await router._check_content_access(f"{base}/thumbnails/x/t.png", anonymous_user, db)
