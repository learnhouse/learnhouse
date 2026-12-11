/**
 * Goal: prove the assignments LIST dashboard (/dash/assignments) works: search
 * narrows by title, the Published/Drafts status filters segment assignments,
 * and each card exposes its Editor link and a Submissions panel. Uses the shared admin
 * session (storageState) so it adds no logins.
 */
import { test, expect } from '../../../core/fixtures'
import { ADMIN_STATE } from '../../../core/sharedAuth'
import { login, getOrg, seedAssignment, setPublished, TaskContents, Org } from '../api'
import { ADMIN_EMAIL, ADMIN_PASSWORD, BASE_URL, uniqueSuffix } from '../../../core/instance'

test.use({ storageState: ADMIN_STATE })

const suffix = uniqueSuffix()
const PUBLISHED_TITLE = `E2E List Published ${suffix}`
const DRAFT_TITLE = `E2E List Draft ${suffix}`

test.beforeAll(async () => {
  const token = await login(ADMIN_EMAIL, ADMIN_PASSWORD)
  const org: Org = await getOrg()
  const shortTask = {
    title: 'Q',
    assignment_type: 'SHORT_ANSWER' as const,
    contents: TaskContents.shortAnswer(['x'], 'exact'),
  }
  // One published, one draft, with distinct unique titles so the list is deterministic
  // even though the org already contains many assignments from other specs.
  await seedAssignment(token, org, {
    courseName: `E2E List Course ${suffix}`,
    assignmentTitle: PUBLISHED_TITLE,
    tasks: [shortTask],
  })
  const draft = await seedAssignment(token, org, {
    courseName: `E2E List Course ${suffix}`,
    assignmentTitle: DRAFT_TITLE,
    tasks: [shortTask],
  })
  await setPublished(token, draft.assignmentUuid, false)
})

test('assignments list supports search, status filters, and per-card links', async ({ page }) => {
  await page.goto(`${BASE_URL}/dash/assignments`)
  await expect(page.getByPlaceholder('Search assignments by name or description...')).toBeVisible({
    timeout: 20_000,
  })

  // Search narrows to just our two seeded assignments (shared unique suffix).
  await page.getByPlaceholder('Search assignments by name or description...').fill(suffix)
  await expect(page.getByRole('link', { name: PUBLISHED_TITLE })).toBeVisible()
  await expect(page.getByRole('link', { name: DRAFT_TITLE })).toBeVisible()

  // Each card links to its Editor and opens its Submissions: the Submissions
  // control expands an inline panel whose "Open full view" link goes to the
  // submissions subpage.
  const card = page.getByRole('listitem').filter({ has: page.getByRole('link', { name: PUBLISHED_TITLE }) })
  await expect(card.getByRole('link', { name: 'Editor' })).toHaveAttribute('href', /subpage=editor/)
  const submissions = card.getByRole('button', { name: /^Submissions/ })
  await submissions.click()
  await expect(submissions).toHaveAttribute('aria-expanded', 'true')
  await expect(card.getByRole('link', { name: 'Open full view' })).toHaveAttribute('href', /subpage=submissions/)

  // The status filter is a tab strip ("Published N", "Drafts N").
  const status = page.getByRole('tablist', { name: 'Status' })

  // Published filter → only the published one (within our search scope).
  await status.getByRole('tab', { name: /^Published/ }).click()
  await expect(page.getByRole('link', { name: PUBLISHED_TITLE })).toBeVisible()
  await expect(page.getByRole('link', { name: DRAFT_TITLE })).toHaveCount(0)

  // Drafts filter → only the draft one.
  await status.getByRole('tab', { name: /^Drafts/ }).click()
  await expect(page.getByRole('link', { name: DRAFT_TITLE })).toBeVisible()
  await expect(page.getByRole('link', { name: PUBLISHED_TITLE })).toHaveCount(0)
})
