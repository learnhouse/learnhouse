'use client'
import React, { useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { cn } from '@/lib/utils'

/** The panels that can be made wider or narrower, and their first width. The
 *  two beside the page (Atlas and an activity's preview) share one. */
export const PANELS = {
  aside: { width: 440, min: 340, keep: 720 },
  audit: { width: 576, min: 420, keep: 320 },
  reviews: { width: 576, min: 420, keep: 320 },
  discussion: { width: 720, min: 460, keep: 320 },
  schedule: { width: 560, min: 420, keep: 320 },
  report: { width: 820, min: 520, keep: 320 },
} as const
export type PanelId = keyof typeof PANELS

/** On the page while an edge is held (styles/globals.css). */
const HELD = ['lh-sidebar-resizing', 'lh-panel-resizing']

const key = (id: PanelId) => `lh:panel-width:${id}`
const variable = (id: PanelId) => `--lh-w-${id}`

/** Style for a panel with the `lh-resizable` class (styles/corners.css). */
export const panelWidth = (id: PanelId) => ({ '--panel-w': `var(${variable(id)}, ${PANELS[id].width}px)` }) as React.CSSProperties

function clamp(id: PanelId, width: number) {
  const { min, keep } = PANELS[id]
  return Math.round(Math.max(min, Math.min(width, Math.max(min, window.innerWidth - keep))))
}

function stored(id: PanelId): number | null {
  try {
    const n = Number(window.localStorage.getItem(key(id)))
    return Number.isFinite(n) && n > 0 ? n : null
  } catch {
    return null
  }
}

function apply(id: PanelId, width: number | null) {
  const root = document.documentElement
  if (width == null) root.style.removeProperty(variable(id))
  else root.style.setProperty(variable(id), `${width}px`)
}

/**
 * The inner edge of a side panel: drag it to change the panel's width, press
 * twice to reset it. The width is a CSS variable on the page, so nothing
 * renders while it moves, and it is remembered in this browser. `gap` puts it
 * in the dark gap between the page and a panel beside it.
 */
export default function PanelResizeHandle({ id, gap }: { id: PanelId; gap?: boolean }) {
  const { t } = useTranslation()
  const [dragging, setDragging] = useState(false)
  const [width, setWidth] = useState<number>(PANELS[id].width)
  const from = useRef<{ x: number; width: number; rtl: boolean } | null>(null)
  const lastDown = useRef(0)

  useLayoutEffect(() => {
    const saved = stored(id)
    if (saved == null) return
    apply(id, saved)
    // eslint-disable-next-line react-hooks/set-state-in-effect -- only known in the browser
    setWidth(saved)
  }, [id])

  const save = (next: number | null) => {
    apply(id, next)
    setWidth(next ?? PANELS[id].width)
    try {
      if (next == null) window.localStorage.removeItem(key(id))
      else window.localStorage.setItem(key(id), String(next))
    } catch {
      /* this visit only */
    }
  }

  const at = (e: React.PointerEvent) => {
    const { x, width: start, rtl } = from.current!
    return clamp(id, start + (rtl ? e.clientX - x : x - e.clientX))
  }

  const down = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return
    e.preventDefault()
    const now = Date.now()
    if (now - lastDown.current < 350) {
      lastDown.current = 0
      save(null)
      return
    }
    lastDown.current = now
    e.currentTarget.setPointerCapture?.(e.pointerId)
    from.current = { x: e.clientX, width: clamp(id, width), rtl: getComputedStyle(e.currentTarget).direction === 'rtl' }
    document.documentElement.classList.add(...HELD)
    setDragging(true)
  }
  const release = () => {
    from.current = null
    document.documentElement.classList.remove(...HELD)
    setDragging(false)
  }
  const stop = (e: React.PointerEvent) => {
    if (!from.current) return
    if (Math.abs(e.clientX - from.current.x) > 1) save(at(e))
    release()
  }
  // Taken over by the browser (a touch gesture): its position means nothing,
  // so the panel goes back to where it was.
  const cancel = () => {
    if (!from.current) return
    apply(id, stored(id))
    release()
  }

  // Closed in the middle of a drag: the cursor goes back to normal.
  useLayoutEffect(() => () => document.documentElement.classList.remove(...HELD), [])

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={t('common.resize_panel')}
      aria-valuemin={PANELS[id].min}
      aria-valuenow={width}
      tabIndex={0}
      data-testid="panel-resize"
      onPointerDown={down}
      onPointerMove={(e) => from.current && apply(id, at(e))}
      onPointerUp={stop}
      onPointerCancel={cancel}
      onKeyDown={(e) => {
        const rtl = getComputedStyle(e.currentTarget).direction === 'rtl'
        const step = (e.shiftKey ? 80 : 24) * (rtl ? -1 : 1)
        if (e.key === 'Home') save(null)
        else if (e.key === 'ArrowLeft') save(clamp(id, width + step))
        else if (e.key === 'ArrowRight') save(clamp(id, width - step))
        else return
        e.preventDefault()
      }}
      className={cn(
        'group/resize z-10 hidden cursor-col-resize touch-none select-none items-center justify-center outline-none lg:flex',
        gap ? 'fixed inset-y-(--lh-page-gap) end-[calc(var(--lh-aside)+var(--lh-page-gap))] z-[var(--z-overlay)] w-(--lh-page-gap)' : 'absolute inset-y-0 start-0 w-3 justify-start ps-1',
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          'h-10 w-1 rounded-full opacity-0 transition-[opacity,height] duration-150 group-hover/resize:opacity-100 group-focus-visible/resize:opacity-100',
          gap ? 'bg-white/45' : 'bg-neutral-400',
          dragging && 'h-16 opacity-100',
        )}
      />
    </div>
  )
}
