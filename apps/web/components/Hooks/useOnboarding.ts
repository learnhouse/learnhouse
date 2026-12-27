'use client'
import { useCallback, useMemo } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useOrg } from '@components/Contexts/OrgContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import useAdminStatus from '@components/Hooks/useAdminStatus'
import {
  getOnboardingState,
  onboardingKeys,
  patchOnboardingState,
  recordOnboardingEvent,
  type OnboardingEvent,
  type OnboardingGoal,
  type OnboardingState,
} from '@services/onboarding/onboarding'

export type OnboardingIntent = OnboardingGoal

export function useOnboardingQuery() {
  const org = useOrg() as any
  const session = useLHSession() as any
  const token = session?.data?.tokens?.access_token
  const orgId: number | undefined = org?.id
  // Setup state is for admins and maintainers (the API refuses everyone
  // else), so don't ask on every page an instructor opens.
  const { canManageOrg, rights } = useAdminStatus()
  const isOrgStaff =
    canManageOrg || rights?.organizations?.action_read === true || session?.data?.user?.is_backoffice_staff === true
  const query = useQuery({
    queryKey: onboardingKeys.state(orgId),
    queryFn: () => getOnboardingState(token, orgId as number),
    enabled: !!token && !!orgId && isOrgStaff,
    // Short: what was done in another tab counts when the admin comes back.
    staleTime: 15_000,
    refetchOnWindowFocus: true,
    // A non-admin gets 403: nothing for them, and no retry storm.
    retry: false,
  })
  return { query, token, orgId }
}

/**
 * What a new organization has done so far, read from its data by the server:
 * whether it has a course, and which first times are still to be celebrated.
 */
export function useOnboarding() {
  const { query, token, orgId } = useOnboardingQuery()
  const queryClient = useQueryClient()
  const data: OnboardingState | undefined = query.data
  const key = onboardingKeys.state(orgId)

  const recordEvent = useCallback(
    async (event: OnboardingEvent) => {
      if (!orgId) return
      try {
        await recordOnboardingEvent(token, orgId, event)
      } finally {
        queryClient.invalidateQueries({ queryKey: key })
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [orgId, token, queryClient],
  )

  // Optimistic: the change shows at once, the server's answer replaces it.
  const markCelebrated = useCallback(
    async (ids: string[]) => {
      if (!orgId || !ids.length) return
      queryClient.setQueryData<OnboardingState>(key, (s) => (s ? { ...s, celebrate: s.celebrate.filter((id) => !ids.includes(id)) } : s))
      try {
        queryClient.setQueryData(key, await patchOnboardingState(token, orgId, { celebrated: ids }))
      } catch {
        queryClient.invalidateQueries({ queryKey: key })
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [orgId, token, queryClient],
  )

  const steps = useMemo(() => (data?.steps ?? []).map((s) => ({ id: s.id, completed: s.done || s.skipped })), [data?.steps])

  return {
    loaded: !!data,
    steps,
    uncelebrated: data?.celebrate ?? [],
    invitesGate: data?.invites ?? { gated: false, unlocks_at: null },
    markCelebrated,
    recordEvent,
  }
}
