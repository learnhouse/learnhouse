/**
 * Plan utilities for the frontend.
 *
 * All plan data (feature configs, limits, requirements) lives in the API.
 * The frontend reads `resolved_features` from the org config returned by the API.
 *
 * This file only provides:
 *   - PlanLevel type
 *   - Plan hierarchy for UI comparisons (plan badges, upgrade prompts)
 *   - Deployment mode helpers (OSS/EE bypass)
 */

import { getDeploymentMode } from '@services/config/config'

// Plan ids MUST match the backend (src/security/features_utils/plans.py): the
// family tier is 'personal-family', not 'family'. Using 'family' broke
// PLAN_HIERARCHY.indexOf() (→ -1) so planMeetsRequirement() denied every gated
// feature for those orgs.
export type PlanLevel = 'free' | 'personal' | 'personal-family' | 'standard' | 'pro' | 'business' | 'enterprise' | 'oss'

// Plan hierarchy for SaaS mode (lower index = lower tier).
// 'oss' is kept as a display-only type value (not in hierarchy) for OSS mode label rendering.
export const PLAN_HIERARCHY: PlanLevel[] = ['free', 'personal', 'personal-family', 'standard', 'pro', 'business', 'enterprise']

// Features blocked in OSS mode; they require EE or SaaS/enterprise plan
// (mirrors OSS_BLOCKED_FEATURES in the API's core/deployment_mode.py). Custom
// domains only route in multi tenancy (EE); OSS is always single tenancy.
// mcp, landing and advanced_groups are web-only keys: pages with no feature of
// their own in the API.
const OSS_BLOCKED_FEATURES = new Set([
  'sso', 'audit_logs', 'payments', 'analytics', 'analytics_advanced', 'scorm', 'lti', 'xapi', 'live_sessions', 'scim', 'required_training', 'newsletter', 'custom_domains',
  'messaging', 'ai', 'folders', 'paths', 'contributions', 'mcp', 'landing', 'advanced_groups',
])

/**
 * Check if the current plan meets or exceeds the required plan level.
 * Only used in SaaS mode; EE/OSS bypass is handled in isFeatureAvailable().
 */
export function planMeetsRequirement(
  currentPlan: PlanLevel,
  requiredPlan: PlanLevel
): boolean {
  // Business and Enterprise gate EE-only features (SSO, LTI, SCORM, audit logs).
  if (currentPlan === 'oss') return requiredPlan !== 'business' && requiredPlan !== 'enterprise'
  const currentIndex = PLAN_HIERARCHY.indexOf(currentPlan)
  const requiredIndex = PLAN_HIERARCHY.indexOf(requiredPlan)
  return currentIndex >= requiredIndex
}

/**
 * Check if a feature is available based on deployment mode.
 *
 * In SaaS mode, feature availability is determined by `resolved_features`
 * from the API; this function only handles mode-level bypass:
 * - OSS: EE-only features blocked, all others allowed
 * - EE: all features allowed
 * - SaaS: always returns true (callers should check resolved_features)
 */
export function isFeatureAvailable(featureKey: string, _currentPlan?: PlanLevel): boolean {
  const mode = getDeploymentMode()
  if (mode === 'oss') return !OSS_BLOCKED_FEATURES.has(featureKey)
  if (mode === 'ee') return true
  // SaaS: resolved_features from the API is the source of truth.
  // Return true here; callers gate on resolved_features separately.
  return true
}

/**
 * Pro and above are white-labelled: no LearnHouse marks anywhere the org's
 * learners or staff can see them. EE is white-label by license; OSS never is.
 */
export function isWhiteLabelPlan(
  plan: PlanLevel,
  mode: string = getDeploymentMode()
): boolean {
  if (mode === 'ee') return true
  return plan !== 'oss' && planMeetsRequirement(plan, 'pro')
}
