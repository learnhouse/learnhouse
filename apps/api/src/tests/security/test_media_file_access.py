"""
Security tests for media-file access (folder-aware) + random share links.

Targets the access *decisions* (the security-critical part) via the service
authorizers, not the byte streaming.
"""

from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from src.db.media.media import Media, MediaTypeEnum


async def _mk_media(db, org, public=True, name="m"):
    m = Media(
        name=name, media_type=MediaTypeEnum.UPLOAD, public=public, org_id=org.id,
        media_uuid=f"media_{name}", file_id="x.pdf",
        storage_key=f"orgs/{org.org_uuid}/media/rand/x.pdf", file_format="pdf",
        creation_date=str(datetime.now()), update_date=str(datetime.now()),
    )
    db.add(m)
    await db.commit()
    await db.refresh(m)
    return m


class TestCheckContentAccessMediaBranch:
    """The legacy /content/...media... gate in both serving routers."""

    @pytest.mark.parametrize("module", [
        "src.routers.content_files",
        "src.routers.local_content",
    ])
    @pytest.mark.asyncio
    async def test_legacy_media_path_checks_access(self, db, org, admin_user, mock_request, module):
        import importlib
        mod = importlib.import_module(module)
        m = await _mk_media(db, org, public=True, name="gated")
        path = f"orgs/{org.org_uuid}/media/{m.media_uuid}/file.pdf"
        with patch("src.security.rbac.check_resource_access", new_callable=AsyncMock) as chk:
            await mod._check_content_access(path, admin_user, db, request=mock_request)
            assert chk.await_count == 1  # media access was enforced

    @pytest.mark.parametrize("module", [
        "src.routers.content_files",
        "src.routers.local_content",
    ])
    @pytest.mark.asyncio
    async def test_randomized_media_key_denied(self, db, org, admin_user, mock_request, module):
        import importlib
        mod = importlib.import_module(module)
        # A randomized storage dir (not 'media_...') is never resolvable by path → denied.
        path = f"orgs/{org.org_uuid}/media/randomtoken123/file.pdf"
        with pytest.raises(HTTPException) as exc:
            await mod._check_content_access(path, admin_user, db, request=mock_request)
        assert exc.value.status_code == 403
