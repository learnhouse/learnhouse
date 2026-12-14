import { useEffect, useState } from 'react'

/**
 * Whether a document shows a Library resource other than a media file (a play,
 * a podcast, a course...). Those load from the LearnHouse site, at addresses
 * that carry the organization's slug.
 */
export function hasLibraryResource(doc: unknown): boolean {
  const stack: unknown[] = [doc]
  while (stack.length) {
    const node = stack.pop() as { type?: unknown; attrs?: any; content?: unknown } | null
    if (!node || typeof node !== 'object') continue
    if (node.type === 'blockLibrary' && node.attrs?.resourceUuid && node.attrs?.resourceType && node.attrs.resourceType !== 'media') {
      return true
    }
    if (Array.isArray(node.content)) stack.push(...node.content)
  }
  return false
}

/**
 * The organization's slug, looked up by uuid only when `enabled` (the
 * renderer otherwise never needs it), once per organization.
 */
export function useOrgSlug(client: any, orgUuid: string | undefined, enabled: boolean): string | null {
  const [slugs, setSlugs] = useState<Record<string, string>>({})
  const known = orgUuid ? slugs[orgUuid] : undefined

  useEffect(() => {
    if (!enabled || !client?.orgs?.getByUuid || !orgUuid || known) return
    let alive = true
    Promise.resolve(client.orgs.getByUuid(orgUuid))
      .then((org: any) => {
        if (alive && typeof org?.slug === 'string' && org.slug) setSlugs((s) => ({ ...s, [orgUuid]: org.slug }))
      })
      .catch(() => {
        /* no slug: resources show as cards */
      })
    return () => {
      alive = false
    }
  }, [enabled, client, orgUuid, known])

  return known ?? null
}
