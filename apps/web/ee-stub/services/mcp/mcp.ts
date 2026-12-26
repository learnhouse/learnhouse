// OSS stub: connecting AI apps requires Enterprise Edition.
export interface MCPConnection {
  grant_uuid: string
  client_name: string
  client_uri: string | null
  logo_uri: string | null
  scopes: string[]
  created_at: number
  last_used_at: number | null
  // The member lets this app publish here without asking each time.
  may_publish?: boolean
  user: {
    user_uuid: string
    username: string
    first_name: string | null
    last_name: string | null
    avatar_image: string | null
  }
  // Only in the member's own list: everything this connection covers.
  all_orgs?: boolean
  organizations?: { id: number; name: string; slug: string }[]
}

export interface MCPSettings {
  enabled: boolean
  server_enabled: boolean
  mcp_url: string
}

export async function getMCPSettings(_orgId: number, _accessToken: string): Promise<MCPSettings | null> {
  return null
}

export async function listMCPConnections(_orgId: number, _scope: 'org' | 'mine', _accessToken: string): Promise<MCPConnection[]> {
  return []
}
