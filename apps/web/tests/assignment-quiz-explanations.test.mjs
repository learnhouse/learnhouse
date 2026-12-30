import { afterEach, expect, mock, test } from 'bun:test'
import { Window } from 'happy-dom'

const win = new Window({ url: 'http://localhost/' })
Object.assign(globalThis, { window: win, document: win.document, IS_REACT_ACT_ENVIRONMENT: true })
const { createElement, act } = await import('react')
const { createRoot } = await import('react-dom/client')

let assignment, taskState, submissions, root, saveTask
const dispatch = () => {}
const update = mock(async () => ({ success: true }))
mock.module('@components/Contexts/Assignments/AssignmentContext', () => ({ useAssignments: () => assignment }))
mock.module('@components/Contexts/Assignments/AssignmentSubmissionContext', () => ({
  useAssignmentSubmission: () => submissions, useAssignmentTaskSubmissions: () => null,
}))
mock.module('@components/Contexts/Assignments/AssignmentsTaskContext', () => ({
  useAssignmentsTask: () => taskState, useAssignmentsTaskDispatch: () => dispatch,
}))
mock.module('@components/Contexts/LHSessionContext', () => ({ useLHSession: () => null }))
mock.module('@components/Objects/Activities/Assignment/AssignmentBoxUI', () => ({
  default: ({ children, saveFC }) => { saveTask = saveFC; return children },
}))
mock.module('@services/courses/assignments', () => ({
  updateAssignmentTask: update, getAssignmentTask: mock(), getAssignmentTaskSubmissionsUser: mock(),
  handleAssignmentTaskSubmission: mock(),
}))
mock.module('@/lib/i18n', () => ({ default: { t: (key) => key } }))
mock.module('@tanstack/react-query', () => ({ useQueryClient: () => ({}) }))
mock.module('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
mock.module('react-hot-toast', () => ({ default: { success() {} } }))
const { default: Quiz } = await import('../app/orgs/[orgslug]/dash/assignments/[assignmentuuid]/_components/TaskEditor/Subs/TaskTypes/TaskQuizObject.tsx')

async function mount(view, status, showAnswers, hasKey = true) {
  const questions = ['First', 'Second'].map((text, index) => ({
    questionUUID: 'q' + index, questionText: text, explanation: text + ' reason',
    options: ['Yes', 'No'].map((label, i) => ({
      text: label, optionUUID: 'o' + i, ...(hasKey ? { assigned_right_answer: i === 0 } : {}),
    })),
  }))
  const task = { assignment_task_uuid: 'task', contents: { questions } }
  taskState = { assignmentTask: task }
  assignment = {
    assignment_object: { assignment_uuid: 'assignment', show_correct_answers: showAnswers },
    assignment_tasks: [task],
  }
  submissions = [{ submission_status: status }]
  root = createRoot(document.body)
  await act(async () => root.render(createElement(Quiz, { view, assignmentTaskUUID: 'task' })))
}

afterEach(async () => { await act(async () => root.unmount()) })

test.each([
  ['hidden before grading', 'SUBMITTED', true, true, false],
  ['hidden when the teacher disables answer reveal', 'GRADED', false, true, false],
  ['hidden when the server withholds the key for retries', 'GRADED', true, false, false],
  ['shown with the released answer key', 'GRADED', true, true, true],
])('student feedback is %s', async (_scenario, status, reveal, hasKey, visible) => {
  await mount('student', status, reveal, hasKey)
  expect(document.body.textContent).toContain('First')
  for (const reason of ['First reason', 'Second reason']) {
    expect(document.body.textContent.includes(reason)).toBe(visible)
  }
})

test('a teacher can edit one explanation without changing another question', async () => {
  await mount('teacher')
  const fields = document.querySelectorAll('textarea[placeholder$="explanation_placeholder"]')
  expect(fields[1].value).toBe('Second reason')
  await act(async () => {
    Object.getOwnPropertyDescriptor(win.HTMLTextAreaElement.prototype, 'value').set.call(fields[1], 'Updated')
    fields[1].dispatchEvent(new win.Event('input', { bubbles: true }))
  })
  await act(async () => { await saveTask() })
  const { questions } = update.mock.calls[0][0].contents
  expect(questions.map((q) => q.explanation)).toEqual(['First reason', 'Updated'])
  expect(questions[1].options[0].assigned_right_answer).toBe(true)
})
