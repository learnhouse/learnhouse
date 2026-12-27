/**
 * Quits each course in turn and stops at the first failure, which the caller
 * gets. `refresh` always runs: the courses before a failure are already gone.
 */
export async function quitCourses(
  courseUuids: string[],
  { quit, onProgress, refresh }: {
    quit: (courseUuid: string) => Promise<unknown>
    onProgress: (percent: number) => void
    refresh: () => Promise<unknown>
  }
): Promise<void> {
  try {
    for (let i = 0; i < courseUuids.length; i++) {
      await quit(courseUuids[i])
      onProgress(Math.round(((i + 1) / courseUuids.length) * 100))
    }
  } finally {
    await refresh()
  }
}
