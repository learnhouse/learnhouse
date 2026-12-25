import { afterEach, beforeEach, describe, expect, mock, test } from 'bun:test'
import { Window } from 'happy-dom'

const win = new Window({ url: 'http://localhost/' })
Object.assign(globalThis, { window: win, document: win.document, IS_REACT_ACT_ENVIRONMENT: true })
const { createElement, act } = await import('react')
const { createRoot } = await import('react-dom/client')

const realFetch = globalThis.fetch
const toasts = { loading: mock(() => 'loading'), dismiss: mock(), success: mock(), error: mock() }
const dispatch = mock()
const upgrade = mock(() => false)
const course = { courseStructure: {} }
mock.module('@components/Contexts/CourseContext', () => ({ useCourse: () => course, useCourseDispatch: () => dispatch }))
mock.module('@components/Contexts/LHSessionContext', () => ({
  useLHSession: () => ({ data: { tokens: { access_token: 'token' } } }),
}))
mock.module('@components/Contexts/OrgContext', () => ({ useOrg: () => ({ id: 1, slug: 'school' }) }))
mock.module('@components/Contexts/BackgroundTasksContext', () => ({ useBackgroundTasks: () => ({}) }))
mock.module('@components/Dashboard/Shared/PlanRestricted/UpgradeModalContext', () => ({
  useUpgradeModal: () => ({ handlePlanLimit: upgrade }),
}))
mock.module('@services/organizations/orgs', () => ({ getOrganizationContextInfoWithoutCredentials: async () => ({ id: 1 }) }))
mock.module('@services/analytics', () => ({
  useLHAnalytics: () => ({ track() {} }), AnalyticsEvent: {},
}))
mock.module('@components/Dashboard/Shared/DashKit/DashKit', () => ({
  Button: ({ children, type }) => createElement('button', { type }, children),
  ConfirmDialog: ({ onConfirm, title }) => createElement('button', { type: 'button', 'data-confirm': title, onClick: onConfirm }),
  INPUT: '', TEXTAREA: '', SelectBox: () => null,
}))
mock.module('@components/Objects/Modals/Activities/Create/NewActivity', () => ({
  getActivityType: () => undefined,
  default: ({ submitActivity, submitExternalVideo }) => [
    createElement('button', { key: 1, type: 'button', id: 'submit-page', onClick: () => submitActivity({ name: 'Intro' }) }),
    createElement('button', { key: 2, type: 'button', id: 'submit-video', onClick: () => submitExternalVideo({ name: 'Intro' }, 'activity') }),
  ],
}))
mock.module('@components/Objects/StyledElements/Modal/Modal', () => ({
  default: ({ isDialogOpen, dialogContent }) => (isDialogOpen ? createElement('div', { role: 'dialog' }, dialogContent) : null),
}))
mock.module('@components/Objects/StyledElements/Tooltip/Tooltip', () => ({ default: ({ children }) => children }))
mock.module('@components/ui/switch', () => ({ Switch: () => null }))
mock.module('next/navigation', () => ({ useRouter: () => ({ refresh() {}, push() {}, prefetch() {} }) }))
mock.module('next/dynamic', () => ({ default: () => () => null }))
mock.module('@tanstack/react-query', () => ({ useQueryClient: () => ({ invalidateQueries: async () => {} }) }))
mock.module('react-i18next', () => ({
  useTranslation: () => ({ i18n: {}, t: (key) => key }),
}))
mock.module('@/lib/i18n', () => ({ default: { t: (key) => key } }))
mock.module('react-hot-toast', () => ({ default: toasts }))

const structure = '../components/Dashboard/Pages/Course/EditCourseStructure/'
const { default: NewActivityButton } = await import(structure + 'Buttons/NewActivityButton.tsx')
const { default: NewAssignment } = await import('../components/Objects/Modals/Activities/Create/NewActivityModal/AssignmentActivityModal.tsx')

const refused = () => Response.json({ detail: 'Permission denied' }, { status: 403 })
const done = () => Response.json({ activity_uuid: 'activity_new', id: 9 })
const failures = [
  ['refused', refused, () => 'Permission denied'],
  ['never sent', () => { throw new TypeError('Failed to fetch') }, (generic) => generic],
]
// One handler per "METHOD path", everything else works.
let requests
const serve = (handlers = {}) => {
  requests = []
  globalThis.fetch = mock(async (url, options = {}) => {
    const request = `${options.method ?? 'GET'} ${String(url).split('/api/v1/')[1]?.split('?')[0]}`
    requests.push(request)
    return (handlers[request] ?? done)()
  })
}

let root
const render = (element) => act(async () => root.render(element))
const click = (selector, index = 0) => act(async () => { document.querySelectorAll(selector)[index].click() })

beforeEach(() => {
  for (const fn of [...Object.values(toasts), dispatch, upgrade]) fn.mockClear()
  course.courseStructure = { course_uuid: 'course_1', chapters: [] }
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.innerHTML = ''
  globalThis.fetch = realFetch
})

describe('adding an activity', () => {
  const open = async () => {
    await render(createElement(NewActivityButton, { chapterId: '1', orgslug: 'school', autoOpen: true }))
  }

  for (const [button, request] of [['#submit-page', 'POST activities/'], ['#submit-video', 'POST activities/external_video']]) {
    test.each(failures)(`${request} that is %s keeps the form open`, async (_name, response, message) => {
      serve({ [request]: response })
      await open()
      await click(button)
      expect(requests).toEqual([request])
      expect(toasts.error.mock.calls).toEqual([[message('dashboard.courses.structure.activity.toasts.create_error')]])
      expect(toasts.success).not.toHaveBeenCalled()
      expect(toasts.dismiss).toHaveBeenCalledWith('loading')
      expect(document.querySelector('[role="dialog"]')).not.toBeNull()
    })
  }

  test('a created activity closes the form', async () => {
    serve()
    await open()
    await click('#submit-page')
    expect(toasts.success).toHaveBeenCalledTimes(1)
    expect(toasts.error).not.toHaveBeenCalled()
    expect(document.querySelector('[role="dialog"]')).toBeNull()
  })
})

describe('adding an assignment', () => {
  const fill = async (closeModal) => {
    await render(createElement(NewAssignment, { closeModal, chapterId: 1, course }))
    const input = document.querySelector('#assignment-activity-title')
    await act(async () => {
      Object.getOwnPropertyDescriptor(win.HTMLInputElement.prototype, 'value').set.call(input, 'Essay')
      input.dispatchEvent(new win.Event('input', { bubbles: true }))
    })
    await act(async () => { document.querySelector('form').dispatchEvent(new win.Event('submit', { bubbles: true, cancelable: true })) })
  }

  for (const request of ['POST activities/', 'POST assignments/']) {
    test.each(failures)(`${request} that is %s keeps the typed text`, async (_name, response, message) => {
      serve({ [request]: response })
      const closeModal = mock()
      await fill(closeModal)
      expect(toasts.error.mock.calls).toEqual([[message('dashboard.assignments.modals.create.toasts.error')]])
      expect(toasts.success).not.toHaveBeenCalled()
      expect(closeModal).not.toHaveBeenCalled()
      expect(document.querySelector('#assignment-activity-title').value).toBe('Essay')
      // The activity made for it is removed again, so a retry doesn't leave a second one.
      expect(requests.includes('DELETE activities/activity_new')).toBe(request === 'POST assignments/')
    })
  }

  test('a cleanup that fails too is not reported on top of the first failure', async () => {
    serve({ 'POST assignments/': refused, 'DELETE activities/activity_new': refused })
    await fill(mock())
    expect(toasts.error).toHaveBeenCalledTimes(1)
  })

  test('a created assignment closes the form', async () => {
    serve()
    const closeModal = mock()
    await fill(closeModal)
    expect(toasts.success).toHaveBeenCalledTimes(1)
    expect(closeModal).toHaveBeenCalledTimes(1)
  })
})
