import { afterEach, expect, mock, test } from 'bun:test'
import { Window } from 'happy-dom'

const win = new Window({ url: 'http://localhost/' })
Object.assign(globalThis, { window: win, document: win.document, matchMedia: win.matchMedia.bind(win), MutationObserver: win.MutationObserver, IS_REACT_ACT_ENVIRONMENT: true })
const { createElement, act } = await import('react')
const { createRoot } = await import('react-dom/client')
const { default: toast } = await import('react-hot-toast')

const i18n = { t: (key) => key }
let bootstrap
const nothing = { default: () => null }
mock.module('@components/Contexts/LHSessionContext', () => ({ useLHSession: () => ({ data: { tokens: { access_token: 'token' } } }) }))
mock.module('@components/Contexts/AuthContext', () => ({ useAuth: () => ({ accessToken: 'token', status: 'authenticated' }) }))
mock.module('@tanstack/react-query', () => ({ useQuery: () => ({ data: bootstrap }) }))
mock.module('react-i18next', () => ({ useTranslation: () => i18n }))
mock.module('@/lib/i18n', () => ({ default: i18n }))
mock.module('@ee/components/Atlas/AtlasMiniContext', () => ({ useRegisterAtlasPageContext() {} }))
mock.module('@components/Objects/Activities/Resource/ResourceActivity', () => nothing)
mock.module('@components/Dashboard/Onboarding/OnboardingTracker', () => nothing)
mock.module('../components/Objects/Editor/EditorWrapper.tsx', () => nothing)
mock.module('../components/Objects/Editor/EditorSkeleton.tsx', () => nothing)
mock.module('../components/Objects/Editor/Translation/TranslationGate.tsx', () => ({ ...nothing, useEditorLocaleParam: () => null }))
const { default: EditorLoader } = await import('../components/Objects/Editor/EditorLoader.tsx')

const realFetch = globalThis.fetch
let root

afterEach(async () => {
  await act(async () => { toast.remove(); root.unmount() })
  document.body.innerHTML = ''
  globalThis.fetch = realFetch
})

// The editor page has no toaster of its own: the text editor brings one, and
// these lessons do not use the text editor.
test.each([
  ['embed', { embed_url: 'https://example.com/week-1' }],
  ['markdown', { markdown_url: 'https://example.com/week-1.md' }],
])('editing a %s lesson shows why a save was refused', async (kind, content) => {
  bootstrap = { activity: { activity_uuid: 'activity_1', activity_sub_type: `SUBTYPE_DYNAMIC_${kind.toUpperCase()}`, content } }
  globalThis.fetch = async (_url, options) =>
    options?.method === 'PUT' ? Response.json({ detail: 'Permission denied' }, { status: 403 }) : new Response('# Week 1')
  root = createRoot(document.body.appendChild(document.createElement('div')))
  await act(async () => root.render(createElement(EditorLoader, { courseid: '1', activityuuid: '1' })))

  const input = document.querySelector('input[type="url"]')
  await act(async () => {
    Object.getOwnPropertyDescriptor(win.HTMLInputElement.prototype, 'value').set.call(input, 'https://example.com/week-2')
    input.dispatchEvent(new win.Event('input', { bubbles: true }))
  })
  await act(async () => { input.parentElement.querySelector('button').click() })
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)) })
  const messages = [...document.querySelectorAll('[role="status"]')].map((el) => el.textContent)
  expect(messages).toContain('Permission denied')
  expect(messages.filter((text) => text === 'Permission denied')).toHaveLength(1)
})
