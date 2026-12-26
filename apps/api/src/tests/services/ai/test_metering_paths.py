"""Failure paths of the metered AI endpoints and jobs: a charge opened before
the stream / background reply starts is refunded when setup fails, and a
failing settlement never breaks the stream or reply."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest


pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _gates():
    with patch("src.services.security.rate_limiting.enforce_ai_rate_limit"):
        yield


async def test_role_change_skips_orgs_without_config():
    from src.security.features_utils import usage

    role = SimpleNamespace(rights={"dashboard": {"action_access": True}}, role_type=None)
    with patch.object(usage, "_role_grants_dashboard_access", return_value=True), \
         patch.object(usage, "_get_org_config", new=AsyncMock(return_value=None)), \
         patch.object(usage, "check_admin_seat_limit", new=AsyncMock()) as check:
        await usage.enforce_admin_seat_limit_for_role_change(1, 2, role, AsyncMock())
    check.assert_not_awaited()
