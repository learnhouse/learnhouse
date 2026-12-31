/**
 * Saves an episode's details, then its new files one by one, and refreshes the
 * list. When a file is refused the details are already saved, so the list is
 * refreshed all the same before the error is passed on.
 */
export async function saveEpisodeChanges({
  details,
  files,
  refresh,
}: {
  details: () => Promise<unknown>
  files: (() => Promise<unknown>)[]
  refresh: () => Promise<unknown>
}): Promise<void> {
  await details()
  try {
    for (const upload of files) await upload()
  } catch (error) {
    await refresh().catch(() => undefined)
    throw error
  }
  await refresh()
}
