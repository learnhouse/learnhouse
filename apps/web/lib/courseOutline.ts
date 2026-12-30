/** A course's chapters and activities, as the editor shows them and as the API saves them. */

type Activity = { id: number; activity_uuid: string }
type Chapter = { id: number; chapter_uuid: string; activities?: Activity[] }

const orderOf = (chapters: Chapter[]) =>
  chapters.map((chapter) => ({
    chapter_id: chapter.id,
    activities_order_by_ids: (chapter.activities ?? []).map((activity) => ({ activity_id: activity.id })),
  }))

/**
 * The order call's payload: the outline on screen, and the one its moves
 * started from, so the API can tell them from places that are merely older.
 */
export function outlineOrder(chapters: Chapter[], base: Chapter[]) {
  return { chapter_order_by_ids: orderOf(chapters), base: orderOf(base) }
}

const ids = (activities: Activity[] | undefined) => (activities ?? []).map((a) => a.activity_uuid)

/** The outline with each activity changed; one that becomes null goes. */
export const mapActivities = (chapters: any[], change: (_activity: any) => any | null): any[] =>
  chapters.map((chapter) => ({ ...chapter, activities: (chapter.activities ?? []).map(change).filter(Boolean) }))

/** What is there `now`, in my order when I changed it, in its own order when I did not. */
function arrange(mine: string[], was: string[], now: string[]): string[] {
  if (mine.join() === was.join()) return now
  return [...mine.filter((id) => now.includes(id)), ...now.filter((id) => !mine.includes(id))]
}

/**
 * The server's outline with the moves made here that still wait for Save.
 * `base` is the outline those moves started from: what differs from it was
 * moved on purpose, everything else is as the server has it. So what a
 * colleague or an AI app added, moved or deleted meanwhile shows up, and saving
 * does not undo it. A lesson moved on both sides is only where it was put here.
 */
export function mergeOutline<C extends Chapter>(here: C[], server: C[], base: C[]): C[] {
  const chapters = new Map(server.map((c) => [c.chapter_uuid, c]))
  const activities = new Map(server.flatMap((c) => c.activities ?? []).map((a) => [a.activity_uuid, a]))
  const mine = new Map(here.map((c) => [c.chapter_uuid, ids(c.activities)]))
  const was = new Map(base.map((c) => [c.chapter_uuid, ids(c.activities)]))
  // Put into a chapter here, when both still exist.
  const movedIn = new Map(
    server.map(({ chapter_uuid: c }) => [
      c,
      (mine.get(c) ?? []).filter((id) => activities.has(id) && !(was.get(c) ?? []).includes(id)),
    ])
  )
  const moved = new Set([...movedIn.values()].flat())
  const order = arrange(
    here.map((c) => c.chapter_uuid),
    base.map((c) => c.chapter_uuid),
    server.map((c) => c.chapter_uuid)
  )
  return order.map((uuid) => {
    const chapter = chapters.get(uuid)!
    const mineHere = mine.get(uuid) ?? []
    const wasHere = was.get(uuid) ?? []
    const left = (id: string) => moved.has(id) && !mineHere.includes(id)
    const stays = ids(chapter.activities).filter((id) => !left(id))
    const now = [...stays, ...movedIn.get(uuid)!.filter((id) => !stays.includes(id))]
    return { ...chapter, activities: arrange(mineHere, wasHere, now).map((id) => activities.get(id)!) }
  })
}
