import { afterEach, describe, expect, mock, test } from 'bun:test'

import {
  addUserGroupToActivity,
  createActivity,
  createExternalVideoActivity,
  deleteActivity,
  removeUserGroupFromActivity,
} from '../services/courses/activities'
import { deleteActivities } from '../lib/courses/deleteActivities'

const realFetch = globalThis.fetch
const answer = (make) => { globalThis.fetch = mock(async () => make()) }

afterEach(() => {
  globalThis.fetch = realFetch
})

const calls = [
  ['createActivity', () => createActivity({ name: 'Intro' }, 4, 1, 'token')],
  ['createExternalVideoActivity', () => createExternalVideoActivity({ name: 'Intro' }, 'activity', 4, 'token')],
  ['deleteActivity', () => deleteActivity('activity_1', 'token')],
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

test('an activity already removed by another editor can be deleted again', async () => {
  answer(() => Response.json({ detail: 'Activity not found' }, { status: 404 }))
  await expect(deleteActivity('activity_1', 'token')).resolves.toBeUndefined()
})

test('any other missing record is still a failed delete', async () => {
  answer(() => Response.json({ detail: 'Course not found' }, { status: 404 }))
  await expect(deleteActivity('activity_1', 'token')).rejects.toMatchObject({ status: 404 })
})

test('deleting several activities carries on after a failure and says which are left', async () => {
  const requests = []
  globalThis.fetch = mock(async (url) => {
    const path = String(url).split('/api/v1/')[1]
    requests.push(path)
    if (path === 'activities/activity_1') return Response.json({ detail: 'Permission denied' }, { status: 403 })
    if (path === 'assignments/activity/activity_2') return new Response('<html>Bad Gateway</html>', { status: 502 })
    if (path === 'activities/activity_3') throw new TypeError('Failed to fetch')
    return Response.json({})
  })
  const result = await deleteActivities([
    { activity_uuid: 'activity_1' },
    { activity_uuid: 'activity_2', activity_type: 'TYPE_ASSIGNMENT' },
    { activity_uuid: 'activity_3' },
    { activity_uuid: 'activity_4', activity_type: 'TYPE_ASSIGNMENT' },
  ], 'token')
  expect(result).toEqual({ deleted: ['activity_4'], failed: ['activity_1', 'activity_2', 'activity_3'] })
  // An assignment that is still there keeps its activity.
  expect(requests).not.toContain('activities/activity_2')
  expect(requests.slice(-2)).toEqual(['assignments/activity/activity_4', 'activities/activity_4'])
})
