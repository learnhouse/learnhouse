"""
Single source of truth for deployment mode detection.

Three modes:
- 'saas': LEARNHOUSE_SAAS=true; plan-based gating, usage limits apply
- 'ee':   EE folder present (and not SaaS); all features enabled, unlimited
- 'oss':  EE folder absent (and not SaaS); EE features blocked, unlimited otherwise

Development override:
- LEARNHOUSE_FORCE_EE=1 skips the license check when the EE folder is present.
  Only effective when development_mode=true in config. Never set this in production.
"""

import logging
import os
from typing import Literal
from config.config import get_learnhouse_config
from src.core.ee_hooks import is_ee_available, get_ee_hooks

logger = logging.getLogger(__name__)

DeploymentMode = Literal['saas', 'oss', 'ee']

# Features blocked in OSS mode but available in EE and plan-gated in SaaS
EE_ONLY_FEATURES: frozenset[str] = frozenset({
    'sso', 'audit_logs', 'payments', 'analytics_advanced', 'scorm', 'lti', 'xapi', 'live_sessions', 'messaging',
    'playgrounds', 'scim', 'required_training', 'company_seats', 'newsletter', 'boards',
    'crm', 'crm_salesforce',
})

# Blocked in OSS mode only. EE_ONLY_FEATURES plus features whose code is EE but
# that no EE license leaves out, so they must never reach the EE license check:
# - analytics: the org and course analytics routers are mounted by EE only.
# - custom_domains: only the multi-tenant (EE) resolver routes a custom domain;
#   OSS always runs single tenancy, so a domain added there could never serve.
# - ai, folders (the library), paths, contributions: every EE license includes
#   them, and older licenses don't name them.
OSS_BLOCKED_FEATURES: frozenset[str] = EE_ONLY_FEATURES | frozenset({
    'analytics', 'custom_domains', 'ai', 'folders', 'paths', 'contributions',
})


def is_ee_feature_licensed(feature: str) -> bool:
    """Whether the self-hosted EE license includes ``feature``.

    Only meaningful in 'ee' mode, where the license decides. SaaS gates by
    plan elsewhere and OSS has no EE features, so both answer True here and
    leave the decision to their own rules. Fails open when the EE hooks
    module predates feature entitlements (older EE builds licensed everything).
    """
    if get_deployment_mode() != 'ee':
        return True
    hooks = get_ee_hooks()
    checker = getattr(hooks, 'is_feature_licensed', None) if hooks is not None else None
    if checker is None:
        return True
    try:
        return bool(checker(feature))
    except Exception:
        logger.exception("EE feature license check failed for %s; allowing", feature)
        return True


def get_deployment_mode() -> DeploymentMode:
    """
    Determine the current deployment mode.

    Priority: saas > ee > oss

    IMPORTANT: SaaS deployments always ship with the EE folder present, so
    is_ee_available() returns True in SaaS mode. The saas_mode flag MUST be
    checked first; never reorder these checks.
    """
    if get_learnhouse_config().general_config.saas_mode:
        return 'saas'
    # Only reaches here for self-hosted deployments.
    # EE folder present = self-hosted enterprise; absent = OSS.
    if is_ee_available():
        # Dev override: bypass license check when explicitly requested.
        # LEARNHOUSE_FORCE_EE=1 is only honoured in development_mode to
        # prevent accidental use in production deployments.
        if (
            os.environ.get('LEARNHOUSE_FORCE_EE') == '1'
            and get_learnhouse_config().general_config.development_mode
        ):
            return 'ee'
        # When EE is present, license + integrity verification gate the mode:
        # invalid / missing / revoked / tampered → degrade to 'oss' so the
        # frontend transparently hides EE features.
        #
        # Fail CLOSED when the hooks module cannot be loaded. is_ee_available()
        # only checks that an `ee` directory exists, so a present-but-broken EE
        # package used to land here and fall through to 'ee': full Enterprise
        # with the license branch never reached and verify_manifest() never run,
        # since its only caller lives inside the module that failed to import.
        # Any import error in the EE tree silently unlocked every EE feature.
        hooks = get_ee_hooks()
        if hooks is None or not hasattr(hooks, 'is_license_active'):
            logger.error(
                "EE directory is present but its hooks module did not load "
                "(is_license_active unavailable); refusing to enable EE. "
                "Deployment will run as OSS until the import error is fixed."
            )
            return 'oss'
        return 'ee' if hooks.is_license_active() else 'oss'
    return 'oss'
