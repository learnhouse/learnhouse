import { afterEach, beforeEach, expect, mock, test } from 'bun:test'
import { Window } from 'happy-dom'

const win = new Window({ url: 'http://localhost/' })
Object.assign(globalThis, { window: win, document: win.document, sessionStorage: win.sessionStorage, IS_REACT_ACT_ENVIRONMENT: true })
const { createElement, act } = await import('react')
const { createRoot } = await import('react-dom/client')

const realFetch = globalThis.fetch
const toasts = { success: mock(), error: mock() }
const dispatch = mock()
const track = mock()
let taskState
mock.module('@components/Contexts/Assignments/AssignmentContext', () => ({
  useAssignments: () => ({ assignment_object: { assignment_uuid: 'assignment_1' }, assignment_tasks: [] }),
}))
mock.module('@components/Contexts/Assignments/AssignmentsTaskContext', () => ({
  useAssignmentsTask: () => taskState, useAssignmentsTaskDispatch: () => dispatch,
}))
mock.module('@components/Contexts/LHSessionContext', () => ({
  useLHSession: () => ({ data: { tokens: { access_token: 'token' } } }),
}))
mock.module('@components/Contexts/OrgContext', () => ({ useOrg: () => null }))
mock.module('@services/analytics', () => ({
  useLHAnalytics: () => ({ track }), AnalyticsEvent: { AssignmentTaskCreated: 'created' },
}))
mock.module('@components/Objects/StyledElements/ConfirmationModal/ConfirmationModal', () => ({
  default: ({ functionToExecute }) => createElement('button', { type: 'button', id: 'delete', onClick: functionToExecute }),
}))
mock.module('../app/orgs/[orgslug]/dash/assignments/[assignmentuuid]/_components/Tasks', () => ({
  TASK_TYPE_META: { QUIZ: { label: 'Quiz', Icon: () => null } }, TaskCreateActions: () => null,
}))
mock.module('next/dynamic', () => ({ default: () => () => null }))
mock.module('@tanstack/react-query', () => ({
  useQueryClient: () => ({ invalidateQueries() {}, getQueryData: () => [] }),
}))
mock.module('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
mock.module('react-hot-toast', () => ({ default: Object.assign(() => {}, toasts) }))

const dir = '../app/orgs/[orgslug]/dash/assignments/[assignmentuuid]/_components/'
const { default: NewTaskModal } = await import(dir + 'Modals/NewTaskModal.tsx')
const { default: TaskEditor } = await import(dir + 'TaskEditor/TaskEditor.tsx')

const refused = () => Response.json({ detail: 'Permission denied' }, { status: 403 })
const crashed = () => new Response('<html>Bad Gateway</html>', { status: 502 })
const offline = () => { throw new TypeError('Failed to fetch') }
const failures = [
  ['refused', refused, () => 'Permission denied'],
  ['met with a server crash', crashed, (generic) => generic],
  ['never sent', offline, (generic) => generic],
]
const answer = (make) => { globalThis.fetch = mock(async () => make()) }

let root
const render = (element) => act(async () => root.render(element))
const task = (over = {}) => ({
  assignment_task_uuid: 'task_1', assignment_type: 'QUIZ', title: 'Untitled Task', description: '', hint: '', ...over,
})
const titleInput = () => document.querySelector('input[type="text"]')
const editTitle = async (value) => {
  const input = titleInput()
  await act(async () => {
    Object.getOwnPropertyDescriptor(win.HTMLInputElement.prototype, 'value').set.call(input, value)
    input.dispatchEvent(new win.Event('input', { bubbles: true }))
  })
  await act(async () => { input.dispatchEvent(new win.FocusEvent('focusout', { bubbles: true })) })
}
const savedTick = () => document.querySelector('.text-emerald-600')

beforeEach(() => {
  for (const fn of [toasts.success, toasts.error, dispatch, track]) fn.mockClear()
  taskState = { assignmentTask: task() }
  const host = document.body.appendChild(document.createElement('div'))
  root = createRoot(host)
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.innerHTML = ''
  globalThis.fetch = realFetch
})

test.each(failures)('a new task that is %s keeps the picker open and says so', async (_name, response, message) => {
  answer(response)
  const closeModal = mock()
  await render(createElement(NewTaskModal, { closeModal, assignment_uuid: 'assignment_1' }))
  await act(async () => { document.querySelector('button').click() })
  expect(toasts.error.mock.calls).toEqual([[message('dashboard.assignments.editor.toasts.task_save_error')]])
  expect(toasts.success).not.toHaveBeenCalled()
  expect(track).not.toHaveBeenCalled()
  expect(closeModal).not.toHaveBeenCalled()
  expect(document.querySelector('button').disabled).toBe(false)
})

test('a double click creates one task, then opens it', async () => {
  let respond
  globalThis.fetch = mock(() => new Promise((resolve) => { respond = resolve }))
  const closeModal = mock()
  await render(createElement(NewTaskModal, { closeModal, assignment_uuid: 'assignment_1' }))
  await act(async () => { document.querySelector('button').click() })
  await act(async () => { document.querySelector('button').click() })
  expect(globalThis.fetch).toHaveBeenCalledTimes(1)
  await act(async () => { respond(Response.json({ assignment_task_uuid: 'task_2' })) })
  expect(dispatch).toHaveBeenCalledWith({ type: 'setSelectedAssignmentTaskUUID', payload: 'task_2' })
  expect(toasts.success).toHaveBeenCalledTimes(1)
  expect(closeModal).toHaveBeenCalledWith(false)
})

test.each(failures)('a task delete that is %s keeps the task open', async (_name, response, message) => {
  answer(response)
  await render(createElement(TaskEditor))
  await act(async () => { document.querySelector('#delete').click() })
  expect(toasts.error.mock.calls).toEqual([[message('dashboard.assignments.editor.toasts.task_delete_error')]])
  expect(toasts.success).not.toHaveBeenCalled()
  expect(dispatch).not.toHaveBeenCalled()
})

test.each([
  ['deleted now', () => Response.json({ message: 'Assignment Task deleted' })],
  ['already deleted elsewhere', () => Response.json({ detail: 'Assignment Task not found' }, { status: 404 })],
])('a task %s leaves the editor', async (_name, response) => {
  answer(response)
  await render(createElement(TaskEditor))
  await act(async () => { document.querySelector('#delete').click() })
  expect(toasts.success).toHaveBeenCalledTimes(1)
  expect(dispatch.mock.calls[0][0].payload.selectedAssignmentTaskUUID).toBeNull()
})

test.each(failures)('a title save that is %s shows no tick and keeps the text', async (_name, response, message) => {
  answer(response)
  await render(createElement(TaskEditor))
  await editTitle('Cells and tissues')
  expect(toasts.error.mock.calls).toEqual([[message('dashboard.assignments.editor.toasts.task_update_error')]])
  expect(savedTick()).toBeNull()
  expect(dispatch).not.toHaveBeenCalled()
  expect(titleInput().value).toBe('Cells and tissues')
  expect(titleInput().disabled).toBe(false)
})

test('a failed save right after a good one does not keep the earlier tick', async () => {
  await render(createElement(TaskEditor))
  answer(() => Response.json({}))
  await editTitle('Cells')
  expect(savedTick()).not.toBeNull()
  answer(refused)
  await editTitle('Cells and tissues')
  expect(savedTick()).toBeNull()
})

test('text that failed to save does not carry over to another task', async () => {
  answer(refused)
  await render(createElement(TaskEditor))
  await editTitle('Cells and tissues')
  taskState = { assignmentTask: task({ assignment_task_uuid: 'task_2' }) }
  await render(createElement(TaskEditor, { page: 'again' }))
  expect(titleInput().value).toBe('Untitled Task')
})

test('a reference file upload that never got through stops loading', async () => {
  answer(offline)
  await render(createElement(TaskEditor))
  const input = document.querySelector('input[type="file"]')
  Object.defineProperty(input, 'files', { value: [new Blob(['x'])] })
  await act(async () => { input.dispatchEvent(new win.Event('change', { bubbles: true })) })
  expect(toasts.error.mock.calls).toEqual([['dashboard.assignments.editor.toasts.task_update_error']])
  expect(document.querySelector('.animate-spin')).toBeNull()
})
