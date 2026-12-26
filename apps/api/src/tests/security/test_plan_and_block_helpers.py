"""Small rules other checks are built on: plans by feature key, API access,
who blocked whom, and which optional items a group can be linked to."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from sqlmodel import select

from src.db.courses.courses import Course
from src.db.folders.folders import Folder
from src.db.media.media import Media, MediaTypeEnum
from src.db.moderation import UserBlock
from src.db.paths import Path, PathCourse
from src.security.features_utils import plan_check, usage
from src.security.features_utils.plans import FEATURE_PLAN_REQUIREMENTS
from src.services.api_tokens.api_tokens import _require_api_access_plan
from src.services.moderation.user_blocks import blocked_by, blockers_of
from src.services.usergroups import access
from src.services.users.usergroups import _validate_resource_exists_and_belongs_to_org

NOW = "2026-01-01"


async def test_a_feature_key_finds_its_plan(db):
    with patch.object(plan_check, "check_org_plan", new=AsyncMock(return_value=True)) as check:
        assert await plan_check.check_org_feature_plan(1, "api_tokens", "API Access", db) is True
    check.assert_awaited_once_with(1, FEATURE_PLAN_REQUIREMENTS["api_tokens"], "API Access", db, feature="api_tokens")


@pytest.mark.parametrize("status", [403, 404])
async def test_an_api_token_needs_a_plan_with_api_access(db, status):
    refused = AsyncMock(side_effect=HTTPException(status_code=status, detail="needs Pro"))
    with patch.object(plan_check, "check_org_plan", new=refused), pytest.raises(HTTPException) as denied:
        await _require_api_access_plan(1, db)
    assert denied.value.status_code == 403


def test_credits_are_charged_up_to_what_is_left():
    redis = MagicMock()
    redis.register_script.return_value.return_value = b"5"
    with patch.object(usage, "_get_redis_client", return_value=redis):
        assert usage.charge_ai_credit_up_to(1, 20, {"base": 100, "extra": 0, "unlimited": False}) == 5
        assert usage.charge_ai_credit_up_to(1, 20) == 5
        assert usage.charge_ai_credit_up_to(1, 0) == 0


async def test_blocks_read_both_ways(db, admin_user, regular_user):
    db.add(UserBlock(blocker_user_id=admin_user.id, blocked_user_id=regular_user.id, creation_date=NOW))
    await db.commit()
    assert (await db.execute(blocked_by(admin_user.id))).scalars().all() == [regular_user.id]
    assert (await db.execute(blockers_of(regular_user.id))).scalars().all() == [admin_user.id]


async def test_groups_link_to_optional_items_only_where_they_exist(db, org, other_org, course):
    path = Path(name="P", path_uuid="path_a", org_id=org.id, creation_date=NOW, update_date=NOW)
    db.add_all([
        path, Folder(name="F", folder_uuid="folder_a", org_id=org.id, creation_date=NOW, update_date=NOW),
        Media(name="M", media_uuid="media_a", org_id=org.id, media_type=MediaTypeEnum.UPLOAD, creation_date=NOW, update_date=NOW),
        Folder(name="Theirs", folder_uuid="folder_b", org_id=other_org.id, creation_date=NOW, update_date=NOW),
    ])
    await db.commit()
    found = (await db.execute(select(Course).where(Course.id == course.id))).scalars().one()
    db.add(PathCourse(path_id=path.id, course_id=found.id, org_id=org.id, position=1, creation_date=NOW, update_date=NOW))
    await db.commit()
    wanted = ["path_a", "folder_a", "media_a", "folder_b"]

    with patch("src.core.ee_hooks.is_ee_available", return_value=True):
        links, refused = await access._expand(db, org.id, wanted)
        assert links == [found.course_uuid, "folder_a", "media_a"]  # a path links its courses
        assert refused == [{"resource_uuid": "folder_b", "result": "not_found"}]
        for uuid in ("folder_a", "media_a"):
            await _validate_resource_exists_and_belongs_to_org(uuid, org.id, db)
        with pytest.raises(HTTPException):
            await _validate_resource_exists_and_belongs_to_org("folder_b", org.id, db)

    with patch("src.core.ee_hooks.is_ee_available", return_value=False):
        assert await access.describe_resources(db, org.id, wanted) == {}
        for uuid in ("folder_a", "media_a"):
            with pytest.raises(HTTPException):
                await _validate_resource_exists_and_belongs_to_org(uuid, org.id, db)
