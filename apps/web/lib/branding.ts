import { isWhiteLabelPlan, type PlanLevel } from '@services/plans/plans'

type GeneralConfig = { watermark?: boolean; watermark_opt_in?: boolean } | undefined

function readGeneral(org: any, key: keyof NonNullable<GeneralConfig>): boolean | undefined {
  const v2: GeneralConfig = org?.config?.config?.customization?.general
  const v1: GeneralConfig = org?.config?.config?.general
  return v2?.[key] ?? v1?.[key]
}

/**
 * Whether the badge is part of the deal: the Cloud Free plan and the community
 * edition. The API refuses to turn it off for these two as well
 * (update_org_watermark_config).
 */
export function isBrandingRequired(plan: PlanLevel): boolean {
  return plan === 'free' || plan === 'oss'
}

/**
 * Whether pages shown without the site around them (chrome=none, podcast
 * embeds) carry the badge too: the community edition only.
 */
export function brandsEmbeddedPages(plan: PlanLevel): boolean {
  return plan === 'oss'
}

/**
 * Whether LearnHouse branding (logo marks, "made with" badges) should render
 * for the current org.
 *
 *   1. EE / Pro+          → hidden unless the admin turned the badge on.
 *   2. SaaS free and OSS  → always shown (see isBrandingRequired).
 *   3. Otherwise          → the admin's watermark toggle (default on).
 */
export function showLearnHouseBranding(org: any, plan: PlanLevel, mode?: string): boolean {
  if (isWhiteLabelPlan(plan, mode)) {
    return readGeneral(org, 'watermark_opt_in') === true && readGeneral(org, 'watermark') !== false
  }
  if (isBrandingRequired(plan)) return true
  return readGeneral(org, 'watermark') !== false
}

