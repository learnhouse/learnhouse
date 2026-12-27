"""Every way of changing a membership by hand sends the same webhook, only
for what really changed, and group changes made from the older screens follow
the same membership rules as the group page.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlmodel import select

from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.users import InternalUser
from src.services.orgs.users import remove_all_users_from_org, remove_batch_users_from_org
from src.services.usergroups import access, bulk, groups
from src.services.users.usergroups import (
    add_resources_to_usergroup,
    add_users_to_usergroup,
    remove_resources_from_usergroup,
    remove_users_from_usergroup,
)
from src.services.webhooks.events import WEBHOOK_EVENTS
from src.tests.services.test_usergroups_v2_core import NOW, members, mkgroup, mkuser


@pytest.fixture
def sent():
    """[(event name, data)] of the webhooks sent, in order."""
    events: list[tuple[str, dict]] = []

    async def record(event_name, org_id, data):
        assert org_id == 1
        assert set(data) == set(WEBHOOK_EVENTS[event_name]["data_schema"])
        events.append((event_name, data))

    with patch("src.services.webhooks.dispatch.dispatch_webhooks", record), \
         patch("src.services.users.usergroups.dispatch_webhooks", record), \
         patch("src.services.orgs.users.dispatch_webhooks", record), \
         patch("src.services.orgs.users.decrease_feature_usage", new_callable=AsyncMock), \
         patch("src.routers.users._invalidate_session_cache"):
        yield events


@pytest.fixture
async def world(db, org, admin_user, regular_user, user_role):
    """Group 12 is inside group 10. In group 12: 3 by hand, 4 by hand and
    through a rule, 5 through a rule only. 6 is in no group."""
    for uid in (3, 4, 5, 6):
        await mkuser(db, uid, f"u{uid}@school.edu")
    await mkgroup(db, 10, "Parent")
    await mkgroup(db, 12, "Child", parent_id=10)
    for uid, sources in ((3, ["manual"]), (4, ["manual", "rule"]), (5, ["rule"])):
        db.add(UserGroupUser(usergroup_id=12, user_id=uid, org_id=1, sources=sources))
        db.add(UserGroupUser(usergroup_id=10, user_id=uid, org_id=1, sources=["inherited"]))
    await db.commit()
    return admin_user


def users_event(name: str, gid: int, ids: list[int]) -> tuple[str, dict]:
    return name, {"usergroup_id": gid, "usergroup_uuid": f"usergroup_{gid}", "user_ids": ids}


def resources_event(name: str, gid: int, uuids: list[str]) -> tuple[str, dict]:
    return name, {"usergroup_id": gid, "usergroup_uuid": f"usergroup_{gid}", "resource_uuids": uuids}


# ── people in groups ────────────────────────────────────────────────────


async def test_removing_users_keeps_who_belongs_another_way(db, world, mock_request, sent):
    with patch("src.services.users.usergroups.audit_event") as audit:
        await remove_users_from_usergroup(mock_request, db, world, 12, "3,4,5,99")
    assert await members(db, 12) == {4: ["rule"], 5: ["rule"]}
    # 3 leaves the parent group too: only the sub-group put them there.
    assert await members(db, 10) == {4: ["inherited"], 5: ["inherited"]}
    assert sent == [users_event("usergroup_users_removed", 12, [3])]
    assert audit.call_args.kwargs["details"] == {"user_ids": [3], "count": 1}

    with patch("src.services.users.usergroups.audit_event") as audit:
        await remove_users_from_usergroup(mock_request, db, world, 12, "3,5")
    assert len(sent) == 1
    audit.assert_not_called()


async def test_adding_users_by_hand_is_kept_next_to_the_other_reasons(db, world, mock_request, sent):
    with patch("src.services.users.usergroups.audit_event") as audit:
        await add_users_to_usergroup(mock_request, db, world, 12, "3,5,6,6,99")
    assert await members(db, 12) == {3: ["manual"], 4: ["manual", "rule"], 5: ["rule", "manual"], 6: ["manual"]}
    assert (await members(db, 10))[6] == ["inherited"]
    assert sent == [users_event("usergroup_users_added", 12, [6])]
    assert audit.call_args.kwargs["details"] == {"user_ids": [5, 6], "count": 2}
    row = (await db.execute(select(UserGroupUser).where(
        UserGroupUser.usergroup_id == 12, UserGroupUser.user_id == 6
    ))).scalars().one()
    assert row.added_by_id == world.id

    with patch("src.services.users.usergroups.audit_event") as audit:
        await add_users_to_usergroup(mock_request, db, world, 12, "3,6")
    assert len(sent) == 1
    audit.assert_not_called()


async def test_hand_adds_to_a_rules_only_group_are_refused(db, world, mock_request, sent):
    await mkgroup(db, 30, "Smart", kind="smart")
    with pytest.raises(HTTPException) as e:
        await add_users_to_usergroup(mock_request, db, world, 30, "3")
    assert e.value.status_code == 409 and sent == []
    # Purchases and invitations still can.
    await add_users_to_usergroup(mock_request, db, InternalUser(id=0), 30, "3")
    assert await members(db, 30) == {3: ["manual"]}


async def test_group_page_removal_sends_the_webhook(db, world, sent):
    await groups.remove_members(None, db, world, 12, [3, 4, 99])
    assert sent == [users_event("usergroup_users_removed", 12, [3])]
    await groups.remove_members(None, db, world, 12, [4, 99])
    assert len(sent) == 1


async def test_users_table_changes_send_the_webhooks(db, world, sent):
    await mkgroup(db, 11, "Other")
    await bulk.bulk(None, db, world, 1, bulk.BulkBody(
        action="move", user_ids=[3, 4, 6], usergroup_uuids=["usergroup_11"], from_usergroup_uuid="usergroup_12"))
    assert sent == [
        users_event("usergroup_users_added", 11, [3, 4, 6]),
        users_event("usergroup_users_removed", 12, [3]),
    ]
    sent.clear()
    await bulk.bulk(None, db, world, 1, bulk.BulkBody(action="remove", user_ids=[3, 4, 5], usergroup_uuids=["usergroup_11", "usergroup_12"]))
    assert sent == [users_event("usergroup_users_removed", 11, [3, 4])]
    sent.clear()
    await bulk.bulk(None, db, world, 1, bulk.BulkBody(action="add", user_ids=[6], usergroup_uuids=["usergroup_11"]))
    assert sent == []


async def test_csv_import_sends_the_webhook(db, world, sent):
    await bulk.import_apply(None, db, world, 1, bulk.ImportBody(
        csv="email\nu5@school.edu\nu6@school.edu\n", usergroup_uuid="usergroup_12"))
    assert sent == [users_event("usergroup_users_added", 12, [6])]


# ── what groups unlock ──────────────────────────────────────────────────


async def test_unlinking_resources_sends_the_webhook(db, world, course, mock_request, sent):
    await add_resources_to_usergroup(mock_request, db, world, 12, course.course_uuid)
    assert sent == [resources_event("usergroup_resources_added", 12, [course.course_uuid])]
    await add_resources_to_usergroup(mock_request, db, world, 12, course.course_uuid)
    assert len(sent) == 1
    sent.clear()

    await remove_resources_from_usergroup(mock_request, db, world, 12, f"{course.course_uuid},course_other")
    assert sent == [resources_event("usergroup_resources_removed", 12, [course.course_uuid])]
    await remove_resources_from_usergroup(mock_request, db, world, 12, course.course_uuid)
    assert len(sent) == 1


async def test_group_page_unlink_sends_the_webhook(db, world, course, sent):
    db.add(UserGroupResource(usergroup_id=12, resource_uuid=course.course_uuid, org_id=1, creation_date=NOW, update_date=NOW))
    await db.commit()
    await access.remove_access(None, db, world, 12, [course.course_uuid, "course_other"])
    assert sent == [resources_event("usergroup_resources_removed", 12, [course.course_uuid])]
    await access.remove_access(None, db, world, 12, [course.course_uuid])
    assert len(sent) == 1


# ── members of the organization ─────────────────────────────────────────


async def test_removing_several_org_members_sends_one_webhook_each(db, world, org, mock_request, sent):
    await remove_batch_users_from_org(mock_request, org.id, [3, 4, 99], db, world)
    assert sorted(d["user_id"] for _, d in sent) == [3, 4]
    assert {name for name, _ in sent} == {"user_removed_from_org"}
    sent.clear()
    await remove_batch_users_from_org(mock_request, org.id, [3, 99], db, world)
    assert sent == []

    await remove_all_users_from_org(mock_request, org.id, db, world)
    # Everyone left but the person doing it.
    assert sorted(d["user_id"] for _, d in sent) == [2, 5, 6]
    assert {name for name, _ in sent} == {"user_removed_from_org"}
