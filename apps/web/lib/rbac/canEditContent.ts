export type ContentKind = 'courses' | 'podcasts'

type WithAuthors = {
  authors?: Array<{ user?: { user_uuid: string } | null; authorship?: string; authorship_status?: string }> | null
}

/**
 * Whether someone can edit an item of a dashboard list: their role in this
 * organization edits everything of that kind, or they are one of its authors
 * (a Reporter is credited, but only reads).
 * A list can also hold items shared with their group, which they only read.
 * For showing the right actions; the API checks again.
 */
export function canEditContent(session: any, orgUuid: string | undefined, kind: ContentKind, item: WithAuthors): boolean {
  const roles = session?.roles
  if (
    Array.isArray(roles) &&
    roles.some((r: any) => r.org?.org_uuid === orgUuid && r.role?.rights?.[kind]?.action_update === true)
  ) {
    return true
  }
  const me = session?.user?.user_uuid
  return (
    !!me &&
    !!item.authors?.some(
      (a) => a.user?.user_uuid === me && a.authorship !== 'REPORTER' && (a.authorship_status ?? 'ACTIVE') === 'ACTIVE'
    )
  )
}
