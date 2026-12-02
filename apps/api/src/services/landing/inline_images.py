"""Inline images in classic landing configs.

The classic landing editor could save an image as a base64 ``data:`` URL
inside the org config. The page builder only takes http(s) addresses and site
paths, so the converter drops those images, and while they sit in the config
every org lookup carries them around. Before a classic landing is converted,
each inline image is uploaded to the org's landing folder (where the builder's
own uploads go) and replaced by its address.
"""

from __future__ import annotations

import base64
import binascii
import logging
import re
from typing import Any, Optional
from uuid import uuid4

from fastapi import Request

from src.security.file_validation import validate_image_content
from src.services.email.utils import get_media_base_url
from src.services.utils.upload_content import upload_content

logger = logging.getLogger(__name__)

DATA_URL = re.compile(r"^data:image/(png|jpe?g|gif|webp);base64,", re.IGNORECASE)
EXTENSIONS = {"png": "png", "jpeg": "jpg", "jpg": "jpg", "gif": "gif", "webp": "webp"}
MAX_IMAGE_BYTES = 15 * 1024 * 1024


def _decode(value: str) -> Optional[tuple[bytes, str]]:
    """The image bytes and file extension of a data URL, or None."""
    match = DATA_URL.match(value)
    if not match:
        return None
    payload = value[match.end():]
    if len(payload) > MAX_IMAGE_BYTES * 4 // 3 + 4:
        return None
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not validate_image_content(raw):
        return None
    return raw, EXTENSIONS[match.group(1).lower()]


def landing_media_url(org_uuid: str, filename: str, request: Optional[Request] = None) -> str:
    path = f"/content/orgs/{org_uuid}/landing/{filename}"
    base = get_media_base_url(request)
    return f"{base}{path}" if base else path


async def _store(value: str, org_uuid: str, request: Optional[Request]) -> Optional[str]:
    decoded = _decode(value)
    if decoded is None:
        return None
    raw, ext = decoded
    filename = f"{uuid4()}_landing.{ext}"
    try:
        await upload_content("landing", "orgs", org_uuid, raw, filename)
    except Exception:  # noqa: BLE001 - the image stays inline, as before
        logger.warning("landing: could not store an inline image for %s", org_uuid, exc_info=True)
        return None
    return landing_media_url(org_uuid, filename, request)


async def externalize_inline_images(landing: Any, org_uuid: str, request: Optional[Request] = None) -> Any:
    """A copy of ``landing`` with every inline image stored as a file and
    replaced by its address. A value that is not a valid image, or that could
    not be stored, is left as it was."""
    if isinstance(landing, dict):
        return {key: await externalize_inline_images(value, org_uuid, request) for key, value in landing.items()}
    if isinstance(landing, list):
        return [await externalize_inline_images(value, org_uuid, request) for value in landing]
    if isinstance(landing, str) and landing[:5].lower() == "data:":
        return await _store(landing, org_uuid, request) or landing
    return landing
