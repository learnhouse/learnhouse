// Library resources (plays, podcasts, courses...) live on the LearnHouse site,
// never on the page that hosts the renderer: link and frame them from the
// provider's `siteUrl`, or show a plain card when there is none.
import { runtime } from '../runtime'

export function resourceSiteBase(): string | null {
  return runtime.siteUrl
}
