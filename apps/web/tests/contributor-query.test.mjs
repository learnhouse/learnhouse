import { afterEach, expect, mock, test } from 'bun:test'

import { getCourseContributors } from '../services/courses/courses'

const realFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = realFetch
})

test('contributors can share a query cache without a response wrapper', async () => {
  const contributors = [{ user_id: 1, authorship_status: 'ACTIVE' }]
  globalThis.fetch = mock(async () => Response.json(contributors))

  await expect(getCourseContributors('course_test', 'test-token')).resolves.toEqual(contributors)
})

test('an error response cannot become cached contributor data', async () => {
  globalThis.fetch = mock(async () =>
    Response.json({ detail: 'Course not found' }, { status: 404 })
  )

  await expect(getCourseContributors('course_test', 'test-token')).rejects.toThrow('Course not found')
})
