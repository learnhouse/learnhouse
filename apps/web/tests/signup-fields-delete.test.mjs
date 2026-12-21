import { afterEach, beforeEach, describe, expect, mock, test } from 'bun:test'
import { Window } from 'happy-dom'

const win = new Window({ url: 'http://localhost/' })
Object.assign(globalThis, { window: win, document: win.document, IS_REACT_ACT_ENVIRONMENT: true })
const { createElement, act } = await import('react')
const { createRoot } = await import('react-dom/client')

const org = { id: 1, slug: 'school' }
const saved = ['Team', 'Region'].map((label, order) => ({
  label, order, key: label.toLowerCase(), type: 'text', required: false, enabled: true, options: [],
}))
const save = mock(async () => {})
mock.module('@components/Contexts/OrgContext', () => ({ useOrg: () => org }))
mock.module('@components/Contexts/LHSessionContext', () => ({ useLHSession: () => null }))
mock.module('@components/Hooks/useAdminStatus', () => ({
  default: () => ({ rights: { organizations: { action_update: true } } }),
}))
mock.module('@components/Hooks/useResolvedFeature', () => ({ useResolvedFeature: () => ({ enabled: false }) }))
mock.module('@services/settings/org', () => ({
  readSignupFields: () => saved, updateOrgSignupFieldsConfig: save, SIGNUP_PEOPLE_FIELDS: [],
}))
mock.module('@services/utils/ts/requests', () => ({ revalidateTags: async () => {} }))
mock.module('@tanstack/react-query', () => ({ useQueryClient: () => ({ invalidateQueries() {} }) }))
mock.module('react-i18next', () => ({ useTranslation: () => ({ t: (key, opts) => opts?.defaultValue ?? key }) }))
mock.module('react-hot-toast', () => ({ default: { loading() {}, success() {}, error() {} } }))
const { default: OrgSignupFields } = await import('../components/Dashboard/Pages/Users/OrgAccess/OrgSignupFields.tsx')

let root
const buttons = () => [...document.querySelectorAll('button')]
const click = (name) => act(async () => {
  buttons().find((b) => b.textContent.trim() === name || b.getAttribute('aria-label') === name).click()
})
const labels = () => [...document.querySelectorAll('input[id^="signup-field-label-"]')]
const keys = () => [...document.querySelectorAll('code')].map((el) => el.textContent)
const type = (input, value) => act(async () => {
  Object.getOwnPropertyDescriptor(win.HTMLInputElement.prototype, 'value').set.call(input, value)
  input.dispatchEvent(new win.Event('input', { bubbles: true }))
})

beforeEach(async () => {
  save.mockClear()
  root = createRoot(document.body)
  await act(async () => root.render(createElement(OrgSignupFields)))
})
afterEach(async () => { await act(async () => root.unmount()) })

describe('custom signup fields', () => {
  test('a saved field needs two delete clicks, a new field only one', async () => {
    await click('Delete')
    expect(keys()).toEqual(['team', 'region'])
    await click('Delete')
    expect(keys()).toEqual(['region'])
    await click('Add field')
    await act(async () => document.querySelectorAll('button[aria-label="Delete"]')[1].click())
    expect(keys()).toEqual(['region'])
  })

  test('a new label keeps generating a fresh key after passing through a deleted key', async () => {
    await click('Delete')
    await click('Delete')
    await click('Add field')
    await type(labels()[1], 'Team')
    expect(keys()).toEqual(['region', 'team_2'])
    await type(labels()[1], 'Team size')
    await type(labels()[0], 'Location')
    expect(keys()).toEqual(['region', 'team_size'])
    await click('dashboard.users.dash.signup_fields.save')
    expect(save.mock.calls[0][1].fields).toEqual([
      { ...saved[1], order: 0, label: 'Location' },
      { ...saved[0], order: 1, key: 'team_size', label: 'Team size' },
    ])
  })

  test('typing a removed key manually blocks saving but leaves the new key editable', async () => {
    await click('Delete')
    await click('Delete')
    await click('Add field')
    await type(labels()[1], 'Size')
    await act(async () => document.querySelectorAll('button[aria-expanded]')[1].click())
    const key = document.querySelector('input[id^="signup-field-key-"]')
    await type(key, 'team')
    expect(key.disabled).toBe(false)
    await click('dashboard.users.dash.signup_fields.save')
    expect(save).not.toHaveBeenCalled()
    await type(key, 'team_size')
    await click('dashboard.users.dash.signup_fields.save')
    expect(save.mock.calls[0][1].fields[1].key).toBe('team_size')
  })
})
