import { afterEach, beforeEach, expect, mock, test } from 'bun:test'
import { Window } from 'happy-dom'

const win = new Window({ url: 'http://localhost/' })
Object.assign(globalThis, { window: win, document: win.document, IS_REACT_ACT_ENVIRONMENT: true })
const { createElement, act } = await import('react')
const { createRoot } = await import('react-dom/client')

const realFetch = globalThis.fetch
const toasts = { success: mock(), error: mock() }
mock.module('@components/Contexts/LHSessionContext', () => ({
  useLHSession: () => ({ data: { tokens: { access_token: 'token' } } }),
}))
mock.module('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
mock.module('@/lib/i18n', () => ({ default: { t: (key) => key } }))
mock.module('react-hot-toast', () => ({ default: Object.assign(() => {}, toasts) }))
mock.module('github-markdown-css/github-markdown-light.css', () => ({}))

const { default: EmbedActivity } = await import('../components/Objects/Activities/Embed/EmbedActivity.tsx')
const { default: MarkdownActivity } = await import('../components/Objects/Activities/Markdown/MarkdownActivity.tsx')

const GOOD = 'https://github.com/open-atlas/field-guide/blob/main/README.md'
const WRONG = 'https://github.com/open-atlas/field-guide/blob/main/REAMDE.md'
const screens = [
  ['embed', EmbedActivity, { embed_url: GOOD }],
  ['markdown', MarkdownActivity, { markdown_url: GOOD }],
]
const failures = [
  ['refused', () => Response.json({ detail: 'Permission denied' }, { status: 403 }), 'Permission denied'],
  ['met with a server crash', () => new Response('<html>Bad Gateway</html>', { status: 502 }), null],
  ['never sent', () => { throw new TypeError('Failed to fetch') }, null],
]

let root
let save
const saves = []
const urlInput = () => document.querySelector('input[type="url"]')
const saveButton = () => urlInput().parentElement.querySelector('button')
const button = (label) => [...document.querySelectorAll('button')].find((el) => el.textContent === label)
const show = (Component, content, editable = true) =>
  act(async () => root.render(createElement(Component, { activity: { activity_uuid: 'activity_1', content }, editable })))
const saveUrl = async (value) => {
  await act(async () => {
    Object.getOwnPropertyDescriptor(win.HTMLInputElement.prototype, 'value').set.call(urlInput(), value)
    urlInput().dispatchEvent(new win.Event('input', { bubbles: true }))
  })
  await act(async () => { saveButton().click() })
}

beforeEach(() => {
  saves.length = 0
  save = () => Response.json({})
  toasts.success.mockClear()
  toasts.error.mockClear()
  globalThis.fetch = mock(async (url, options) => {
    if (options?.method !== 'PUT') {
      return String(url).includes('REAMDE') ? new Response('', { status: 404 }) : new Response('# Field guide')
    }
    saves.push(Object.values(JSON.parse(options.body).content)[0])
    return save()
  })
  root = createRoot(document.body.appendChild(document.createElement('div')))
})

afterEach(async () => {
  await act(async () => root.unmount())
  document.body.innerHTML = ''
  globalThis.fetch = realFetch
})

for (const [kind, Component, content] of screens) {
  test.each(failures)(`${kind}: a URL save that is %s is not reported as saved and keeps the text`, async (_name, answer, message) => {
    save = answer
    await show(Component, content)
    await saveUrl(WRONG)
    expect(toasts.success).not.toHaveBeenCalled()
    expect(toasts.error.mock.calls).toEqual([[message ?? `activities.${kind}_activity.update_failed`]])
    expect(urlInput().value).toBe(WRONG)
    expect(saveButton().disabled).toBe(false)
  })

  test(`${kind}: the previous URL can be put back after saving another one`, async () => {
    await show(Component, content)
    await saveUrl(WRONG)
    expect(saveButton().disabled).toBe(true)
    await saveUrl(GOOD)
    expect(saves).toEqual([WRONG, GOOD])
    expect(toasts.success).toHaveBeenCalledTimes(2)
  })
}

test('markdown: a URL that does not load can still be corrected', async () => {
  await show(MarkdownActivity, { markdown_url: WRONG })
  expect(document.body.textContent).toContain('activities.markdown_activity.fetch_failed_status')
  expect(urlInput().value).toBe(WRONG)
  await saveUrl(GOOD)
  expect(saves).toEqual([GOOD])
  expect(document.querySelector('.markdown-body').textContent).toContain('Field guide')
})

test('markdown: retry loads the URL that was just saved', async () => {
  await show(MarkdownActivity, { markdown_url: GOOD })
  await saveUrl(WRONG)
  globalThis.fetch.mockClear()
  await act(async () => { button('common.retry').click() })
  expect(globalThis.fetch.mock.calls.map(([url]) => String(url))).toEqual([
    'https://raw.githubusercontent.com/open-atlas/field-guide/main/REAMDE.md',
  ])
})

test('markdown: a learner sees the error without the URL field', async () => {
  await show(MarkdownActivity, { markdown_url: WRONG }, false)
  expect(document.body.textContent).toContain('activities.markdown_activity.fetch_failed_status')
  expect(urlInput()).toBeNull()
})
