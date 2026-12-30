import { describe, expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { mapActivities, mergeOutline, outlineOrder } from '../lib/courseOutline.ts'

const lesson = (id, extra = {}) => ({ id, activity_uuid: `activity_${id}`, name: `Lesson ${id}`, ...extra })
const chapter = (id, ...activities) => ({ id, chapter_uuid: `chapter_${id}`, name: `Chapter ${id}`, activities })
const shape = (chapters) => chapters.map((c) => [c.id, c.activities.map((a) => a.id)])

describe('mergeOutline', () => {
  const base = [chapter(1, lesson(10), lesson(11)), chapter(2, lesson(20))]

  test('keeps the moves that wait for Save', () => {
    const here = [chapter(2, lesson(10), lesson(20)), chapter(1, lesson(11))]
    expect(shape(mergeOutline(here, base, base))).toEqual([[2, [10, 20]], [1, [11]]])
  })

  test('shows what was added meanwhile, after what was there', () => {
    const here = [chapter(2, lesson(10), lesson(20)), chapter(1, lesson(11))]
    const server = [chapter(1, lesson(10), lesson(12), lesson(11)), chapter(2, lesson(20), lesson(21)), chapter(3, lesson(30))]
    expect(shape(mergeOutline(here, server, base))).toEqual([[2, [10, 20, 21]], [1, [11, 12]], [3, [30]]])
  })

  test("does not undo a colleague's move", () => {
    // Lesson 20 moved to chapter 1 there, and the chapters swapped, while lesson 11 went up here.
    const here = [chapter(1, lesson(11), lesson(10)), chapter(2, lesson(20))]
    const server = [chapter(2), chapter(1, lesson(20), lesson(10), lesson(11))]
    expect(shape(mergeOutline(here, server, base))).toEqual([[2, []], [1, [11, 10, 20]]])
  })

  test('a lesson moved on both sides is only where it was put here', () => {
    const three = [...base, chapter(3)]
    const here = [chapter(1, lesson(11)), chapter(2, lesson(20)), chapter(3, lesson(10))]
    const server = [chapter(1, lesson(11)), chapter(2, lesson(20), lesson(10)), chapter(3)]
    expect(shape(mergeOutline(here, server, three))).toEqual([[1, [11]], [2, [20]], [3, [10]]])
    // Also out of a chapter this page had never seen.
    expect(shape(mergeOutline(here, [chapter(1, lesson(11)), chapter(2, lesson(20)), chapter(3), chapter(4, lesson(10))], three))).toEqual(
      [[1, [11]], [2, [20]], [3, [10]], [4, []]]
    )
  })

  test('drops what was deleted meanwhile, and only that', () => {
    const here = [chapter(1, lesson(11)), chapter(2, lesson(10), lesson(20))]
    expect(shape(mergeOutline(here, [chapter(1, lesson(10)), chapter(2, lesson(20))], base))).toEqual([[1, []], [2, [10, 20]]])
    // Moved into a chapter that is gone: it is still where the server has it.
    expect(shape(mergeOutline(here, [chapter(1, lesson(10), lesson(11))], base))).toEqual([[1, [11, 10]]])
  })

  test('a lesson that sits in two chapters keeps both places', () => {
    const here = [chapter(1, lesson(11), lesson(10)), chapter(2, lesson(20))]
    const server = [chapter(1, lesson(10), lesson(11)), chapter(2, lesson(20), lesson(10))]
    expect(shape(mergeOutline(here, server, base))).toEqual([[1, [11, 10]], [2, [20, 10]]])
  })

  test('takes names and states from the server, and leaves its answer untouched', () => {
    const server = [chapter(1, lesson(10, { published: true }), lesson(11)), chapter(2, lesson(20))]
    const before = JSON.stringify(server)
    const [first] = mergeOutline([chapter(1, lesson(11), lesson(10, { published: false })), chapter(2, lesson(20))], server, base)
    expect(first.activities.map((a) => a.published)).toEqual([undefined, true])
    first.activities.push(lesson(99))
    expect(JSON.stringify(server)).toBe(before)
  })
})

test('mapActivities changes one activity where it is now, or takes it out', () => {
  const dragged = [chapter(1, lesson(11)), chapter(2, lesson(20), lesson(10)), { id: 3, chapter_uuid: 'chapter_3' }]
  const only = (id, change) => (a) => (a.id === id ? change(a) : a)
  const published = mapActivities(dragged, only(10, (a) => ({ ...a, published: true })))
  expect(shape(published)).toEqual([[1, [11]], [2, [20, 10]], [3, []]])
  expect(published[1].activities.map((a) => a.published)).toEqual([undefined, true])
  expect(shape(mapActivities(dragged, only(10, () => null)))).toEqual([[1, [11]], [2, [20]], [3, []]])
})

test('outlineOrder sends the outline and the one it was made from', () => {
  const base = [chapter(1, lesson(10)), chapter(2)]
  expect(outlineOrder([chapter(2, lesson(10)), { id: 1, chapter_uuid: 'chapter_1' }], base)).toEqual({
    chapter_order_by_ids: [
      { chapter_id: 2, activities_order_by_ids: [{ activity_id: 10 }] },
      { chapter_id: 1, activities_order_by_ids: [] },
    ],
    base: [
      { chapter_id: 1, activities_order_by_ids: [{ activity_id: 10 }] },
      { chapter_id: 2, activities_order_by_ids: [] },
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
