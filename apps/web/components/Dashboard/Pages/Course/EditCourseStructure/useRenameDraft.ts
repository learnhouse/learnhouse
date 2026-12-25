'use client'
import { useTranslation } from 'react-i18next'
import { useQueryClient } from '@tanstack/react-query'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useCourse } from '@components/Contexts/CourseContext'
import { updateChapter } from '@services/courses/chapters'
import { updateActivity } from '@services/courses/activities'
import { useSectionDraft } from '../courseEditorSave'

type Renames = {
  chapters: Record<string, string>
  activities: Record<string, string>
  // Chapter description by chapter id; '' removes it.
  descriptions?: Record<string, string>
  // Chapter emoji by chapter id; '' removes it.
  emojis?: Record<string, string>
  // Lesson emoji by activity uuid; '' removes it.
  activityEmojis?: Record<string, string>
}

const EMPTY: Renames = { chapters: {}, activities: {}, descriptions: {}, emojis: {}, activityEmojis: {} }

// Chapter and activity names, emojis and chapter descriptions edited inline on
// the Content tab. They are staged here and sent by the header Save, like every
// other field. Creating, deleting, publishing and locking stay immediate actions.
export function useRenameDraft() {
  const { t } = useTranslation()
  const session = useLHSession() as any
  const accessToken = session?.data?.tokens?.access_token
  const queryClient = useQueryClient()
  const course = useCourse() as any
  const cleanUuid = String(course?.courseStructure?.course_uuid ?? '').replace(/^course_/, '')

  const chapterNameById = (id: string): string =>
    course?.courseStructure?.chapters?.find((c: any) => String(c.id) === id)?.name ?? id

  // Edits to something deleted since have nowhere to go: sending them fails
  // for ever, and so would every later save.
  const alive = (value: Renames): Renames => {
    const chapters: any[] | undefined = course?.courseStructure?.chapters
    if (!chapters) return value
    const ids = new Set(chapters.map((c) => String(c.id)))
    const uuids = new Set(chapters.flatMap((c) => (c.activities ?? []).map((a: any) => a.activity_uuid)))
    const only = (edits: Record<string, string> | undefined, known: Set<string>) =>
      Object.fromEntries(Object.entries(edits ?? {}).filter(([id]) => known.has(id)))
    return {
      chapters: only(value.chapters, ids),
      activities: only(value.activities, uuids),
      descriptions: only(value.descriptions, ids),
      emojis: only(value.emojis, ids),
      activityEmojis: only(value.activityEmojis, uuids),
    }
  }

  const draft = useSectionDraft<Renames>('content-names', {
    label: t('dashboard.courses.editor.content.outline_section'),
    tab: 'content',
    validate: (edits: Renames) => {
      const value = alive(edits)
      return [...Object.values(value.chapters), ...Object.values(value.activities)].some((name) => !name.trim())
        ? t('dashboard.courses.editor.content.name_required')
        : null
    },
    save: async (edits: Renames) => {
      const value = alive(edits)
      const failed: string[] = []
      const emojis = value.emojis ?? {}
      const descriptions = value.descriptions ?? {}
      // One request per chapter, carrying everything that changed on it. The API
      // merges extra_metadata, so other keys on the chapter are kept.
      const chapterIds = new Set([...Object.keys(value.chapters), ...Object.keys(descriptions), ...Object.keys(emojis)])
      for (const id of chapterIds) {
        const payload: Record<string, unknown> = {}
        if (id in value.chapters) payload.name = value.chapters[id].trim()
        if (id in descriptions) payload.description = descriptions[id].trim()
        if (id in emojis) payload.extra_metadata = { emoji: emojis[id] || null }
        try {
          await updateChapter(id, payload, accessToken)
        } catch {
          failed.push(value.chapters[id] ?? chapterNameById(id))
        }
      }
      const activityEmojis = value.activityEmojis ?? {}
      for (const uuid of new Set([...Object.keys(value.activities), ...Object.keys(activityEmojis)])) {
        const payload: Record<string, unknown> = {}
        if (uuid in value.activities) payload.name = value.activities[uuid].trim()
        if (uuid in activityEmojis) payload.extra_metadata = { emoji: activityEmojis[uuid] || null }
        const res = await updateActivity(payload, uuid, accessToken).catch(() => ({ success: false }))
        if (res?.success === false) failed.push(value.activities[uuid] ?? activityEmojis[uuid] ?? uuid)
      }
      await queryClient.invalidateQueries({ queryKey: ['course', cleanUuid, 'meta'] })
      if (failed.length > 0) {
        throw new Error(t('dashboard.courses.editor.content.rename_failed', { names: failed.join(', ') }))
      }
    },
  })

  const value = draft.value ?? EMPTY

  const write = (next: Renames) => {
    const empty =
      Object.keys(next.chapters).length === 0 &&
      Object.keys(next.activities).length === 0 &&
      Object.keys(next.descriptions ?? {}).length === 0 &&
      Object.keys(next.emojis ?? {}).length === 0 &&
      Object.keys(next.activityEmojis ?? {}).length === 0
    if (empty) draft.clear()
    else draft.set(next)
  }

  return {
    chapterName: (id: string | number, fallback: string) => value.chapters[String(id)] ?? fallback,
    activityName: (uuid: string, fallback: string) => value.activities[uuid] ?? fallback,
    isChapterRenamed: (id: string | number) =>
      [value.chapters, value.descriptions, value.emojis].some((edits) => String(id) in (edits ?? {})),
    chapterDescription: (id: string | number, saved: string) => (value.descriptions ?? {})[String(id)] ?? saved,
    // Passing the saved text drops the edit; '' means "remove".
    setChapterDescription: (id: string | number, text: string, saved: string) => {
      const descriptions = { ...(value.descriptions ?? {}) }
      if (text === saved) delete descriptions[String(id)]
      else descriptions[String(id)] = text
      write({ ...value, descriptions })
    },
    chapterEmoji: (id: string | number, saved: string) => (value.emojis ?? {})[String(id)] ?? saved,
    // Passing the saved emoji drops the edit; '' means "remove".
    setChapterEmoji: (id: string | number, emoji: string, saved: string) => {
      const emojis = { ...(value.emojis ?? {}) }
      if (emoji === saved) delete emojis[String(id)]
      else emojis[String(id)] = emoji
      write({ ...value, emojis })
    },
    isActivityRenamed: (uuid: string) => uuid in value.activities || uuid in (value.activityEmojis ?? {}),
    activityEmoji: (uuid: string, saved: string) => (value.activityEmojis ?? {})[uuid] ?? saved,
    setActivityEmoji: (uuid: string, emoji: string, saved: string) => {
      const activityEmojis = { ...(value.activityEmojis ?? {}) }
      if (emoji === saved) delete activityEmojis[uuid]
      else activityEmojis[uuid] = emoji
      write({ ...value, activityEmojis })
    },
    // Passing the saved name drops the edit instead of staging a no-op.
    renameChapter: (id: string | number, name: string, saved: string) => {
      const chapters = { ...value.chapters }
      if (name === saved) delete chapters[String(id)]
      else chapters[String(id)] = name
      write({ ...value, chapters })
    },
    renameActivity: (uuid: string, name: string, saved: string) => {
      const activities = { ...value.activities }
      if (name === saved) delete activities[uuid]
      else activities[uuid] = name
      write({ ...value, activities })
    },
  }
}
