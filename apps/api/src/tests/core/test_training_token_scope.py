"""The ``training`` token bucket: who may grant it, and which routes the
token API documentation lists."""

import pytest
from fastapi import HTTPException

from src.services.api_tokens.api_tokens import _TOKEN_BUCKET_CAPS, cap_token_rights, validate_rights_structure
from src.services.api_tokens.openapi_spec import build_api_token_openapi_spec

ALL = {f"action_{a}": True for a in ("create", "read", "update", "delete")}
NONE = {f"action_{a}": False for a in ("create", "read", "update", "delete")}


def test_training_bucket_is_capped_by_org_rights():
    assert _TOKEN_BUCKET_CAPS["training"] == "organizations"

    class Role:
        id = 99
        rights = {"organizations": {"action_read": True}}

    assert cap_token_rights({"training": ALL}, Role())["training"] == {**NONE, "action_read": True}


async def test_training_rights_need_the_same_org_rights():
    base = {k: dict(NONE) for k in ("courses", "activities", "coursechapters", "folders", "media",
                                    "certifications", "usergroups", "payments", "search")}
    await validate_rights_structure({**base, "training": ALL}, {"organizations": ALL})
    with pytest.raises(HTTPException) as e:
        await validate_rights_structure({**base, "training": ALL}, {"organizations": {**NONE, "action_read": True}})
    assert e.value.status_code == 403


def test_only_token_routes_are_documented():
    spec = build_api_token_openapi_spec({"paths": {
        "/api/v1/training/{org_id}/assign": {"post": {"tags": ["training"], "x-learnhouse-scope": "training.create"}},
        "/api/v1/training/{org_id}/me": {"get": {"tags": ["training-dashboard"]}},
        "/api/v1/people/{org_id}/members": {"get": {"tags": ["people"], "x-learnhouse-scope": "users.read"}},
        "/api/v1/people/{org_id}/import": {"post": {"tags": ["people-dashboard"]}},
    }, "tags": []})
    assert set(spec["paths"]) == {"/api/v1/training/{org_id}/assign", "/api/v1/people/{org_id}/members"}
    assert spec["paths"]["/api/v1/training/{org_id}/assign"]["post"]["x-learnhouse-scope"] == "training.create"
    assert {t["name"] for t in spec["tags"]} == {"training", "people"}
