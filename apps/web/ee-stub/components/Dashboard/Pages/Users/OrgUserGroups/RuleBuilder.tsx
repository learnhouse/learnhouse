import type { Rules } from '@components/Dashboard/Pages/Users/OrgUserGroups/groupsApi'

// OSS stub: smart groups require Enterprise Edition.
export function emptyRules(): Rules {
  return { match: 'all', conditions: [] } as Rules
}

export default function RuleBuilder(_props: { value: Rules; onChange: (_rules: Rules) => void; groupId?: number }) {
  return null
}
