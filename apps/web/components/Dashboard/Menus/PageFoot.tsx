'use client'
import React, { useEffect, useRef } from 'react'
import { usePathname } from 'next/navigation'

/** What scrolls at the bottom of the page: the element there that scrolls by
 *  itself, or the window. Nothing when a bar is pinned there (a save bar, the
 *  chat's message box): that has to stay sharp. */
function scrollerAtFoot(foot: HTMLElement): HTMLElement | null | undefined {
  const box = foot.getBoundingClientRect()
  const hit = document.elementFromPoint(box.left + box.width / 2, box.bottom - 6)
  const main = document.querySelector('.lh-dash-main')
  // Bars that float higher than the point looked at mark themselves.
  if (main?.querySelector('[data-page-bar]')) return null
  // A dialog is in front: leave things as they are.
  if (!hit || !main?.contains(hit)) return undefined
  for (let el: Element | null = hit; el && el !== main; el = el.parentElement) {
    const { overflowY, position } = getComputedStyle(el)
    if (position === 'sticky' || position === 'fixed') return null
    if ((overflowY === 'auto' || overflowY === 'scroll') && el.scrollHeight > el.clientHeight + 1) return el as HTMLElement
  }
  return document.documentElement
}

/** A small soft blur along the bottom edge of every dashboard page. It fades away at
 *  the end of the page, so the last row is always clear. */
export default function PageFoot() {
  const ref = useRef<HTMLDivElement>(null)
  const pathname = usePathname()

  useEffect(() => {
    const foot = ref.current
    const main = document.querySelector('.lh-dash-main')
    if (!foot || !main) return
    let frame = 0
    let timer = 0

    const update = () => {
      frame = 0
      const scroller = scrollerAtFoot(foot)
      if (scroller === undefined) return
      const left = scroller ? scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop : 0
      foot.style.setProperty('--lh-foot', String(Math.max(0, Math.min(1, (left - 2) / 56))))
    }
    const soon = () => {
      frame ||= requestAnimationFrame(update)
    }
    // Content that arrives or folds changes how much is left to scroll.
    const later = () => {
      timer ||= window.setTimeout(() => {
        timer = 0
        soon()
      }, 200)
    }

    soon()
    const resized = new ResizeObserver(later)
    resized.observe(main)
    const changed = new MutationObserver(later)
    changed.observe(main, { childList: true, subtree: true })
    // Capture: scrolling inside a page doesn't bubble.
    document.addEventListener('scroll', soon, { passive: true, capture: true })
    return () => {
      cancelAnimationFrame(frame)
      window.clearTimeout(timer)
      resized.disconnect()
      changed.disconnect()
      document.removeEventListener('scroll', soon, { capture: true })
    }
  }, [pathname])

  return (
    <div ref={ref} data-testid="page-foot" className="lh-page-foot">
      <div />
      <div />
      <div />
      <div />
    </div>
  )
}
