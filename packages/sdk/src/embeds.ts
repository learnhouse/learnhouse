/**
 * Addresses of LearnHouse embeds: pages that show one thing alone, with no
 * site menus, and that any site may put in an `<iframe>`. Pair them with
 * `<script src="{siteUrl}/embed.js" async>` and an iframe carrying
 * `data-learnhouse-embed` to have the iframe follow its content's height.
 */

/** Resources that have an embed of their own. */
export type EmbeddableResource = 'play' | 'podcast'

export interface ResourceEmbedInput {
  /** The LearnHouse site (not the API), e.g. `https://learn.acme.com`. */
  siteUrl: string
  /** Slug of the organization the resource belongs to. */
  orgSlug: string
  kind: EmbeddableResource
  /** `playground_...` for a play, `podcast_...` (or the bare id) for a podcast. */
  uuid: string
}

export interface ActivityEmbedInput {
  siteUrl: string
  orgSlug: string
  /** `course_...` or the bare id. */
  courseUuid: string
  /** `activity_...` or the bare id. */
  activityUuid: string
}

function site(siteUrl: string): string {
  const url = new URL(siteUrl)
  if (url.protocol !== 'https:' && url.protocol !== 'http:') {
    throw new Error('@learnhouse/sdk: siteUrl must be an http(s) URL')
  }
  return `${url.origin}${url.pathname}`.replace(/\/+$/, '')
}

const segment = (value: string) => encodeURIComponent(value)
const strip = (value: string, prefix: string) => (value.startsWith(prefix) ? value.slice(prefix.length) : value)

/** The embed of a play or a podcast: `{siteUrl}/embed/{org}/play/{uuid}`. */
export function resourceEmbedUrl({ siteUrl, orgSlug, kind, uuid }: ResourceEmbedInput): string {
  const id = kind === 'podcast' ? strip(uuid, 'podcast_') : uuid
  return `${site(siteUrl)}/embed/${segment(orgSlug)}/${kind}/${segment(id)}`
}

/** The embed of a course activity: `{siteUrl}/embed/{org}/course/{course}/activity/{activity}`. */
export function activityEmbedUrl({ siteUrl, orgSlug, courseUuid, activityUuid }: ActivityEmbedInput): string {
  return `${site(siteUrl)}/embed/${segment(orgSlug)}/course/${segment(strip(courseUuid, 'course_'))}/activity/${segment(strip(activityUuid, 'activity_'))}`
}
