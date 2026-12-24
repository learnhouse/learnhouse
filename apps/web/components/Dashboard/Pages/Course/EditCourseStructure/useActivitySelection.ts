'use client'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

export type ActivitySelection = {
  ids: Set<string>
  active: boolean
  /** With `range` (shift), everything from the last one picked to this one. */
  toggle: (_uuid: string, _range?: boolean) => void
  /** Picks all of these, or drops them when they are all picked. */
  toggleAll: (_uuids: string[]) => void
  clear: () => void
}

/** The activities picked in a course's outline, across its chapters. */
export function useActivitySelection(chapters: any[]): ActivitySelection {
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const last = useRef<string | null>(null)
  const order: string[] = useMemo(
    () => chapters.flatMap((c) => (c.activities ?? []).map((a: any) => a.activity_uuid)),
    [chapters],
  )
  // One that was deleted elsewhere is no longer picked.
  const ids = useMemo(() => new Set(order.filter((id) => picked.has(id))), [order, picked])

  const toggle = useCallback(
    (uuid: string, range?: boolean) => {
      setPicked((prev) => {
        const next = new Set(prev)
        const from = range && last.current ? order.indexOf(last.current) : -1
        if (from < 0) {
          if (!next.delete(uuid)) next.add(uuid)
        } else {
          const to = order.indexOf(uuid)
          order.slice(Math.min(from, to), Math.max(from, to) + 1).forEach((id) => next.add(id))
        }
        return next
      })
      // After the update above has read the previous one.
      queueMicrotask(() => {
        last.current = uuid
      })
    },
    [order],
  )
  const toggleAll = useCallback((uuids: string[]) => {
    setPicked((prev) => {
      const next = new Set(prev)
      const all = uuids.every((id) => next.has(id))
      uuids.forEach((id) => (all ? next.delete(id) : next.add(id)))
      return next
    })
  }, [])
  const clear = useCallback(() => {
    last.current = null
    setPicked(new Set())
  }, [])

  const active = ids.size > 0
  useEffect(() => {
    if (!active) return
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null
      // Escape first belongs to a dialog, a menu or a field.
      if (e.key !== 'Escape' || e.defaultPrevented || el?.closest('input, textarea, [contenteditable=true], [role=dialog], [role=alertdialog], [role=menu]')) return
      clear()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [active, clear])

  return { ids, active, toggle, toggleAll, clear }
}
