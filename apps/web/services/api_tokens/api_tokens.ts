import { getAPIUrl } from '@services/config/config'
import {
  RequestBodyWithAuthHeader,
  getResponseMetadata,
  apiFetch,
} from '@services/utils/ts/requests'

// Types - API Token access is restricted to specific resources
export interface APITokenRights {
  courses: {
    action_create: boolean
    action_read: boolean
    action_read_own: boolean
    action_update: boolean
    action_update_own: boolean
    action_delete: boolean
    action_delete_own: boolean
  }
  activities: {
    action_create: boolean
    action_read: boolean
    action_update: boolean
    action_delete: boolean
  }
  // Headless assignments: create/read/update/delete covers authoring, tasks,
  // reading submissions & grades, and manual grading (grading = action_update).
  assignments: {
    action_create: boolean
    action_read: boolean
    action_update: boolean
    action_delete: boolean
  }
  coursechapters: {
    action_create: boolean
    action_read: boolean
    action_update: boolean
    action_delete: boolean
  }
  folders: {
    action_create: boolean
    action_read: boolean
    action_update: boolean
    action_delete: boolean
  }
  media: {
    action_create: boolean
    action_read: boolean
    action_update: boolean
    action_delete: boolean
  }
  certifications: {
    action_create: boolean
    action_read: boolean
    action_update: boolean
    action_delete: boolean
  }
  usergroups: {
    action_create: boolean
    action_read: boolean
    action_update: boolean
    action_delete: boolean
  }
  payments: {
    action_create: boolean
    action_read: boolean
    action_update: boolean
    action_delete: boolean
  }
  search: {
    action_read: boolean
  }
  // Admin API: user management and role assignment. Optional because tokens
  // created before these buckets existed don't carry them.
  users?: {
    action_create: boolean
    action_read: boolean
    action_update: boolean
    action_delete: boolean
  }
  roles?: {
    action_create: boolean
    action_read: boolean
    action_update: boolean
    action_delete: boolean
  }
  // Plays authoring API (plays, steps, rules, results, analytics, import).
  // `_own` = plays created by the token's creator. Optional: older tokens
  // don't carry it (their reads fall back to `courses` read).
  playgrounds?: {
    action_create: boolean
    action_read: boolean
    action_read_own?: boolean
    action_update: boolean
    action_update_own?: boolean
    action_delete: boolean
    action_delete_own?: boolean
  }
  // Newsletter API (lists, subscribers, segments, campaigns, automations,
  // settings). Optional: tokens created before newsletters don't carry it.
  newsletter?: {
    action_create: boolean
    action_read: boolean
    action_update: boolean
    action_delete: boolean
  }
  // CRM integrations (EE): read status, errors, mapping; update starts
  // syncs, retries and changes the mapping. Optional for older tokens.
  crm?: {
    action_read: boolean
    action_update: boolean
  }
  // Agent API (EE): read lists/reads agents and conversations, create starts
  // conversations and sends messages, delete removes conversations, update
  // lets the token approve risky actions itself. Optional for older tokens.
  agent?: {
    action_create: boolean
    action_read: boolean
    action_update: boolean
    action_delete: boolean
  }
  // Required training (EE): read status, create/delete assign and unassign,
  // update changes rules and exemptions. Optional for older tokens.
  training?: {
    action_create: boolean
    action_read: boolean
    action_update: boolean
    action_delete: boolean
  }
}

export interface APIToken {
  id: number
  token_uuid: string
  name: string
  description: string | null
  token_prefix: string
  org_id: number
  rights: APITokenRights | null
  created_by_user_id: number
  creation_date: string
  update_date: string
  last_used_at: string | null
  expires_at: string | null
  is_active: boolean
}

export interface APITokenCreateRequest {
  name: string
  description?: string | null
  rights?: APITokenRights | null
  expires_at?: string | null
}

export interface APITokenUpdateRequest {
  name?: string
  description?: string | null
  rights?: APITokenRights | null
  expires_at?: string | null
}

export interface APITokenCreatedResponse extends APIToken {
  token: string // The full token (only shown once!)
}

// Default rights template with all permissions disabled
export const getDefaultRights = (): APITokenRights => ({
  courses: {
    action_create: false,
    action_read: false,
    action_read_own: false,
    action_update: false,
    action_update_own: false,
    action_delete: false,
    action_delete_own: false,
  },
  activities: {
    action_create: false,
    action_read: false,
    action_update: false,
    action_delete: false,
  },
  assignments: {
    action_create: false,
    action_read: false,
    action_update: false,
    action_delete: false,
  },
  coursechapters: {
    action_create: false,
    action_read: false,
    action_update: false,
    action_delete: false,
  },
  folders: {
    action_create: false,
    action_read: false,
    action_update: false,
    action_delete: false,
  },
  media: {
    action_create: false,
    action_read: false,
    action_update: false,
    action_delete: false,
  },
  certifications: {
    action_create: false,
    action_read: false,
    action_update: false,
    action_delete: false,
  },
  usergroups: {
    action_create: false,
    action_read: false,
    action_update: false,
    action_delete: false,
  },
  payments: {
    action_create: false,
    action_read: false,
    action_update: false,
    action_delete: false,
  },
  search: {
    action_read: false,
  },
  users: {
    action_create: false,
    action_read: false,
    action_update: false,
    action_delete: false,
  },
  roles: {
    action_create: false,
    action_read: false,
    action_update: false,
    action_delete: false,
  },
  newsletter: {
    action_create: false,
    action_read: false,
    action_update: false,
    action_delete: false,
  },
  crm: {
    action_read: false,
    action_update: false,
  },
  agent: {
    action_create: false,
    action_read: false,
    action_update: false,
    action_delete: false,
  },
  training: {
    action_create: false,
    action_read: false,
    action_update: false,
    action_delete: false,
  },
})

// Full permissions template
export const getFullRights = (): APITokenRights => ({
  courses: {
    action_create: true,
    action_read: true,
    action_read_own: true,
    action_update: true,
    action_update_own: true,
    action_delete: true,
    action_delete_own: true,
  },
  activities: {
    action_create: true,
    action_read: true,
    action_update: true,
    action_delete: true,
  },
  assignments: {
    action_create: true,
    action_read: true,
    action_update: true,
    action_delete: true,
  },
  coursechapters: {
    action_create: true,
    action_read: true,
    action_update: true,
    action_delete: true,
  },
  folders: {
    action_create: true,
    action_read: true,
    action_update: true,
    action_delete: true,
  },
  media: {
    action_create: true,
    action_read: true,
    action_update: true,
    action_delete: true,
  },
  certifications: {
    action_create: true,
    action_read: true,
    action_update: true,
    action_delete: true,
  },
  usergroups: {
    action_create: true,
    action_read: true,
    action_update: true,
    action_delete: true,
  },
  payments: {
    action_create: true,
    action_read: true,
    action_update: true,
    action_delete: true,
  },
  search: {
    action_read: true,
  },
  users: {
    action_create: true,
    action_read: true,
    action_update: true,
    action_delete: true,
  },
  roles: {
    action_create: true,
    action_read: true,
    action_update: true,
    action_delete: true,
  },
  playgrounds: {
    action_create: true,
    action_read: true,
    action_read_own: true,
    action_update: true,
    action_update_own: true,
    action_delete: true,
    action_delete_own: true,
  },
  newsletter: {
    action_create: true,
    action_read: true,
    action_update: true,
    action_delete: true,
  },
  crm: {
    action_read: true,
    action_update: true,
  },
  agent: {
    // Self-approval (update) is left out of Full Access: a token that approves
    // its own risky actions has to be chosen under Custom.
    action_create: true,
    action_read: true,
    action_update: false,
    action_delete: true,
  },
  training: {
    action_create: true,
    action_read: true,
    action_update: true,
    action_delete: true,
  },
})

// Read-only permissions template
export const getReadOnlyRights = (): APITokenRights => ({
  courses: {
    action_create: false,
    action_read: true,
    action_read_own: true,
    action_update: false,
    action_update_own: false,
    action_delete: false,
    action_delete_own: false,
  },
  activities: {
    action_create: false,
    action_read: true,
    action_update: false,
    action_delete: false,
  },
  assignments: {
    action_create: false,
    action_read: true,
    action_update: false,
    action_delete: false,
  },
  coursechapters: {
    action_create: false,
    action_read: true,
    action_update: false,
    action_delete: false,
  },
  folders: {
    action_create: false,
    action_read: true,
    action_update: false,
    action_delete: false,
  },
  media: {
    action_create: false,
    action_read: true,
    action_update: false,
    action_delete: false,
  },
  certifications: {
    action_create: false,
    action_read: true,
    action_update: false,
    action_delete: false,
  },
  usergroups: {
    action_create: false,
    action_read: true,
    action_update: false,
    action_delete: false,
  },
  payments: {
    action_create: false,
    action_read: true,
    action_update: false,
    action_delete: false,
  },
  search: {
    action_read: true,
  },
  users: {
    action_create: false,
    action_read: true,
    action_update: false,
    action_delete: false,
  },
  roles: {
    action_create: false,
    action_read: true,
    action_update: false,
    action_delete: false,
  },
  playgrounds: {
    action_create: false,
    action_read: true,
    action_read_own: true,
    action_update: false,
    action_update_own: false,
    action_delete: false,
    action_delete_own: false,
  },
  newsletter: {
    action_create: false,
    action_read: true,
    action_update: false,
    action_delete: false,
  },
  crm: {
    action_read: true,
    action_update: false,
  },
  agent: {
    action_create: false,
    action_read: true,
    action_update: false,
    action_delete: false,
  },
  training: {
    action_create: false,
    action_read: true,
    action_update: false,
    action_delete: false,
  },
})

/**
 * List all API tokens for an organization
 */
export async function listAPITokens(
  orgId: number,
  accessToken: string
): Promise<APIToken[]> {
  const url = `${getAPIUrl()}orgs/${orgId}/api-tokens`
  return apiFetch(url, accessToken)
}

/**
 * Get a specific API token by UUID
 */
export async function getAPIToken(
  orgId: number,
  tokenUuid: string,
  accessToken: string
): Promise<APIToken> {
  const url = `${getAPIUrl()}orgs/${orgId}/api-tokens/${tokenUuid}`
  return apiFetch(url, accessToken)
}

/**
 * Create a new API token
 * Returns the full token value - this is the ONLY time it will be shown!
 */
export async function createAPIToken(
  orgId: number,
  data: APITokenCreateRequest,
  accessToken: string
) {
  const result = await fetch(
    `${getAPIUrl()}orgs/${orgId}/api-tokens`,
    RequestBodyWithAuthHeader('POST', data, null, accessToken)
  )
  const res = await getResponseMetadata(result)
  return res
}

/**
 * Update an API token
 */
export async function updateAPIToken(
  orgId: number,
  tokenUuid: string,
  data: APITokenUpdateRequest,
  accessToken: string
) {
  const result = await fetch(
    `${getAPIUrl()}orgs/${orgId}/api-tokens/${tokenUuid}`,
    RequestBodyWithAuthHeader('PUT', data, null, accessToken)
  )
  const res = await getResponseMetadata(result)
  return res
}

/**
 * Revoke an API token
 */
export async function revokeAPIToken(
  orgId: number,
  tokenUuid: string,
  accessToken: string
) {
  const result = await fetch(
    `${getAPIUrl()}orgs/${orgId}/api-tokens/${tokenUuid}`,
    RequestBodyWithAuthHeader('DELETE', null, null, accessToken)
  )
  const res = await getResponseMetadata(result)
  return res
}

/**
 * Regenerate an API token secret
 * Returns the new full token value - this is the ONLY time it will be shown!
 */
export async function regenerateAPIToken(
  orgId: number,
  tokenUuid: string,
  accessToken: string
) {
  const result = await fetch(
    `${getAPIUrl()}orgs/${orgId}/api-tokens/${tokenUuid}/regenerate`,
    RequestBodyWithAuthHeader('POST', null, null, accessToken)
  )
  const res = await getResponseMetadata(result)
  return res
}

/**
 * Fetch the OpenAPI specification scoped to API token routes.
 * The public /openapi.json only exists in development mode.
 */
export async function fetchOpenAPISpec(orgId: number, accessToken: string) {
  const response = await fetch(
    `${getAPIUrl()}orgs/${orgId}/api-tokens/openapi.json`,
    RequestBodyWithAuthHeader('GET', null, null, accessToken)
  )

  if (!response.ok) {
    throw new Error('Failed to fetch OpenAPI spec')
  }

  return response.json()
}
