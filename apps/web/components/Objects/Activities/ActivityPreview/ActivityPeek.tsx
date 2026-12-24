'use client'
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { ArrowSquareOut, Play, X } from '@phosphor-icons/react'
import { useTranslation } from 'react-i18next'
import { cn } from '@/lib/utils'
import { queryKeys } from '@lib/query/keys'
import { useCourse } from '@components/Contexts/CourseContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useOrg } from '@components/Contexts/OrgContext'
import { getActivity } from '@services/courses/activities'
import { getAssignmentFromActivityUUID } from '@services/courses/assignments'
import { getAPIUrl } from '@services/config/config'
import { apiFetch } from '@services/utils/ts/requests'
import { detectVideoLink } from '@components/Objects/Activities/Video/providers/registry'
import { resolveVideoCardImage } from '@components/Objects/Activities/Video/videoSource'
import { getActivityMediaDirectory, getActivityVideoStreamUrl } from '@services/media/media'
import ActivityPreview from './ActivityPreview'

/** The page inside the card is always laid out this wide; the small card shows
 *  it scaled down, so growing never moves a word to another line. */
const PAGE = 640
const SMALL = { width: 348, height: 208 }
const SCALE = SMALL.width / PAGE
/** The first card waits for the pointer to rest; the next ones come at once. */
const REST = 420
const EASE = [0.22, 0.8, 0.24, 1] as const

type Peeked = { activity: any; title: string; type: string; Icon: React.ElementType; emoji?: string | null; href: string }
type Box = { left: number; top: number; width: number; height: number }

type Peek = {
  register: (_id: string, _peeked: Peeked | null) => void
  /** The pointer moves over a row. */
  over: (_event: React.PointerEvent<HTMLElement>, _id: string) => void
  /** The pointer left the row. */
  out: () => void
  /** Something in the row is being used. */
  cancel: () => void
}

const PeekContext = createContext<Peek | null>(null)

/** What a row needs for its preview: spread `row` on it. */
export function useActivityPeek(peeked: Peeked, off?: boolean) {
  const peek = useContext(PeekContext)
  const id: string = peeked.activity.activity_uuid
  useEffect(() => {
    peek?.register(id, off ? null : peeked)
  })
  useEffect(() => () => peek?.register(id, null), [peek, id])
  return {
    cancel: () => peek?.cancel(),
    row: {
      'data-peek': id,
      onPointerMove: (e: React.PointerEvent<HTMLElement>) => {
        const control = (e.target as HTMLElement).closest('button, a, input, [data-rfd-drag-handle-draggable-id]')
        // The chapter around the row is a drag handle too.
        if (off || (control && e.currentTarget.contains(control))) peek?.cancel()
        else peek?.over(e, id)
      },
      onPointerLeave: () => peek?.out(),
      onPointerDown: () => peek?.cancel(),
    },
  }
}

/** Over the middle of its row, a bit past it on both sides, always on screen. */
function smallBox(row: DOMRect): Box {
  return {
    ...SMALL,
    left: row.left + (row.width - SMALL.width) / 2,
    top: Math.max(16, Math.min(window.innerHeight - SMALL.height - 16, row.top + (row.height - SMALL.height) / 2)),
  }
}

function bigBox(): Box {
  const page = document.querySelector('.lh-dash-main')?.getBoundingClientRect()
  const left = Math.max(0, page?.left ?? 0)
  const room = window.innerWidth - left
  const width = Math.min(PAGE, room - 32)
  const height = Math.min(600, window.innerHeight - 64)
  return { width, height, left: left + (room - width) / 2, top: (window.innerHeight - height) / 2 }
}

/** One preview card for a whole list of activities. */
export function ActivityPeekProvider({ children }: { children: React.ReactNode }) {
  const [shown, setShown] = useState<(Peeked & { box: Box }) | null>(null)
  const [big, setBig] = useState(false)
  const rows = useRef(new Map<string, Peeked>())
  const timer = useRef(0)
  const rest = useRef<{ x: number; y: number; id: string } | null>(null)
  // What is on screen now, for handlers that outlive a render.
  const live = useRef<{ id: string | null; big: boolean }>({ id: null, big: false })
  const queryClient = useQueryClient()
  const session = useLHSession() as any
  const token = session?.data?.tokens?.access_token

  const close = useCallback(() => {
    window.clearTimeout(timer.current)
    rest.current = null
    live.current = { id: null, big: false }
    setBig(false)
    setShown(null)
  }, [])

  const show = useCallback(
    (id: string, row: Element) => {
      const peeked = rows.current.get(id)
      if (!peeked) return
      live.current.id = id
      setShown({ ...peeked, box: smallBox(row.getBoundingClientRect()) })
      // The rows around it are the likely next ones.
      const all = [...document.querySelectorAll<HTMLElement>('[data-peek]')]
      const at = all.indexOf(row as HTMLElement)
      all.slice(Math.max(0, at - 2), at + 3).forEach((el) => void queryClient.prefetchQuery(detailQuery(el.dataset.peek!, token)))
    },
    [queryClient, token],
  )

  const peek = useMemo<Peek>(
    () => ({
      register(id, peeked) {
        if (peeked) rows.current.set(id, peeked)
        else rows.current.delete(id)
      },
      over(event, id) {
        if (event.pointerType !== 'mouse' || event.buttons || live.current.big) return
        if (live.current.id) {
          window.clearTimeout(timer.current)
          if (live.current.id !== id) show(id, event.currentTarget)
          return
        }
        const at = rest.current
        // Still on its way: only a pointer that stays put is asking.
        if (at && at.id === id && Math.hypot(event.clientX - at.x, event.clientY - at.y) < 10) return
        rest.current = { x: event.clientX, y: event.clientY, id }
        const row = event.currentTarget
        window.clearTimeout(timer.current)
        void queryClient.prefetchQuery(detailQuery(id, token))
        timer.current = window.setTimeout(() => show(id, row), REST)
      },
      out() {
        window.clearTimeout(timer.current)
        rest.current = null
        // A moment to get to the card or to the next row.
        if (live.current.id && !live.current.big) timer.current = window.setTimeout(close, 180)
      },
      cancel() {
        if (!live.current.big) close()
      },
    }),
    [close, show, queryClient, token],
  )

  useEffect(() => () => window.clearTimeout(timer.current), [])

  // The small card belongs to a row: when that moves, it goes.
  useEffect(() => {
    if (!shown || big) return
    window.addEventListener('scroll', close, { passive: true, capture: true })
    window.addEventListener('resize', close)
    return () => {
      window.removeEventListener('scroll', close, { capture: true })
      window.removeEventListener('resize', close)
    }
  }, [shown, big, close])

  return (
    <PeekContext.Provider value={peek}>
      {children}
      {typeof document !== 'undefined' &&
        createPortal(
          <AnimatePresence>
            {shown && (
              <PeekCard
                key="peek"
                peeked={shown}
                box={shown.box}
                big={big}
                token={token}
                onGrow={() => {
                  window.clearTimeout(timer.current)
                  live.current.big = true
                  setBig(true)
                }}
                onClose={close}
                onEnter={() => window.clearTimeout(timer.current)}
                onMove={(e) => {
                  window.clearTimeout(timer.current)
                  // The card hangs over the rows around its own: it follows the
                  // pointer to them as if it weren't in the way.
                  const row = document.elementsFromPoint(e.clientX, e.clientY).find((el) => (el as HTMLElement).dataset?.peek) as HTMLElement | undefined
                  if (row && row.dataset.peek !== live.current.id) show(row.dataset.peek!, row)
                }}
                onLeave={peek.out}
              />
            )}
          </AnimatePresence>,
          document.body,
        )}
    </PeekContext.Provider>
  )
}

const detailQuery = (uuid: string, token?: string) => ({
  queryKey: [...queryKeys.activity.detail(uuid), 'peek'],
  queryFn: () => getActivity(uuid, null, token || ''),
  staleTime: 20_000,
})

function PeekCard({ peeked, box, big, token, onGrow, onClose, onEnter, onMove, onLeave }: { peeked: Peeked; box: Box; big: boolean; token?: string; onGrow: () => void; onClose: () => void; onEnter: () => void; onMove: (_event: React.PointerEvent) => void; onLeave: () => void }) {
  const { t } = useTranslation()
  const calm = useReducedMotion() ?? false
  const { activity, title, type, Icon, emoji, href } = peeked
  const { data, isPending } = useQuery(detailQuery(activity.activity_uuid, token))
  const [large, setLarge] = useState<Box | null>(null)
  const cardRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!big) return
    const fit = () => setLarge(bigBox())
    fit()
    const before = document.activeElement as HTMLElement | null
    cardRef.current?.focus({ preventScroll: true })
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        onClose()
      }
      // Two or three things to reach in here: keep Tab among them.
      if (e.key === 'Tab' && cardRef.current) {
        const stops = [...cardRef.current.querySelectorAll<HTMLElement>('a[href], button, video, iframe')]
        const last = stops[stops.length - 1]
        if (e.shiftKey ? document.activeElement === stops[0] || document.activeElement === cardRef.current : document.activeElement === last) {
          e.preventDefault()
          ;(e.shiftKey ? last : stops[0])?.focus()
        }
      }
    }
    window.addEventListener('resize', fit)
    document.addEventListener('keydown', onKey, true)
    return () => {
      window.removeEventListener('resize', fit)
      document.removeEventListener('keydown', onKey, true)
      before?.focus?.({ preventScroll: true })
    }
  }, [big, onClose])

  const to = (big && large) || box
  const scale = big && large ? 1 : SCALE
  const pageWidth = big && large ? large.width : PAGE
  const grow = { duration: calm ? 0 : big ? 0.42 : 0.24, ease: EASE }
  const detail = data && !data.detail ? { ...activity, ...data } : activity

  return (
    <>
      <motion.div
        aria-hidden="true"
        className={cn('fixed inset-0 bg-black/30 in-data-[theme=dark]:bg-black/60', !big && 'pointer-events-none')}
        style={{ zIndex: 'var(--z-overlay)' }}
        initial={{ opacity: 0 }}
        animate={{ opacity: big ? 1 : 0 }}
        exit={{ opacity: 0, transition: { duration: calm ? 0 : 0.22 } }}
        transition={{ duration: calm ? 0 : 0.36, ease: 'easeOut' }}
        onClick={onClose}
      />
      <motion.div
        ref={cardRef}
        role={big ? 'dialog' : undefined}
        aria-modal={big || undefined}
        tabIndex={big ? -1 : undefined}
        aria-label={big ? title : undefined}
        data-testid="activity-peek"
        data-big={big || undefined}
        className={cn('lh-float fixed overflow-hidden rounded-2xl text-start outline-none', !big && 'cursor-zoom-in')}
        style={{ zIndex: 'calc(var(--z-overlay) + 1)' }}
        initial={{ ...box, opacity: 0, scale: calm ? 1 : 0.95 }}
        animate={{ ...to, opacity: 1, scale: 1 }}
        // From the big size it goes back towards its row while it fades.
        exit={big && !calm ? { ...box, opacity: 0, transition: { duration: 0.3, ease: EASE, opacity: { duration: 0.2, delay: 0.08 } } } : { opacity: 0, scale: calm ? 1 : 0.98, transition: { duration: calm ? 0 : 0.14, ease: 'easeIn' } }}
        transition={{ ...grow, opacity: { duration: calm ? 0 : 0.2 }, scale: { duration: calm ? 0 : 0.3, ease: EASE } }}
        onPointerEnter={onEnter}
        onPointerMove={big ? undefined : onMove}
        onPointerLeave={big ? undefined : onLeave}
        onClick={big ? undefined : onGrow}
      >
        <motion.div
          className="absolute start-0 top-0 flex flex-col ltr:origin-top-left rtl:origin-top-right"
          style={{ width: pageWidth }}
          initial={false}
          animate={{ scale, height: to.height / scale }}
          exit={big && !calm ? { scale: SCALE, height: box.height / SCALE, transition: { duration: 0.3, ease: EASE } } : undefined}
          transition={grow}
        >
          <header className="flex shrink-0 items-center gap-3.5 border-b border-neutral-100 py-4 pe-4 ps-5">
            <span className="lh-key flex size-10 shrink-0 items-center justify-center rounded-xl text-neutral-500">
              {emoji ? <span className="text-xl leading-none">{emoji}</span> : <Icon size={20} weight="duotone" />}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[19px] font-semibold leading-snug text-neutral-900">{title}</span>
              <span className="mt-0.5 flex items-center gap-2 text-sm text-neutral-500">
                <span>{type}</span>
                <span className={cn('size-1.5 rounded-full', activity.published ? 'bg-emerald-500' : 'bg-amber-500')} aria-hidden="true" />
                <span>{t(`dashboard.courses.structure.activity.status.${activity.published ? 'published' : 'draft'}`)}</span>
              </span>
            </span>
            {big ? (
              <span className="flex items-center gap-1">
                <a href={href} target="_blank" rel="noopener noreferrer" className="flex h-9 items-center gap-2 rounded-lg px-3 text-[13px] font-medium text-neutral-600 transition-colors hover:bg-neutral-100 hover:text-neutral-900">
                  <ArrowSquareOut size={16} />
                  <span>{t('activities.preview.open_page')}</span>
                </a>
                <button type="button" onClick={onClose} aria-label={t('common.close')} className="flex size-9 items-center justify-center rounded-lg text-neutral-500 transition-colors hover:bg-neutral-100 hover:text-neutral-900">
                  <X size={17} />
                </button>
              </span>
            ) : null}
          </header>
          <div
            // Small, it is a picture of the page: one click target, no scrolling.
            inert={!big}
            className={cn('min-h-0 flex-1 [scrollbar-color:rgb(0_0_0/0.18)_transparent] [scrollbar-width:thin]', big ? 'overflow-y-auto overscroll-contain' : 'overflow-hidden [mask-image:linear-gradient(to_top,transparent,#000_80px)]')}
          >
            <motion.div key={activity.activity_uuid} className="h-full" initial={{ opacity: calm ? 1 : 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.16 }}>
            <PeekBody activity={detail} loading={isPending} big={big} token={token} type={type} Icon={Icon} />
            </motion.div>
          </div>
        </motion.div>
      </motion.div>
    </>
  )
}

function PeekBody({ activity, loading, big, token, type, Icon }: { activity: any; loading: boolean; big: boolean; token?: string; type: string; Icon: React.ElementType }) {
  const { t } = useTranslation()
  const org = useOrg() as any
  const course = useCourse() as any
  const courseUuid = course?.courseStructure?.course_uuid
  const content = activity.content || {}

  if (loading) {
    return (
      <div aria-hidden="true" className="space-y-3.5 px-8 py-7">
        {[92, 100, 84, 0, 46, 96, 88, 70].map((w, i) => (
          <div key={i} className={cn('h-3.5 rounded-full', w && 'animate-pulse bg-neutral-100')} style={{ width: `${w}%` }} />
        ))}
      </div>
    )
  }

  if (activity.activity_type === 'TYPE_VIDEO') {
    const link = detectVideoLink(content.uri || '')
    const image = resolveVideoCardImage(activity, { orgUuid: org?.org_uuid, courseUuid, activityUuid: activity.activity_uuid })
    if (link) {
      return (
        <Frame>
          {big ? (
            <iframe title={activity.name} src={link.embedUrl} allow="fullscreen; encrypted-media; picture-in-picture" className="h-full w-full border-0" />
          ) : (
            <>
              {image && <img src={image} alt="" className="h-full w-full object-cover" />}
              <span className="absolute inset-0 m-auto flex size-16 items-center justify-center rounded-full bg-white/95 text-neutral-900 shadow-lg">
                <Play size={26} weight="fill" />
              </span>
            </>
          )}
        </Frame>
      )
    }
    if (content.filename) {
      return (
        <Frame>
          <video src={getActivityVideoStreamUrl(org?.org_uuid, courseUuid, content.activity_uuid || activity.activity_uuid, content.filename)} poster={image ?? undefined} controls={big} muted={!big} preload="metadata" playsInline className="h-full w-full object-contain" />
        </Frame>
      )
    }
  }

  if (activity.activity_type === 'TYPE_DOCUMENT' && content.filename) {
    const file = getActivityMediaDirectory(org?.org_uuid, courseUuid, content.activity_uuid || activity.activity_uuid, content.filename, 'documentpdf')
    return <iframe title={activity.name} src={`${file}#toolbar=0&navpanes=0&view=FitH`} className="h-full min-h-[440px] w-full border-0 bg-neutral-100" />
  }

  if (activity.activity_type === 'TYPE_ASSIGNMENT') return <AssignmentBody activity={activity} token={token} />

  if (activity.activity_type === 'TYPE_DYNAMIC' && (activity.content?.content?.length || content.markdown_url || content.embed_url)) {
    return (
      // The shared preview is drawn for a narrow panel: here it fills a page.
      <div className="px-5 pb-8 pt-3 [zoom:1.4]">
        <ActivityPreview activity={activity} autoFetch={false} className="px-0" />
      </div>
    )
  }

  return (
    <div className="flex h-full min-h-[290px] flex-col items-center justify-center gap-4 px-8 text-center">
      <span className="lh-key flex size-16 items-center justify-center rounded-2xl text-neutral-400">
        <Icon size={30} weight="duotone" />
      </span>
      <p className="max-w-sm text-[15px] leading-relaxed text-neutral-500">{activity.activity_type === 'TYPE_DYNAMIC' ? t('activities.preview.page_empty') : t('activities.preview.open_to_see', { type })}</p>
    </div>
  )
}

function Frame({ children }: { children: React.ReactNode }) {
  return (
    <div className="px-6 pb-8 pt-6">
      <div className="relative aspect-video overflow-hidden rounded-xl bg-neutral-900">{children}</div>
    </div>
  )
}

/** An assignment's instructions and tasks. */
export function AssignmentBody({ activity, token }: { activity: any; token?: string }) {
  const { t } = useTranslation()
  const { data, isPending } = useQuery({
    queryKey: [...queryKeys.activity.detail(activity.activity_uuid), 'peek-assignment'],
    queryFn: async () => {
      const assignment = (await getAssignmentFromActivityUUID(activity.activity_uuid, token || ''))?.data
      const tasks = assignment?.assignment_uuid ? await apiFetch(`${getAPIUrl()}assignments/${assignment.assignment_uuid}/tasks`, token) : []
      return { assignment, tasks: Array.isArray(tasks) ? tasks : [] }
    },
    staleTime: 20_000,
  })
  if (isPending) return null
  const tasks = data?.tasks ?? []
  return (
    <div className="px-8 py-6">
      {data?.assignment?.description && <p className="mb-5 text-[15px] leading-relaxed text-neutral-700">{data.assignment.description}</p>}
      <p className="mb-2.5 text-sm font-medium text-neutral-500">{t('activities.preview.tasks', { count: tasks.length })}</p>
      <ol className="space-y-2">
        {tasks.map((task: any, i: number) => (
          <li key={task.assignment_task_uuid ?? i} className="flex items-start gap-3.5 rounded-xl border border-neutral-200/70 px-4 py-3.5">
            <span className="w-4 shrink-0 text-sm tabular-nums leading-6 text-neutral-400">{i + 1}</span>
            <span className="min-w-0 flex-1">
              <span className="block text-[15px] font-medium leading-6 text-neutral-900">{task.title}</span>
              {task.description && <span className="mt-0.5 block text-sm leading-relaxed text-neutral-500">{task.description}</span>}
            </span>
            {!!task.max_grade_value && <span className="shrink-0 text-sm tabular-nums leading-6 text-neutral-500">{t('activities.preview.points', { count: task.max_grade_value })}</span>}
          </li>
        ))}
      </ol>
    </div>
  )
}
