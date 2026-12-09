import { getUriWithOrg } from '@services/config/config'
import { resourceSiteBase } from '@/lib/library/resourceSite'

/*
 Route resolution for a Library resource, shared by the Resource activity and
 the Library editor block. Mirrors resourceHref's uuid-prefix handling.
*/

export type ResourceKind =
  | 'course'
  | 'podcast'
  | 'community'
  | 'board'
  | 'playground'
  | 'media'

/** The resource's own page, as a path on the org's site. `media` has none. */
export function resourcePath(kind: ResourceKind, resourceUuid: string): string | null {
  if (!resourceUuid) return null
  switch (kind) {
    case 'board':
      return `/board/${resourceUuid.replace('board_', '')}`
    case 'community':
      return `/community/${resourceUuid.replace('community_', '')}`
    case 'podcast':
      return `/podcast/${resourceUuid.replace('podcast_', '')}`
    case 'playground':
      // Playgrounds use the full prefixed uuid.
      return `/playground/${resourceUuid}`
    case 'course':
      return `/course/${resourceUuid.replace('course_', '')}`
    default:
      return null
  }
}

/**
 * Base internal route for a Library resource. Boards live at a top-level
 * chrome-free route; the other kinds live under the (withmenu) group (see
 * buildEmbedUrl for the chrome=none suppression used when embedding).
 * `media` has no page of its own; it is rendered by MediaViewer instead.
 */
export function buildResourceUrl(
  kind: ResourceKind,
  resourceUuid: string,
  orgslug: string
): string | null {
  const path = resourcePath(kind, resourceUuid)
  return path ? getUriWithOrg(orgslug, path) : null
}

// Boards already render chrome-free; the (withmenu) kinds need ?chrome=none.
export function buildEmbedUrl(kind: ResourceKind, baseUrl: string): string {
  if (kind === 'board') return baseUrl
  return baseUrl.includes('?') ? `${baseUrl}&chrome=none` : `${baseUrl}?chrome=none`
}

/**
 * Kinds with a page under /embed: the resource alone, no site chrome, that any
 * site may frame. They are things a learner takes in (a play, a podcast), so
 * framing them gives a framing site nothing to trick a signed-in visitor into.
 * Courses, communities and boards stay framable by this site only.
 */
export const EMBED_KINDS = ['playground', 'podcast'] as const
export type EmbedKind = (typeof EMBED_KINDS)[number]

export const isEmbedKind = (kind: string | null | undefined): kind is EmbedKind =>
  !!kind && (EMBED_KINDS as readonly string[]).includes(kind)

const EMBED_SEGMENT: Record<EmbedKind, string> = { playground: 'play', podcast: 'podcast' }

/** `/embed/{org}/play/{uuid}` and friends, or null for kinds without one. */
export function resourceEmbedPath(kind: ResourceKind, resourceUuid: string, orgslug: string): string | null {
  if (!isEmbedKind(kind) || !resourceUuid || !orgslug) return null
  const id = kind === 'podcast' ? resourceUuid.replace('podcast_', '') : resourceUuid
  return `/embed/${encodeURIComponent(orgslug)}/${EMBED_SEGMENT[kind]}/${encodeURIComponent(id)}`
}

/**
 * The page to show a resource inside a lesson, or null to show a card.
 * Play and podcast embeds work from any site; the other kinds only inside the
 * web app itself, as their own page without the site's menus.
 */
export function resourceFrameUrl(kind: ResourceKind, resourceUuid: string, orgslug: string): string | null {
  const site = resourceSiteBase()
  if (site === null || !orgslug) return null
  const embedPath = resourceEmbedPath(kind, resourceUuid, orgslug)
  if (embedPath) return `${site}${embedPath}`
  if (site !== '') return null
  const page = buildResourceUrl(kind, resourceUuid, orgslug)
  return page ? buildEmbedUrl(kind, page) : null
}

/** Where "Open" goes: the resource's page on the org's site, or null when unknown. */
export function resourceLinkUrl(kind: ResourceKind, resourceUuid: string, orgslug: string): string | null {
  const site = resourceSiteBase()
  if (site === null) return null
  if (site === '') return orgslug ? buildResourceUrl(kind, resourceUuid, orgslug) : null
  const path = resourcePath(kind, resourceUuid)
  return path ? `${site}${path}` : null
}
