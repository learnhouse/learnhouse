/*
 Where the pages of Library resources live, as seen from the code that shows
 them. Inside the web app they are on this same site, so links and frames use
 paths. @learnhouse/react swaps this module for one that answers with the
 site URL given to its provider (or null when it has none).
*/

/** The site that serves resource pages: '' for this same site, null when unknown. */
export function resourceSiteBase(): string | null {
  return ''
}
