import { afterEach, describe, expect, test } from 'bun:test'
import { removeActivity } from '../components/Dashboard/Pages/Course/EditCourseStructure/removeActivity.ts'

// A lesson the server refused to delete must stay in the outline: hidden, it
// would be dropped from the course at the next reorder.
const realFetch = globalThis.fetch
afterEach(() => {
  globalThis.fetch = realFetch
})

const answer = (statuses) => {
  const calls = []
  globalThis.fetch = async (url, init) => {
    const kind = String(url).includes('assignments/') ? 'assignment' : 'activity'
    calls.push(`${init.method} ${kind}`)
    return new Response(JSON.stringify({ detail: 'x' }), { status: statuses[kind] ?? 200 })
  }
  return calls
}
const page = { activity_uuid: 'activity_1', activity_type: 'TYPE_DYNAMIC' }
const assignment = { activity_uuid: 'activity_2', activity_type: 'TYPE_ASSIGNMENT' }

describe('removeActivity', () => {
  test('is true only when the server deleted it', async () => {
    answer({ activity: 200 })
    expect(await removeActivity(page, 'token')).toBe(true)
    for (const status of [403, 404, 500]) {
      answer({ activity: status })
      expect(await removeActivity(page, 'token')).toBe(false)
    }
  })

  test('stops when the assignment behind it cannot go', async () => {
    const calls = answer({ assignment: 403 })
    expect(await removeActivity(assignment, 'token')).toBe(false)
    expect(calls).toEqual(['DELETE assignment'])
  })

  test('goes on when that assignment is already gone', async () => {
    const calls = answer({ assignment: 404 })
    expect(await removeActivity(assignment, 'token')).toBe(true)
    expect(calls).toEqual(['DELETE assignment', 'DELETE activity'])
  })
})
