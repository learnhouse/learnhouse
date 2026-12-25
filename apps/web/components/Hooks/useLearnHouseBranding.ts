'use client'
import { useOrg } from '@components/Contexts/OrgContext'
import { isWhiteLabelPlan } from '@services/plans/plans'
import { usePlan } from '@components/Hooks/usePlan'
import { isBrandingRequired, showLearnHouseBranding } from '@/lib/branding'

export { isBrandingRequired, isWhiteLabelPlan, showLearnHouseBranding }

export function useShowLearnHouseBranding(): boolean {
  const org = useOrg() as any
  const plan = usePlan()
  return showLearnHouseBranding(org, plan)
}
