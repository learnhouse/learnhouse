'use client'
import React, { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { CircleNotch, Globe, Lock, Trash, X } from '@phosphor-icons/react'
import { useTranslation } from 'react-i18next'
import toast from 'react-hot-toast'
import { useMediaQuery } from 'usehooks-ts'
import { queryKeys } from '@lib/query/keys'
import { cn } from '@/lib/utils'
import { useCourse, useCourseDispatch } from '@components/Contexts/CourseContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { ConfirmDialog } from '@components/Dashboard/Shared/DashKit/DashKit'
import { SIDEBAR_COLLAPSED_WIDTH, useSidebarPrefs } from '@components/Dashboard/Menus/sidebarWidth'
import { updateActivity } from '@services/courses/activities'
import { revalidateTags } from '@services/utils/ts/requests'
import { removeActivity } from './removeActivity'
import type { ActivitySelection } from './useActivitySelection'

/**
 * What can be done with the picked activities: a small bar that rises at the
 * foot of the page, so the outline itself never moves and the actions stay in
 * reach however long the course is.
 */
export default function SelectionBar({ selection, courseUuid, orgslug }: { selection: ActivitySelection; courseUuid: string; orgslug: string }) {
  const { t } = useTranslation()
  const session = useLHSession() as any
  const token = session?.data?.tokens?.access_token
  const course = useCourse() as any
  const dispatch = useCourseDispatch() as any
  const queryClient = useQueryClient()
  const still = useReducedMotion()
  const phone = useMediaQuery('(max-width: 1023px)')
  const { collapsed, width } = useSidebarPrefs()
  const [busy, setBusy] = useState(false)
  const [confirming, setConfirming] = useState(false)

  const count = selection.ids.size
  const words = (key: string, options: Record<string, unknown> = {}) => t(`dashboard.courses.structure.bulk_actions.${key}`, options)

  // The outline as it is when the requests come back, not when they left: a
  // drag in between must not be undone.
  const latest = useRef(course)
  useEffect(() => {
    latest.current = course
  }, [course])

  // Already saved by the server: shown without touching other unsaved edits.
  const patch = (change: (_activity: any) => any | null) =>
    dispatch({
      type: 'patchStructure',
      payload: {
        chapters: latest.current.courseStructure.chapters.map((c: any) => ({ ...c, activities: c.activities.map(change).filter(Boolean) })),
      },
    })

  /** Runs an action on each picked activity; the ones that worked are shown. */
  const run = async (action: (_activity: any) => Promise<{ success?: boolean }>, change: (_activity: any) => any | null, success: string, error: string) => {
    setBusy(true)
    const picked = course.courseStructure.chapters.flatMap((c: any) => c.activities).filter((a: any) => selection.ids.has(a.activity_uuid))
    const done = new Set<string>()
    await Promise.all(
      picked.map((a: any) =>
        action(a).then(
          (res) => res?.success !== false && done.add(a.activity_uuid),
          () => undefined,
        ),
      ),
    )
    if (done.size) patch((a) => (done.has(a.activity_uuid) ? change(a) : a))
    if (done.size === picked.length) toast.success(words(success, { count: picked.length }))
    else toast.error(done.size ? words('partial_error', { failed: picked.length - done.size, total: picked.length }) : words(error))
    selection.clear()
    setBusy(false)
    await queryClient.invalidateQueries({ queryKey: queryKeys.courses.meta(courseUuid.replace(/^course_/, '')) })
    revalidateTags(['courses'], orgslug)
  }

  const publish = (published: boolean) =>
    run(
      (a) => updateActivity({ published }, a.activity_uuid, token),
      (a) => ({ ...a, published }),
      published ? 'publish_success' : 'unpublish_success',
      published ? 'publish_error' : 'unpublish_error',
    )
  const remove = () =>
    run(
      async (a) => ({ success: await removeActivity(a, token) }),
      () => null,
      'delete_success',
      'delete_error',
    )

  return (
    <>
      <div
        className="pointer-events-none fixed inset-x-0 bottom-[calc(var(--lh-mobile-nav-h)+14px)] z-30 flex justify-center px-4"
        // Centered on the page: past the sidebar, short of a panel beside it.
        style={phone ? undefined : { insetInlineStart: collapsed ? SIDEBAR_COLLAPSED_WIDTH : width, insetInlineEnd: 'var(--lh-page-shift, 0px)' }}
      >
        <AnimatePresence>
          {selection.active && (
            <motion.div
              role="toolbar"
              aria-label={words('selected', { count })}
              data-testid="selection-bar"
              data-page-bar
              initial={still ? { opacity: 0 } : { opacity: 0, y: 18, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={still ? { opacity: 0 } : { opacity: 0, y: 10, scale: 0.99, transition: { duration: 0.14, ease: 'easeIn' } }}
              transition={{ duration: 0.28, ease: [0.2, 0.8, 0.2, 1] }}
              className="lh-float pointer-events-auto flex h-12 items-center gap-0.5 rounded-2xl ps-2 pe-1.5"
            >
              <button
                type="button"
                onClick={selection.clear}
                aria-label={words('clear')}
                title={words('clear')}
                className="flex size-8 items-center justify-center rounded-lg text-neutral-400 transition-colors hover:bg-neutral-100 hover:text-neutral-800"
              >
                <X size={14} weight="bold" />
              </button>
              <span className="min-w-[5.5rem] ps-1 pe-3 text-[13px] font-semibold tabular-nums text-neutral-900">{words('selected', { count })}</span>
              <span aria-hidden="true" className="me-1 h-5 w-px bg-neutral-200" />
              {busy ? (
                <span className="flex h-9 w-40 items-center justify-center">
                  <CircleNotch size={16} className="animate-spin text-neutral-400" />
                </span>
              ) : (
                <>
                  <Action icon={<Globe size={15} />} label={t('dashboard.courses.structure.actions.publish')} onClick={() => publish(true)} />
                  <Action icon={<Lock size={15} />} label={t('dashboard.courses.structure.actions.unpublish')} onClick={() => publish(false)} />
                  <Action danger icon={<Trash size={15} />} label={words('delete')} onClick={() => setConfirming(true)} />
                </>
              )}
            </motion.div>
          )}
        </AnimatePresence>
      </div>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={words('delete_title')}
        message={words('delete_confirm', { count })}
        confirmLabel={words('delete_button')}
        onConfirm={remove}
      />
    </>
  )
}

function Action({ icon, label, onClick, danger }: { icon: React.ReactNode; label: string; onClick: () => void; danger?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      className={cn(
        'flex h-9 items-center gap-2 rounded-xl px-3 text-[13px] font-medium transition-colors',
        danger ? 'text-red-600 hover:bg-red-50' : 'text-neutral-700 hover:bg-neutral-100 hover:text-neutral-900',
      )}
    >
      {icon}
      <span className="max-sm:hidden">{label}</span>
    </button>
  )
}
