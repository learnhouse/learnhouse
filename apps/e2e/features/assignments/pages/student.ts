/**
 * Page object for the student-facing assignment activity view.
 *
 * Drives the assignment exactly like a learner: answer each task, let the
 * answers autosave, submit for grading, and read the resulting grade.
 * Selectors match the 2.0 activity UI:
 *   - Quiz options are rows inside a `radiogroup` (pick one) or a `group`
 *     (select all that apply), each row a `radio` / `checkbox` whose name
 *     starts with its letter ("A", "B", …). The byline avatar also reads "A",
 *     so never match the letter as bare text.
 *   - Short answer  -> input placeholder "Type your answer..."
 *   - Number answer -> input placeholder "Enter a number..."
 *   - Form blank    -> the assignment's only <input> without a placeholder.
 *   - There is no "Save your progress" button: each task autosaves about a
 *     second after the last edit and shows "Unsaved changes" / "Saving…" /
 *     "Saved" under it. "Submit for grading" flushes pending saves anyway.
 *   - "Submit for grading" opens a confirm dialog with "Submit Assignment".
 *   - Once graded, the activity bar shows a "Graded <n>/100" status button
 *     (it also opens the result modal). Per-task cards show "<n>/100 points",
 *     so the overall grade must be read from that status button.
 */
import { Page, Locator, expect } from '@playwright/test'
import { BASE_URL } from '../../../core/instance'

export class AssignmentPage {
  constructor(private readonly page: Page) {}

  /** Open the student activity view. Pass bare UUIDs (no course_/activity_ prefix). */
  async open(bareCourseUuid: string, bareActivityUuid: string): Promise<void> {
    await this.page.goto(`${BASE_URL}/course/${bareCourseUuid}/activity/${bareActivityUuid}`)
    await expect(this.page.getByText('Assignment', { exact: true }).first()).toBeVisible({
      timeout: 20_000,
    })
  }

  /** The assignment body (excludes the top nav, which has its own search input). */
  private body(): Locator {
    return this.page.locator('main')
  }

  /**
   * Toggle a quiz option by its letter (e.g. "A"). Single-response questions
   * render `radio` rows (picking one replaces the previous pick); select-all
   * questions render `checkbox` rows. Asserts the row ends up selected.
   */
  async answerQuiz(optionLetter: string): Promise<void> {
    const name = new RegExp(`^${optionLetter}(\\s|$)`)
    const option = this.body()
      .getByRole('radio', { name })
      .or(this.body().getByRole('checkbox', { name }))
      .first()
    await option.click()
    await expect(option).toHaveAttribute('aria-checked', 'true')
  }

  /** Type into a short-answer task. */
  async answerShort(text: string): Promise<void> {
    await this.page.getByPlaceholder('Type your answer...').first().fill(text)
  }

  /** Type into a number-answer task. */
  async answerNumber(value: string): Promise<void> {
    await this.page.getByPlaceholder('Enter a number...').first().fill(value)
  }

  /** Fill a form-task blank (the only assignment input without a placeholder). */
  async answerForm(text: string, index = 0): Promise<void> {
    await this.body().locator('input:not([placeholder])').nth(index).fill(text)
  }

  /**
   * Upload a file for a FILE_SUBMISSION task. The "Submit File" button opens a
   * native file chooser; we satisfy it via Playwright's filechooser event
   * (mirrors the real user gesture; the component uploads on selection).
   */
  async uploadFile(filePath: string): Promise<void> {
    const [chooser] = await Promise.all([
      this.page.waitForEvent('filechooser'),
      this.body().getByRole('button', { name: 'Submit File' }).click(),
    ])
    await chooser.setFiles(filePath)
    // The file row reads "Uploaded" once the upload has finished; the task's
    // autosave then records it (see saveProgress).
    await expect(this.body().getByText('Uploaded', { exact: true }).first()).toBeVisible({
      timeout: 30_000,
    })
  }

  /**
   * Wait for every task's answer to be persisted. Answers autosave on their
   * own (there is no save button any more): each edited task shows
   * "Unsaved changes", then "Saving…", then "Saved" (or "Couldn't save,
   * retrying…" while a failed save backs off). Waiting for every non-"Saved"
   * state to clear means each answer reached the server before we submit.
   */
  async saveProgress(): Promise<void> {
    const pending = this.body().getByText(/^(Unsaved changes|Saving…|Couldn't save, retrying…)$/)
    await expect(pending).toHaveCount(0, { timeout: 15_000 })
  }

  /** Submit the whole assignment and confirm the dialog. */
  async submitForGrading(): Promise<void> {
    // The activity bar and the end-of-page card both carry this button.
    await this.body()
      .getByRole('button', { name: 'Submit for grading' })
      .filter({ visible: true })
      .first()
      .click()
    await this.confirmHandIn()
  }

  /**
   * Confirm the "Submit Assignment" dialog. Confirming first flushes every
   * unsaved answer, then POSTs the hand-in. The dialog closes right away while
   * the bar reads "Submitting…", so wait for the hand-in request itself and for
   * the bar to settle.
   */
  private async confirmHandIn(): Promise<void> {
    const confirm = this.page.getByRole('button', { name: 'Submit Assignment' })
    await expect(confirm).toBeVisible({ timeout: 10_000 })
    const handIn = this.page.waitForResponse(
      (r) =>
        r.request().method() === 'POST' &&
        /\/assignments\/[^/]+\/submissions$/.test(new URL(r.url()).pathname),
      { timeout: 30_000 },
    )
    await confirm.click()
    expect((await handIn).ok(), 'hand-in request succeeded').toBe(true)
    await expect(this.body().getByRole('status').filter({ hasText: 'Submitting…' })).toHaveCount(0, {
      timeout: 15_000,
    })
  }

  /**
   * Wait for the auto-grade result and assert the displayed score.
   * Returns the parsed numeric grade (out of 100).
   */
  async expectGraded(expectedGrade?: number): Promise<number> {
    // After submit the activity bar's status flips to "Graded <n>/100". Read
    // the overall grade there: every task card also shows "<n>/100 points".
    // Matched by text, not role: the result modal opens on its own and marks
    // the page behind it aria-hidden, which hides the button from getByRole.
    const status = this.body()
      .locator('button', { hasText: /Graded\s*\d+\/100/ })
      .filter({ visible: true })
      .first()
    await expect(status).toBeVisible({ timeout: 20_000 })
    const text = (await status.textContent()) || ''
    const m = text.match(/(\d+)\/100/)
    const grade = m ? parseInt(m[1], 10) : NaN
    if (expectedGrade !== undefined) {
      expect(grade).toBe(expectedGrade)
    }
    return grade
  }

  /**
   * Retry a graded assignment: click the result modal's "Try again", then
   * confirm in the follow-up dialog. Leaves the assignment re-answerable.
   */
  async retry(): Promise<void> {
    await this.page.getByRole('button', { name: 'Try again' }).first().click()
    const confirm = this.page
      .getByRole('dialog', { name: 'Dialog' })
      .getByRole('button', { name: 'Try again' })
    await confirm.click()
    await this.page.waitForTimeout(1500)
  }

  /** Wait until the submission is graded (status chip flips to "Graded …").
   * Use for non-numeric grading types where the score isn't shown as "n/100". */
  async waitGraded(): Promise<void> {
    await expect(this.page.getByText('Graded', { exact: false }).first()).toBeVisible({
      timeout: 20_000,
    })
  }

  /**
   * Hand in a formative assignment. The trigger reads "Hand in my work" rather
   * than "Submit for grading" (nothing downstream will grade it), but the
   * confirmation dialog is the same one.
   */
  async handIn(): Promise<void> {
    const trigger = this.body().getByText('Hand in my work')
    const count = await trigger.count()
    for (let i = 0; i < count; i++) {
      const btn = trigger.nth(i)
      if (await btn.isVisible().catch(() => false)) {
        await btn.click()
        break
      }
    }
    await this.confirmHandIn()
  }

  /** The "Handed in" status chip a formative assignment settles on. */
  async expectHandedIn(): Promise<void> {
    await expect(this.page.getByText('Handed in', { exact: true }).first()).toBeVisible({
      timeout: 20_000,
    })
  }

  /** The model answer is present but still withheld. */
  async expectSolutionLocked(): Promise<void> {
    await expect(this.body().getByText('Model answer locked').first()).toBeVisible({
      timeout: 20_000,
    })
  }

  /** The model answer is revealed; asserts the corrigé text is on screen. */
  async expectSolutionVisible(text: string): Promise<void> {
    await expect(this.body().getByText('Model answer', { exact: true }).first()).toBeVisible({
      timeout: 20_000,
    })
    await expect(this.body().getByText(text).first()).toBeVisible({ timeout: 20_000 })
  }

  /** A formative assignment must never show a score anywhere on the page. */
  async expectNoGradeShown(): Promise<void> {
    await expect(this.page.getByText(/\b\d+\/100\b/)).toHaveCount(0)
    await expect(this.page.getByText('Grading in progress', { exact: true })).toHaveCount(0)
  }

  /** Close the celebratory result modal if it is open. */
  async dismissResultModal(): Promise<void> {
    const close = this.page.getByRole('button', { name: 'Close' }).first()
    if (await close.isVisible().catch(() => false)) {
      await close.click().catch(() => {})
    }
  }
}
