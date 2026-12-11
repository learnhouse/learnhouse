"""Tests for the root API router composition."""

import importlib
import sys
from types import ModuleType
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import APIRouter


def _module(name: str, **attrs):
    module = ModuleType(name)
    module.__dict__.update(attrs)
    return module


def _named_router(name: str) -> APIRouter:
    router = APIRouter()
    setattr(router, "_router_name", name)
    return router


def _dependency(name: str):
    async def dependency(*_args, **_kwargs):
        return True

    dependency.__name__ = name
    return dependency


def _plan_factory(factory_name: str):
    def factory(*args, **kwargs):
        required_plan = args[0] if args else kwargs.get("required_plan", "plan")
        feature_name = args[1] if len(args) > 1 else kwargs.get("feature_name", "feature")
        dep_name = (
            f"{factory_name}_{str(required_plan).lower()}_"
            f"{str(feature_name).lower().replace(' ', '_')}"
        )
        return _dependency(dep_name)

    return factory


def _preload_unstubbed_routers() -> None:
    """Import, for real, the router modules src/router.py uses that the stubs
    below don't replace. Without this the test only passed when an earlier
    test in the same worker had already imported them."""
    import ast
    import importlib
    from pathlib import Path

    tree = ast.parse((Path(__file__).resolve().parents[1] / "router.py").read_text())
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("src.routers"):
            for alias in node.names:
                names.add(f"{node.module}.{alias.name}")
    for name in sorted(names):
        try:
            importlib.import_module(name)
        except ImportError:
            pass  # a symbol, not a module (e.g. `from src.routers.x import router`)
    # Route registration builds the AI tool registry; build it before the
    # stubs replace the modules its tools import.
    from src.services.ai.tools import get_registry

    get_registry()


def _install_stub_modules(monkeypatch: pytest.MonkeyPatch) -> None:
    _preload_unstubbed_routers()
    def install(name: str, **attrs):
        monkeypatch.setitem(sys.modules, name, _module(name, **attrs))

    def install_router_module(name: str, router_name: str, **attrs):
        install(name, router=_named_router(router_name), **attrs)

    def install_package(name: str, **attrs):
        module = _module(name, **attrs)
        module.__path__ = []  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, name, module)
        return module

    install_package("src.routers")
    install_package("src.routers.ai")
    install_package("src.routers.orgs")
    install_package("src.routers.courses")
    install_package("src.routers.folders")
    install_package("src.routers.media")
    install_package("src.routers.paths")
    install_package("src.routers.messaging")
    install_package("src.routers.courses.activities")
    install_package("src.routers.communities")
    install_package("src.routers.podcasts")
    install_package("src.routers.integrations")
    install_package("src.services")
    install_package("src.services.dev")
    install_package("src.security")
    install_package("src.security.features_utils")
    install_package("src.core")

    for name in [
        "admin",
        "analytics",
        "code_execution",
        "code_submissions",
        "health",
        "instance",
        "monitoring",
        "plans",
        "usergroups",
        "usergroups_manage",
        "dev",
        "trail",
        "users",
        "auth",
        "orgs",
        "roles",
        "search",
        "stream",
        "api_tokens",
        "webhooks",
    ]:
        install_router_module(f"src.routers.{name}", f"src.routers.{name}")

    install_router_module("src.routers.utils", "src.routers.utils")

    install_router_module(
        "src.routers.integrations.zapier", "src.routers.integrations.zapier"
    )
    sys.modules["src.routers.integrations"].zapier = sys.modules[
        "src.routers.integrations.zapier"
    ]

    install_router_module("src.routers.ai.ai", "src.routers.ai.ai")
    install_router_module("src.routers.ai.magicblocks", "src.routers.ai.magicblocks")
    install_router_module(
        "src.routers.ai.courseplanning", "src.routers.ai.courseplanning"
    )
    install_router_module("src.routers.ai.rag", "src.routers.ai.rag")
    install_router_module("src.routers.ai.images", "src.routers.ai.images")
    install_router_module("src.routers.ai.quiz", "src.routers.ai.quiz")
    install_router_module(
        "src.routers.ai.assignment_gen", "src.routers.ai.assignment_gen"
    )
    install_router_module("src.routers.ai.scenario", "src.routers.ai.scenario")
    sys.modules["src.routers.ai"].ai = sys.modules["src.routers.ai.ai"]
    sys.modules["src.routers.ai"].magicblocks = sys.modules[
        "src.routers.ai.magicblocks"
    ]
    sys.modules["src.routers.ai"].courseplanning = sys.modules[
        "src.routers.ai.courseplanning"
    ]
    sys.modules["src.routers.ai"].rag = sys.modules["src.routers.ai.rag"]
    sys.modules["src.routers.ai"].images = sys.modules["src.routers.ai.images"]
    sys.modules["src.routers.ai"].quiz = sys.modules["src.routers.ai.quiz"]
    sys.modules["src.routers.ai"].assignment_gen = sys.modules[
        "src.routers.ai.assignment_gen"
    ]
    sys.modules["src.routers.ai"].scenario = sys.modules["src.routers.ai.scenario"]

    install_router_module("src.routers.orgs.ai_credits", "src.routers.orgs.ai_credits")
    install_router_module(
        "src.routers.orgs.custom_domains",
        "src.routers.orgs.custom_domains",
        public_router=_named_router("src.routers.orgs.custom_domains.public_router"),
        internal_router=_named_router("src.routers.orgs.custom_domains.internal_router"),
    )
    install_router_module(
        "src.routers.orgs.packs",
        "src.routers.orgs.packs",
        internal_router=_named_router("src.routers.orgs.packs.internal_router"),
    )
    install_router_module(
        "src.routers.orgs.org_plan",
        "src.routers.orgs.org_plan",
        internal_router=_named_router("src.routers.orgs.org_plan.internal_router"),
    )
    sys.modules["src.routers.orgs"].ai_credits = sys.modules[
        "src.routers.orgs.ai_credits"
    ]
    sys.modules["src.routers.orgs"].custom_domains = sys.modules[
        "src.routers.orgs.custom_domains"
    ]
    sys.modules["src.routers.orgs"].packs = sys.modules["src.routers.orgs.packs"]
    sys.modules["src.routers.orgs"].org_plan = sys.modules["src.routers.orgs.org_plan"]
    install_router_module(
        "src.routers.orgs.aws_marketplace", "src.routers.orgs.aws_marketplace"
    )
    sys.modules["src.routers.orgs"].aws_marketplace = sys.modules["src.routers.orgs.aws_marketplace"]

    install_router_module("src.routers.courses.chapters", "src.routers.courses.chapters")
    install_router_module(
        "src.routers.folders.folders", "src.routers.folders.folders"
    )
    install_router_module(
        "src.routers.media.media", "src.routers.media.media"
    )
    install_router_module(
        "src.routers.paths.paths",
        "src.routers.paths.paths",
        certificates_router=_named_router("src.routers.paths.paths.certificates"),
    )
    install_router_module(
        "src.routers.messaging.messaging", "src.routers.messaging.messaging"
    )
    install_router_module("src.routers.courses.courses", "src.routers.courses.courses")
    install_router_module(
        "src.routers.courses.assignments", "src.routers.courses.assignments"
    )
    install_router_module(
        "src.routers.courses.certifications", "src.routers.courses.certifications"
    )
    install_router_module("src.routers.courses.migration", "src.routers.courses.migration")
    install_router_module(
        "src.routers.courses.activities.activities",
        "src.routers.courses.activities.activities",
    )
    install_router_module(
        "src.routers.courses.activities.blocks",
        "src.routers.courses.activities.blocks",
    )
    sys.modules["src.routers.courses"].chapters = sys.modules[
        "src.routers.courses.chapters"
    ]
    sys.modules["src.routers.folders"].folders = sys.modules[
        "src.routers.folders.folders"
    ]
    sys.modules["src.routers.media"].media = sys.modules[
        "src.routers.media.media"
    ]
    sys.modules["src.routers.paths"].paths = sys.modules[
        "src.routers.paths.paths"
    ]
    sys.modules["src.routers.messaging"].messaging = sys.modules[
        "src.routers.messaging.messaging"
    ]
    sys.modules["src.routers.courses"].courses = sys.modules["src.routers.courses.courses"]
    sys.modules["src.routers.courses"].assignments = sys.modules[
        "src.routers.courses.assignments"
    ]
    sys.modules["src.routers.courses"].certifications = sys.modules[
        "src.routers.courses.certifications"
    ]
    sys.modules["src.routers.courses"].migration = sys.modules[
        "src.routers.courses.migration"
    ]
    sys.modules["src.routers.courses.activities"].activities = sys.modules[
        "src.routers.courses.activities.activities"
    ]
    sys.modules["src.routers.courses.activities"].blocks = sys.modules[
        "src.routers.courses.activities.blocks"
    ]

    install_router_module(
        "src.routers.communities.communities", "src.routers.communities.communities"
    )
    install_router_module(
        "src.routers.communities.discussions", "src.routers.communities.discussions"
    )
    sys.modules["src.routers.communities"].communities = sys.modules[
        "src.routers.communities.communities"
    ]
    sys.modules["src.routers.communities"].discussions = sys.modules[
        "src.routers.communities.discussions"
    ]

    install_router_module("src.routers.podcasts.podcasts", "src.routers.podcasts.podcasts")
    install_router_module("src.routers.podcasts.episodes", "src.routers.podcasts.episodes")
    sys.modules["src.routers.podcasts"].podcasts = sys.modules[
        "src.routers.podcasts.podcasts"
    ]
    sys.modules["src.routers.podcasts"].episodes = sys.modules[
        "src.routers.podcasts.episodes"
    ]

    install(
        "src.core.ee_hooks",
        register_ee_routers=lambda _router: None,
        # The AI tool registry asks for EE hooks while routes register.
        get_ee_hooks=lambda: None,
    )
    install(
        "src.services.dev.dev",
        isDevModeEnabledOrRaise=_dependency("isDevModeEnabledOrRaise"),
    )
    install("src.security.auth", get_current_user=object())

    async def require_non_api_token_user(user):
        return user

    async def get_authenticated_non_api_token_user(request=None, db_session=None):
        return object()

    async def require_authenticated_user_or_api_token(request=None, db_session=None):
        return object()

    install(
        "src.security.api_token_utils",
        require_non_api_token_user=require_non_api_token_user,
        get_authenticated_non_api_token_user=get_authenticated_non_api_token_user,
        require_authenticated_user_or_api_token=require_authenticated_user_or_api_token,
    )

    plan_module = _module(
        "src.security.features_utils.plan_check",
        require_plan=_plan_factory("require_plan"),
        require_plan_for_certifications=_plan_factory("require_plan_for_certifications"),
        require_plan_for_community=_plan_factory("require_plan_for_community"),
        require_plan_for_usergroups=_plan_factory("require_plan_for_usergroups"),
        require_plan_for_paths=_plan_factory("require_plan_for_paths"),
    )
    monkeypatch.setitem(sys.modules, "src.security.features_utils.plan_check", plan_module)


@pytest.fixture
def root_router(monkeypatch):
    _install_stub_modules(monkeypatch)
    monkeypatch.delitem(sys.modules, "src.router", raising=False)

    include_calls = []
    original_include_router = APIRouter.include_router

    def include_spy(self, router, *args, **kwargs):
        include_calls.append(
            {
                "router_name": getattr(router, "_router_name", router.__class__.__name__),
                "prefix": kwargs.get("prefix"),
                "tags": kwargs.get("tags"),
                "dependencies": kwargs.get("dependencies", []),
            }
        )
        return original_include_router(self, router, *args, **kwargs)

    with patch.object(APIRouter, "include_router", new=include_spy):
        module = importlib.import_module("src.router")

    module._include_calls = include_calls
    return module


def _dependency_names(call_record):
    return [
        getattr(dep.dependency, "__name__", repr(dep.dependency))
        for dep in call_record["dependencies"]
    ]


class TestRootRouter:
    def test_root_router_wires_key_routes_and_dependencies(self, root_router):
        assert root_router.v1_router.prefix == "/api/v1"

        calls = root_router._include_calls
        assert len(calls) >= 30

        users = next(call for call in calls if call["router_name"] == "src.routers.users")
        assert users["prefix"] == "/users"
        assert users["tags"] == ["users"]
        assert _dependency_names(users) == ["get_non_api_token_user"]

        usergroups = next(
            call for call in calls if call["router_name"] == "src.routers.usergroups"
        )
        assert usergroups["prefix"] == "/usergroups"
        assert usergroups["tags"] == ["usergroups"]
        # usergroups admits API tokens (headless enrollment/usergroup mgmt) via
        # require_authenticated_user_or_api_token; anonymous is still rejected
        # (401) and the plan gate still applies. Per-handler rbac_check enforces
        # the token's usergroups rights + org boundary.
        assert _dependency_names(usergroups) == [
            "require_authenticated_user_or_api_token",
            "require_plan_for_usergroups_standard_user_groups",
        ]

        api_tokens = next(
            call for call in calls if call["router_name"] == "src.routers.api_tokens"
        )
        assert api_tokens["prefix"] == "/orgs"
        assert api_tokens["tags"] == ["api-tokens"]
        # F-2: api_tokens uses the stricter auth dep that also rejects anon.
        assert _dependency_names(api_tokens) == [
            "get_authenticated_non_api_token_user",
            "require_plan_pro_api_access",
        ]

        custom_domains_public = next(
            call
            for call in calls
            if call["router_name"] == "src.routers.orgs.custom_domains.public_router"
            and call["prefix"] == "/orgs"
            and call["tags"] == ["custom-domains"]
            and not call["dependencies"]
        )
        assert custom_domains_public["prefix"] == "/orgs"

        custom_domains_internal = next(
            call
            for call in calls
            if call["router_name"] == "src.routers.orgs.custom_domains.internal_router"
        )
        assert custom_domains_internal["prefix"] == "/internal"
        assert custom_domains_internal["tags"] == ["custom-domains-internal"]

        packs_internal = next(
            call for call in calls if call["router_name"] == "src.routers.orgs.packs.internal_router"
        )
        assert packs_internal["prefix"] == "/internal/packs"
        assert packs_internal["tags"] == ["packs-internal"]

        # Boards are mounted by EE (ee/hooks.py), never by core.
        assert not any("boards" in str(call["router_name"]) for call in calls)

        dev = next(call for call in calls if call["router_name"] == "src.routers.dev")
        assert dev["prefix"] == "/dev"
        assert _dependency_names(dev) == [
            "isDevModeEnabledOrRaise",
            "get_non_api_token_user",
        ]

        messaging = next(
            call for call in calls if call["router_name"] == "src.routers.messaging.messaging"
        )
        assert messaging["prefix"] == "/messaging"
        assert messaging["tags"] == ["messaging"]

        health = next(call for call in calls if call["router_name"] == "src.routers.health")
        assert health["prefix"] == "/health"
        assert health["tags"] == ["health"]
        assert _dependency_names(health) == ["get_non_api_token_user"]

    async def test_get_non_api_token_user_delegates(self, root_router):
        with patch.object(
            root_router,
            "require_non_api_token_user",
            new=AsyncMock(return_value="delegated-user"),
        ) as mock_require:
            result = await root_router.get_non_api_token_user("user")

        mock_require.assert_awaited_once_with("user")
        assert result == "delegated-user"
