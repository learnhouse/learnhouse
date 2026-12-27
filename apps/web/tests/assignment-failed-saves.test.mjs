import { afterEach, beforeEach, expect, mock, test } from 'bun:test'
import { Window } from 'happy-dom'

const win = new Window({ url: 'http://localhost/' })
Object.assign(globalThis, { window: win, document: win.document, IS_REACT_ACT_ENVIRONMENT: true })
const { createElement, act } = await import('react')
const { createRoot } = await import('react-dom/client')

const realFetch = globalThis.fetch
const toasts = { success: mock(), error: mock(), loading: mock(), dismiss: mock() }
const dispatch = mock()
const invalidate = mock()
let assignment, taskState, taskList, dragEnd
// Hooks hand back the same object on every render, as the real ones do.
const session = { data: { tokens: { access_token: 'token' } } }
const org = { id: 1 }
const submissions = []
const i18n = { t: (key) => key }
const search = new URLSearchParams('section=solution')
const queryClient = {
  invalidateQueries: invalidate,
  getQueryData: () => taskList,
  setQueryData: (_key, next) => { taskList = next },
}
mock.module('@components/Contexts/Assignments/AssignmentContext', () => ({ useAssignments: () => assignment }))
mock.module('@components/Contexts/Assignments/AssignmentSubmissionContext', () => ({
  useAssignmentSubmission: () => submissions, useAssignmentTaskSubmissions: () => null,
}))
mock.module('@components/Contexts/Assignments/AssignmentsTaskContext', () => ({
  useAssignmentsTask: () => taskState, useAssignmentsTaskDispatch: () => dispatch,
}))
mock.module('@components/Contexts/LHSessionContext', () => ({
  useLHSession: () => session,
}))
mock.module('@components/Contexts/OrgContext', () => ({ useOrg: () => org, useOrgMembership: () => ({}) }))
mock.module('@components/Hooks/useAICredits', () => ({ useAICreditPrices: () => ({}) }))
mock.module('@components/Objects/Activities/Assignment/AssignmentBoxUI', () => ({
  default: ({ children, saveFC }) => createElement('div', null, createElement('button', { id: 'save', onClick: () => saveFC() }), children),
}))
mock.module('@hello-pangea/dnd', () => ({
  DragDropContext: ({ onDragEnd, children }) => { dragEnd = onDragEnd; return children },
  Droppable: () => null,
  Draggable: () => null,
}))
mock.module('next/dynamic', () => ({
  default: () => ({ value, onChange }) => createElement('textarea', { value, onChange: (e) => onChange?.(e.target.value) }),
}))
mock.module('@uiw/codemirror-theme-tokyo-night', () => ({ tokyoNight: 'dark' }))
mock.module('@codemirror/lang-python', () => ({ python: () => 'python' }))
mock.module('next/navigation', () => ({ usePathname: () => '/', useSearchParams: () => search }))
mock.module('@tanstack/react-query', () => ({ useQueryClient: () => queryClient, useQuery: () => ({ data: null }) }))
mock.module('@/lib/i18n', () => ({ default: i18n }))
mock.module('react-i18next', () => ({ useTranslation: () => i18n }))
mock.module('react-hot-toast', () => ({ default: Object.assign(() => {}, toasts) }))

const dir = '../app/orgs/[orgslug]/dash/assignments/[assignmentuuid]/'
const load = async (path) => (await import(dir + path + '.tsx')).default
const types = '_components/TaskEditor/Subs/TaskTypes/'
const Tasks = await load('_components/Tasks')
const GenerateTasksAIModal = await load('_components/Modals/GenerateTasksAIModal')
const General = await load('subpages/AssignmentGeneralSubPage')

const T = 'dashboard.assignments.editor.toasts.'
const ok = () => Response.json({})
const refused = () => Response.json({ detail: 'Permission denied' }, { status: 403 })
const crashed = () => new Response('<html>Bad Gateway</html>', { status: 502 })
const offline = () => { throw new TypeError('Failed to fetch') }
const failures = [
  ['refused', refused, () => 'Permission denied'],
  ['met with a server crash', crashed, (generic) => generic],
  ['never sent', offline, (generic) => generic],
]

let root
let requests
const answer = (make) => {
  requests = []
  globalThis.fetch = mock(async (url, options) => {
    const request = `${options?.method ?? 'GET'} ${String(url).split('/api/v1/')[1]}`
    requests.push([request, options?.body])
    return make(request, options)
  })
}
const render = (element) => act(async () => root.render(element))
const click = (element) => act(async () => { element.click() })
const settled = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 5)) })
const button = (label) => [...document.querySelectorAll('button')].find((el) => el.textContent === label)
const type = (field, value) => act(async () => {
  const proto = field.tagName === 'TEXTAREA' ? win.HTMLTextAreaElement : win.HTMLInputElement
  Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(field, value)
  field.dispatchEvent(new win.Event('input', { bubbles: true }))
})

beforeEach(() => {
  for (const fn of [...Object.values(toasts), dispatch, invalidate]) fn.mockClear()
  assignment = {
    assignment_object: { assignment_uuid: 'assignment_1', title: 'Reading a tide table', description: 'Week 2', solution_file: 'key.pdf' },
    assignment_tasks: [{ id: 1, order: 0, assignment_task_uuid: 'task_1' }, { id: 2, order: 1, assignment_task_uuid: 'task_2' }],
  }
  taskList = assignment.assignment_tasks
  taskState = { selectedAssignmentTaskUUID: 'task_1' }
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.innerHTML = ''
  globalThis.fetch = realFetch
})

// ── Save button of each task editor ──
const OLD = 'When is high tide?'
const NEW = 'When is low tide?'
const question = { questionUUID: 'q', questionText: OLD, options: [{ optionUUID: 'o', text: 'Noon', assigned_right_answer: true }], blanks: [{ blankUUID: 'b', placeholder: 'time', correctAnswer: 'noon' }] }
const editors = [
  ['quiz', 'TaskQuizObject', { questions: [question] }, 'task_save_error'],
  ['form', 'TaskFormObject', { questions: [question] }, 'task_save_error'],
  ['code', 'TaskCodeObject', { language_id: 71, starter_code: OLD, test_cases: [] }, 'task_update_error'],
  ['short answer', 'TaskShortAnswerObject', { prompt: OLD, correct_answers: ['Noon'], match_mode: 'exact' }, 'task_update_error'],
  ['number', 'TaskNumberAnswerObject', { prompt: OLD, correct_value: 12, tolerance: 0 }, 'task_update_error'],
]
for (const [name, file, contents, generic] of editors) {
  const Editor = await load(types + file)
  const field = (value) => [...document.querySelectorAll('input, textarea')].find((el) => el.value === value)
  const edit = async () => {
    taskState = { assignmentTask: { assignment_task_uuid: 'task_1', contents: structuredClone(contents) } }
    await render(createElement(Editor, { view: 'teacher', assignmentTaskUUID: 'task_1' }))
    await settled()
    dispatch.mockClear()
    await type(field(OLD), NEW)
    await click(document.querySelector('#save'))
  }

  test.each(failures)(`${name} task: a save that is %s says so and keeps the text`, async (_name, response, message) => {
    answer(response)
    await edit()
    expect(requests.map(([request]) => request)).toEqual(['PUT assignments/assignment_1/tasks/task_1'])
    expect(toasts.error.mock.calls).toEqual([[message(T + generic)]])
    expect(toasts.success).not.toHaveBeenCalled()
    expect(dispatch).not.toHaveBeenCalledWith({ type: 'reload' })
    expect(field(NEW)).toBeDefined()
  })

  test(`${name} task: a save that worked is reported as saved`, async () => {
    answer(ok)
    await edit()
    expect(toasts.success).toHaveBeenCalledTimes(1)
    expect(toasts.error).not.toHaveBeenCalled()
    expect(dispatch).toHaveBeenCalledWith({ type: 'reload' })
  })
}

// ── Task order ──
test.each(failures)('a new task order that is %s goes back to the real one', async (_name, response, message) => {
  answer(response)
  await render(createElement(Tasks, { assignment_uuid: 'assignment_1' }))
  const before = taskList
  await act(async () => { await dragEnd({ source: { index: 0 }, destination: { index: 1 } }) })
  expect(requests).toEqual([['PUT assignments/assignment_1/tasks/order', JSON.stringify({ task_uuids: ['task_2', 'task_1'] })]])
  expect(taskList).toBe(before)
  expect(invalidate).toHaveBeenCalledTimes(1)
  expect(toasts.error.mock.calls).toEqual([[message(T + 'reorder_failed')]])
})

// ── Generated tasks ──
const G = 'dashboard.assignments.editor.generate_ai_modal.'
const openHistory = async () => {
  const closeModal = mock()
  await render(createElement(GenerateTasksAIModal, { assignment_uuid: 'assignment_1', closeModal }))
  await click(button(G + 'history'))
  return closeModal
}
const generated = [{
  ai_generation_uuid: 'gen_1', session_uuid: 's', prompt: 'Tides', plan: {
    title: 'Tide quiz', tasks: ['First', 'Second', 'Third'].map((title) => ({ title, description: '', assignment_type: 'FORM', contents: { questions: [] } })),
  },
}]
const created = () => requests.filter(([request]) => request.startsWith('POST')).map(([, body]) => JSON.parse(body).title)

test.each(failures)('a generated task that is %s is the only one added again', async (_name, response) => {
  answer((request, options) => {
    if (request.startsWith('GET')) return Response.json(generated)
    return JSON.parse(options.body).title === 'Second' ? response() : ok()
  })
  const closeModal = await openHistory()
  await click([...document.querySelectorAll('button')].find((el) => el.textContent.includes('Tide quiz')))
  toasts.success.mockClear()
  await click(button(G + 'add_to_assignment'))
  expect(created()).toEqual(['First', 'Second', 'Third'])
  expect(toasts.error.mock.calls).toEqual([[G + 'save_failed_count']])
  expect(closeModal).not.toHaveBeenCalled()

  answer(ok)
  await click(button(G + 'add_to_assignment'))
  expect(created()).toEqual(['Second'])
  expect(closeModal).toHaveBeenCalledWith(false)
})

test.each(failures)('a history entry whose delete is %s stays in the list', async (_name, response) => {
  answer((request) => (request.startsWith('GET') ? Response.json(generated) : response()))
  await openHistory()
  await click(document.querySelector('span[role="button"]'))
  expect(toasts.error.mock.calls).toEqual([[G + 'delete_history_failed']])
  expect(document.body.textContent).toContain('Tide quiz')
})

// ── Assignment settings ──
const E = 'dashboard.assignments.modals.edit.'
const save = () => click(button('dashboard.kit.save') ?? [...document.querySelectorAll('.sticky button')].at(-1))
const attach = async () => {
  const input = document.querySelector('input[type="file"]')
  Object.defineProperty(input, 'files', { value: [new File(['x'], 'answers.pdf')], configurable: true })
  await act(async () => { input.dispatchEvent(new win.Event('change', { bubbles: true })) })
}
const files = [
  ['removing the model answer document', () => click(button(E + 'form.solution_remove_file')), 'DELETE', 'toasts.error', E + 'form.solution_no_file'],
  ['uploading a model answer document', attach, 'POST', 'toasts.solution_file_error', 'answers.pdf'],
]
for (const [what, change, method, generic, shown] of files) {
  test.each(failures)(`${what}: a request that is %s is not reported as saved and stays pending`, async (_name, response, message) => {
    answer((request) => (request.startsWith(method) ? response() : ok()))
    await render(createElement(General))
    await change()
    await save()
    await settled()
    expect(requests.map(([request]) => request)).toEqual(['PUT assignments/assignment_1', `${method} assignments/assignment_1/solution_file`])
    expect(toasts.success).not.toHaveBeenCalled()
    expect(toasts.error.mock.calls).toEqual([[message(E + generic)]])
    expect(document.body.textContent).toContain(shown)
    expect(document.querySelector('.sticky')).not.toBeNull()
  })
}

test('the assignment settings say why they were not saved', async () => {
  answer(refused)
  await render(createElement(General))
  await attach()
  await save()
  await settled()
  expect(requests).toHaveLength(1)
  expect(toasts.error.mock.calls).toEqual([['Permission denied']])
  expect(toasts.success).not.toHaveBeenCalled()
})

test('a model answer document that was removed is reported as saved', async () => {
  answer(ok)
  await render(createElement(General))
  await click(button(E + 'form.solution_remove_file'))
  await save()
  await settled()
  expect(toasts.success.mock.calls).toEqual([[E + 'toasts.success']])
  expect(toasts.error).not.toHaveBeenCalled()
  expect(document.querySelector('.sticky')).toBeNull()
})
