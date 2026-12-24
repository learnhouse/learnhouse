import { describe, expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { mergeOutline, outlineOrder } from '../lib/courseOutline.ts'

const lesson = (id, extra = {}) => ({ id, activity_uuid: `activity_${id}`, name: `Lesson ${id}`, ...extra })
const chapter = (id, ...activities) => ({ id, chapter_uuid: `chapter_${id}`, name: `Chapter ${id}`, activities })
const shape = (chapters) => chapters.map((c) => [c.id, c.activities.map((a) => a.id)])

describe('mergeOutline', () => {
  test('keeps a move that is not saved yet', () => {
    const server = [chapter(1, lesson(10), lesson(11)), chapter(2)]
    const here = [chapter(2, lesson(10)), chapter(1, lesson(11))]
    expect(shape(mergeOutline(here, server))).toEqual([[2, [10]], [1, [11]]])
  })

  test('shows what was added meanwhile at the end of its chapter', () => {
    const here = [chapter(2, lesson(10)), chapter(1, lesson(11))]
    const server = [chapter(1, lesson(10), lesson(11), lesson(12)), chapter(2), chapter(3, lesson(13))]
    expect(shape(mergeOutline(here, server))).toEqual([[2, [10]], [1, [11, 12]], [3, [13]]])
  })

  test('drops what was deleted meanwhile, and only that', () => {
    const here = [chapter(1, lesson(10), lesson(11)), chapter(2)]
    expect(shape(mergeOutline(here, [chapter(1, lesson(11))]))).toEqual([[1, [11]]])
    // A lesson moved here into a chapter deleted there goes back where the server has it.
    const moved = [chapter(1), chapter(2, lesson(10))]
    expect(shape(mergeOutline(moved, [chapter(1, lesson(10))]))).toEqual([[1, [10]]])
  })

  test('takes names and states from the server, and leaves its answer untouched', () => {
    const server = [chapter(1, lesson(10, { published: true }))]
    const before = JSON.stringify(server)
    const [first] = mergeOutline([chapter(1, lesson(10, { published: false }))], server)
    expect(first.activities[0].published).toBe(true)
    first.activities.push(lesson(99))
    expect(JSON.stringify(server)).toBe(before)
  })
})

test('outlineOrder sends every chapter and activity by id', () => {
  expect(outlineOrder([chapter(2, lesson(10)), { id: 1, chapter_uuid: 'chapter_1' }])).toEqual({
    chapter_order_by_ids: [
      { chapter_id: 2, activities_order_by_ids: [{ activity_id: 10 }] },
      { chapter_id: 1, activities_order_by_ids: [] },
    ],
  })
})

test("editing a task's text never sends its points", () => {
  const source = readFileSync(
    new URL(
      '../app/orgs/[orgslug]/dash/assignments/[assignmentuuid]/_components/TaskEditor/Subs/TaskInlineDetails.tsx',
      import.meta.url
    ),
    'utf8'
  )
  expect(source).not.toContain('max_grade_value')
})
