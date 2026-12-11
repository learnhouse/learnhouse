/**
 * Page objects for the teacher's assignment dashboard (/dash/assignments/{uuid}).
 * Selectors match the 2.0 dashboard:
 *   - The page has a tab bar: General / Editor / Submissions / Peer review /
 *     Analytics, mirrored in ?subpage=. The header carries Preview and
 *     Publish / Unpublish.
 *   - General tab: the assignment settings form (it replaced the old "Edit"
 *     modal). Sub-tabs Details / Grading / Grading options / Model answer /
 *     AI grading; settings are switches inside labelled rows; edits show a
 *     docked "Save changes" bar until saved.
 *   - Submissions tab: stat cards "Total / To grade / Late / Graded" (each a
 *     filter), a "Status" tab strip ("All N", "Submitted N", "Late N",
 *     "Graded N"), the search box "Search by name or email...", and one row
 *     per learner showing their full name or @username (emails are not
 *     exposed to other users). Each row's "Evaluate" (or "Review" once
 *     graded) button exists twice, compact and desktop, one of them hidden.
 *   - The evaluate dialog ("Evaluate <name>"): per-task "Full" / "Half" /
 *     "Zero" shortcuts, a "Grade" number input + "Grade" apply button, an
 *     "Overall feedback" textbox, and "Finalize & Complete", "Set final
 *     grade", "Reject Assignment".
 */
import { Page, Locator, expect } from '@playwright/test'
import { BASE_URL } from '../../../core/instance'

/** Escape a label for use inside a RegExp. */
function escapeRe(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

export class TeacherSubmissionsPage {
  constructor(private readonly page: Page) {}

  /** Open the submissions subpage. Pass the BARE assignment uuid (no prefix). */
  async open(bareAssignmentUuid: string): Promise<void> {
    await this.page.goto(
      `${BASE_URL}/dash/assignments/${bareAssignmentUuid}?subpage=submissions`,
    )
    await expect(this.page.getByText('Total', { exact: true }).first()).toBeVisible({
      timeout: 20_000,
    })
  }

  /**
   * Read a stat card's count by its label. "To grade" counts submitted but
   * not yet graded work (SUBMITTED + LATE).
   */
  async statCount(label: 'Total' | 'To grade' | 'Late' | 'Graded'): Promise<number> {
    // Each stat card is a label paragraph followed by a count paragraph.
    const value = this.page
      .locator('p', { hasText: new RegExp(`^${label}$`) })
      .first()
      .locator('xpath=following-sibling::p[1]')
    const txt = (await value.textContent().catch(() => '')) || ''
    return parseInt(txt.trim() || '0', 10)
  }

  /** Click a tab of the "Status" filter strip (e.g. "Submitted"). */
  async filter(status: 'All' | 'Late' | 'Submitted' | 'Graded'): Promise<void> {
    const tab = this.page
      .getByRole('tablist', { name: 'Status' })
      .getByRole('tab', { name: new RegExp(`^${status}\\s*\\d*$`) })
    await tab.click()
    await expect(tab).toHaveAttribute('aria-selected', 'true')
  }

  async search(text: string): Promise<void> {
    await this.page.getByPlaceholder('Search by name or email...').fill(text)
    await this.page.waitForTimeout(400)
  }

  /** The visible per-row action buttons ("Evaluate", or "Review" once graded). */
  private rowActions(): Locator {
    return this.page
      .getByRole('button', { name: /^(Evaluate|Review)$/ })
      .filter({ visible: true })
  }

  /** Number of submission rows currently shown. */
  async rowCount(): Promise<number> {
    return this.rowActions().count()
  }

  /**
   * A learner's row label as the list shows it. The list never shows emails
   * (the user API withholds them), only the full name or "@username".
   */
  row(username: string): Locator {
    return this.page.getByText(`@${username}`, { exact: true })
  }

  /** Whether a submission row for the given learner username is visible (waited). */
  async hasStudent(username: string): Promise<boolean> {
    try {
      await this.row(username).first().waitFor({ state: 'visible', timeout: 5000 })
      return true
    } catch {
      return false
    }
  }

  /** Open the grading modal for the first (or only) submission row. */
  async evaluateFirst(): Promise<GradingModal> {
    await this.rowActions().first().click()
    const dialog = this.page.getByRole('dialog', { name: /^Evaluate / })
    await expect(dialog).toBeVisible({ timeout: 15_000 })
    return new GradingModal(this.page, dialog)
  }
}

/** The General tab's settings sub-tabs. */
type GeneralSection = 'Details' | 'Grading' | 'Grading options' | 'Model answer'

/**
 * Page object for the assignment authoring surfaces: the Editor tab (tasks)
 * and the General tab (settings), plus the header's publish toggle.
 */
export class AssignmentEditorPage {
  constructor(private readonly page: Page) {}

  /** The task list column's "Add Task" button (an empty editor shows a second one). */
  private addTaskButton(): Locator {
    return this.page.getByRole('complementary').getByRole('button', { name: 'Add Task' })
  }

  async open(bareAssignmentUuid: string): Promise<void> {
    await this.page.goto(
      `${BASE_URL}/dash/assignments/${bareAssignmentUuid}?subpage=editor`,
    )
    await expect(this.addTaskButton()).toBeVisible({ timeout: 20_000 })
  }

  /** Switch the dashboard tab bar to the given tab. */
  private async openTab(name: 'General' | 'Editor'): Promise<void> {
    const tab = this.page.getByRole('tab', { name, exact: true })
    await tab.click()
    await expect(tab).toHaveAttribute('aria-selected', 'true')
  }

  /** Open one sub-tab of the General settings form. */
  async openGeneral(section: GeneralSection = 'Details'): Promise<void> {
    await this.openTab('General')
    // A sub-tab's name gains "Unsaved changes" while its section is dirty.
    const tab = this.page
      .getByRole('tablist', { name: 'Details' })
      .getByRole('tab', { name: new RegExp(`^${escapeRe(section)}(\\s*Unsaved changes)?$`) })
    await tab.click()
    await expect(tab).toHaveAttribute('aria-selected', 'true')
  }

  /** The on/off switch of a settings row, found by the row's title. */
  settingSwitch(title: string): Locator {
    return this.page
      .getByText(title, { exact: true })
      .locator('xpath=ancestor::div[.//button[@role="switch"]][1]')
      .getByRole('switch')
  }

  /** Flip a settings switch and check it actually changed state. */
  async toggleSetting(title: string): Promise<void> {
    const sw = this.settingSwitch(title)
    const before = await sw.getAttribute('aria-checked')
    await sw.click()
    await expect(sw).toHaveAttribute('aria-checked', before === 'true' ? 'false' : 'true')
  }

  /** Save the General form through its docked bar and wait for it to settle. */
  async saveGeneral(): Promise<void> {
    const save = this.page.getByRole('button', { name: 'Save changes' })
    await Promise.all([
      this.page.waitForResponse(
        (r) => /\/assignments\/assignment_[^/]+$/.test(new URL(r.url()).pathname) && r.request().method() === 'PUT',
        { timeout: 15_000 },
      ),
      save.click(),
    ])
    // The bar disappears once the saved values are reloaded into the form.
    await expect(save).toBeHidden({ timeout: 15_000 })
  }

  /** Pick a grading type on General > Grading, and save. */
  async editGradingType(
    type: 'Alphabet' | 'Numeric' | 'Percentage' | 'Pass / Fail' | 'GPA Scale',
  ): Promise<void> {
    await this.openGeneral('Grading')
    const option = this.page
      .getByRole('radiogroup')
      .getByRole('radio', { name: new RegExp(escapeRe(type)) })
    await option.click()
    await expect(option).toHaveAttribute('aria-checked', 'true')
    await this.saveGeneral()
  }

  /**
   * Turn the assignment into a formative one through the General settings:
   * switch on "Formative (no grading)", write the model answer, and choose when
   * it unlocks. Drives the real form rather than the API so the spec proves the
   * authoring surface works, not just the endpoint behind it.
   */
  async configureFormative(opts: {
    solution: string
    reveal?: 'Never' | 'On hand-in' | 'After grading'
    /** Hold on the model-answer section before saving (for a recorded demo). */
    showCorrigeFor?: number
  }): Promise<void> {
    await this.openGeneral('Grading')
    await this.toggleSetting('Formative (no grading)')

    await this.openGeneral('Model answer')
    await this.page
      .getByPlaceholder('Write the worked solution learners should compare their work against…')
      .fill(opts.solution)

    const reveal = this.page.getByRole('radio', { name: new RegExp(`^${escapeRe(opts.reveal ?? 'On hand-in')}`) })
    await reveal.click()
    await expect(reveal).toHaveAttribute('aria-checked', 'true')

    if (opts.showCorrigeFor) {
      await this.page.waitForTimeout(opts.showCorrigeFor)
    }

    await this.saveGeneral()
  }

  /** Header toggle: unpublish, and wait for it to flip to "Publish". */
  async unpublish(): Promise<void> {
    await this.page.getByRole('button', { name: 'Unpublish', exact: true }).click()
    await expect(this.page.getByRole('button', { name: 'Publish', exact: true })).toBeVisible({
      timeout: 15_000,
    })
  }

  /** Header toggle: publish, and wait for it to flip to "Unpublish". */
  async publish(): Promise<void> {
    await this.page.getByRole('button', { name: 'Publish', exact: true }).click()
    await expect(this.page.getByRole('button', { name: 'Unpublish', exact: true })).toBeVisible({
      timeout: 15_000,
    })
  }

  /** Add a task of the given type via the "Add Task" modal (Editor tab). */
  async addTask(
    type: 'Quiz' | 'File submission' | 'Form' | 'Code' | 'Short answer' | 'Number answer',
  ): Promise<void> {
    if (!(await this.addTaskButton().isVisible().catch(() => false))) {
      await this.openTab('Editor')
    }
    await this.addTaskButton().click()
    const dialog = this.page.getByRole('dialog', { name: 'Add an Assignment Task' })
    await expect(dialog).toBeVisible({ timeout: 15_000 })
    await dialog.getByRole('button', { name: new RegExp(`^${type}`) }).click()
    await this.page.waitForTimeout(800)
  }
}

export class GradingModal {
  constructor(private readonly page: Page, private readonly dialog: Locator) {}

  /**
   * Click a control and wait for the API call it triggers to come back OK.
   * Waiting on the request (rather than network idle, which this app rarely
   * reaches) means the next step never reads or sums stale state.
   */
  private async clickAndAwait(
    control: Locator,
    method: string,
    path: RegExp,
    what: string,
  ): Promise<void> {
    const response = this.page.waitForResponse(
      (r) => r.request().method() === method && path.test(new URL(r.url()).pathname),
      { timeout: 15_000 },
    )
    await control.click()
    expect((await response).ok(), `${what} request succeeded`).toBe(true)
  }

  /** Apply the per-task "Grade" button and wait for the save to persist. */
  private async applyTaskGrade(): Promise<void> {
    // The per-task grade is saved when "Grade" is clicked; wait for that request
    // so it persists BEFORE we finalize (otherwise finalize sums a stale grade).
    await Promise.all([
      this.page
        .waitForResponse(
          (r) => r.url().includes('/submissions') && ['PUT', 'POST'].includes(r.request().method()),
          { timeout: 10_000 },
        )
        .catch(() => null),
      this.dialog.getByRole('button', { name: 'Grade', exact: true }).first().click(),
    ])
    await this.page.waitForTimeout(400)
  }

  /** Set the first task's grade using the Full / Half / Zero shortcut, then apply. */
  async gradeFirstTask(level: 'Full' | 'Half' | 'Zero'): Promise<void> {
    await this.dialog.getByRole('button', { name: level, exact: true }).first().click()
    await this.applyTaskGrade()
  }

  /** Set the first task's grade to a custom numeric value via the "Grade" input, then apply. */
  async gradeFirstTaskNumeric(value: number): Promise<void> {
    await this.dialog.getByRole('spinbutton', { name: 'Grade' }).first().fill(String(value))
    await this.applyTaskGrade()
  }

  async setOverallFeedback(text: string): Promise<void> {
    await this.dialog.getByRole('textbox', { name: /Overall feedback/ }).fill(text)
  }

  /** "Set final grade": computes and stores the final grade (POST .../grade). */
  async setFinalGrade(): Promise<void> {
    await this.clickAndAwait(
      this.dialog.getByRole('button', { name: 'Set final grade' }),
      'POST',
      /\/submissions\/[^/]+\/grade$/,
      'final grade',
    )
  }

  /** "Finalize & Complete": stores the final grade, then marks the activity done. */
  async finalizeAndComplete(): Promise<void> {
    await this.clickAndAwait(
      this.dialog.getByRole('button', { name: 'Finalize & Complete' }),
      'POST',
      /\/submissions\/[^/]+\/done$/,
      'finalize',
    )
  }

  async reject(): Promise<void> {
    await this.dialog.getByRole('button', { name: 'Reject Assignment' }).click()
    // A confirmation dialog (titled "Dialog") appears with its own confirm button.
    const confirm = this.page
      .getByRole('dialog', { name: 'Dialog' })
      .getByRole('button', { name: 'Reject Assignment' })
    await this.clickAndAwait(confirm, 'DELETE', /\/submissions\/[^/]+$/, 'reject')
  }
}
