import { useQuery } from '@tanstack/react-query'
import { useOrg } from '@components/Contexts/OrgContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import useAdminStatus from '@components/Hooks/useAdminStatus'
import { useIsOrgStaff } from '@components/Hooks/useIsOrgStaff'
import { useResolvedFeature } from '@components/Hooks/useResolvedFeature'
import { useEnterpriseIntegrationStates } from '@ee/components/Integrations/integrationStates'
import { queryKeys } from '@/lib/query/keys'
import { listAPITokens, type APIToken } from '@services/api_tokens/api_tokens'
import { getSSOConfig } from '@services/auth/sso'
import { getAPIUrl } from '@services/config/config'
import { apiFetch } from '@services/utils/ts/requests'
import type { WebhookEndpoint } from '@services/webhooks/webhooks'
import { isFeatureAvailable } from '@services/plans/plans'
import { blockedState, countState, isLiveToken, type IntegrationState, type IntegrationStates } from './types'

const list = <T,>(data: T[] | undefined): T[] => (Array.isArray(data) ? data : [])

/**
 * The state of every integration in this organization. Each one is read with
 * the query its own screen uses, so the two never disagree and opening the
 * screen afterwards costs nothing. What a plan or a role closes is not asked
 * for: the API would refuse.
 */
export function useIntegrationStates(): IntegrationStates {
  const org = useOrg() as any
  const session = useLHSession() as any
  const token: string | undefined = session?.data?.tokens?.access_token
  const orgId: number | undefined = org?.id
  const isOrgStaff = useIsOrgStaff()
  const { canManageOrg } = useAdminStatus()
  const ready = !!(orgId && token)
  // The API refuses webhooks and API tokens while impersonating, for everyone:
  // don't ask.
  const canReadKeys = isOrgStaff && !session?.data?.impersonation

  const scorm = useResolvedFeature('scorm')
  const webhooks = useResolvedFeature('webhooks')
  const api = useResolvedFeature('api_access')
  const sso = useResolvedFeature('sso')

  const webhooksQ = useQuery<WebhookEndpoint[]>({
    queryKey: orgId ? queryKeys.org.automations(orgId) : ['automations-disabled'],
    queryFn: () => apiFetch(`${getAPIUrl()}orgs/${orgId}/webhooks`, token),
    enabled: ready && canReadKeys && !webhooks.reason && !webhooks.loading,
    staleTime: 60_000,
    retry: false,
  })
  const tokensQ = useQuery<APIToken[]>({
    queryKey: orgId ? ['org', orgId, 'api-tokens'] : ['api-tokens-disabled'],
    queryFn: () => listAPITokens(orgId as number, token as string),
    enabled: ready && canReadKeys && !api.reason && !api.loading,
    staleTime: 60_000,
    retry: false,
  })
  const ssoQ = useQuery({
    queryKey: ['org', orgId, 'sso', 'config'],
    queryFn: () => getSSOConfig(orgId as number, token as string),
    enabled: ready && canManageOrg && isFeatureAvailable('sso') && !sso.reason && !sso.loading,
    staleTime: 60_000,
    retry: false,
  })
  const enterprise = useEnterpriseIntegrationStates()

  const ALWAYS: IntegrationState = { status: 'ready' }
  const noQuery = { isLoading: false, isError: false }

  return {
    ...enterprise,
    embeds: ALWAYS,
    lms_import: ALWAYS,
    scorm: blockedState(scorm, true, noQuery, 'business') ?? ALWAYS,
    website_tags: countState(list(org?.scripts?.scripts).length),
    webhooks: blockedState(webhooks, canReadKeys, webhooksQ, 'pro') ?? countState(list(webhooksQ.data).filter((w) => w.is_active).length),
    api: blockedState(api, canReadKeys, tokensQ, 'pro') ?? countState(list(tokensQ.data).filter((tk) => isLiveToken(tk)).length),
    sso: blockedState(sso, canManageOrg, ssoQ, 'business') ?? { status: ssoQ.data?.enabled ? 'on' : 'off' },
  }
}
