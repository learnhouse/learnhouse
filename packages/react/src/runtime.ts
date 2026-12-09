// Module-level instance settings read by the web app's config getters
// (see shims/config.ts). Set by <LearnHouseProvider> before its children render.
export const runtime = {
  backendUrl: '',
  apiUrl: '',
  /** The LearnHouse site (not the API): where Library resources are linked and framed from. */
  siteUrl: null as string | null,
  config: {} as Record<string, string>,
}

/** A site URL as an origin plus path, no trailing slash; null unless http(s). */
export function normalizeSiteUrl(siteUrl: string | null | undefined): string | null {
  if (!siteUrl) return null
  try {
    const url = new URL(siteUrl)
    if (url.protocol !== 'https:' && url.protocol !== 'http:') return null
    return `${url.origin}${url.pathname}`.replace(/\/+$/, '')
  } catch {
    return null
  }
}

export function configureRuntime(baseUrl: string, mediaUrl?: string, siteUrl?: string | null) {
  const backend = baseUrl.replace(/\/+$/, '')
  runtime.backendUrl = backend
  runtime.apiUrl = `${backend}/api/v1`
  runtime.siteUrl = normalizeSiteUrl(siteUrl)
  runtime.config = {
    NEXT_PUBLIC_LEARNHOUSE_BACKEND_URL: `${backend}/`,
    ...(mediaUrl ? { NEXT_PUBLIC_LEARNHOUSE_MEDIA_URL: mediaUrl } : {}),
  }
}
