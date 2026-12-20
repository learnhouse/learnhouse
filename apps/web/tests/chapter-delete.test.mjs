import { afterEach, expect, mock, test } from 'bun:test'

import { deleteChapter } from '../services/courses/chapters'

const realFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = realFetch
})

test('a chapter already removed by another editor can be deleted again', async () => {
  globalThis.fetch = mock(async () =>
    Response.json({ detail: 'Chapter does not exist' }, { status: 404 })
  )

  await expect(deleteChapter(12, 'test-token')).resolves.toBeUndefined()
})

test('a failed delete remains an error when the chapter may still exist', async () => {
  globalThis.fetch = mock(async () =>
    Response.json({ detail: 'Permission denied' }, { status: 403 })
  )

  await expect(deleteChapter(12, 'test-token')).rejects.toThrow('Permission denied')
})
