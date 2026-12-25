import { afterEach, beforeEach, expect, mock, test } from 'bun:test'
import { Window } from 'happy-dom'

const win = new Window({ url: 'http://localhost/' })
Object.assign(globalThis, {
  window: win, document: win.document, localStorage: win.localStorage, sessionStorage: win.sessionStorage,
  FileReader: win.FileReader, IS_REACT_ACT_ENVIRONMENT: true,
  IntersectionObserver: class { observe() {} disconnect() {} },
})
const { createContext, createElement, act } = await import('react')
const { createRoot } = await import('react-dom/client')

// Hooks hand back the same object on every render, as the real ones do.
const toasts = { success: mock(), error: mock(), loading: mock(() => 'toast'), dismiss: mock() }
const session = { status: 'authenticated', data: { user: { id: 7 }, roles: [], tokens: { access_token: 'token' } } }
const org = { id: 1, org_uuid: 'org_1', slug: 'tidewater' }
const membership = { isUserPartOfTheOrg: true }
const i18n = { t: (key) => key, i18n: { language: 'en' } }
const router = { push() {}, replace() {}, refresh() {} }
const search = new URLSearchParams()
const queryClient = { invalidateQueries: mock(async () => {}), prefetchQuery() {} }
const analytics = { track: mock() }
const refreshPodcast = mock(async () => {})
const reload = mock()
const dispatchCourse = mock()
const cover = 'cover.png'
const podcast = { podcast_uuid: 'podcast_1', name: 'Harbour stories', description: '', about: '', tags: '', thumbnail_image: cover }
const episodes = [{ episode_uuid: 'episode_1', title: 'The night ferry', description: '', order: 0, published: true, duration_seconds: 60 }]
const course = { courseStructure: { course_uuid: 'course_1', chapters: [{ activities: [{ activity_uuid: 'activity_1', published: false }] }] } }
const folder = { folder_uuid: 'folder_1', name: 'Charts', subfolders: [], content: [] }
let library

const pass = ({ children }) => createElement('div', null, children)
const names = (list, value) => Object.fromEntries(list.map((name) => [name, value]))
mock.module('@components/Contexts/LHSessionContext', () => ({ useLHSession: () => session }))
mock.module('@components/Contexts/OrgContext', () => ({ useOrg: () => org, useOrgMembership: () => membership }))
mock.module('@components/Contexts/PodcastContext', () => ({
  usePodcast: () => ({ podcast, episodes, isLoading: false, refreshPodcast, setPodcast() {}, setEpisodes() {} }),
}))
mock.module('@components/Contexts/CourseContext', () => ({ CourseContext: createContext(null), CourseDispatchContext: createContext(null), useCourse: () => course, useCourseDispatch: () => dispatchCourse }))
mock.module('@components/Contexts/AuthContext', () => ({ signOut() {} }))
mock.module('@components/Hooks/useAdminStatus', () => ({
  default: () => ({ rights: { folders: { action_update: true } }, isAdmin: true }),
  canManageOrgFromSession: () => false, seesPlatformHubFromSession: () => false,
}))
mock.module('@components/Hooks/useCourseCertification', () => ({ useCourseCertification: () => ({ isEnabled: false }) }))
mock.module('@components/Security/AuthenticatedClientElement', () => ({ default: pass }))
mock.module('@components/Dashboard/Library/LibraryHeader', () => ({ default: () => null }))
mock.module('@components/Dashboard/Library/ManageAccessModal', () => ({ default: () => null }))
mock.module('@components/Dashboard/Shared/SEO/ResourceSeoEditor', () => ({ ResourceSeoEditor: () => null }))
mock.module('@components/Dashboard/Library/LibraryBrowser', () => ({ default: (props) => { library = props; return null } }))
mock.module('@components/Objects/StyledElements/Modal/Modal', () => ({
  default: ({ isDialogOpen, dialogContent, footer }) => (isDialogOpen ? createElement('div', { id: 'modal' }, dialogContent, footer) : null),
}))
mock.module('@components/Objects/StyledElements/Tooltip/Tooltip', () => ({ default: pass }))
mock.module('@components/Objects/Activities/ActivityPreview/ActivityPreview', () => ({ default: () => null }))
mock.module('@components/Objects/Editor/editorPrefetch', () => ({ prefetchActivityEditor() {} }))
for (const kind of ['Video', 'Document', 'Scorm']) {
  mock.module(`@components/Objects/Modals/Activities/Edit/Edit${kind}ActivityModal`, () => ({ default: () => null }))
}
mock.module('@components/Onboarding/PendingInvites', () => ({ default: () => null }))
mock.module('@components/ui/switch', () => ({ Switch: () => null }))
mock.module('@components/ui/dropdown-menu', () => ({
  ...names(['DropdownMenu', 'DropdownMenuContent', 'DropdownMenuLabel', 'DropdownMenuTrigger', 'DropdownMenuSub', 'DropdownMenuSubTrigger', 'DropdownMenuSubContent', 'DropdownMenuPortal'], pass),
  DropdownMenuSeparator: () => null,
  DropdownMenuItem: ({ children, onSelect }) => createElement('div', { role: 'menuitem', onClick: onSelect }, children),
}))
mock.module('@components/ui/dialog', () => ({
  ...names(['DialogContent', 'DialogHeader', 'DialogTitle', 'DialogDescription', 'DialogFooter'], pass),
  Dialog: ({ open, children }) => (open ? createElement('div', { role: 'dialog' }, children) : null),
}))
mock.module('@components/Dashboard/Pages/Course/EditCourseStructure/useRenameDraft', () => ({
  useRenameDraft: () => ({ activityName: (_uuid, name) => name, isActivityRenamed: () => false, activityEmoji: () => '' }),
}))
mock.module('@hello-pangea/dnd', () => {
  const slot = ({ children }) => children({ innerRef() {}, draggableProps: {}, dragHandleProps: {}, droppableProps: {} }, {})
  return { DragDropContext: ({ children }) => children, Droppable: slot, Draggable: slot }
})
mock.module('@services/analytics', () => ({ useLHAnalytics: () => analytics, AnalyticsEvent: {} }))
mock.module('@services/analytics/useLHAnalytics', () => ({ useLHAnalytics: () => analytics }))
mock.module('@/lib/shortcuts/ShortcutsContext', () => ({ useShortcut() {} }))
mock.module('@/hooks/useContentLanguage', () => ({ useContentLanguage: () => ({ lang: '', ready: false }) }))
mock.module('@/lib/i18n', () => ({ default: i18n, changeLanguage() {} }))
mock.module('next/dynamic', () => ({ default: () => () => null }))
mock.module('next/link', () => ({ default: ({ children }) => createElement('a', null, children) }))
mock.module('next/navigation', () => ({ useRouter: () => router, usePathname: () => '/', useSearchParams: () => search, useParams: () => ({}) }))
mock.module('swr', () => ({ default: (key) => ({ data: String(key).includes('folder_1') ? folder : [], mutate: reload, isLoading: false }) }))
mock.module('@tanstack/react-query', () => ({
  useQueryClient: () => queryClient,
  useQuery: ({ queryKey }) => ({
    data: queryKey[0] === 'orgs' ? [{ id: 1, slug: 'tidewater', name: 'Tidewater' }] : undefined, isFetched: true, refetch: reload,
  }),
}))
mock.module('react-i18next', () => ({ useTranslation: () => i18n }))
mock.module('react-hot-toast', () => ({ default: Object.assign(() => {}, toasts) }))

const load = async (path) => (await import(`../${path}.tsx`)).default
const EditPodcastGeneral = await load('components/Dashboard/Pages/Podcast/EditPodcastGeneral/EditPodcastGeneral')
const EditPodcastEpisodes = await load('components/Dashboard/Pages/Podcast/EditPodcastEpisodes/EditPodcastEpisodes')
const LibraryHome = await load('app/orgs/[orgslug]/dash/library/client')
const FolderView = await load('app/orgs/[orgslug]/dash/library/folder/[folderid]/client')
const Home = await load('app/home/home')
const CoursesActions = await load('components/Objects/Courses/CourseActions/CoursesActions')
const ActivityElement = await load('components/Dashboard/Pages/Course/EditCourseStructure/DraggableElements/ActivityElement')

const ok = () => Response.json({})
const failures = [
  ['refused', () => Response.json({ detail: 'Permission denied' }, { status: 403 }), 'Permission denied'],
  ['met with a server crash', () => new Response('<html>Bad Gateway</html>', { status: 502 }), null],
  ['never sent', () => { throw new TypeError('Failed to fetch') }, null],
]
const realFetch = globalThis.fetch
let root
let requests
// Only the request a test is about gets the failure; everything else works.
const answer = (make, about = '') => {
  requests = []
  globalThis.fetch = mock(async (url, options) => {
    const request = `${options?.method ?? 'GET'} ${String(url).split('/api/v1/')[1] ?? url}`
    if (options?.method && options.method !== 'GET' && !String(url).includes('revalidate')) requests.push(request)
    return request.includes(about) ? make() : ok()
  })
}
const render = (element) => act(async () => root.render(element))
const click = (element) => act(async () => { element.click() })
const settled = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 5)) })
const button = (label) => [...document.querySelectorAll('button')].filter((el) => el.textContent === label).at(-1)
const pick = (input) => act(async () => {
  Object.defineProperty(input, 'files', { value: [new win.File(['x'], 'new-cover.png', { type: 'image/png' })], configurable: true })
  input.dispatchEvent(new win.Event('change', { bubbles: true }))
})
const lastError = () => toasts.error.mock.calls.map(([message]) => message)

beforeEach(() => {
  for (const fn of [...Object.values(toasts), refreshPodcast, reload, dispatchCourse, analytics.track, queryClient.invalidateQueries]) fn.mockClear()
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.innerHTML = ''
  globalThis.fetch = realFetch
})

// ── Podcast ──
const savePodcastCover = async () => {
  await render(createElement(EditPodcastGeneral, { orgslug: 'tidewater' }))
  await pick(document.querySelector('input[type="file"]'))
  await settled()
  await click(button('podcasts.dashboard.save_changes'))
  await settled()
}
test.each(failures)('podcast settings: a cover that is %s is not reported as saved and stays picked', async (_name, response, message) => {
  answer(response, 'thumbnail')
  await savePodcastCover()
  expect(requests).toEqual(['PUT podcasts/podcast_1', 'PUT podcasts/podcast_1/thumbnail'])
  expect(toasts.success).not.toHaveBeenCalled()
  expect(lastError()).toEqual([message ?? 'podcasts.dashboard.save_error'])
  expect(button('podcasts.dashboard.save_changes')).toBeDefined()
  // The text fields were accepted, so the page shows them as saved.
  expect(refreshPodcast).toHaveBeenCalledTimes(1)
})
test('podcast settings: a cover that was accepted is reported as saved', async () => {
  answer(ok)
  await savePodcastCover()
  expect(toasts.success).toHaveBeenCalledTimes(1)
  expect(toasts.error).not.toHaveBeenCalled()
  expect(button('podcasts.dashboard.save_changes')).toBeUndefined()
})

const saveEpisodeCover = async () => {
  await render(createElement(EditPodcastEpisodes, { orgslug: 'tidewater', podcastuuid: 'podcast_1' }))
  const edit = [...document.querySelectorAll('button, [role="menuitem"]')].find((el) => /edit/.test(`${el.textContent} ${el.title} ${el.getAttribute('aria-label')}`))
  await click(edit)
  await pick(document.querySelector('#modal input[accept="image/*"]'))
  await act(async () => { document.querySelector('#modal form').dispatchEvent(new win.Event('submit', { bubbles: true, cancelable: true })) })
  await settled()
}
test.each(failures)('podcast episode: a cover that is %s is not reported as saved and the window stays open', async (_name, response, message) => {
  answer(response, 'thumbnail')
  await saveEpisodeCover()
  expect(requests).toHaveLength(2)
  expect(toasts.success).not.toHaveBeenCalled()
  expect(lastError()).toEqual([message ?? expect.any(String)])
  expect(document.querySelector('#modal').textContent).toContain('new-cover.png')
})
test('podcast episode: a cover that was accepted closes the window', async () => {
  answer(ok)
  await saveEpisodeCover()
  expect(toasts.success).toHaveBeenCalledTimes(1)
  expect(document.querySelector('#modal')).toBeNull()
})

// ── Library ──
const libraries = [
  ['library', () => createElement(LibraryHome, { orgslug: 'tidewater', org_id: 1 })],
  ['library folder', () => createElement(FolderView, { orgslug: 'tidewater', org_id: 1, folderid: 'folder_1', initialFolder: folder })],
]
for (const [name, page] of libraries) {
  test.each(failures)(`${name}: a sort choice that is %s goes back to the saved one`, async (_name, response, message) => {
    answer(response, 'folders-sort')
    await render(page())
    reload.mockClear()
    await act(async () => { await library.onSortChange('manual') })
    expect(requests).toEqual(['PUT orgs/1/config/folders-sort?sort_mode=manual'])
    expect(library.sortMode).toBe('name_asc')
    expect(lastError()).toEqual([message ?? expect.any(String)])
    expect(reload).not.toHaveBeenCalled()
  })
  test(`${name}: a sort choice that was accepted stays`, async () => {
    answer(ok)
    await render(page())
    await act(async () => { await library.onSortChange('manual') })
    expect(library.sortMode).toBe('manual')
    expect(toasts.error).not.toHaveBeenCalled()
  })
}

// ── Leaving an organization ──
const leave = async () => {
  await render(createElement(Home))
  await click([...document.querySelectorAll('[role="menuitem"]')].find((el) => el.textContent === 'common.leave_organization'))
  await click(button('common.leave_organization'))
}
test.each(failures)('leaving an organization: a request that is %s keeps the window open and says why', async (_name, response, message) => {
  answer(response, 'leave')
  await leave()
  expect(requests).toHaveLength(1)
  expect(document.querySelector('[role="dialog"]').textContent).toContain(message ?? 'common.leave_organization_error')
  expect(queryClient.invalidateQueries).not.toHaveBeenCalled()
})
test('leaving an organization: a refusal that carries a code shows its message', async () => {
  answer(() => Response.json({ detail: { code: 'NOT_ALLOWED', message: 'Sign in directly to leave.' } }, { status: 403 }), 'leave')
  await leave()
  expect(document.querySelector('[role="dialog"]').textContent).toContain('Sign in directly to leave.')
})
test('leaving an organization closes the window once it worked', async () => {
  answer(ok)
  await leave()
  expect(document.querySelector('[role="dialog"]')).toBeNull()
  expect(queryClient.invalidateQueries).toHaveBeenCalledTimes(1)
})

// ── Contributor application ──
const apply = async () => {
  const data = { id: 1, org_id: 1, course_uuid: 'course_1', open_to_contributors: true, chapters: [] }
  await render(createElement(CoursesActions, { courseuuid: '1', orgslug: 'tidewater', course: data, trailData: { runs: [] } }))
  await settled()
  analytics.track.mockClear()
  await click(button('courses.apply_to_contribute'))
  await settled()
}
test.each(failures)('contributor application: a request that is %s is not reported as sent', async (_name, response, message) => {
  answer(response, 'apply-contributor')
  await apply()
  expect(requests).toEqual(['POST courses/course_1/apply-contributor'])
  expect(toasts.success).not.toHaveBeenCalled()
  expect(analytics.track).not.toHaveBeenCalled()
  expect(lastError()).toEqual([message ?? 'courses.contributor_application_error'])
})
test('contributor application: a request that was accepted is reported as sent', async () => {
  answer(ok)
  await apply()
  expect(toasts.success).toHaveBeenCalledTimes(1)
  expect(toasts.error).not.toHaveBeenCalled()
})

// ── Publish switch of an activity ──
const publish = async () => {
  const activity = { activity_uuid: 'activity_1', name: 'Reading the tide', activity_type: 'TYPE_DYNAMIC', published: false }
  await render(createElement(ActivityElement, { orgslug: 'tidewater', activity, activityIndex: 0, course_uuid: 'course_1' }))
  await click(document.querySelector('button[title="dashboard.courses.structure.actions.publish"]'))
  await settled()
}
test.each(failures)('activity publish switch: a change that is %s says so and stays off', async (_name, response) => {
  answer(response, 'activities/')
  await publish()
  expect(requests).toEqual(['PUT activities/activity_1'])
  expect(toasts.success).not.toHaveBeenCalled()
  expect(lastError()).toEqual(['dashboard.courses.structure.activity.toasts.update_error'])
  expect(dispatchCourse).not.toHaveBeenCalled()
  expect(document.querySelector('button[title="dashboard.courses.structure.actions.publish"]').disabled).toBe(false)
})
