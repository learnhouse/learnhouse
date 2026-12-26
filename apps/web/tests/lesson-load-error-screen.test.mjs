// The lesson page when its own request (or its assignment's) fails: the reason
// and a way to try again, in place of an endless skeleton or an empty page.
import { afterEach, beforeEach, expect, mock, test } from 'bun:test'
import { Window } from 'happy-dom'

const win = new Window({ url: 'http://localhost/' })
for (const key of Object.getOwnPropertyNames(win)) if (!(key in globalThis)) globalThis[key] = win[key]
Object.assign(globalThis, {
  window: win, document: win.document, navigator: win.navigator, getComputedStyle: win.getComputedStyle.bind(win),
  EventTarget: win.EventTarget, Event: win.Event, CustomEvent: win.CustomEvent, IS_REACT_ACT_ENVIRONMENT: true,
})
const React = await import('react')
const { createElement: h, act } = React
const { createRoot } = await import('react-dom/client')
const { QueryClient, QueryClientProvider } = await import('@tanstack/react-query')

const nothing = () => null
const children = ({ children }) => children ?? null
const t = (key, opts) => (typeof opts === 'string' ? opts : opts?.defaultValue ?? key)
const org = { id: 1, slug: 'school', org_uuid: 'org_1' }
const session = { status: 'authenticated', data: { tokens: { access_token: 'token' }, user: { id: 7 }, roles: [] } }
const router = { replace() {}, push() {}, refresh() {}, prefetch() {} }

mock.module('@/lib/i18n', () => ({ default: { t, language: 'en' }, changeLanguage: nothing }))
mock.module('react-i18next', () => ({ useTranslation: () => ({ t, i18n: { language: 'en' } }) }))
mock.module('next/navigation', () => ({
  useRouter: () => router, useSearchParams: () => new URLSearchParams(), usePathname: () => '/', useParams: () => ({}),
}))
mock.module('next/link', () => ({ default: ({ children, href }) => h('a', { href: String(href) }, children) }))
mock.module('@components/Contexts/OrgContext', () => ({
  useOrg: () => org, useOrgMembership: () => ({ isUserPartOfTheOrg: true }), OrgContext: React.createContext(null),
}))
mock.module('@components/Contexts/LHSessionContext', () => ({ useLHSession: () => session }))
mock.module('@components/Contexts/CourseContext', () => ({ CourseProvider: children, useCourse: () => null }))
mock.module('@components/Contexts/AI/AIChatBotContext', () => ({ default: children }))
mock.module('@components/Objects/Activities/AI/AIActivityAsk', () => ({
  default: nothing, AISidePanelContentWrapper: children, AISidePanelInline: nothing,
}))
mock.module('@components/Contexts/Assignments/AssignmentContext', () => ({ AssignmentProvider: children }))
mock.module('@components/Contexts/Assignments/AssignmentsTaskContext', () => ({ AssignmentsTaskProvider: children }))
mock.module('@components/Contexts/Assignments/AssignmentSubmissionContext', () => ({ default: children }))
mock.module('@components/Objects/Activities/Assignment/AssignmentStudentActivity', () => ({ default: () => h('b', null, 'the assignment') }))
mock.module('@components/Objects/Activities/Assignment/AssignmentTools', () => ({ default: nothing }))
mock.module('@components/Objects/Activities/Markdown/MarkdownActivity', () => ({ default: () => h('b', null, 'the lesson') }))
mock.module('@components/Objects/Activities/Notes/NotesButton', () => ({ default: nothing }))
mock.module('@components/Objects/Activities/Notes/NotesHost', () => ({ default: nothing }))
mock.module('@components/Pages/Activity/ActivityChapterDropdown', () => ({ default: nothing }))
mock.module('@components/Pages/Activity/ActivityShareDropdown', () => ({ default: nothing }))
mock.module('@components/Pages/Activity/FixedActivitySecondaryBar', () => ({ default: nothing }))
mock.module('@components/Pages/Activity/MobileActivityBar', () => ({ default: nothing }))
mock.module('@components/Pages/Activity/CourseEndView', () => ({ default: nothing }))
mock.module('@components/Pages/Courses/ActivityIndicators', () => ({ default: nothing }))
mock.module('@components/Objects/Courses/CourseAuthorsLine', () => ({ default: nothing }))
mock.module('@components/Security/AuthenticatedClientElement', () => ({ default: nothing }))
mock.module('@/hooks/useContentLanguage', () => ({
  useContentLanguage: () => ({ lang: '', ready: true, prefs: [], setLanguage() {} }),
}))
mock.module('@/lib/shortcuts/ShortcutsContext', () => ({ useShortcut: nothing }))
mock.module('@services/analytics', () => ({
  useLHAnalytics: () => ({ track() {} }), useTrackView: nothing, AnalyticsEvent: {},
}))

const { default: Lesson } = await import(
  '../app/orgs/[orgslug]/(withmenu)/course/[courseuuid]/activity/[activityid]/activity.tsx'
)

const RETRY = 'activity_session.locked.retry'
const course = {
  course_uuid: 'course_c1', name: 'Knots',
  chapters: [{ id: 1, name: 'Basics', activities: [{ id: 1, activity_uuid: 'activity_a1', name: 'Bowline', activity_type: 'TYPE_DYNAMIC' }] }],
}
const lesson = {
  id: 1, activity_uuid: 'activity_a1', name: 'Bowline', published: true, content: {},
  activity_type: 'TYPE_DYNAMIC', activity_sub_type: 'SUBTYPE_DYNAMIC_MARKDOWN',
}
const json = (status, body) => new Response(typeof body === 'string' ? body : JSON.stringify(body), { status })
const settle = () => act(async () => { for (let i = 0; i < 20; i++) await new Promise((r) => setTimeout(r, 0)) })
const text = () => document.body.textContent
const locked = () => document.querySelector('[data-session-locked]')?.getAttribute('data-session-locked')
const retry = async () => {
  const button = [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === RETRY)
  await act(async () => button.click())
  await settle()
}

let root, client, activity, assignment
beforeEach(() => {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  root = createRoot(document.body)
  globalThis.fetch = async (url) => {
    const u = String(url)
    if (u.includes('/assignments/activity/')) return assignment()
    if (u.includes('/activities/activity_a1')) return activity()
    if (u.includes('/courses/')) return json(200, course)
    return json(404, { detail: 'Not found' })
  }
})
afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
})
const open = async () => {
  await act(async () => root.render(
    h(QueryClientProvider, { client }, h(Lesson, { activityid: 'a1', courseuuid: 'c1', orgslug: 'school' })),
  ))
  await settle()
}

for (const [what, failure] of [
  ['the API fails', () => json(500, { detail: 'Internal Server Error' })],
  ['a proxy answers with a page', () => json(502, '<html>Bad gateway</html>')],
  ['the network drops', () => { throw new TypeError('Failed to fetch') }],
]) {
  test(`when ${what}, the lesson can be tried again`, async () => {
    activity = failure
    await open()
    expect(locked()).toBe('error')
    expect(!!document.querySelector('.animate-pulse')).toBe(false)
    activity = () => json(200, lesson)
    await retry()
    expect(text()).toContain('the lesson')
    expect(locked()).toBeUndefined()
  })
}

test('no access and a missing lesson keep their own message', async () => {
  activity = () => json(403, { detail: 'Access denied' })
  await open()
  expect(locked()).toBe('forbidden')
  await act(async () => root.unmount())
  client.clear()
  root = createRoot(document.body)
  activity = () => json(404, { detail: 'Activity not found' })
  await open()
  expect(locked()).toBe('missing')
})

test('a failed background refresh keeps the lesson on screen', async () => {
  activity = () => json(200, lesson)
  await open()
  activity = () => json(500, { detail: 'Internal Server Error' })
  await act(async () => { await client.invalidateQueries({ queryKey: ['activity'] }) })
  await settle()
  expect(text()).toContain('the lesson')
  expect(locked()).toBeUndefined()
})

test('an assignment that did not load can be tried again', async () => {
  activity = () => json(200, { ...lesson, activity_type: 'TYPE_ASSIGNMENT', activity_sub_type: 'SUBTYPE_ASSIGNMENT_ANY' })
  assignment = () => json(500, { detail: 'Internal Server Error' })
  await open()
  expect(locked()).toBe('error')
  expect(text()).not.toContain('the assignment')
  assignment = () => { throw new TypeError('Failed to fetch') }
  await retry()
  expect(locked()).toBe('error')
  assignment = () => json(200, { assignment_uuid: 'assignment_1' })
  await retry()
  expect(text()).toContain('the assignment')
  expect(locked()).toBeUndefined()
})
