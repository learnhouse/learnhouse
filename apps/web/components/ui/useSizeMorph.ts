import { useEffect } from 'react'

const EASE = 'cubic-bezier(0.32, 0.72, 0, 1)'
const DURATION = 340
/** Smaller changes (a new line while typing, an error message) just happen. */
const MIN_CHANGE = 48

/**
 * A dialog whose content changes to another view glides to its new size
 * instead of jumping. It watches the element's own size, so it works for any
 * dialog, whatever made the content change.
 */
export function useSizeMorph(el: HTMLElement | null) {
  useEffect(() => {
    if (!el || typeof ResizeObserver === 'undefined' || typeof el.animate !== 'function') return
    let last: { w: number; h: number; window: number } | null = null
    let running: Animation | null = null

    const observer = new ResizeObserver(() => {
      if (running) return
      const now = { w: el.offsetWidth, h: el.offsetHeight, window: window.innerWidth }
      const from = last
      last = now
      if (!from || from.window !== now.window || !now.w || !from.w) return
      if (Math.max(Math.abs(from.w - now.w), Math.abs(from.h - now.h)) < MIN_CHANGE) return
      if (el.dataset.state === 'closed' || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return

      // The new view may cap its own size: lift the caps while it travels.
      const free = { minWidth: '0px', minHeight: '0px', maxWidth: 'none', maxHeight: 'none', overflow: 'clip' }
      el.dataset.resizing = ''
      running = el.animate(
        [
          { width: `${from.w}px`, height: `${from.h}px`, ...free },
          { width: `${now.w}px`, height: `${now.h}px`, ...free },
        ],
        { duration: DURATION, easing: EASE }
      )
      const done = () => {
        running = null
        delete el.dataset.resizing
      }
      running.onfinish = done
      running.oncancel = done
    })
    observer.observe(el)
    return () => {
      observer.disconnect()
      running?.cancel()
    }
  }, [el])
}
