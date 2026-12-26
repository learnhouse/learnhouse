// The copyright notice shown in the app and written into its pages. The full
// text is in NOTICE at the root of the repository.

export const COPYRIGHT = '© 2022–present LearnHouse, Inc.'
export const LICENSE_URL = 'https://github.com/learnhouse/learnhouse/blob/main/LICENSE'
export const CONTRIBUTING_URL = 'https://github.com/learnhouse/learnhouse/blob/main/CONTRIBUTING.md'

/**
 * The notice for the page source. It covers the software only: what an
 * organization publishes stays its own. Enterprise builds have their own
 * license, so AGPL-3.0 is not named there.
 */
export function softwareNotice(mode?: string): string {
  const license = mode === 'ee' ? '' : ' Licensed under AGPL-3.0, without warranty.'
  return `LearnHouse software ${COPYRIGHT}${license} Page content belongs to its owner.`
}
