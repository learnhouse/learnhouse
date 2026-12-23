import { describe, expect, test } from 'bun:test'

import { MAX_FAVORITES, parseFavorites, toggleFavorite } from '../lib/dash/favorites'
import { MAX_RECENT_COURSES, keepOrder, parseRecentCourses, recentWithFallback, withVisit } from '../lib/dash/recentCourses'

const course = (id, name = `Course ${id}`) => ({ course_uuid: `course_${id}`, name })
const ids = (list) => list.map((c) => c.course_uuid)

describe('last opened courses', () => {
  test('a visit moves the course to the front without repeating it', () => {
    const list = [course('a'), course('b'), course('c')]
    expect(ids(withVisit(list, course('c')))).toEqual(['course_c', 'course_a', 'course_b'])
  })

  test('the list stops growing at its limit', () => {
    let list = []
    for (let i = 0; i < MAX_RECENT_COURSES + 5; i++) list = withVisit(list, course(i))
    expect(list).toHaveLength(MAX_RECENT_COURSES)
    expect(list[0].course_uuid).toBe(`course_${MAX_RECENT_COURSES + 4}`)
  })

  test('latest courses fill the list up after the opened ones', () => {
    const shown = recentWithFallback([course('b')], [course('a'), course('b'), course('c')], 3)
    expect(ids(shown)).toEqual(['course_b', 'course_a', 'course_c'])
  })

  test('an opened course shows its current name', () => {
    const shown = recentWithFallback([course('a', 'Old name')], [course('a', 'New name')], 3)
    expect(shown[0].name).toBe('New name')
  })

  test('rows stay put while the same courses are listed', () => {
    const next = [course('b'), course('a')]
    const id = (c) => c.course_uuid
    expect(ids(keepOrder(['course_a', 'course_b'], next, id))).toEqual(['course_a', 'course_b'])
    expect(ids(keepOrder(['course_a', 'course_z'], next, id))).toEqual(['course_b', 'course_a'])
  })

  test('garbage in storage reads as empty', () => {
    expect(parseRecentCourses({})).toEqual([])
    expect(parseRecentCourses([null, { name: 'x' }, course('a')])).toEqual([course('a')])
  })
})

describe('favorites', () => {
  const fav = (ref, org_id = 1, kind = 'course') => ({ org_id, kind, ref, label: ref })

  test('toggling adds at the end, then removes', () => {
    const added = toggleFavorite([fav('a')], fav('b'))
    expect(added.map((f) => f.ref)).toEqual(['a', 'b'])
    expect(toggleFavorite(added, fav('a')).map((f) => f.ref)).toEqual(['b'])
  })

  test('the same page in another organization is its own favorite', () => {
    expect(toggleFavorite([fav('paths', 1, 'page')], fav('paths', 2, 'page'))).toHaveLength(2)
  })

  test('a full list drops its oldest entry', () => {
    const full = Array.from({ length: MAX_FAVORITES }, (_, i) => fav(`c${i}`))
    const next = toggleFavorite(full, fav('new'))
    expect(next).toHaveLength(MAX_FAVORITES)
    expect(next[0].ref).toBe('c1')
    expect(next.at(-1).ref).toBe('new')
  })

  test('unknown entries are dropped', () => {
    expect(parseFavorites('x')).toEqual([])
    expect(parseFavorites([fav('a'), { org_id: 1, kind: 'other', ref: 'b' }, { kind: 'page', ref: 'c' }])).toEqual([fav('a')])
  })
})
