"""
Tests for src/services/search/search.py

Covers: _escape_like_wildcards, search_across_org (folders, users,
        anonymous vs authenticated visibility).
"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from src.db.folders.folders import Folder
from src.db.users import APITokenUser
from src.db.courses.courses import Course
from src.services.courses.courses import count_search_courses, search_courses
from src.services.search.search import SearchResult, _escape_like_wildcards, search_across_org
from src.services.search.normalization import (
    build_like_pattern,
    escape_like_wildcards,
    normalize_search_term,
)


async def _make_course(db, org, *, id, name="Extra Course", course_uuid=None,
                 public=True, published=True):
    """Helper to insert an additional course."""
    c = Course(
        id=id,
        name=name,
        description=f"Description for {name}",
        public=public,
        published=published,
        open_to_contributors=False,
        org_id=org.id,
        course_uuid=course_uuid or f"course_{id}",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(c)
    await db.commit()
    await db.refresh(c)
    return c


async def _make_folder(db, org, *, id, name="Extra Folder",
                     folder_uuid=None, public=True):
    """Helper to insert an additional folder."""
    f = Folder(
        id=id,
        name=name,
        description=f"Description for {name}",
        public=public,
        org_id=org.id,
        folder_uuid=folder_uuid or f"folder_{id}",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(f)
    await db.commit()
    await db.refresh(f)
    return f


class TestEscapeLikeWildcards:
    """Tests for _escape_like_wildcards()."""

    def test_escape_like_wildcards(self):
        assert _escape_like_wildcards("hello") == "hello"
        assert _escape_like_wildcards("100%") == "100\\%"
        assert _escape_like_wildcards("under_score") == "under\\_score"
        assert _escape_like_wildcards("back\\slash") == "back\\\\slash"
        # Combined
        assert _escape_like_wildcards("%_\\") == "\\%\\_\\\\"


class TestSearchAcrossOrg:
    """Tests for search_across_org()."""

    @pytest.mark.asyncio
    async def test_search_nonexistent_org_returns_empty(
        self, db, org, anonymous_user, mock_request
    ):
        with patch(
            "src.services.search.search.search_courses",
            new_callable=AsyncMock, return_value=[],
        ):
            result = await search_across_org(
                mock_request, anonymous_user, "fake-org", "anything", db
            )

        assert isinstance(result, SearchResult)
        assert result.courses == []
        assert result.folders == []
        assert result.users == []

    @pytest.mark.asyncio
    async def test_search_finds_folders_by_name(
        self, db, org, anonymous_user, mock_request
    ):
        await _make_folder(
            db, org, id=70, name="Searchable Bundle",
            folder_uuid="folder_searchable", public=True,
        )

        with patch(
            "src.services.search.search.search_courses",
            new_callable=AsyncMock, return_value=[],
        ):
            result = await search_across_org(
                mock_request, anonymous_user, "test-org", "Searchable", db
            )

        folder_names = [f.name for f in result.folders]
        assert "Searchable Bundle" in folder_names

    @pytest.mark.asyncio
    async def test_search_anonymous_no_users(
        self, db, org, admin_user, anonymous_user, mock_request
    ):
        with patch(
            "src.services.search.search.search_courses",
            new_callable=AsyncMock, return_value=[],
        ):
            result = await search_across_org(
                mock_request, anonymous_user, "test-org", "admin", db
            )

        assert result.users == []

    @pytest.mark.asyncio
    async def test_search_authenticated_finds_users(
        self, db, org, admin_user, mock_request
    ):
        with patch(
            "src.services.search.search.search_courses",
            new_callable=AsyncMock, return_value=[],
        ), patch(
            "src.services.search.search.is_org_member",
            return_value=True,
        ):
            result = await search_across_org(
                mock_request, admin_user, "test-org", "Admin", db
            )

        usernames = [u.username for u in result.users]
        assert "admin" in usernames

    @pytest.mark.asyncio
    async def test_search_authenticated_non_member_no_users(
        self, db, org, admin_user, mock_request
    ):
        with patch(
            "src.services.search.search.search_courses",
            new_callable=AsyncMock, return_value=[],
        ), patch(
            "src.services.search.search.is_org_member",
            return_value=False,
        ):
            result = await search_across_org(
                mock_request, admin_user, "test-org", "Admin", db
            )

        assert result.users == []

    @pytest.mark.asyncio
    async def test_search_api_token_without_rights_is_denied(
        self, db, org, mock_request
    ):
        token_user = APITokenUser(org_id=org.id, rights=None, token_name="demo")

        with pytest.raises(HTTPException) as exc:
            await search_across_org(mock_request, token_user, "test-org", "Test", db)
        assert exc.value.status_code == 403

    @pytest.mark.asyncio
    async def test_search_api_token_rejects_cross_org_access(
        self, db, org, mock_request
    ):
        token_user = APITokenUser(
            org_id=999,
            rights={"search": {"action_read": True}},
            token_name="demo",
        )

        with patch(
            "src.services.search.search.search_courses",
            new_callable=AsyncMock,
            return_value=[],
        ):
            with pytest.raises(Exception) as exc_info:
                await search_across_org(
                    mock_request, token_user, "test-org", "Test", db
                )

        assert getattr(exc_info.value, "status_code", None) == 403

    @pytest.mark.asyncio
    async def test_search_api_token_dict_rights_branches(
        self, db, org, mock_request
    ):
        allowed_token = APITokenUser(
            org_id=org.id,
            rights={"search": {"action_read": True}},
            token_name="demo",
        )
        denied_token = APITokenUser(
            org_id=org.id,
            rights={"search": {"action_read": False}},
            token_name="demo",
        )

        with patch(
            "src.services.search.search.search_courses",
            new_callable=AsyncMock,
            return_value=[],
        ), patch(
            "src.services.search.search.is_org_member",
            return_value=False,
        ):
            allowed = await search_across_org(
                mock_request, allowed_token, "test-org", "Test", db
            )

        assert allowed.users == []

        with patch(
            "src.services.search.search.search_courses",
            new_callable=AsyncMock,
            return_value=[],
        ):
            with pytest.raises(Exception) as exc_info:
                await search_across_org(
                    mock_request, denied_token, "test-org", "Test", db
                )

        assert getattr(exc_info.value, "status_code", None) == 403

    @pytest.mark.asyncio
    async def test_search_api_token_object_rights_branches(
        self, db, org, mock_request
    ):
        allowed_token = APITokenUser(
            org_id=org.id,
            rights={},
            token_name="demo",
        )
        allowed_token.rights = SimpleNamespace(
            search=SimpleNamespace(action_read=True)
        )
        denied_token = APITokenUser(
            org_id=org.id,
            rights={},
            token_name="demo",
        )
        denied_token.rights = SimpleNamespace(
            search=SimpleNamespace(action_read=False)
        )

        with patch(
            "src.services.search.search.search_courses",
            new_callable=AsyncMock,
            return_value=[],
        ), patch(
            "src.services.search.search.is_org_member",
            return_value=False,
        ):
            allowed = await search_across_org(
                mock_request, allowed_token, "test-org", "Test", db
            )

        assert allowed.folders == []

        with patch(
            "src.services.search.search.search_courses",
            new_callable=AsyncMock,
            return_value=[],
        ):
            with pytest.raises(Exception) as exc_info:
                await search_across_org(
                    mock_request, denied_token, "test-org", "Test", db
                )

        assert getattr(exc_info.value, "status_code", None) == 403

    @pytest.mark.asyncio
    async def test_search_has_no_playgrounds_without_ee(
        self, db, org, anonymous_user, mock_request
    ):
        # Plays are an EE feature (searched by ee/services/playgrounds/search.py).
        with patch(
            "src.services.search.search.search_courses",
            new_callable=AsyncMock,
            return_value=[],
        ):
            result = await search_across_org(
                mock_request, anonymous_user, "test-org", "Searchable Playground", db
            )

        assert result.playgrounds == [] and result.total_playgrounds == 0

class TestUnicodeNormalization:
    """Helper-level tests for normalize_search_term / build_like_pattern.

    The combined form (NFC) of "café" is 4 code points; the decomposed form
    (NFD) is 5 ("cafe" + U+0301). If a user pastes one form and the stored
    value uses the other, ILIKE fails to match. Normalizing both sides to NFC
    fixes that. Same idea for emoji modifiers (skin tones, ZWJ family).
    """

    def test_normalize_collapses_nfc_nfd(self):
        nfc = "café"
        nfd = "café"
        assert nfc != nfd
        assert normalize_search_term(nfc) == normalize_search_term(nfd)

    def test_normalize_strips_whitespace(self):
        assert normalize_search_term("  hello  ") == "hello"

    def test_normalize_handles_empty(self):
        assert normalize_search_term("") == ""
        assert normalize_search_term(None) == ""  # type: ignore[arg-type]

    def test_normalize_preserves_emoji(self):
        assert normalize_search_term("hello \U0001f600") == "hello \U0001f600"

    def test_escape_like_wildcards_alias_matches_export(self):
        # Back-compat alias kept in search.py for callers/tests.
        assert _escape_like_wildcards("%_\\") == escape_like_wildcards("%_\\")

    def test_build_like_pattern_normalizes_and_escapes(self):
        # NFD diacritic in input becomes NFC in pattern.
        pattern = build_like_pattern("café")
        assert pattern == "%café%"

        # Wildcards inside the term are escaped.
        assert build_like_pattern("100%") == "%100\\%%"

    def test_build_like_pattern_handles_emoji(self):
        # ZWJ family emoji round-trips intact through normalize + escape.
        family = "\U0001f468‍\U0001f469‍\U0001f467"
        pattern = build_like_pattern(family)
        assert family in pattern


class TestSearchUnicodeMatching:
    """End-to-end: emoji and accented chars in stored data are searchable.

    Use SQLite-friendly assertions (no Postgres-specific collation tricks).
    """

    @pytest.mark.asyncio
    async def test_search_finds_folder_with_emoji_in_name(
        self, db, org, anonymous_user, mock_request
    ):
        await _make_folder(
            db, org, id=71,
            name="Rocket Bundle \U0001f680",
            folder_uuid="folder_emoji",
            public=True,
        )

        with patch(
            "src.services.search.search.search_courses",
            new_callable=AsyncMock, return_value=[],
        ):
            result = await search_across_org(
                mock_request, anonymous_user, "test-org", "\U0001f680", db
            )

        names = [f.name for f in result.folders]
        assert "Rocket Bundle \U0001f680" in names

    @pytest.mark.asyncio
    async def test_search_matches_nfd_query_to_nfc_stored(
        self, db, org, anonymous_user, mock_request
    ):
        # Stored as NFC ("café"); user query is NFD ("cafe" + U+0301).
        await _make_folder(
            db, org, id=72,
            name="café club",
            folder_uuid="folder_cafe",
            public=True,
        )

        with patch(
            "src.services.search.search.search_courses",
            new_callable=AsyncMock, return_value=[],
        ):
            result = await search_across_org(
                mock_request, anonymous_user, "test-org", "café", db
            )

        names = [f.name for f in result.folders]
        assert "café club" in names


class TestSearchPaging:
    """Totals cover every match, and paging neither repeats nor skips a row."""

    @pytest.mark.asyncio
    async def test_course_total_counts_every_match(self, db, org, anonymous_user, mock_request):
        for i in range(5):
            await _make_course(db, org, id=400 + i, name=f"Paging {i}")
        await _make_course(db, org, id=410, name="Paging hidden", public=False)

        seen, totals = [], []
        for page in (1, 2, 3, 4):
            result = await search_across_org(
                mock_request, anonymous_user, org.slug, "Paging", db, page=page, limit=2
            )
            seen += [c.name for c in result.courses]
            totals.append(result.total_courses)

        assert sorted(seen) == [f"Paging {i}" for i in range(5)]
        assert totals == [5, 5, 5, 5]

    @pytest.mark.asyncio
    async def test_unknown_org_has_no_courses(self, db, org, mock_request):
        token = APITokenUser(org_id=org.id, rights=None, token_name="demo")
        assert await search_courses(mock_request, token, "missing", "Paging", db) == []
        assert await count_search_courses(token, "missing", "Paging", db) == 0

    @pytest.mark.asyncio
    async def test_every_result_type_has_a_stable_order(self, db, org, admin_user, mock_request):
        statements = []
        execute = db.execute

        async def record(statement, *args, **kwargs):
            statements.append(str(statement))
            return await execute(statement, *args, **kwargs)

        with patch.object(db, "execute", side_effect=record):
            await search_across_org(mock_request, admin_user, org.slug, "a", db, page=2, limit=2)

        paged = [s for s in statements if "OFFSET" in s.upper()]
        assert len(paged) == 7
        for statement in paged:
            order_by = statement.upper().rsplit("ORDER BY", 1)
            assert len(order_by) == 2, statement
            # The id settles ties between rows with the same name or date.
            assert ".ID" in order_by[1].split("LIMIT")[0], statement
