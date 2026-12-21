"""What core does where an optional edition can add to it, with a stand-in for
the edition: its page blocks and its record of former addresses."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from src.security import org_auth
from src.services.admin import admin
from src.services.courses.activities import content_nodes as cn


@pytest.fixture
def unloaded():
    """The registry as at startup, before anything read it."""
    with patch.dict(cn._NODES, clear=True), patch.object(cn, "_loaded", False), \
            patch("src.core.ee_hooks.is_ee_available", return_value=True):
        yield


def test_registered_blocks_replace_the_kept_ones(unloaded):
    node = cn.ContentNode(name="diagram", label="Diagram", attrs=("title", "data"))
    module = SimpleNamespace(register_content_nodes=lambda register: register(node))
    with patch.object(cn.importlib.util, "find_spec", return_value=object()), \
            patch.object(cn.importlib, "import_module", return_value=module):
        assert cn.names() == ("diagram",) and cn.get("diagram") is node
    assert set(cn.kept()) == set(cn.KEPT) - {"diagram"}
    # A block that says nothing about its text shows none.
    assert node.lines({"title": "x"}) == [] and list(node.strings({"title": "x"})) == []


def test_an_edition_without_blocks_or_with_a_broken_module(unloaded):
    with patch.object(cn.importlib.util, "find_spec", return_value=None):
        assert cn.names() == ()
    cn._loaded = False
    with patch.object(cn.importlib.util, "find_spec", return_value=object()), \
            patch.object(cn.importlib, "import_module", side_effect=RuntimeError("broken")):
        assert cn.names() == () and set(cn.kept()) == set(cn.KEPT)


async def test_admin_api_follows_a_former_address(db, org):
    token = SimpleNamespace(org_id=org.id)
    history = SimpleNamespace(resolve_moved_slug=AsyncMock(return_value=org.slug))
    with patch("src.services.orgs.slug_change.former_addresses", return_value=history), \
            patch.object(admin, "require_plan_for_org", new=AsyncMock(), create=True), \
            patch.object(admin, "_require_admin_api_plan", new=AsyncMock(), create=True):
        try:
            found = await admin._resolve_org_slug("old-address", token, db)
        except HTTPException as exc:
            assert exc.status_code == 403 and "plan" in str(exc.detail).lower()
        else:
            assert found.id == org.id
        # Another organization's token gets nothing from it.
        with pytest.raises(HTTPException) as refused:
            await admin._resolve_org_slug("old-address", SimpleNamespace(org_id=org.id + 1), db)
        assert refused.value.status_code == 403
        history.resolve_moved_slug.return_value = None
        with pytest.raises(HTTPException) as missing:
            await admin._resolve_org_slug("old-address", token, db)
        assert missing.value.status_code == 404


def test_a_plain_object_is_never_an_expired_row():
    assert org_auth._expired(object()) is False


async def test_copying_an_assignment_page_without_an_assignment(db, activity):
    """An activity whose assignment row is gone copies as a plain page."""
    from src.services.courses import courses

    assert await courses._clone_assignment(
        db, activity, activity, new_activity_path="", new_course_id=1, new_chapter_id=1, org_id=1, published=None,
    ) is None


async def test_ai_settings_an_edition_validates(db, org, admin_user):
    from src.services.orgs import orgs
    from src.tests.security.test_ai_feature_switches import _config, _v2

    await _config(db, org, _v2())
    hooks = SimpleNamespace(merge_ai_settings=lambda config, change: {"checked": change})
    with patch.object(orgs, "get_ee_hooks", return_value=hooks), patch.object(orgs, "rbac_check", new=AsyncMock()), \
            patch.object(orgs, "dispatch_webhooks", new=AsyncMock()):
        await orgs.update_org_ai_settings(None, org.id, admin_user, db, ee={"tone": "calm"})
    from src.security.features_utils.ai_features import ai_toggle, load_org_config

    assert ai_toggle(await load_org_config(org.id, db))["ee"] == {"checked": {"tone": "calm"}}


# ── the organization's address ─────────────────────────────────────────────


async def test_address_rules(db, org, other_org):
    from src.services.orgs import slug_change

    async def reason(slug, target=org):
        return (await slug_change.check_org_slug(target, slug, db))["reason"]

    assert await reason("  A-Fresh-Name ") is None
    assert await reason("-nope-") == "invalid"
    assert await reason(org.slug) == "current"
    taken = await slug_change.check_org_slug(org, other_org.slug, db)
    assert taken["reason"] == "taken" and taken["suggestion"] and not taken["available"]
    with patch("src.services.orgs.name_check.check_enabled", return_value=True), \
            patch("src.services.orgs.name_check.reasons", return_value=["looks_fake"]):
        assert await reason("a-fresh-name") == "not_allowed"
    assert await slug_change.validate_new_slug(org, "A-Fresh-Name", db) == "a-fresh-name"
    for slug, status in ((other_org.slug, 409), ("-nope-", 400)):
        with pytest.raises(HTTPException) as refused:
            await slug_change.validate_new_slug(org, slug, db)
        assert refused.value.status_code == status and refused.value.detail["code"].startswith("SLUG_")


async def test_an_edition_keeps_the_former_address(db, org):
    from src.services.orgs import slug_change

    history = SimpleNamespace(record_slug_change=AsyncMock(), is_own_former=AsyncMock(return_value=True))
    with patch.object(slug_change, "former_addresses", return_value=history), \
            patch("src.services.onboarding.slugs.is_taken", new=AsyncMock(return_value=False)):
        assert (await slug_change.check_org_slug(org, "once-mine", db))["former"] is True
        await slug_change.record_slug_change(db, org.id, "old", "new")
    history.record_slug_change.assert_awaited_once_with(db, org.id, "old", "new")


async def test_every_way_to_change_the_address_is_capped_and_refreshes_everyone(db, org, admin_user, regular_user, mock_request):
    from src.db.organizations import OrganizationUpdate
    from src.services.orgs import slug_change
    from src.services.orgs.orgs import update_org

    limit = "src.services.security.rate_limiting.check_rate_limit"
    with patch("src.services.orgs.orgs.rbac_check", new=AsyncMock()), \
            patch.object(slug_change, "invalidate_after_slug_change") as cleared:
        with patch(limit, return_value=(False, 6, 60)), pytest.raises(HTTPException) as capped:
            await update_org(mock_request, OrganizationUpdate(slug="harbor"), org.id, admin_user, db)
        assert capped.value.status_code == 429 and capped.value.headers["Retry-After"] == "60"
        with patch(limit, side_effect=RuntimeError("no redis")):
            assert (await update_org(mock_request, OrganizationUpdate(slug="harbor"), org.id, admin_user, db)).slug == "harbor"
    assert set(cleared.call_args.args[2]) == {admin_user.id, regular_user.id}


def test_caches_of_a_changed_address():
    from unittest.mock import MagicMock

    from src.services.orgs import cache, slug_change

    r = MagicMock()
    with patch.object(cache, "get_redis_client", return_value=None), \
            patch("src.routers.users._get_redis_pool_client", return_value=None):
        slug_change.invalidate_after_slug_change("old", "new", [1])
    with patch.object(cache, "get_redis_client", return_value=r), \
            patch("src.routers.users._get_redis_pool_client", return_value=r):
        slug_change.invalidate_after_slug_change("old", "new", [1, 2])
        r.delete.assert_any_call("session:1", "session:2")
        r.delete.side_effect = RuntimeError("down")
        slug_change.invalidate_after_slug_change("old", "new", [1])  # best effort


def test_general_settings_in_either_config_version():
    from src.services.orgs import theme

    v2 = {"config_version": "2.0"}
    theme.writable_general(v2)["favicon"] = "a.png"
    assert v2["customization"]["general"] == {"favicon": "a.png"} and theme.general_settings(v2) == {"favicon": "a.png"}
    v1 = {"config_version": "1.0"}
    theme.writable_general(v1)["favicon"] = "b.png"
    assert v1["general"] == {"favicon": "b.png"}


async def test_an_invitation_whose_organization_is_gone(db, regular_user):
    from src.services.onboarding import invite_links, invites

    inv = SimpleNamespace(org_id=987654, email="x@example.org", invitation_uuid="inv_1")
    token = "a" * 43
    assert invite_links.TOKEN_RE.fullmatch(token)
    with patch("src.services.orgs.invitations.apply.invitation_by_token", new=AsyncMock(return_value=inv)), \
            patch("src.services.orgs.invitations.policy.effective_status", return_value="pending"):
        with pytest.raises(HTTPException) as gone:
            await invite_links._db_invitation(db, token)
        assert gone.value.status_code == 404
        assert await invite_links.resolve_invite_token(db, token) is None
    with patch("src.services.users.users.inbox_proven", return_value=True), \
            patch.object(invites, "_db_pending", new=AsyncMock(return_value={987654: inv})) as pending, \
            patch.object(invites, "_pending_records", return_value={}):
        assert await invites.apply_all_pending_invites(None, db, regular_user, via="email") == []
    pending.assert_awaited_once()
