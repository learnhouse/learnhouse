"""Landing tools: undoable theme and page edits, and the organization's
theme words in a page theme."""

from datetime import datetime

import pytest
from sqlmodel import select

from src.db.landing_pages import LandingPageVersion
from src.db.organization_config import OrganizationConfig
from src.services.ai.tools import ToolRegistry, run_tool
from src.services.ai.tools.base import ToolContext, make_synthetic_request
from src.services.landing import service, tools
from src.services.landing.schema import empty_doc

NOW = str(datetime.now())


@pytest.fixture
async def config(db, org):
    cfg = OrganizationConfig(org_id=org.id, config={"config_version": "2.0", "plan": "pro", "customization": {}}, creation_date=NOW, update_date=NOW)
    db.add(cfg)
    await db.commit()
    await db.refresh(cfg)
    return cfg


@pytest.fixture
def registry():
    r = ToolRegistry()
    r.register_all(tools.SPECS)
    return r


def _ctx(db, org, user, *, approved=False):
    return ToolContext(request=make_synthetic_request(), db_session=db, user=user, org=org, org_slug=org.slug, mode="execute",
                       scope_key="test", surface="agent", approved=approved)


def ok(out):
    assert out.status == "executed", (out.denied_code, out.reason)
    return out.result


def _page_doc(**theme_colors):
    doc = empty_doc()
    doc["theme"]["colors"].update(theme_colors)
    doc["root"] = [
        {"id": "hero", "type": "section", "props": {}, "children": [
            {"id": "h1", "type": "heading", "props": {"text": "Learn to sail", "level": 2}},
            {"id": "pic", "type": "image", "props": {"src": "https://example.org/a.jpg", "alt": ""}},
        ]},
        {"id": "more", "type": "section", "props": {}, "children": [
            {"id": "go", "type": "button", "props": {"label": "Start", "href": "#"}},
            {"id": "gone", "type": "text", "props": {"text": "x"}, "hidden": {"desktop": True, "tablet": True, "mobile": True}},
        ]},
    ]
    return doc


# ─── tools ───────────────────────────────────────────────────────────────────


async def test_theme_change_can_be_undone(db, org, config, admin_user, registry):
    approved = _ctx(db, org, admin_user, approved=True)
    first = ok(await run_tool(registry, "update_org_theme", {"color": "#0e7490", "font": "Inter", "theme": {"radius": "round"}}, approved))
    second = ok(await run_tool(registry, "update_org_theme", {"color": "#fde047", "theme": {"heading_font": "Fraunces"}}, approved))
    assert second["before"]["color"] == "#0e7490" and second["after"]["heading_font"] == "Fraunces"
    undo = second["undo"]
    assert undo["tool"] == "update_org_theme"
    back = ok(await run_tool(registry, undo["tool"], undo["args"], approved))
    assert back["color"] == "#0e7490" and back["theme"]["heading_font"] == first["theme"]["heading_font"]
    assert back["theme"]["radius"] == "round"


async def test_each_page_edit_can_be_undone_alone(db, org, config, admin_user, registry):
    ctx = _ctx(db, org, admin_user)
    home = await service.ensure_home(db, org, admin_user)
    await service.write_draft(db, home, _page_doc(), admin_user.id)
    first = ok(await run_tool(registry, "set_landing_copy", {"changes": [{"node_id": "h1", "value": "Sail with us"}]}, ctx))
    second = ok(await run_tool(registry, "set_landing_copy", {"changes": [{"node_id": "go", "field": "label", "value": "Book a lesson"}]}, ctx))
    assert first["undo"]["tool"] == "restore_landing_version" and first["page"]["slug"] == ""
    # Taking back the second edit keeps the first one.
    ok(await run_tool(registry, "restore_landing_version", second["undo"]["args"], ctx))
    home = await service.ensure_home(db, org, admin_user)
    texts = {n["id"]: n["props"] for s in home.draft["root"] for n in s["children"]}
    assert texts["h1"]["text"] == "Sail with us" and texts["go"]["label"] == "Start"
    # Undo steps stay out of the history the member sees.
    listed = ok(await run_tool(registry, "list_landing_versions", {}, ctx))
    assert all(v["kind"] != service.STEP_KIND for v in listed["items"])
    steps = (await db.execute(select(LandingPageVersion).where(LandingPageVersion.kind == service.STEP_KIND))).scalars().all()
    assert len(steps) == 3


async def test_steps_are_capped_without_touching_the_history(db, org, config, admin_user, monkeypatch):
    monkeypatch.setattr(service, "MAX_STEPS", 2)
    home = await service.ensure_home(db, org, admin_user)
    await service._add_version(db, home, "publish", home.draft, admin_user.id, label="Live")
    for i in range(4):
        await service.add_step(db, home, admin_user, f"edit {i}")
    await db.commit()
    rows = (await db.execute(select(LandingPageVersion).where(LandingPageVersion.page_id == home.id))).scalars().all()
    assert sorted(v.label for v in rows if v.kind == service.STEP_KIND) == ["edit 2", "edit 3"]
    assert any(v.kind == "publish" for v in rows)


async def test_restyle_takes_the_organization_theme_words(db, org, config, admin_user, registry):
    ctx = _ctx(db, org, admin_user)
    ok(await run_tool(registry, "restyle_landing_page", {"theme": {"radius": "soft", "headingWeight": 400, "colors": {"primary": "#0e7490"}}}, ctx))
    home = await service.ensure_home(db, org, admin_user)
    assert home.draft["theme"]["radius"] == "md" and home.draft["theme"]["headingWeight"] == "500"
    assert (await run_tool(registry, "restyle_landing_page", {"theme": {"radius": "wobbly"}}, ctx)).status != "executed"


async def test_helpers_for_other_tool_modules(db, org, config, admin_user, registry):
    ctx = _ctx(db, org, admin_user, approved=True)
    before = await tools.theme_preview(db, org.id, {"color": "#0e7490"})
    assert before["after"]["color"] == "#0e7490" and before["before"]["color"] != "#0e7490"
    with pytest.raises(Exception, match="No preset"):
        await tools.theme_preview(db, org.id, {"preset": "nope"})
    assert (await tools.org_config(db, org.id)).id == config.id
    page = await tools.load_page(ctx, "home")
    assert page.id in {p.id for p in await tools.org_pages(db, org.id)}
    out = await tools.write_draft(ctx, page, _page_doc(), "Rewrote the page")
    assert out
    spec = tools.landing_spec("other_tool", "Does it.", tools.UpdateThemeParams, tools.SPECS[0].tier, tools._update_theme, "Other")
    assert spec.name == "other_tool"
