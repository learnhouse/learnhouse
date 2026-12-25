import { afterEach, describe, expect, mock, test } from 'bun:test'

import {
  addUserGroupToActivity,
  createActivity,
  createExternalVideoActivity,
  removeUserGroupFromActivity,
} from '../services/courses/activities'

const realFetch = globalThis.fetch
const answer = (make) => { globalThis.fetch = mock(async () => make()) }

afterEach(() => {
  globalThis.fetch = realFetch
})

const calls = [
  ['createActivity', () => createActivity({ name: 'Intro' }, 4, 1, 'token')],
  ['createExternalVideoActivity', () => createExternalVideoActivity({ name: 'Intro' }, 'activity', 4, 'token')],
  ['addUserGroupToActivity', () => addUserGroupToActivity('activity_1', 'usergroup_1', 'token')],
  ['removeUserGroupFromActivity', () => removeUserGroupFromActivity('activity_1', 'usergroup_1', 'token')],
]

describe.each(calls)('%s', (_name, call) => {
  test('returns the server answer when it worked', async () => {
    answer(() => Response.json({ activity_uuid: 'activity_1' }))
    expect(await call()).toEqual({ activity_uuid: 'activity_1' })
  })

  test('rejects with the server message when it was refused', async () => {
    answer(() => Response.json({ detail: 'Permission denied' }, { status: 403 }))
    await expect(call()).rejects.toMatchObject({ status: 403, detail: 'Permission denied' })
  })

  test('rejects when the error body is not JSON', async () => {
    answer(() => new Response('<html>Bad Gateway</html>', { status: 502 }))
    await expect(call()).rejects.toMatchObject({ status: 502 })
  })

  test('rejects when the request never got through', async () => {
    answer(() => { throw new TypeError('Failed to fetch') })
    await expect(call()).rejects.toThrow('Failed to fetch')
  })
})
