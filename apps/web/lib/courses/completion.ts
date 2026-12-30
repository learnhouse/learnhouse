// Course-completion checks against the learner's trail.
//
// Trail runs carry the course as `run.course.course_uuid` and steps as
// `{ activity_id, complete }`. The activity page used to look for
// `run.course_uuid` and `step.activity_uuid`, which never exist, so it never
// saw a course as finished: `course_completed` was never sent and finishing
// the last open lesson out of order skipped the end page.

const clean = (uuid: unknown) => String(uuid ?? '').replace(/^course_/, '')

function findRun(trail: any, courseUuid: string): any | null {
  const key = clean(courseUuid)
  if (!key) return null
  const runs = Array.isArray(trail?.runs) ? trail.runs : []
  return runs.find((run: any) => clean(run?.course?.course_uuid ?? run?.course_uuid) === key) ?? null
}

function courseActivityIds(course: any): number[] {
  const ids: number[] = []
  for (const chapter of course?.chapters ?? []) {
    for (const activity of chapter?.activities ?? []) {
      if (typeof activity?.id === 'number') ids.push(activity.id)
    }
  }
  return ids
}

function completedIds(run: any): Set<number> {
  const done = new Set<number>()
  for (const step of run?.steps ?? []) {
    if (step?.complete === true && typeof step.activity_id === 'number') done.add(step.activity_id)
  }
  return done
}

export type CourseProgress = { done: number; total: number; percent: number; completed: boolean }

/**
 * Progress of one trail run, from the counts the API makes (published
 * activities only). 100% is kept for a finished course: 199 of 200 is 99%.
 */
export function runProgress(run: any): CourseProgress {
  const total = Number(run?.course_total_steps) || 0
  const steps: any[] = Array.isArray(run?.steps) ? run.steps : []
  const done = Math.min(total, Number(run?.course_completed_steps ?? steps.filter((s) => s?.complete !== false).length) || 0)
  const completed = total > 0 && done >= total
  const percent = completed ? 100 : total > 0 ? Math.min(99, Math.round((done / total) * 100)) : 0
  return { done, total, percent, completed }
}

/** The learner's progress in a course, or null when they haven't started it. */
export function courseProgress(trail: any, courseUuid: string): CourseProgress | null {
  const run = findRun(trail, courseUuid)
  return run ? runProgress(run) : null
}

/** True when every activity in the course is complete in this trail. */
export function isCourseComplete(trail: any, course: any): boolean {
  const ids = courseActivityIds(course)
  if (ids.length === 0) return false
  const run = findRun(trail, course?.course_uuid)
  if (!run) return false
  const done = completedIds(run)
  return ids.every((id) => done.has(id))
}

/**
 * True when marking `activityId` complete finishes the course: every other
 * activity is already complete. Works before the trail has a run for the
 * course (a one-activity course).
 */
export function willCompleteCourse(trail: any, course: any, activityId: number): boolean {
  const ids = courseActivityIds(course)
  if (!ids.includes(activityId)) return false
  const done = completedIds(findRun(trail, course?.course_uuid))
  return ids.every((id) => id === activityId || done.has(id))
}
