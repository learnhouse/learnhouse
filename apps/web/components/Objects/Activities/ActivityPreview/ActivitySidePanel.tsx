'use client'
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { usePathname } from 'next/navigation'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { ArrowClockwise, ArrowSquareOut, X } from '@phosphor-icons/react'
import { useTranslation } from 'react-i18next'
import { cn } from '@/lib/utils'
import { useOrg } from '@components/Contexts/OrgContext'
import { useAtlasMini } from '@ee/components/Atlas/AtlasMiniContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { AssignmentBody } from './ActivityPeek'
import { RENDERABLE_ACTIVITY_TYPES } from '@components/Objects/Activities/ActivityRenderer/ActivityRenderer'
import PanelResizeHandle from '@components/Dashboard/Shared/PanelResizeHandle'

const EASE = [0.22, 0.8, 0.24, 1] as const

export type PanelActivity = {
  activity: any
  courseUuid: string
  title: string
  type: string
  Icon: React.ElementType
  emoji?: string | null
  /** The activity's own page. */
  href: string
}

type SidePanel = { shownId: string | null; open: (_shown: PanelActivity) => void; close: () => void }

const SidePanelContext = createContext<SidePanel>({ shownId: null, open: () => {}, close: () => {} })
export const useActivitySidePanel = () => useContext(SidePanelContext)

/** What the panel can run live: the activity as learners get it. */
function liveUrl({ activity, courseUuid }: PanelActivity, orgslug: string): string | null {
  const base = `/embed/${encodeURIComponent(orgslug)}`
  if (RENDERABLE_ACTIVITY_TYPES.includes(activity.activity_type)) {
    return `${base}/course/${courseUuid.replace('course_', '')}/activity/${activity.activity_uuid.replace('activity_', '')}?showlearnhouselogo=false&preview=1`
  }
  const play = activity.activity_type === 'TYPE_PLAY' && activity.content?.playground_uuid
  return play ? `${base}/play/${play}?showlearnhouselogo=false` : null
}

/**
 * A panel beside the dashboard's page, like Atlas's, where an activity runs
 * for real while its course is being edited. The page gives it room. Only one
 * of the two is open at a time.
 */
export function ActivitySidePanelProvider({ children }: { children: React.ReactNode }) {
  const [shown, setShown] = useState<PanelActivity | null>(null)
  const { open: atlasOpen, setOpen: setAtlasOpen } = useAtlasMini()
  const pathname = usePathname()

  const close = useCallback(() => setShown(null), [])
  const open = useCallback(
    (next: PanelActivity) => {
      setAtlasOpen(false)
      setShown(next)
    },
    [setAtlasOpen],
  )
  // Atlas takes the place back, and another page has nothing to do with it.
  const wasOpen = useRef(atlasOpen)
  useEffect(() => {
    if (atlasOpen && !wasOpen.current) setShown(null)
    wasOpen.current = atlasOpen
  }, [atlasOpen])
  const at = useRef(pathname)
  useEffect(() => {
    if (at.current !== pathname) setShown(null)
    at.current = pathname
  }, [pathname])

  const value = useMemo(() => ({ shownId: shown?.activity.activity_uuid ?? null, open, close }), [shown, open, close])
  const room = 'calc(var(--lh-aside) + var(--lh-page-gap))'

  return (
    <SidePanelContext.Provider value={value}>
      <div
        className="lh-aside-room transition-[margin] duration-300 ease-lh-out motion-reduce:transition-none"
        style={shown ? ({ marginInlineEnd: `min(${room}, 100vw)`, '--lh-page-shift': room } as React.CSSProperties) : undefined}
      >
        {children}
      </div>
      <AnimatePresence>{shown && <Panel key="panel" shown={shown} onClose={close} />}</AnimatePresence>
      {shown && <PanelResizeHandle id="aside" gap />}
    </SidePanelContext.Provider>
  )
}

function Panel({ shown, onClose }: { shown: PanelActivity; onClose: () => void }) {
  const { t } = useTranslation()
  const org = useOrg() as any
  const session = useLHSession() as any
  const calm = useReducedMotion() ?? false
  const [run, setRun] = useState(0)
  const { activity, title, type, Icon, emoji, href } = shown
  const url = liveUrl(shown, org?.slug ?? '')

  return (
    <motion.aside
      aria-label={t('activities.preview.panel', { name: title })}
      data-testid="activity-side-panel"
      initial={calm ? { opacity: 0 } : { x: 'calc(var(--side) * 105%)', opacity: 1 }}
      animate={{ x: 0, opacity: 1 }}
      exit={calm ? { opacity: 0 } : { x: 'calc(var(--side) * 105%)', transition: { duration: 0.22, ease: 'easeIn' } }}
      transition={{ duration: calm ? 0 : 0.34, ease: EASE }}
      className="fixed inset-y-0 end-0 z-[var(--z-overlay)] flex w-full flex-col overflow-hidden bg-white [--side:1] md:w-(--lh-aside) lg:inset-y-(--lh-page-gap) lg:end-(--lh-page-gap) lg:rounded-(--lh-sheet-radius) rtl:[--side:-1]"
    >
      <header className="flex h-14 shrink-0 items-center gap-1 border-b border-neutral-200/70 pe-2.5 ps-3.5">
        <span className="lh-key flex size-8 shrink-0 items-center justify-center rounded-lg text-neutral-500">
          {emoji ? <span className="text-base leading-none">{emoji}</span> : <Icon size={16} weight="duotone" />}
        </span>
        <span className="ms-2 min-w-0 flex-1">
          <span className="block truncate text-sm font-semibold leading-tight text-neutral-900">{title}</span>
          <span className="block truncate text-xs text-neutral-500">{type}</span>
        </span>
        {url && (
          <button type="button" onClick={() => setRun((n) => n + 1)} aria-label={t('activities.preview.reload')} title={t('activities.preview.reload')} className={TOOL}>
            <ArrowClockwise size={16} />
          </button>
        )}
        <a href={href} target="_blank" rel="noopener noreferrer" aria-label={t('activities.preview.open_page')} title={t('activities.preview.open_page')} className={TOOL}>
          <ArrowSquareOut size={16} />
        </a>
        <button type="button" onClick={onClose} aria-label={t('common.close')} title={t('common.close')} className={TOOL}>
          <X size={16} />
        </button>
      </header>
      {url ? (
        <Live key={`${activity.activity_uuid}-${run}`} url={url} title={title} />
      ) : activity.activity_type === 'TYPE_ASSIGNMENT' ? (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <AssignmentBody activity={activity} token={session?.data?.tokens?.access_token} />
        </div>
      ) : (
        <div className="flex flex-1 flex-col items-center justify-center gap-4 px-10 text-center">
          <span className="lh-key flex size-14 items-center justify-center rounded-2xl text-neutral-400">
            <Icon size={26} weight="duotone" />
          </span>
          <p className="max-w-xs text-sm leading-relaxed text-neutral-500">{t('activities.preview.open_to_see', { type })}</p>
          <a href={href} target="_blank" rel="noopener noreferrer" className="flex h-9 items-center gap-2 rounded-xl bg-neutral-900 px-4 text-[13px] font-medium text-white transition-colors hover:bg-neutral-800">
            <ArrowSquareOut size={15} />
            <span>{t('activities.preview.open_page')}</span>
          </a>
        </div>
      )}
    </motion.aside>
  )
}

const TOOL = 'flex size-8 items-center justify-center rounded-lg text-neutral-500 transition-colors hover:bg-neutral-100 hover:text-neutral-900'

/** The activity in a page of its own size, so it lays out for the panel. */
function Live({ url, title }: { url: string; title: string }) {
  const [ready, setReady] = useState(false)
  return (
    <div className="relative min-h-0 flex-1 bg-white">
      <div aria-hidden="true" className={cn('absolute inset-0 space-y-3.5 px-6 py-7 transition-opacity duration-200', ready && 'opacity-0')}>
        {[70, 100, 92, 84, 0, 52, 96, 88].map((w, i) => (
          <div key={i} className={cn('h-3.5 rounded-full', w && 'animate-pulse bg-neutral-100')} style={{ width: `${w}%` }} />
        ))}
      </div>
      <iframe
        title={title}
        src={url}
        onLoad={() => setReady(true)}
        allow="fullscreen; autoplay; encrypted-media; picture-in-picture; clipboard-write"
        className={cn('absolute inset-0 h-full w-full border-0 transition-opacity duration-200', !ready && 'opacity-0')}
      />
    </div>
  )
}
