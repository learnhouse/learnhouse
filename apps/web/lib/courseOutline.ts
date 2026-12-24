/** A course's chapters and activities, as the editor shows them and as the API saves them. */

type Activity = { id: number; activity_uuid: string }
type Chapter = { id: number; chapter_uuid: string; activities?: Activity[] }

/** The order call's payload for the outline on screen. */
export function outlineOrder(chapters: Chapter[]) {
  return {
    chapter_order_by_ids: chapters.map((chapter) => ({
      chapter_id: chapter.id,
      activities_order_by_ids: (chapter.activities ?? []).map((activity) => ({ activity_id: activity.id })),
    })),
  }
}

/**
 * The server's outline, with chapters and activities where the editor has put
 * them. While something waits for Save, this shows what was added meanwhile
 * (by this editor, a colleague or an AI app), at the end of its chapter, and
 * drops what was deleted, without undoing a move.
 */
export function mergeOutline<C extends Chapter>(here: C[], server: C[]): C[] {
  const chapters = new Map(server.map((c) => [c.chapter_uuid, c]))
  const activities = new Map(server.flatMap((c) => c.activities ?? []).map((a) => [a.activity_uuid, a]))
  const placed = new Set(here.flatMap((c) => (chapters.has(c.chapter_uuid) ? (c.activities ?? []) : [])).map((a) => a.activity_uuid))
  const added = (c: C) => (c.activities ?? []).filter((a) => !placed.has(a.activity_uuid))
  const known = new Set(here.map((c) => c.chapter_uuid))
  return [
    ...here.flatMap((c) => {
      const saved = chapters.get(c.chapter_uuid)
      if (!saved) return []
      const kept = (c.activities ?? []).flatMap((a) => activities.get(a.activity_uuid) ?? [])
      return [{ ...saved, activities: [...kept, ...added(saved)] }]
    }),
    ...server.filter((c) => !known.has(c.chapter_uuid)).map((c) => ({ ...c, activities: added(c) })),
  ]
}
