"""
Redis cache layer for organization lookups.

Caches org-by-slug and instance info with short TTLs.
Falls back gracefully: if Redis is unavailable, queries hit the DB directly.
"""

import json
import logging
from typing import Optional

from src.core.redis import get_redis_client

logger = logging.getLogger(__name__)

CACHE_TTL_ORG_SLUG = 120       # org-by-slug, 2 min (short, keeps frontend fresh)
CACHE_TTL_INSTANCE_INFO = 600  # instance info, 10 min
CACHE_TTL_ORG_CONFIG = 120     # org config, same TTL as slug

_KEY_PREFIX = "org_cache"

# Org entries are read from Redis on most requests for that org, so an entry
# this big turns into real bandwidth. Normal entries are a few KB; a large one
# usually means a file was saved inline in the org config.
LARGE_ENTRY_BYTES = 256 * 1024


def _warn_if_large(key: str, payload: str) -> None:
    if len(payload) > LARGE_ENTRY_BYTES:
        logger.warning(
            "Org cache entry %s is %d KB; every lookup of this org reads it from Redis",
            key, len(payload) // 1024,
        )

# Versioned: the cached payload's SHAPE changed when `mode` and
# `multi_org_enabled` moved out of it and became per-request. Deploys are
# rolling, so old and new pods share this Redis for the length of a rollout.
# On the old key an old pod would read the new trimmed blob and return it
# verbatim, giving clients an /instance/info response with no `mode` at all,
# which the frontend proxy writes into the LH_mode cookie, and which then
# reads back as "oss". EE surfaces and the SaaS billing guard would switch off
# fleet-wide for up to the cache TTL. Bumping the key means neither version
# ever sees the other's payload; the stale key simply expires.
_INSTANCE_INFO_KEY = f"{_KEY_PREFIX}:instance_info:v2"


def get_cached_org_config(org_id: int) -> Optional[dict]:
    """Return cached org config for an org_id, or None."""
    r = get_redis_client()
    if r is None:
        return None
    try:
        raw = r.get(_config_key(org_id))
        if raw:
            return json.loads(raw)
    except Exception:
        logger.debug("Org config cache read failed for org_id=%s", org_id, exc_info=True)
    return None


# A reader that loaded the row from the database just before a write
# committed would otherwise put the old config back right after the writer
# deleted it, and every request would then read the old config for a whole
# TTL. Invalidating leaves a short fence instead, and a cache fill only lands
# when no fence is up. Checked and written in one script so no invalidation
# can slip in between.
CONFIG_FENCE_SECONDS = 5

_SET_UNLESS_FENCED_LUA = """
if redis.call('exists', KEYS[2]) == 1 then
    return 0
end
redis.call('setex', KEYS[1], ARGV[1], ARGV[2])
return 1
"""


def _config_key(org_id: int) -> str:
    return f"{_KEY_PREFIX}:config:{org_id}"


def _config_fence_key(org_id: int) -> str:
    return f"{_KEY_PREFIX}:config_fence:{org_id}"


def set_cached_org_config(org_id: int, data: dict) -> None:
    """Cache org config keyed by org_id, unless it was just invalidated."""
    r = get_redis_client()
    if r is None:
        return
    try:
        key, payload = _config_key(org_id), json.dumps(data)
        _warn_if_large(key, payload)
        set_unless_fenced = r.register_script(_SET_UNLESS_FENCED_LUA)
        set_unless_fenced(
            keys=[key, _config_fence_key(org_id)],
            args=[CACHE_TTL_ORG_CONFIG, payload],
        )
    except Exception:
        logger.debug("Org config cache write failed for org_id=%s", org_id, exc_info=True)


def invalidate_org_config_cache(org_id: int) -> None:
    """Remove cached org config when config is updated, and hold off cache
    fills from reads that started before the update for a few seconds."""
    r = get_redis_client()
    if r is None:
        return
    try:
        pipe = r.pipeline(transaction=False)
        pipe.setex(_config_fence_key(org_id), CONFIG_FENCE_SECONDS, 1)
        pipe.delete(_config_key(org_id))
        pipe.execute()
    except Exception:
        logger.debug("Org config cache invalidate failed for org_id=%s", org_id, exc_info=True)


def get_cached_org_by_slug(slug: str) -> Optional[dict]:
    """Return cached org data for a slug, or None."""
    r = get_redis_client()
    if r is None:
        return None
    try:
        raw = r.get(f"{_KEY_PREFIX}:slug:{slug}")
        if raw:
            return json.loads(raw)
    except Exception:
        logger.debug("Org cache read failed for slug=%s", slug, exc_info=True)
    return None


def set_cached_org_by_slug(slug: str, data: dict) -> None:
    """Cache org data keyed by slug."""
    r = get_redis_client()
    if r is None:
        return
    try:
        key, payload = f"{_KEY_PREFIX}:slug:{slug}", json.dumps(data)
        _warn_if_large(key, payload)
        r.setex(key, CACHE_TTL_ORG_SLUG, payload)
    except Exception:
        logger.debug("Org cache write failed for slug=%s", slug, exc_info=True)


def invalidate_org_cache(slug: str) -> None:
    """Remove cached org data when org is updated."""
    r = get_redis_client()
    if r is None:
        return
    try:
        r.delete(f"{_KEY_PREFIX}:slug:{slug}")
    except Exception:
        logger.debug("Org cache invalidate failed for slug=%s", slug, exc_info=True)


def get_cached_instance_info() -> Optional[dict]:
    """Return cached instance info, or None."""
    r = get_redis_client()
    if r is None:
        return None
    try:
        raw = r.get(_INSTANCE_INFO_KEY)
        if raw:
            return json.loads(raw)
    except Exception:
        logger.debug("Instance info cache read failed", exc_info=True)
    return None


def set_cached_instance_info(data: dict) -> None:
    """Cache instance info."""
    r = get_redis_client()
    if r is None:
        return
    try:
        r.setex(_INSTANCE_INFO_KEY, CACHE_TTL_INSTANCE_INFO, json.dumps(data))
    except Exception:
        logger.debug("Instance info cache write failed", exc_info=True)


def invalidate_instance_info() -> None:
    """Remove cached instance info (it carries the default org's slug)."""
    r = get_redis_client()
    if r is None:
        return
    try:
        r.delete(_INSTANCE_INFO_KEY)
    except Exception:
        logger.debug("Instance info cache invalidate failed", exc_info=True)
