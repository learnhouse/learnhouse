'use client'
import { useEffect, useLayoutEffect, ViewTransition } from 'react'
import { usePathname } from 'next/navigation'
import { releasePageHolds, startHoldingPages } from '@/lib/dash/pageHold'

const PLACEHOLDER = '.animate-pulse, .animate-spin'
/** Data that takes longer than this has its own story to tell. */
const SETTLE_MS = 6000

const isElement = (node: Node): node is HTMLElement => node instanceof HTMLElement
const holdsPlaceholder = (el: HTMLElement) => el.matches(PLACEHOLDER) || !!el.querySelector(PLACEHOLDER)

/**
 * Most pages fetch their data after they open and swap gray boxes for content.
 * While a page settles in, whatever replaces a placeholder fades in.
 */
function watchPlaceholders(page: HTMLElement) {
  const observer = new MutationObserver((records) => {
    const swapped = new Set<Node>()
    for (const { target, removedNodes } of records)
      for (const node of removedNodes) if (isElement(node) && holdsPlaceholder(node)) swapped.add(target)
    if (!swapped.size) return
    for (const { target, addedNodes } of records) {
      if (!swapped.has(target)) continue
      for (const node of addedNodes)
        if (isElement(node) && node.isConnected && !node.matches(PLACEHOLDER)) node.animate?.({ opacity: [0, 1] }, { duration: 260, easing: 'cubic-bezier(0.2, 0, 0, 1)' })
    }
  })
  observer.observe(page, { childList: true, subtree: true })
  const stop = setTimeout(() => observer.disconnect(), SETTLE_MS)
  return () => {
    clearTimeout(stop)
    observer.disconnect()
  }
}

/**
 * A light cross-fade from one dashboard page to the next. What both pages
 * share (the bar, a course's header and tabs) stays still, because the browser
 * blends two pictures of the window and equal pixels don't change.
 *
 * The page itself is not wrapped: a page as tall as its content would be drawn
 * over the bar and its frame while it fades. This only marks "the page
 * changed", which makes React run the navigation as a view transition of the
 * whole window. Without browser support the page just changes. Timing:
 * globals.css, "Dashboard page to page".
 */
export default function PageTransition() {
  const pathname = usePathname()

  // React leaves the window out of a transition when it sees no reason to blend
  // it, unless it is named explicitly. "root" is the name it already has.
  useLayoutEffect(() => {
    const { style } = document.documentElement
    style.viewTransitionName = 'root'
    startHoldingPages()
    return () => {
      style.viewTransitionName = ''
    }
  }, [])

  useEffect(() => {
    releasePageHolds()
    const page = document.querySelector<HTMLElement>('.lh-dash-main')
    if (!page || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    return watchPlaceholders(page)
  }, [pathname])

  return (
    <ViewTransition default="none" update="lh-page-change">
      <span aria-hidden="true" data-page={pathname} className="pointer-events-none fixed start-0 top-0 h-px w-px" />
    </ViewTransition>
  )
}
