import type { PlanLevel } from '@services/plans/plans'

/**
 * Where an integration stands in this organization.
 * - on: connected or switched on
 * - ready: nothing to connect, it works as it is
 * - off: available, not set up yet
 * - attention: connected, but the connection reports a problem
 * - locked: needs a higher plan
 * - disabled: in the plan, switched off for the organization
 * - admin_only: only an admin may see and change it
 * - error: the state could not be read
 */
export type IntegrationStatus =
  | 'loading'
  | 'on'
  | 'ready'
  | 'off'
  | 'attention'
  | 'locked'
  | 'disabled'
  | 'admin_only'
  | 'error'

export interface IntegrationState {
  status: IntegrationStatus
  /** The connected account, e.g. an email or a workspace name. */
  account?: string
  /** How many are set up, for the ones that can have several. */
  count?: number
  /** With `locked`: the plan that includes it. */
  requiredPlan?: PlanLevel
}

export type IntegrationKey =
  | 'embeds'
  | 'lms_import'
  | 'scorm'
  | 'stripe'
  | 'hubspot'
  | 'salesforce'
  | 'website_tags'
  | 'google_meet'
  | 'zoom'
  | 'meeting_links'
  | 'webhooks'
  | 'api'
  | 'atlas_tools'
  | 'lti'
  | 'xapi'
  | 'credly'
  | 'accredible'
  | 'openbadges'
  | 'sso'
  | 'scim'

export type IntegrationStates = Partial<Record<IntegrationKey, IntegrationState>>

interface Gate {
  loading: boolean
  reason?: 'plan' | 'disabled'
  requiredPlan: PlanLevel | null
}

interface Query {
  isLoading: boolean
  isError: boolean
  error?: unknown
}

/** What a closed gate, a pending read or a failed one means; null when the
 *  integration can report its own state. */
export function blockedState(gate: Gate, allowed: boolean, query: Query, fallbackPlan: PlanLevel): IntegrationState | null {
  if (gate.loading) return { status: 'loading' }
  if (gate.reason === 'plan') return { status: 'locked', requiredPlan: gate.requiredPlan ?? fallbackPlan }
  if (gate.reason === 'disabled') return { status: 'disabled' }
  if (!allowed) return { status: 'admin_only' }
  if (query.isLoading) return { status: 'loading' }
  if (query.isError) return { status: (query.error as { status?: number } | null)?.status === 403 ? 'admin_only' : 'error' }
  return null
}

export const countState = (count: number): IntegrationState => (count > 0 ? { status: 'on', count } : { status: 'off' })

/** Whether an API token still works: switched on and not past its end date. */
export function isLiveToken(token: { is_active: boolean; expires_at?: string | null }, now = Date.now()): boolean {
  if (!token.is_active) return false
  if (!token.expires_at) return true
  // An end date nobody can read counts as passed, as it does for the API.
  return Date.parse(token.expires_at) > now
}

/** What the "Connected" filter keeps: what is connected, and what isn't known
 *  yet or couldn't be read, so the list never says "nothing" without knowing. */
export const isMaybeConnected = ({ status }: IntegrationState) =>
  status === 'on' || status === 'attention' || status === 'loading' || status === 'error'
