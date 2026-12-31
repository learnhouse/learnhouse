# ruff: noqa: F811
"""One MCP connection covering several organizations, or all of the member's."""

import asyncio
from contextvars import copy_context
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlparse

import mcp_types as types
import pytest
from fastapi import HTTPException
from mcp.shared.exceptions import MCPError
from sqlalchemy import text
from sqlmodel import select

from src.db.courses.courses import Course
from src.db.mcp_oauth import MCPOAuthGrant, MCPOAuthGrantOrg
from src.db.organization_config import OrganizationConfig
from src.db.organizations import Organization
from src.db.paths import Path
from src.db.user_organizations import UserOrganization
from src.db.users import APITokenUser, PublicUser, User
from src.security.mcp_auth import MCPPrincipal
from src.security.session_context import SessionProvenance, get_session_provenance, set_session_provenance
from src.services.ai.tools import ActionTier, get_mcp_registry
from src.services.ai.tools.registry import ToolRegistry
from src.services.mcp import handlers as h
from src.services.mcp import oauth
from src.services.mcp import server as srv
from src.tests.services.test_mcp_oauth import (  # noqa: F401 - fixtures
    REDIRECT,
    authorize,
    frontend,
    make_request,
    mcp_config,
    pkce_pair,
    register,
)
from src.tests.services.test_mcp_server import _registry, _spec, body, call, ctx_for, sessions  # noqa: F401

RESOURCE = "https://api.example.com/mcp"
ADMIN_SCOPE = "mcp:read mcp:write mcp:admin"


async def join(db, user, org, role_id):
    now = str(datetime.now())
    db.add(UserOrganization(user_id=user.id, org_id=org.id, role_id=role_id, creation_date=now, update_date=now))
    await db.commit()


async def leave(db, user, org):
    row = (
        await db.execute(
            select(UserOrganization).where(UserOrganization.user_id == user.id, UserOrganization.org_id == org.id)
        )
    ).scalars().one()
    await db.delete(row)
    await db.commit()


async def mcp_off(db, org):
    db.add(OrganizationConfig(org_id=org.id, config={"config_version": "2.0", "admin_toggles": {"mcp": {"disabled": True}}}, creation_date="", update_date=""))
    await db.commit()


@pytest.fixture
async def third_org(db):
    now = str(datetime.now())
    o = Organization(id=3, name="Third Org", slug="third-org", email="t@org.com", org_uuid="org_third", creation_date=now, update_date=now)
    db.add(o)
    await db.commit()
    await db.refresh(o)
    return o


@pytest.fixture
async def both(db, org, other_org, admin_user, user_role):
    """The admin of `org` is an ordinary member of `other_org`."""
    await join(db, admin_user, other_org, user_role.id)
    return admin_user


@pytest.fixture(autouse=True)
def no_leaked_provenance():
    set_session_provenance(None)
    yield
    set_session_provenance(None)


async def connect(db, user, client=None, scope=None, policy=None, **orgs):
    """Consent and trade the code in; returns (client, tokens)."""
    client = client or await register(db)
    verifier, challenge = pkce_pair()
    request = await authorize(db, client["client_id"], challenge)
    with patch("src.security.org_auth.enforce_org_mfa", new=policy or AsyncMock()):
        location = await oauth.decide_authorization(request, user, orgs.pop("org_id", None), True, scope, db, **orgs)
    tokens = await oauth.exchange_token(
        {
            "grant_type": "authorization_code", "client_id": client["client_id"], "redirect_uri": REDIRECT,
            "code": parse_qs(urlparse(location).query)["code"][0], "code_verifier": verifier,
        },
        None, make_request(), db,
    )
    return client, tokens


async def reach(db, tokens):
    found = await oauth.verify_access_token(tokens["access_token"], RESOURCE, db)
    return found and found.org_ids


# ─── consent ─────────────────────────────────────────────────────────────────


async def test_a_connection_covers_the_picked_orgs_only(db, org, other_org, third_org, both, user_role, mcp_config, frontend):
    await join(db, both, third_org, user_role.id)
    _, tokens = await connect(db, both, org_ids=[other_org.id, org.id, org.id])
    found = await oauth.verify_access_token(tokens["access_token"], RESOURCE, db)
    assert found.org_ids == (other_org.id, org.id) and found.org_id == other_org.id
    assert found.all_orgs is False


async def test_every_picked_org_must_accept(db, org, other_org, third_org, both, mcp_config, frontend):
    with pytest.raises(oauth.OAuthError):  # not a member of the third
        await connect(db, both, org_ids=[org.id, third_org.id])
    await mcp_off(db, other_org)
    with pytest.raises(oauth.OAuthError, match="turned off"):
        await connect(db, both, org_ids=[org.id, other_org.id])
    assert (await db.execute(select(MCPOAuthGrant))).first() is None


async def test_all_orgs_follows_memberships(db, org, other_org, third_org, both, user_role, mcp_config, frontend):
    _, tokens = await connect(db, both, all_orgs=True)
    assert set(await reach(db, tokens)) == {org.id, other_org.id}
    await join(db, both, third_org, user_role.id)
    assert set(await reach(db, tokens)) == {org.id, other_org.id, third_org.id}
    await leave(db, both, other_org)
    assert set(await reach(db, tokens)) == {org.id, third_org.id}


async def test_all_orgs_skips_orgs_that_refuse_but_needs_one(db, org, other_org, both, mcp_config, frontend):
    async def only_other(_user, org_id, _db):
        if org_id == org.id:
            raise HTTPException(status_code=403, detail="2FA required")

    await connect(db, both, all_orgs=True, policy=only_other)
    grant = (await db.execute(select(MCPOAuthGrant))).scalars().one()
    assert grant.org_id == other_org.id and grant.all_orgs is True
    await mcp_off(db, other_org)
    with pytest.raises(HTTPException, match="2FA"):
        await connect(db, both, all_orgs=True, policy=only_other)
    await mcp_off(db, org)
    with pytest.raises(oauth.OAuthError, match="None of your"):
        await connect(db, both, all_orgs=True)


async def test_a_session_held_to_one_org_cannot_reach_the_rest(db, org, other_org, both, mcp_config, frontend):
    set_session_provenance(SessionProvenance(amr="password", org_id=org.id, custom_domain=True))
    client = await register(db)
    _, challenge = pkce_pair()
    token = await authorize(db, client["client_id"], challenge)
    info = await oauth.describe_authorization(token, both, db)
    assert [o["id"] for o in info["orgs"]] == [org.id] and info["can_pick_all"] is False
    with pytest.raises(oauth.OAuthError, match="only works in one"):
        await oauth.decide_authorization(token, both, None, True, None, db, all_orgs=True)
    with pytest.raises(HTTPException):
        await oauth.decide_authorization(token, both, None, True, None, db, org_ids=[org.id, other_org.id])


async def test_admin_access_needs_an_admin_role_in_one_picked_org(db, org, other_org, both, mcp_config, frontend):
    _, tokens = await connect(db, both, org_ids=[org.id, other_org.id], scope=ADMIN_SCOPE)
    assert "mcp:admin" in tokens["scope"]
    with pytest.raises(oauth.OAuthError, match="admin or maintainer"):
        await connect(db, both, org_ids=[other_org.id], scope=ADMIN_SCOPE)


async def test_reconnecting_with_a_shared_org_ends_the_old_connection(db, org, other_org, both, mcp_config, frontend):
    client, wide = await connect(db, both, org_ids=[org.id, other_org.id])
    _, narrow = await connect(db, both, client=client, org_id=org.id)
    assert await reach(db, wide) is None and await reach(db, narrow) == (org.id,)
    # No organization in common: both stay.
    _, second = await connect(db, both, client=client, org_id=other_org.id)
    assert await reach(db, narrow) == (org.id,) and await reach(db, second) == (other_org.id,)
    _, everything = await connect(db, both, client=client, all_orgs=True)
    assert await reach(db, narrow) is None and await reach(db, second) is None
    assert set(await reach(db, everything)) == {org.id, other_org.id}


async def test_each_org_gets_its_own_audit_entry(db, org, other_org, both, mcp_config, frontend):
    with patch.object(oauth, "audit_event") as audit:
        await connect(db, both, org_ids=[org.id, other_org.id])
    entries = [c.kwargs for c in audit.call_args_list]
    assert [e["org_id"] for e in entries] == [org.id, other_org.id]
    assert all(set(e["details"]) == {"scope", "replaced_connections"} for e in entries)


# ─── disconnecting ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("pick", ["listed", "all"])
async def test_disconnecting_one_org_keeps_the_others(pick, db, org, other_org, both, user_role, mcp_config, frontend):
    chosen = {"all_orgs": True} if pick == "all" else {"org_ids": [org.id, other_org.id]}
    _, tokens = await connect(db, both, **chosen)
    uuid = (await db.execute(select(MCPOAuthGrant.grant_uuid))).scalars().one()
    assert await oauth.revoke_grant_by_uuid(uuid, org.id, db, user_id=both.id) is True
    assert await reach(db, tokens) == (other_org.id,)
    assert await oauth.list_grants(org.id, db) == []
    assert len(await oauth.list_grants(other_org.id, db)) == 1
    assert await oauth.revoke_grant_by_uuid(uuid, org.id, db) is False
    # The last one ends the connection.
    assert await oauth.revoke_grant_by_uuid(uuid, other_org.id, db) is True
    assert await reach(db, tokens) is None


async def test_disconnecting_everywhere_is_the_owners_call(db, org, other_org, both, regular_user, mcp_config, frontend):
    _, tokens = await connect(db, both, org_ids=[org.id, other_org.id])
    uuid = (await db.execute(select(MCPOAuthGrant.grant_uuid))).scalars().one()
    with pytest.raises(ValueError):
        await oauth.revoke_grant_by_uuid(uuid, org.id, db, everywhere=True)
    assert await oauth.revoke_grant_by_uuid(uuid, org.id, db, user_id=regular_user.id, everywhere=True) is False
    assert await reach(db, tokens)
    assert await oauth.revoke_grant_by_uuid(uuid, org.id, db, user_id=both.id, everywhere=True) is True
    assert await reach(db, tokens) is None


async def test_only_the_owner_sees_which_other_orgs_are_covered(db, org, other_org, both, mcp_config, frontend):
    await connect(db, both, org_ids=[org.id, other_org.id])
    own = (await oauth.list_grants(org.id, db, user_id=both.id))[0]
    assert [o["slug"] for o in own["organizations"]] == ["other-org", "test-org"] and own["all_orgs"] is False
    admin_view = (await oauth.list_grants(org.id, db))[0]
    assert "organizations" not in admin_view and "all_orgs" not in admin_view


@pytest.mark.parametrize("pick", ["listed", "all"])
async def test_leaving_an_org_is_final_for_the_connection(pick, db, org, other_org, both, user_role, mcp_config, frontend):
    chosen = {"all_orgs": True} if pick == "all" else {"org_ids": [org.id, other_org.id]}
    _, tokens = await connect(db, both, **chosen)
    assert await oauth.count_member_grants(db, both.id, other_org.id) == 1
    assert await oauth.revoke_member_grants(db, both.id, other_org.id) == 1
    await leave(db, both, other_org)
    assert await reach(db, tokens) == (org.id,)
    await join(db, both, other_org, user_role.id)
    assert await reach(db, tokens) == (org.id,)
    assert await oauth.count_member_grants(db, both.id, other_org.id) == 0
    assert await oauth.revoke_member_grants(db, both.id) == 1
    await db.commit()
    assert await reach(db, tokens) is None


async def test_the_connection_outlives_its_first_org(db, org, other_org, both, mcp_config, frontend):
    """Deleting an organization nulls org_id (ON DELETE SET NULL)."""
    _, tokens = await connect(db, both, org_ids=[org.id, other_org.id])
    grant = (await db.execute(select(MCPOAuthGrant))).scalars().one()
    grant.org_id = None
    db.add(grant)
    await db.commit()
    assert await reach(db, tokens) == (other_org.id,)
    await db.delete((await db.execute(select(MCPOAuthGrantOrg))).scalars().one())
    await db.commit()
    assert await reach(db, tokens) is None


async def test_refresh_replay_is_logged_in_every_org(db, org, other_org, both, mcp_config, frontend):
    client, tokens = await connect(db, both, org_ids=[org.id, other_org.id])
    form = {"grant_type": "refresh_token", "client_id": client["client_id"], "refresh_token": tokens["refresh_token"]}
    await oauth.exchange_token(form, None, make_request(), db)
    with patch.object(oauth, "audit_event") as audit, pytest.raises(oauth.OAuthError):
        await oauth.exchange_token(form, None, make_request(), db)
    assert [c.kwargs["org_id"] for c in audit.call_args_list] == [org.id, other_org.id]


# ─── calling tools ───────────────────────────────────────────────────────────


def principal(user, *orgs, scopes=ADMIN_SCOPE.split(), **extra):
    return MCPPrincipal(
        user=PublicUser.model_validate(user, from_attributes=True), org_id=orgs[0].id, scopes=frozenset(scopes),
        kind="oauth", client_name="Claude", grant_uuid="mcpgrant_x", org_ids=tuple(o.id for o in orgs), **extra,
    )


async def _where(ctx, params):
    return {"acted_in": ctx.org.slug, "can_admin": ctx.can_admin}


async def _find(ctx, params):
    return {"results": [{"id": f"course_{ctx.org.id}", "title": ctx.org.name}], "untrusted_fields": ["results"]}


async def _open(ctx, params):
    if ctx.org.slug != "other-org":
        raise HTTPException(status_code=404, detail="not here")
    return {"id": params.course_uuid}


@pytest.fixture
def handlers():
    registry = _registry()
    registry.register_all(
        [
            _spec("where_am_i", execute=_where, bucket=None, toolset="core"),
            _spec("write_here", ActionTier.EDIT, execute=_where, bucket=None, toolset="core"),
            _spec("search", execute=_find, bucket=None, toolset="core"),
            _spec("fetch", execute=_open, bucket=None, toolset="core"),
        ]
    )
    return h.Handlers(registry)


async def run(handlers, who, tool, /, **args):
    return body(await handlers.call_tool(ctx_for(who), call(tool, args)))


async def test_calls_act_in_the_named_org(db, org, other_org, both, sessions, handlers):
    who = principal(both, org, other_org)
    for wanted in ("other-org", "org_other", "Other Org", " other org "):
        result = await run(handlers, who, "write_here", organization=wanted)
        assert result["acted_in"] == "other-org" and result["organization"] == "other-org"
    # Admin access holds only where the member is an admin.
    assert result["can_admin"] is False
    assert (await run(handlers, who, "where_am_i", organization="test-org"))["can_admin"] is True


async def test_a_tool_the_role_lacks_in_one_org_is_refused_there(db, org, other_org, both, sessions, handlers):
    who = principal(both, org, other_org)
    assert (await run(handlers, who, "create_course", organization="test-org"))["ok"] is True
    refused = (await run(handlers, who, "create_course", organization="other-org"))["error"]
    assert refused["code"] == "not_available_here" and "Other Org" in refused["message"] and refused["hint"]


async def test_a_missing_or_unknown_org_is_never_guessed(db, org, other_org, third_org, both, sessions, handlers):
    who = principal(both, org, other_org)
    missing = (await run(handlers, who, "write_here"))["error"]
    assert missing["code"] == "organization_required" and missing["hint"]
    assert [o["slug"] for o in missing["organizations"]] == ["other-org", "test-org"]
    for wanted in ("third-org", "Other", "nope"):
        assert (await run(handlers, who, "write_here", organization=wanted))["error"]["code"] == "organization_unknown"
    # Through the generic invoke tool as well.
    through = await run(handlers, who, "invoke_tool", name="write_here", arguments={"organization": "other-org"})
    assert through["acted_in"] == "other-org"


async def test_two_orgs_with_one_name_need_the_slug(db, org, other_org, both, sessions, handlers):
    row = await db.get(Organization, other_org.id)
    row.name = "Test Org"
    db.add(row)
    await db.commit()
    who = principal(both, org, other_org)
    assert (await run(handlers, who, "where_am_i", organization="Test Org"))["error"]["code"] == "organization_unknown"
    assert (await run(handlers, who, "where_am_i", organization="other-org"))["acted_in"] == "other-org"


async def test_single_org_connections_work_as_before(db, org, other_org, admin_user, sessions, handlers):
    who = principal(admin_user, org)
    result = await run(handlers, who, "where_am_i")
    assert result == {"acted_in": "test-org", "can_admin": True}
    assert (await run(handlers, who, "where_am_i", organization="test-org"))["acted_in"] == "test-org"
    assert (await run(handlers, who, "where_am_i", organization="other-org"))["error"]["code"] == "organization_unknown"
    tools = (await handlers.list_tools(ctx_for(who), None)).tools
    assert all("organization" not in t.input_schema.get("properties", {}) for t in tools)


async def test_an_org_with_mcp_off_drops_out(db, org, other_org, both, sessions, handlers):
    await mcp_off(db, other_org)
    who = principal(both, org, other_org)
    assert (await run(handlers, who, "where_am_i"))["acted_in"] == "test-org"
    assert (await run(handlers, who, "where_am_i", organization="other-org"))["error"]["code"] == "organization_unknown"
    await mcp_off(db, org)
    assert (await run(handlers, who, "where_am_i"))["error"]["code"] == "mcp_disabled"
    assert (await handlers.list_tools(ctx_for(who), None)).tools == []


async def test_context_lists_the_orgs(db, org, other_org, both, sessions, handlers):
    who = principal(both, org, other_org)
    listed = (await run(handlers, who, "get_context"))["organizations"]
    assert [(o["slug"], o["access"]) for o in listed] == [("other-org", "write"), ("test-org", "admin")]
    assert (await run(handlers, who, "get_context", organization="test-org"))["ok"] is True


async def test_search_and_fetch_look_everywhere(db, org, other_org, both, sessions, handlers):
    who = principal(both, org, other_org)
    found = await run(handlers, who, "search")
    assert [r["id"] for r in found["results"]] == ["course_2", "course_1"]
    assert [o["organization"] for o in found["organizations"]] == ["other-org", "test-org"]
    assert "results" in found["untrusted_fields"]
    opened = await run(handlers, who, "fetch", course_uuid="course_9")
    assert opened["id"] == "course_9" and opened["organization"] == "other-org"
    assert (await run(handlers, principal(both, org, other_org), "fetch", organization="test-org"))["error"]["code"] == "http_404"
    assert (await run(handlers, who, "search", course_uuid=5))["error"]["code"] == "invalid_args"
    with patch.object(h, "MAX_ORGS_AT_ONCE", 1):
        assert (await run(handlers, who, "search"))["error"]["code"] == "organization_required"


async def test_fetch_reports_a_refusal_when_nobody_has_it(db, org, other_org, third_org, both, user_role, sessions, handlers):
    await join(db, both, third_org, user_role.id)
    who = principal(both, org, third_org)
    assert (await run(handlers, who, "fetch"))["error"]["code"] == "http_404"


async def test_rate_limit_applies_before_choosing(db, org, other_org, both, sessions, handlers):
    with patch.object(h, "_rate_limited", return_value=True):
        result = await run(handlers, principal(both, org, other_org), "where_am_i")
    assert result["error"]["code"] == "rate_limited"


async def test_tool_list_asks_for_the_org(db, org, other_org, both, sessions, handlers):
    who = principal(both, org, other_org)
    tools = {t.name: t.input_schema for t in (await handlers.list_tools(ctx_for(who), None)).tools}
    assert "organization" in tools["where_am_i"]["required"]
    for name in srv.ORG_OPTIONAL_TOOLS:
        assert "organization" in tools[name]["properties"]
        assert "organization" not in tools[name].get("required", [])
    found = await run(handlers, who, "search_tools", query="where am i")
    assert "organization" in found["items"][0]["input_schema"]["required"]


async def test_tool_list_batches_memberships_and_roles(db, org, other_org, both, sessions, handlers):
    who = principal(both, org, other_org)
    with patch.object(db, "execute", AsyncMock(wraps=db.execute)) as execute:
        tools = (await handlers.list_tools(ctx_for(who), None)).tools

    assert "where_am_i" in {tool.name for tool in tools}
    sql = [str(call.args[0]) for call in execute.await_args_list]
    assert sum("FROM userorganization" in statement for statement in sql) == 1
    assert not any("FROM role" in statement for statement in sql)


def test_no_tool_has_its_own_organization_argument():
    """The server takes `organization` off every call before the tool sees it."""
    for spec in get_mcp_registry().specs():
        assert srv.ORGANIZATION_ARG not in spec.params_model.model_fields, spec.name


async def test_approvals_are_bound_to_the_org_and_name_it(db, org, other_org, both, admin_role, sessions, handlers):
    row = (await db.execute(select(UserOrganization).where(UserOrganization.org_id == other_org.id))).scalars().one()
    row.role_id = admin_role.id
    db.add(row)
    await db.commit()
    made = SimpleNamespace(id="apr_1")
    with patch.object(h.approvals, "create", return_value=made) as create, \
         patch.object(h, "_describe", new=AsyncMock(return_value={})):
        result = await run(handlers, principal(both, org, other_org), "delete_course", organization="other-org")
    assert result["error"]["code"] == "approval_required" and "(in Other Org)" in result["error"]["summary"]
    assert create.call_args.kwargs["org_id"] == other_org.id
    assert "organization" not in create.call_args.kwargs["arguments"]
    with patch.object(h.approvals, "consume", return_value="approved") as consume:
        await run(handlers, principal(both, org, other_org), "delete_course", organization="other-org", approval_id="apr_1")
    assert consume.call_args.kwargs["org_id"] == other_org.id


async def test_all_orgs_connections_face_each_orgs_sign_in_rules(db, org, other_org, both, sessions, handlers):
    """Consent never asked every org, so each sees where the session was from."""
    seen = []

    async def policy(_user, org_id, _db):
        seen.append((org_id, get_session_provenance().org_id))

    with patch("src.security.org_auth.enforce_org_mfa", new=policy):
        everything = principal(both, org, other_org, all_orgs=True, session_org_id=org.id)
        await run(handlers, everything, "where_am_i", organization="other-org")
        await run(handlers, principal(both, org, other_org), "where_am_i", organization="other-org")
    assert seen == [(other_org.id, org.id), (other_org.id, other_org.id)]


def test_a_principal_never_leaves_its_orgs(org, other_org, admin_user):
    who = principal(admin_user, org)
    with pytest.raises(ValueError):
        who.for_org(other_org.id)


# ─── resources, prompts, completion ──────────────────────────────────────────


def read(uri):
    return types.ReadResourceRequestParams(uri=uri)


async def test_resources_name_their_org(db, org, other_org, both, sessions, handlers):
    ctx = ctx_for(principal(both, org, other_org))
    uris = [str(r.uri) for r in (await handlers.list_resources(ctx, None)).resources]
    for slug in ("test-org", "other-org"):
        assert f"learnhouse://org?organization={slug}" in uris
        assert f"learnhouse://branding?organization={slug}" in uris
        assert f"learnhouse://course/course_1?organization={slug}" in uris
    assert uris.count("learnhouse://blocks") == 1

    overview = (await handlers.read_resource(ctx, read("learnhouse://org"))).contents[0].text
    assert "other-org" in overview and "test-org" in overview
    branding = (await handlers.read_resource(ctx, read("learnhouse://branding?organization=other-org"))).contents[0].text
    assert "Other Org" in branding
    with pytest.raises(MCPError, match="several organizations"):
        await handlers.read_resource(ctx, read("learnhouse://branding"))
    for uri in ("learnhouse://branding?organization=nope", "learnhouse://course/course_1?organization=nope"):
        with pytest.raises(MCPError):
            await handlers.read_resource(ctx, read(uri))
    assert (await handlers.read_resource(ctx, read("learnhouse://course/course_1"))).contents
    assert (await handlers.read_resource(ctx, read("learnhouse://blocks"))).contents


async def test_prompts_and_completion_cover_every_org(db, org, other_org, both, sessions, handlers):
    ctx = ctx_for(principal(both, org, other_org))
    assert (await handlers.list_prompts(ctx, None)).prompts
    params = types.CompleteRequestParams(
        ref=types.ResourceTemplateReference(uri="learnhouse://course/{course_uuid}"),
        argument=types.CompletionArgument(name="course_uuid", value=""),
    )
    assert (await handlers.complete(ctx, params)).completion.values == ["course_1"]


async def test_backoffice_staff_are_ordinary_members_over_mcp(db, org, other_org, both):
    from src.security.org_auth import is_org_admin

    row = await db.get(User, both.id)
    row.is_backoffice_staff = True
    db.add(row)
    await db.commit()
    assert await is_org_admin(both.id, other_org.id, db) is True

    principal = MCPPrincipal(
        user=both, org_id=org.id, scopes=frozenset(oauth.SUPPORTED_SCOPES), kind="oauth",
        org_ids=(org.id, other_org.id),
    )
    request = SimpleNamespace(scope={"state": {"mcp_principal": principal}})

    async def admin_in_each():
        found = h._principal(SimpleNamespace(request=request))
        return [(await srv.act_in(found, o.id, db)).can_admin for o in (org, other_org)]

    # Own context: the block lasts for the request that set it.
    assert await asyncio.create_task(admin_in_each(), context=copy_context()) == [True, False]


async def test_admin_access_does_not_survive_losing_the_admin_org(db, org, other_org, both, user_role, mcp_config, frontend):
    """Picked with admin access for an org they run; left with one they don't."""
    _, tokens = await connect(db, both, org_ids=[org.id, other_org.id], scope=ADMIN_SCOPE)
    uuid = (await db.execute(select(MCPOAuthGrant.grant_uuid))).scalars().one()
    assert await oauth.revoke_grant_by_uuid(uuid, org.id, db, user_id=both.id) is True
    found = await oauth.verify_access_token(tokens["access_token"], RESOURCE, db)
    assert found.org_ids == (other_org.id,)
    assert oauth.SCOPE_ADMIN not in found.scopes and oauth.SCOPE_WRITE in found.scopes
    # Whatever the token says, acting in an org checks the role there.
    left = MCPPrincipal(
        user=both, org_id=other_org.id, scopes=frozenset(oauth.SUPPORTED_SCOPES), kind="oauth", org_ids=(other_org.id,)
    )
    assert (await srv.act_in(left, other_org.id, db)).can_admin is False


async def test_an_api_token_acts_in_its_own_org_with_its_own_rights(db, org, other_org):
    """It is nobody's membership, so there is no role to check it against."""
    token = MCPPrincipal(
        user=APITokenUser(org_id=org.id), org_id=org.id, scopes=frozenset(oauth.SUPPORTED_SCOPES), kind="api_token"
    )
    assert await srv.act_in(token, org.id, db) == token
    with pytest.raises(ValueError):
        await srv.act_in(token, other_org.id, db)


async def test_a_held_session_does_not_see_or_touch_other_orgs(db, org, other_org, both, mcp_config, frontend):
    client, wide = await connect(db, both, org_ids=[org.id, other_org.id])
    set_session_provenance(SessionProvenance(amr="lti", org_id=other_org.id))
    own = (await oauth.list_grants(other_org.id, db, user_id=both.id))[0]
    assert "organizations" not in own and "all_orgs" not in own
    # Reconnecting the app from there takes over that org only.
    _, held = await connect(db, both, client=client, org_id=other_org.id)
    assert await reach(db, held) == (other_org.id,)
    assert await reach(db, wide) == (org.id,)


@pytest.mark.parametrize("all_orgs", [True, False])
async def test_a_membership_left_by_a_deleted_org_is_ignored(db, org, other_org, both, mcp_config, frontend, all_orgs):
    """Older databases allow memberships without an organization, and have some."""
    for statement in (
        "CREATE TABLE old_memberships AS SELECT * FROM userorganization",
        "DROP TABLE userorganization",
        "ALTER TABLE old_memberships RENAME TO userorganization",
    ):
        await db.execute(text(statement))
    await db.execute(
        text(
            "INSERT INTO userorganization (id, user_id, org_id, role_id, creation_date, update_date) "
            "VALUES (9999, :user_id, NULL, 1, '', '')"
        ),
        {"user_id": both.id},
    )
    await db.commit()
    picks = {"all_orgs": True} if all_orgs else {"org_ids": [org.id, other_org.id]}
    _, tokens = await connect(db, both, **picks)
    assert set(await reach(db, tokens)) == {org.id, other_org.id}
    listed = (await oauth.list_grants(org.id, db, user_id=both.id))[0]
    assert {o["id"] for o in listed["organizations"]} == {org.id, other_org.id}
    # A connection whose only organization was deleted reaches nothing.
    grant = (await db.execute(select(MCPOAuthGrant))).scalars().one()
    grant.all_orgs, grant.org_id = False, None
    for row in (await db.execute(select(MCPOAuthGrantOrg))).scalars().all():
        await db.delete(row)
    await db.commit()
    assert await oauth.grant_org_ids(grant, db) == []



def _per_org_lookups(statements):
    """The selects that name a single organization: org, config or membership."""
    single = ("organization.id = ", "organizationconfig.org_id = ", "userorganization.org_id = ")
    return [s for s in statements if any(clause in s for clause in single)]


async def _with_configs(db, *orgs):
    for o in orgs:
        db.add(OrganizationConfig(org_id=o.id, config={"config_version": "2.0"}, creation_date="", update_date=""))
    await db.commit()


async def test_looking_everywhere_loads_each_org_once(db, org, other_org, third_org, both, user_role, sessions, handlers):
    await join(db, both, third_org, user_role.id)
    await _with_configs(db, org, other_org, third_org)
    who = principal(both, org, other_org, third_org)
    with patch.object(db, "execute", AsyncMock(wraps=db.execute)) as execute:
        found = await run(handlers, who, "search")
        opened = await run(handlers, who, "fetch", course_uuid="course_9")
    assert [o["organization"] for o in found["organizations"]] == ["other-org", "test-org", "third-org"]
    assert opened["organization"] == "other-org"
    sql = [" ".join(str(call.args[0]).split()) for call in execute.await_args_list]
    assert _per_org_lookups(sql) == []
    # Admin access still holds only where the member is an admin.
    where = await h.Handlers._in_each_org(handlers, who)
    assert [(here.org_id, here.can_admin, rows.org.slug) for here, _, rows in where] == [
        (other_org.id, False, "other-org"), (org.id, True, "test-org"), (third_org.id, False, "third-org"),
    ]


async def test_resources_and_prompts_load_each_org_once(db, org, other_org, third_org, both, user_role, sessions, handlers):
    await join(db, both, third_org, user_role.id)
    await _with_configs(db, org, other_org, third_org)
    who = principal(both, org, other_org, third_org)
    with patch.object(db, "execute", AsyncMock(wraps=db.execute)) as execute:
        resources = (await handlers.list_resources(ctx_for(who), None)).resources
        prompts = (await handlers.list_prompts(ctx_for(who), None)).prompts
    assert resources and prompts
    sql = [" ".join(str(call.args[0]).split()) for call in execute.await_args_list]
    assert _per_org_lookups(sql) == []


async def test_listing_resources_checks_each_org_once_and_skips_what_it_never_shows(
    db, org, other_org, third_org, both, user_role, sessions
):
    """Links and thumbnails are looked up per course and per organization, and
    a listing shows neither."""
    await join(db, both, third_org, user_role.id)
    await _with_configs(db, org, other_org, third_org)
    now = str(datetime.now())
    for o in (org, other_org, third_org):
        shared = dict(org_id=o.id, public=True, published=True, creation_date=now, update_date=now)
        db.add(Course(name=f"Course {o.id}", course_uuid=f"course_{o.id}", description="", about="", learnings="",
                      tags="", thumbnail_image="cover.png", open_to_contributors=False, **shared))
        db.add(Path(name=f"Path {o.id}", path_uuid=f"path_{o.id}", **shared))
    await db.commit()
    who = principal(both, org, other_org, third_org)
    ids = sorted((org.id, other_org.id, third_org.id))
    with patch.object(h, "_apply_org_policy", AsyncMock(return_value=None)) as policy, \
         patch.object(h, "_rate_limited", return_value=False) as limited, \
         patch("src.services.ai.tools.courses.thumbnail_statuses", AsyncMock()) as thumbnails, \
         patch("src.services.email.utils.get_org_signup_base_url", AsyncMock()) as address:
        listed = (await h.Handlers(get_mcp_registry()).list_resources(ctx_for(who), None)).resources
    titles = {r.title for r in listed if r.name.startswith(("course_", "path_"))}
    assert titles == {f"{kind} {i} ({name})" for kind in ("Course", "Path")
                      for i, name in ((org.id, "Test Org"), (other_org.id, "Other Org"), (third_org.id, "Third Org"))}
    assert sorted(c.args[1] for c in policy.await_args_list) == ids
    assert limited.call_count == len(ids)
    thumbnails.assert_not_awaited()
    address.assert_not_awaited()


async def test_a_refused_listing_does_not_hide_the_next(db, org, both, sessions):
    async def refused(_ctx, _params):
        raise HTTPException(status_code=403, detail="no")

    async def paths(ctx, _params):
        return {"items": [{"uuid": "path_1", "name": f"Path of {ctx.org.slug}"}]}

    registry = ToolRegistry()
    registry.register_all([
        _spec("list_courses", execute=refused, toolset="courses"), _spec("list_paths", execute=paths, toolset="courses"),
    ])
    listed = (await h.Handlers(registry).list_resources(ctx_for(principal(both, org)), None)).resources
    assert [r.title for r in listed if r.name.startswith(("course_", "path_"))] == ["Path of test-org"]


async def test_an_org_deleted_during_a_listing_ends_it_quietly(db, org, both, sessions):
    open_org, deleted = h.srv.open_org, []

    async def deleted_meanwhile(_ctx, _params):
        deleted.append(True)
        raise HTTPException(status_code=404, detail="no")

    async def reopen(db_session, org_id, rows=None):
        return (None, {}) if deleted else await open_org(db_session, org_id, rows)

    paths = AsyncMock(return_value={"items": [{"uuid": "path_1", "name": "Path"}]})
    registry = ToolRegistry()
    registry.register_all([
        _spec("list_courses", execute=deleted_meanwhile, toolset="courses"),
        _spec("list_paths", execute=paths, toolset="courses"),
    ])
    with patch.object(h.srv, "open_org", reopen):
        listed = (await h.Handlers(registry).list_resources(ctx_for(principal(both, org)), None)).resources
    assert deleted and listed
    assert not [r for r in listed if r.name.startswith(("course_", "path_"))]
    paths.assert_not_awaited()


async def test_preloaded_rows_follow_the_org_config(db, org, other_org, both, sessions):
    await _with_configs(db, org)
    who = principal(both, org, other_org)
    rows = await srv.preload_org_rows(who, [org.id, other_org.id], db)
    db.expunge_all()
    loaded, config = await srv.open_org(db, org.id, rows[org.id])
    assert loaded.slug == "test-org" and config == {"config_version": "2.0"}
    assert (await srv.open_org(db, other_org.id, rows[other_org.id]))[1] == {}
    token = MCPPrincipal(
        user=APITokenUser(org_id=org.id, created_by_user_id=both.id), org_id=org.id, scopes=frozenset({"mcp:read"}),
        kind="api_token", client_name="token", grant_uuid="", org_ids=(org.id, other_org.id),
    )
    assert {o: r.memberships for o, r in (await srv.preload_org_rows(token, [org.id, other_org.id], db)).items()} == {
        org.id: [], other_org.id: [],
    }
