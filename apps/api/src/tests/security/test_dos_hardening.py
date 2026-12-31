"""Availability / cost-abuse hardening: debounced reindex, learner upload
limits, library search bounds, list clamps, AI input caps, caption dedupe,
per-recipient magic links, webhook caps and the link-preview throttle."""

import asyncio
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException, UploadFile
from starlette.datastructures import Headers

from src.db.webhooks import WebhookEndpoint, WebhookEndpointCreate


def _deny(*_a, **_k):
    return False, 999, 42


# ---------------------------------------------------------------------------
# 1. RAG reindex debounce
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 2. Learner submission uploads
# ---------------------------------------------------------------------------

def _upload(name, data=b"%PDF-1.4 test", size=None):
    return UploadFile(file=BytesIO(data), filename=name, size=size, headers=Headers({}))


class TestSubmissionUpload:
    # Audio/video are accepted for AI-graded spoken answers, but only when the
    # bytes really are media: a PDF renamed .mp4 is still refused.
    @pytest.mark.parametrize("name", ["clip.mp4", "movie.webm", "pkg.sqlite", "a.mp3"])
    async def test_mismatched_and_other_types_rejected(self, name):
        from src.services.courses.activities.uploads.sub_file import upload_submission_file

        with pytest.raises(HTTPException) as exc:
            await upload_submission_file(_upload(name), "a", "o", "c", "as", "t", 7)
        assert exc.value.status_code == 415

    async def test_oversized_document_rejected(self):
        from src.services.courses.activities.uploads import sub_file

        big = _upload("essay.pdf", size=sub_file.SUBMISSION_MAX_SIZE + 1)
        with pytest.raises(HTTPException) as exc:
            await sub_file.upload_submission_file(big, "a", "o", "c", "as", "t", 7)
        assert exc.value.status_code == 413

    async def test_media_gets_the_larger_cap(self):
        from src.services.courses.activities.uploads import sub_file

        assert sub_file.submission_max_size("talk.MP4") == sub_file.SUBMISSION_MEDIA_MAX_SIZE
        assert sub_file.submission_max_size("essay.pdf") == sub_file.SUBMISSION_MAX_SIZE
        assert sub_file.submission_max_size(None) == sub_file.SUBMISSION_MAX_SIZE
        mp3 = b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"\x00" * 64
        with patch("src.services.utils.upload_content.upload_content", new=AsyncMock()):
            name = await sub_file.upload_submission_file(_upload("answer.mp3", data=mp3), "a", "o", "c", "as", "t", 7)
        assert name.endswith("_submission_u7.mp3")
        big = _upload("answer.mp3", data=mp3, size=sub_file.SUBMISSION_MEDIA_MAX_SIZE + 1)
        with pytest.raises(HTTPException) as exc:
            await sub_file.upload_submission_file(big, "a", "o", "c", "as", "t", 7)
        assert exc.value.status_code == 413

    async def test_small_pdf_accepted(self):
        from src.services.courses.activities.uploads import sub_file

        with patch("src.services.utils.upload_content.upload_content", new=AsyncMock()):
            name = await sub_file.upload_submission_file(
                _upload("essay.pdf"), "a", "o", "c", "as", "t", 7
            )
        assert name.endswith("_submission_u7.pdf")

    async def test_router_rate_limits_uploads(self, mock_request, admin_user):
        from src.routers.courses import assignments as router_mod

        service = AsyncMock()
        with patch.object(router_mod, "check_rate_limit", side_effect=_deny), \
             patch.object(router_mod, "put_assignment_task_submission_file", new=service):
            with pytest.raises(HTTPException) as exc:
                await router_mod.api_put_assignment_task_sub_file(
                    mock_request, "task", _upload("essay.pdf"), admin_user, None
                )
        assert exc.value.status_code == 429
        service.assert_not_awaited()


# ---------------------------------------------------------------------------
# 3/4. Library search + list clamps
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 5. AI input size
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 6. Caption job dedupe
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 7. Magic link per-recipient limit
# ---------------------------------------------------------------------------

class TestMagicLinkPerEmail:
    async def test_per_email_cap_returns_generic_without_sending(self, mock_request):
        from src.routers import auth as auth_mod

        body = auth_mod.MagicLinkLoginRequest(email="victim@example.com")
        resolve = AsyncMock()
        with patch.object(auth_mod, "check_login_rate_limit", return_value=(True, 0)), \
             patch.object(auth_mod, "check_rate_limit", side_effect=_deny) as rl, \
             patch("src.services.auth.magic_login.resolve_org", new=resolve), \
             patch("src.services.auth.magic_login.send_magic_login_email") as send:
            out = await auth_mod.magic_link_request(mock_request, body, MagicMock())

        assert out == {"detail": "If an account exists for that email, a login link has been sent."}
        assert rl.call_args.kwargs["key"] == "magic_link:victim@example.com"
        resolve.assert_not_awaited()
        send.assert_not_called()


# ---------------------------------------------------------------------------
# 8. Webhooks
# ---------------------------------------------------------------------------

class TestWebhookLimits:
    async def test_endpoint_cap_per_org(self, db, org, admin_user, mock_request, monkeypatch):
        from src.services.webhooks import webhooks

        monkeypatch.setattr(webhooks, "MAX_WEBHOOK_ENDPOINTS_PER_ORG", 2)
        for i in range(2):
            db.add(WebhookEndpoint(
                webhook_uuid=f"webhook_{i}", org_id=org.id, url="https://example.com/h",
                secret_encrypted="x", events=["course_created"], is_active=True,
                created_by_user_id=admin_user.id, creation_date="", update_date="",
            ))
        await db.commit()

        obj = WebhookEndpointCreate(url="https://example.com/new", events=["course_created"])
        with patch.object(webhooks, "authorization_verify_if_user_is_anon", new=AsyncMock()), \
             patch.object(webhooks, "require_org_admin", new=AsyncMock()), \
             patch.object(webhooks, "_validate_webhook_url"):
            with pytest.raises(HTTPException) as exc:
                await webhooks.create_webhook_endpoint(mock_request, db, org.id, obj, admin_user)
        assert exc.value.status_code == 400
        assert "at most 2" in exc.value.detail

    async def test_dispatch_skips_orgs_without_endpoints(self, monkeypatch):
        from src.services.webhooks import dispatch

        monkeypatch.setattr(dispatch, "_active_cache_get", lambda org_id: False)
        monkeypatch.setattr(dispatch, "validate_event_data", lambda *a: None)
        deliver = AsyncMock()
        monkeypatch.setattr(dispatch, "_deliver_webhooks", deliver)
        await dispatch.dispatch_webhooks("course_created", 1, {})
        await asyncio.sleep(0)
        deliver.assert_not_called()

        # Explicit test pings still go out
        await dispatch.dispatch_webhooks("ping", 1, {}, webhook_ids=[3])
        await asyncio.gather(*list(dispatch._background_tasks))
        deliver.assert_awaited_once()

    def test_delivery_concurrency_bounded(self):
        from src.services.webhooks import dispatch

        assert dispatch._delivery_semaphore._value == dispatch.MAX_CONCURRENT_DELIVERIES


# ---------------------------------------------------------------------------
# 9/10. AI route limits + link preview
# ---------------------------------------------------------------------------

class TestRouteThrottles:

    async def test_link_preview_rate_limited_per_user(self, admin_user):
        from src.routers import utils as utils_mod

        fetch = AsyncMock()
        with patch.object(utils_mod, "check_rate_limit", side_effect=_deny) as rl, \
             patch.object(utils_mod, "fetch_link_preview", new=fetch):
            with pytest.raises(HTTPException) as exc:
                await utils_mod.link_preview("https://example.com", admin_user)
        assert exc.value.status_code == 429
        assert rl.call_args.kwargs["key"] == f"link_preview:{admin_user.id}"
        fetch.assert_not_awaited()
