"""The API platform works on a community install, with no EE package.

Boards (like Plays) are an Enterprise feature: without EE their toolset is
simply not registered. Everything else on the platform keeps working: the
shared tool registry, the tools API for org API tokens (listing, a course
tool, a user group tool, the approval gate), the org API token OpenAPI spec,
and the org MCP server's tools/list, search_tools and invoke_read_tool / invoke_tool. This suite
pins EE off (src/tests/conftest.py), and these run against the real registry.
"""



from src.services.api_tokens.openapi_spec import build_api_token_openapi_spec

FULL = {"action_create": True, "action_read": True, "action_update": True, "action_delete": True}


def _boardless(names) -> bool:
    # "onboarding" (the org setup routes) is not a board.
    return not any("board" in str(n).lower().replace("onboarding", "") for n in names)


async def test_org_api_token_spec_from_the_app_has_no_board_routes():
    from app import app

    spec = app.openapi()
    assert _boardless(p for p in spec["paths"] if "/config/" not in p)
    tags = {t for ops in spec["paths"].values() for op in ops.values() if isinstance(op, dict) for t in op.get("tags", [])}
    assert _boardless(tags)
    assert _boardless(build_api_token_openapi_spec(spec)["paths"])


