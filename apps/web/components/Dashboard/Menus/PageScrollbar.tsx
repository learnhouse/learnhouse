'use client'
import React, { useEffect, useRef } from 'react'

const MIN_THUMB = 36

/** The window's scrollbar, drawn inside the page's sheet instead of in the gap
 *  beside it (styles/globals.css hides the browser's own). It shows while the
 *  page scrolls or when the pointer is at the edge, and can be dragged. Pages
 *  that scroll inside themselves don't have it. */
export default function PageScrollbar() {
  const trackRef = useRef<HTMLDivElement>(null)
  const thumbRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const track = trackRef.current
    const thumb = thumbRef.current
    if (!track || !thumb) return
    const page = document.documentElement
    let idle = 0

    const measure = () => {
      const hidden = page.scrollHeight - page.clientHeight
      const height = Math.max(MIN_THUMB, (track.clientHeight * page.clientHeight) / page.scrollHeight)
      return { hidden, height, travel: track.clientHeight - height }
    }
    const place = () => {
      const { hidden, height, travel } = measure()
      track.style.visibility = hidden > 1 ? '' : 'hidden'
      thumb.style.height = `${height}px`
      thumb.style.transform = `translateY(${hidden > 1 ? (page.scrollTop / hidden) * travel : 0}px)`
    }
    const onScroll = () => {
      place()
      track.dataset.active = 'true'
      window.clearTimeout(idle)
      idle = window.setTimeout(() => delete track.dataset.active, 800)
    }
    const onPointerDown = (down: PointerEvent) => {
      if (down.button !== 0) return
      down.preventDefault()
      const from = page.scrollTop
      const { hidden, travel } = measure()
      const onMove = (move: PointerEvent) =>
        window.scrollTo({ top: from + ((move.clientY - down.clientY) / travel) * hidden, behavior: 'instant' })
      const onEnd = () => {
        thumb.removeEventListener('pointermove', onMove)
        thumb.removeEventListener('lostpointercapture', onEnd)
      }
      thumb.setPointerCapture(down.pointerId)
      thumb.addEventListener('pointermove', onMove)
      thumb.addEventListener('lostpointercapture', onEnd)
    }

    place()
    const resized = new ResizeObserver(place)
    resized.observe(document.body)
    resized.observe(track)
    window.addEventListener('scroll', onScroll, { passive: true })
    thumb.addEventListener('pointerdown', onPointerDown)
    return () => {
      window.clearTimeout(idle)
      resized.disconnect()
      window.removeEventListener('scroll', onScroll)
      thumb.removeEventListener('pointerdown', onPointerDown)
    }
  }, [])

  return (
    <div ref={trackRef} className="group/scroll pointer-events-auto absolute inset-y-3 end-0 w-2.5">
      <div
        ref={thumbRef}
        className="flex w-full justify-center opacity-0 transition-opacity duration-300 active:opacity-100 group-hover/scroll:opacity-100 group-data-active/scroll:opacity-100"
      >
        <div className="h-full w-1 rounded-full bg-[var(--lh-thumb)]" />
      </div>
    </div>
  )
}
