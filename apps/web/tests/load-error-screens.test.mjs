// A list whose request failed must say so and offer another try. It used to
// read as "nothing here yet", or to keep its skeleton forever.
import { afterEach, beforeEach, describe, expect, mock, test } from 'bun:test'
import { Window } from 'happy-dom'

const win = new Window({ url: 'http://localhost/' })
// The dialog reaches for many browser globals: lend it all of the window's.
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
const org = { id: 1, slug: 'school', org_uuid: 'org_1', config: { config: { resolved_features: { courses: { enabled: true } } } } }
let session
const t = (key, opts) => (typeof opts === 'string' ? opts : opts?.defaultValue ?? key)

mock.module('@/lib/i18n', () => ({ default: { t, language: 'en' }, changeLanguage: nothing }))
mock.module('react-i18next', () => ({ useTranslation: () => ({ t, i18n: { language: 'en' } }) }))
mock.module('next/navigation', () => ({
  useRouter: () => ({ replace() {}, push() {}, refresh() {} }),
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => '/',
  useParams: () => ({}),
}))
mock.module('next/dynamic', () => ({ default: () => nothing }))
mock.module('next/link', () => ({ default: ({ children, href }) => h('a', { href: String(href) }, children) }))
mock.module('@components/Contexts/OrgContext', () => ({
  useOrg: () => org, useOrgMembership: () => ({ isUserPartOfTheOrg: true }), OrgContext: React.createContext(null),
}))
mock.module('@components/Contexts/LHSessionContext', () => ({ useLHSession: () => session }))
mock.module('@components/Contexts/AuthContext', () => ({ signOut: nothing }))
mock.module('@components/Hooks/useAdminStatus', () => ({
  default: () => ({ isAdmin: false }), canManageOrgFromSession: () => false, seesPlatformHubFromSession: () => false,
}))
mock.module('@components/Hooks/useCommunityRights', () => ({ useCommunityRights: () => ({ canManageCommunity: false }) }))
mock.module('@components/Dashboard/Shared/FeatureGate/FeatureGate', () => ({ default: children }))
mock.module('@components/Dashboard/Shared/PlanRestricted/UpgradeModalContext', () => ({
  useUpgradeModal: () => ({ handlePlanLimit: () => false }),
}))
mock.module('@components/Security/AuthenticatedClientElement', () => ({ default: nothing }))
mock.module('@components/Objects/Shortcuts/ListShortcuts', () => ({ default: nothing }))
mock.module('@components/Objects/Thumbnails/CourseThumbnail', () => ({ default: ({ course }) => h('b', null, course.name) }))
mock.module('@components/Objects/Communities/CommentCard', () => ({ CommentCard: ({ comment }) => h('b', null, comment.content) }))
mock.module('@components/Pages/Trail/TrailCourseCard', () => ({ default: ({ course }) => h('b', null, course.name) }))
mock.module('@components/Pages/Trail/ActivityHeatmap', () => ({ default: nothing }))
mock.module('@components/Pages/Trail/MyAssignments', () => ({ default: nothing }))
mock.module('@components/Pages/Trail/UserCertificates', () => ({ default: nothing }))
mock.module('@components/Pages/Trail/UserPaths', () => ({ default: nothing }))
mock.module('@/hooks/useContentLanguage', () => ({
  useContentLanguage: () => ({ lang: '', ready: true, prefs: [], setLanguage() {} }),
}))
mock.module('@services/analytics', () => ({
  useLHAnalytics: () => ({ track() {} }), useTrackView: nothing, AnalyticsEvent: {},
}))

const W = '../app/orgs/[orgslug]/(withmenu)'
const load = async (path) => (await import(path)).default
const { CommentSection } = await import('../components/Objects/Communities/CommentSection.tsx')
const domain = { domain_uuid: 'd1', domain: 'learn.school.test', status: 'pending', created_at: '2026-01-01' }

// `empty`: what the screen wrongly said when its request had failed.
const SCREENS = [
  {
    name: 'course catalog', url: '/courses/org_slug/school/', empty: 'courses.no_courses',
    el: h(await load(`${W}/courses/courses.tsx`), { orgslug: 'school' }),
    data: [{ course_uuid: 'course_1', name: 'Knots for beginners' }], shows: 'Knots for beginners',
  },
  {
    name: 'library folder', url: '/folders/folder_f1', empty: 'library.empty_folder',
    el: h(await load(`${W}/library/folder/[folderid]/FolderClient.tsx`), { orgslug: 'school', folderid: 'f1' }),
    data: { name: 'Handouts', subfolders: [{ folder_uuid: 'folder_f2', name: 'Week one' }], items: [] }, shows: 'Week one',
  },
  {
    name: 'progress page', url: '/trail/org/1/trail', empty: 'user.no_courses_in_progress',
    el: h(await load(`${W}/trail/trail.tsx`), { orgslug: 'school' }),
    data: { runs: [{ course: { course_uuid: 'course_1', name: 'Knots for beginners' }, steps: [], course_total_steps: 3 }] },
    shows: 'Knots for beginners',
  },
  {
    name: 'organization hub', url: '/orgs/user/', empty: null,
    el: h(await load('../app/home/home.tsx')),
    data: [{ id: 1, slug: 'school', name: 'Harbour School' }], shows: 'Harbour School',
  },
  {
    name: 'custom domains', url: '/domains', empty: 'dashboard.organization.domains.no_domains_yet',
    el: h(await load('../components/Dashboard/Pages/Org/OrgEditDomains/OrgEditDomains.tsx')),
    data: [domain], shows: 'learn.school.test',
  },
  {
    name: 'API tokens', url: '/api-tokens', empty: 'dashboard.organization.api_access.no_tokens_yet',
    el: h(await load('../components/Dashboard/Pages/Org/OrgEditAPIAccess/OrgEditAPIAccess.tsx')),
    data: [{ token_uuid: 't1', name: 'Reporting', is_active: true, token_prefix: 'lh_', rights: {} }], shows: 'Reporting',
  },
  {
    name: 'discussion replies', url: '/comments', empty: 'communities.comments.no_replies',
    el: h(CommentSection, { discussionUuid: 'discussion_1' }),
    data: [{ id: 1, comment_uuid: 'c1', content: 'Try a bowline' }], shows: 'Try a bowline',
  },
]

const RETRY = 'activity_session.locked.retry'
const settle = () => act(async () => { for (let i = 0; i < 10; i++) await new Promise((r) => setTimeout(r, 0)) })
const text = () => document.body.textContent
// A plain yes or no: a failing assertion on an element prints the whole tree.
const has = (selector) => !!document.querySelector(selector)
const button = (name) => [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === name)
const click = async (el) => { await act(async () => el.click()); await settle() }

let root, client, answer
const json = (status, body) => new Response(JSON.stringify(body), { status })
const render = async (el) => {
  await act(async () => root.render(h(QueryClientProvider, { client }, el)))
  await settle()
}

beforeEach(() => {
  session = { status: 'authenticated', data: { tokens: { access_token: 'token' }, user: { id: 7, first_name: 'Ilse' }, roles: [] } }
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  root = createRoot(document.body)
  globalThis.fetch = async (url) => answer(String(url))
})
afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
})

for (const { name, url, el, data, shows, empty } of SCREENS) {
  describe(name, () => {
    const ok = (u) => (u.includes(url) ? json(200, data) : json(404, { detail: 'Not found' }))
    const down = (u) => (u.includes(url) ? json(500, { detail: 'Internal Server Error' }) : json(404, { detail: 'Not found' }))

    test('a failed load shows an error, and Try again brings the content', async () => {
      answer = down
      await render(el)
      if (empty) expect(text()).not.toContain(empty)
      expect(has('.animate-pulse')).toBe(false)
      expect(has('[role=alert]')).toBe(true)
      answer = ok
      await click(button(RETRY))
      expect(text()).toContain(shows)
      expect(has('[role=alert]')).toBe(false)
    })

    test('a failed background refresh keeps what is on screen', async () => {
      answer = ok
      await render(el)
      expect(text()).toContain(shows)
      answer = down
      await act(async () => { await client.invalidateQueries() })
      await settle()
      expect(text()).toContain(shows)
      expect(!!button(RETRY)).toBe(false)
    })
  })
}

test('no access says so, without a pointless Try again', async () => {
  answer = () => json(403, { detail: 'You do not have access' })
  await render(SCREENS[5].el)
  expect(text()).toContain("You don't have access to this")
  // Nor a count of zero next to the tab's name.
  expect(text()).not.toContain('api_tokens0')
  expect(!!button(RETRY)).toBe(false)
})

test('a signed-out visitor the catalog refuses still gets the sign-in prompt', async () => {
  session = { status: 'unauthenticated', data: null }
  answer = () => json(403, { detail: 'Not allowed' })
  await render(SCREENS[0].el)
  expect(has('[role=alert]')).toBe(false)
  expect(has('a[href*="/login"]')).toBe(true)
})

test('a language filter that did not load is not "no results"', async () => {
  const courses = [{ course_uuid: 'course_1', name: 'Knots for beginners', default_locale: 'en', available_locales: ['fr'] }]
  answer = (u) => (u.includes('language=') ? json(500, { detail: 'Internal Server Error' }) : json(200, courses))
  await render(SCREENS[0].el)
  const select = document.querySelector('select')
  await act(async () => {
    select.value = 'fr'
    select.dispatchEvent(new win.Event('change', { bubbles: true }))
  })
  await settle()
  expect(text()).not.toContain('courses.no_search_results')
  answer = () => json(200, courses)
  await click(button(RETRY))
  expect(text()).toContain('Knots for beginners')
})

test('DNS records that did not load can be asked for again', async () => {
  answer = (u) => (u.includes('/verification-info') ? json(500, { detail: 'Internal Server Error' }) : json(200, [domain]))
  await render(SCREENS[4].el)
  await click(button('dashboard.organization.domains.verify'))
  expect(has('[role=alert]')).toBe(true)
  answer = () => json(200, { txt_record_host: '_check.learn', txt_record_value: 'abc', cname_record_host: 'learn', cname_record_value: 'edge.test' })
  await click(button(RETRY))
  expect(text()).toContain('_check.learn')
})
