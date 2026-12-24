// The lesson Start, Continue and the progress page's "Next" lead to.

export type NextLesson = {
  activity: any
  chapter: any
  chapterIndex: number
  // Clean activity uuid, for the /activity/<id> link.
  activityId: string
  // False when no open lesson is left to do and this is only a place to land.
  unfinished: boolean
}

/**
 * The first open lesson the learner hasn't finished. When every open one is
 * done, the first open lesson; when none is open, the first lesson, whose page
 * explains the lock. `run` is the learner's trail run, if they started.
 */
export function getNextLesson(course: any, run?: any): NextLesson | null {
  // A step isn't always a finished lesson: sending an assignment back, or
  // trying it again, keeps the step and sets complete to false.
  const steps: any[] = Array.isArray(run?.steps) ? run.steps : []
  const doneIds = new Set(steps.filter((step) => step?.complete === true).map((step) => step.activity_id))

  const lessons: NextLesson[] = []
  const chapters: any[] = Array.isArray(course?.chapters) ? course.chapters : []
  chapters.forEach((chapter, chapterIndex) => {
    for (const activity of Array.isArray(chapter?.activities) ? chapter.activities : []) {
      // No uuid yet: a link to it would be /activity/null.
      if (!activity?.activity_uuid) continue
      lessons.push({
        activity,
        chapter,
        chapterIndex,
        activityId: String(activity.activity_uuid).replace('activity_', ''),
        unfinished: !activity.is_locked && !doneIds.has(activity.id),
      })
    }
  })

  return (
    lessons.find((lesson) => lesson.unfinished) ??
    lessons.find((lesson) => !lesson.activity.is_locked) ??
    lessons[0] ??
    null
  )
}
