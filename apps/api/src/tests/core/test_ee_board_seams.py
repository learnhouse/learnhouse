"""Where core reaches boards (an EE feature) through ``get_ee_module``.

Core never imports boards directly: the RBAC uuid lookups, folders, user
group links, offboarding and the demo ask
``src.core.ee_hooks.get_ee_module`` and carry on without boards when it
answers None (community installs; this suite pins EE off). These tests cover
both answers, the "with EE" one through stand-in models
(src/tests/core/board_standins.py); the real board models, services, routers
and tools are exercised in ee/tests/test_board*.py.
"""

from datetime import date
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from src.core import ee_hooks
from src.tests.core.board_standins import BOARDS, StandInBoard, StandInBoardMember

EPOCH_DAY = date(2026, 8, 9)


def _with_ee(**modules):
    """Patch get_ee_module to answer with the given stand-ins by name."""
    table = {"ee.db.boards": BOARDS, **modules}
    return patch.object(ee_hooks, "get_ee_module", side_effect=lambda name: table.get(name))


async def _board(db, org, uuid="board_1", public=False, **kw):
    board = StandInBoard(org_id=org.id, board_uuid=uuid, name=uuid, public=public, **kw)
    db.add(board)
    await db.commit()
    await db.refresh(board)
    return board


def test_without_ee_there_are_no_boards():
    assert ee_hooks.get_ee_module("ee.db.boards") is None


# ─── RBAC ────────────────────────────────────────────────────────────────────


async def test_rbac_org_of_a_board(db, org):
    from src.security.rbac.utils import get_element_organization_id

    await _board(db, org)
    assert await get_element_organization_id("board_1", db) is None
    with _with_ee():
        assert await get_element_organization_id("board_1", db) == org.id


def test_rbac_resource_model_with_ee():
    from src.security.rbac.resource_access import _resource_model

    assert _resource_model("boards") is None
    with _with_ee():
        assert _resource_model("boards") == (StandInBoard, "board_uuid")


# ─── user groups ─────────────────────────────────────────────────────────────


async def test_usergroup_access_describes_boards_only_with_ee(db, org):
    from src.services.usergroups.access import _model, describe_resources

    await _board(db, org, uuid="board_desc")
    assert _model("board") is None
    assert await describe_resources(db, org.id, ["board_desc"]) == {}
    with _with_ee():
        assert _model("board")[0] is StandInBoard
        described = await describe_resources(db, org.id, ["board_desc"])
    assert described["board_desc"]["kind"] == "board" and described["board_desc"]["name"] == "board_desc"


async def test_linking_a_board_to_a_group_needs_ee(db, org):
    from src.services.users.usergroups import _validate_resource_exists_and_belongs_to_org

    await _board(db, org, uuid="board_link")
    with pytest.raises(HTTPException) as exc:
        await _validate_resource_exists_and_belongs_to_org("board_link", org.id, db)
    assert exc.value.status_code == 404
    with _with_ee():
        assert await _validate_resource_exists_and_belongs_to_org("board_link", org.id, db) is True


# ─── offboarding ─────────────────────────────────────────────────────────────


async def test_offboarding_drops_board_membership_with_ee(db, org, other_org, regular_user):
    from src.services.orgs.users import _revoke_org_grants

    mine = await _board(db, org, uuid="board_mine")
    theirs = await _board(db, other_org, uuid="board_theirs")
    db.add_all([
        StandInBoardMember(board_id=mine.id, user_id=regular_user.id),
        StandInBoardMember(board_id=theirs.id, user_id=regular_user.id),
    ])
    await db.commit()

    # Without EE there are no board members to drop.
    await _revoke_org_grants(db, org, [regular_user.id])
    await db.commit()
    assert len((await db.execute(select(StandInBoardMember))).scalars().all()) == 2

    with _with_ee():
        await _revoke_org_grants(db, org, [regular_user.id])
    await db.commit()
    left = (await db.execute(select(StandInBoardMember.board_id))).scalars().all()
    assert left == [theirs.id]


# ─── folders ─────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _ee_stays_off(monkeypatch):
    # Belt and braces: whatever another test did, these run as a community install.
    monkeypatch.setenv("LEARNHOUSE_DISABLE_EE", "1")
