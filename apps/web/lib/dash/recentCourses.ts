import { createLocalStore, useLocalStore } from './localStore'

// The courses a member opened last in the dashboard, newest first. Kept in
// this browser, per organization and member, with the name and picture they
// had then so the sidebar can list them without loading every course.

export interface RecentCourse {
  course_uuid: string
  name: string
  thumbnail_image?: string | null
}

export const MAX_RECENT_COURSES = 12
const NONE: RecentCourse[] = []

export function parseRecentCourses(raw: unknown): RecentCourse[] {
  if (!Array.isArray(raw)) return NONE
  return raw
    .filter((c) => c && typeof c.course_uuid === 'string' && typeof c.name === 'string')
    .slice(0, MAX_RECENT_COURSES)
}

export function withVisit(list: RecentCourse[], course: RecentCourse): RecentCourse[] {
  return [course, ...list.filter((c) => c.course_uuid !== course.course_uuid)].slice(0, MAX_RECENT_COURSES)
}

/** What was opened first, then the organization's latest courses to fill the
 *  list up. A course found in `latest` shows its current name and picture. */
export function recentWithFallback(visited: RecentCourse[], latest: RecentCourse[], limit: number): RecentCourse[] {
  const fresh = new Map(latest.map((c) => [c.course_uuid, c]))
  const opened = visited.map((c) => fresh.get(c.course_uuid) ?? c)
  const seen = new Set(opened.map((c) => c.course_uuid))
  return [...opened, ...latest.filter((c) => !seen.has(c.course_uuid))].slice(0, limit)
}

/** Keep the order on screen while the same entries are listed, so opening one
 *  doesn't move the rows under the pointer. A new entry brings the new order. */
export function keepOrder<T>(shown: string[], next: T[], idOf: (_item: T) => string): T[] {
  const byId = new Map(next.map((item) => [idOf(item), item]))
  if (shown.length !== next.length || !shown.every((id) => byId.has(id))) return next
  return shown.map((id) => byId.get(id) as T)
}

const store = createLocalStore<RecentCourse[]>(parseRecentCourses, NONE)
const keyFor = (orgId?: number, userId?: number) => (orgId && userId ? `dash-recent-courses:${orgId}:${userId}` : '')

export function recordCourseVisit(orgId: number | undefined, userId: number | undefined, course: RecentCourse) {
  const key = keyFor(orgId, userId)
  if (!key || !course.course_uuid || !course.name) return
  store.set(key, withVisit(store.get(key), course))
}

export function forgetCourse(orgId: number | undefined, userId: number | undefined, courseUuid: string) {
  const key = keyFor(orgId, userId)
  if (key && store.get(key).some((c) => c.course_uuid === courseUuid)) {
    store.set(key, store.get(key).filter((c) => c.course_uuid !== courseUuid))
  }
}

export function useVisitedCourses(orgId?: number, userId?: number): RecentCourse[] {
  return useLocalStore(store, keyFor(orgId, userId))
}
