/**
 * Goal: prove the grading-option TOGGLES on the General tab persist: turning
 * on "Block copy & paste" and "Allow retries" and turning off "Automatic
 * grading" is saved to the assignment (verified via API). Uses the shared
 * admin session.
 */
import { test, expect } from '../../../core/fixtures'
import { ADMIN_STATE } from '../../../core/sharedAuth'
import { login, getOrg, seedAssignment, getAssignment, TaskContents, Org } from '../api'
import { ADMIN_EMAIL, ADMIN_PASSWORD } from '../../../core/instance'
import { AssignmentEditorPage } from '../pages/teacher'

test.use({ storageState: ADMIN_STATE })

let bare: string
let assignmentUuid: string
let token: string

test.beforeAll(async () => {
  token = await login(ADMIN_EMAIL, ADMIN_PASSWORD)
  const org: Org = await getOrg()
  const seeded = await seedAssignment(token, org, {
    courseName: 'E2E Toggles Course',
    assignmentTitle: 'Toggles Assignment',
    autoGrading: true, // starts ON so we can turn it OFF
    tasks: [
      { title: 'Q', assignment_type: 'SHORT_ANSWER', contents: TaskContents.shortAnswer(['x'], 'exact') },
    ],
  })
  assignmentUuid = seeded.assignmentUuid
  bare = assignmentUuid.replace(/^assignment_/, '')
})

test('General-tab toggles for anti-paste, auto-grading and retries persist', async ({ page }) => {
  // Baseline.
  const before = await getAssignment(token, assignmentUuid)
  expect(before.auto_grading).toBe(true)
  expect(before.anti_copy_paste).toBe(false)
  expect(before.allow_retries).toBe(false)

  // The settings live on the General tab (the old Edit modal is gone):
  // "Grading options" holds one switch per option.
  const editor = new AssignmentEditorPage(page)
  await editor.open(bare)
  await editor.openGeneral('Grading options')

  await editor.toggleSetting('Automatic grading') // ON → OFF
  await editor.toggleSetting('Block copy & paste') // OFF → ON
  await editor.toggleSetting('Allow retries') // OFF → ON

  await editor.saveGeneral()

  // All three flips persisted.
  const after = await getAssignment(token, assignmentUuid)
  expect(after.auto_grading).toBe(false)
  expect(after.anti_copy_paste).toBe(true)
  expect(after.allow_retries).toBe(true)
})
