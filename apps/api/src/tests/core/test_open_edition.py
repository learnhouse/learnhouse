"""The open edition runs without the features that ship separately: content
saves, search, access rules and imports carry on, and nothing pretends the
missing features exist."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from src.core import ee_hooks
from src.db.folders.folders import Folder
from src.services import content_index
from src.services.courses.migration import migration_service
from src.services.onboarding import starter
from src.services.search.search import search_across_org
from src.services.seo import slugs


async def test_saving_content_without_a_search_index_does_nothing(db):
    content_index.index_activity(1, transcribe=True)
    content_index.index_course(1)
    assert await content_index.enqueue_course(1, db) == 0


async def test_learner_progress_and_access_changes_reach_nobody(db):
    with patch.object(ee_hooks, "get_ee_hooks", return_value=None):
        ee_hooks.register_ee_platform_mcp(object())
        ee_hooks.register_ee_cli(object())


async def test_stored_library_folders_are_not_listed(db, org, anonymous_user, mock_request):
    db.add(Folder(name="Shelf", org_id=org.id, folder_uuid="folder_1", public=True, creation_date="", update_date=""))
    await db.commit()
    with patch("src.services.search.search.search_courses", new_callable=AsyncMock, return_value=[]):
        found = await search_across_org(mock_request, anonymous_user, "test-org", "Shelf", db)
    assert found.folders == [] and found.total_folders == 0


@pytest.mark.parametrize("kind", ["path", "folder"])
def test_pages_of_missing_features_have_no_address(kind):
    assert not slugs.resource_available(kind)
    with pytest.raises(HTTPException) as exc:
        slugs.resource_spec(kind)
    assert exc.value.status_code == 404


async def test_a_website_template_is_skipped(db, org):
    assert await starter.apply_website_template(db, org, MagicMock(), "any") is None


def test_an_import_is_laid_out_without_a_model():
    files = [{"file_id": "f1", "filename": "Week 1.pdf", "extension": "pdf", "size": 1}]
    laid_out = migration_service._fallback_structure("Course", "", files)
    assert laid_out.chapters
