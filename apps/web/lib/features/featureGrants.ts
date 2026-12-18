/**
 * Plan checks that also honour a feature granted to the org outside its plan.
 *
 * On SaaS the API reports each feature in org.config.config.resolved_features,
 * and `available` there already counts a staff grant. Surfaces that gate by
 * plan name alone (planMeetsRequirement) miss those grants, so they ask here.
 *
 * Self-hosted deployments (EE/OSS) do not send these keys; with the key absent
 * every helper falls back to the plan check, so behaviour there is unchanged.
 */

import { PlanLevel, planMeetsRequirement } from '../../services/plans/plans'

export type ResolvedFeatureMap =
  | Record<string, { available?: boolean | null } | null | undefined>
  | null
  | undefined

/** org.config.config.resolved_features, or undefined when the org has not loaded. */
export function getResolvedFeatures(org: any): ResolvedFeatureMap {
  return org?.config?.config?.resolved_features
}

/**
 * True when the backend says at least one of `keys` is available to the org
 * (in its plan, or granted). Missing or non-boolean data counts as no.
 */
export function isResolvedFeatureAvailable(
  resolvedFeatures: ResolvedFeatureMap,
  keys: string | readonly string[]
): boolean {
  if (!resolvedFeatures) return false
  const list = typeof keys === 'string' ? [keys] : keys
  return list.some((key) => resolvedFeatures[key]?.available === true)
}

/**
 * The plan check, widened by a grant: allowed when the plan meets the
 * requirement OR the backend reports the feature available. It never denies
 * something the plan check alone would allow.
 */
export function planOrGrantAllows(
  currentPlan: PlanLevel,
  requiredPlan: PlanLevel,
  resolvedFeatures: ResolvedFeatureMap,
  keys: string | readonly string[]
): boolean {
  return isResolvedFeatureAvailable(resolvedFeatures, keys) || planMeetsRequirement(currentPlan, requiredPlan)
}

/**
 * Backend feature keys for advanced analytics. `course_analytics` is the web
 * alias of `analytics_advanced`; either one reporting available is enough.
 */
export const ADVANCED_ANALYTICS_KEYS = ['analytics_advanced', 'course_analytics'] as const

export interface PlanBadgeVisibilityInput {
  currentPlan: PlanLevel
  requiredPlan: PlanLevel
  alwaysShow?: boolean
  /** resolved_features[feature]?.available === true for the badge's feature. */
  featureAvailable?: boolean
}

/**
 * Whether an upgrade badge should render. A feature the org already has (by
 * plan or grant) never shows one, even with alwaysShow: the badge would ask
 * the org to buy something it owns. Without that signal the old rule applies.
 */
export function shouldShowPlanBadge(input: PlanBadgeVisibilityInput): boolean {
  if (input.featureAvailable) return false
  if (input.alwaysShow) return true
  return !planMeetsRequirement(input.currentPlan, input.requiredPlan)
}
