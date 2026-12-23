import { describe, expect, test } from 'bun:test'

const { canEditContent } = await import('../lib/rbac/canEditContent.ts')

const session = (rights, org_uuid = 'org_a') => ({
  user: { user_uuid: 'user_me' },
  roles: [{ org: { org_uuid }, role: { rights } }],
})
const by = (user_uuid, authorship_status = 'ACTIVE', authorship = 'CONTRIBUTOR') => ({ authors: [{ user: { user_uuid }, authorship, authorship_status }] })

const INSTRUCTOR = { courses: { action_update: false, action_update_own: true } }
const MANAGER = { courses: { action_update: true } }

describe('canEditContent', () => {
  test.each([
    ['an instructor edits what they author', INSTRUCTOR, by('user_me'), true],
    ['but not what was only shared with them', INSTRUCTOR, by('user_other'), false],
    ['nor before their contribution is accepted', INSTRUCTOR, by('user_me', 'PENDING'), false],
    ['nor what they are only a Reporter on', INSTRUCTOR, by('user_me', 'ACTIVE', 'REPORTER'), false],
    ['a role that edits everything edits any of it', MANAGER, by('user_other'), true],
    ['authors can be missing', INSTRUCTOR, {}, false],
    ['or have lost their account', INSTRUCTOR, { authors: [{ user: null }] }, false],
  ])('%s', (_name, rights, item, expected) => {
    expect(canEditContent(session(rights), 'org_a', 'courses', item)).toBe(expected)
  })

  test('rights count for their own organization and kind only', () => {
    expect(canEditContent(session(MANAGER, 'org_b'), 'org_a', 'courses', by('user_other'))).toBe(false)
    expect(canEditContent(session(MANAGER), 'org_a', 'podcasts', by('user_other'))).toBe(false)
  })

  test('nobody edits before the session has loaded', () => {
    expect(canEditContent(undefined, 'org_a', 'courses', by('user_me'))).toBe(false)
  })
})
