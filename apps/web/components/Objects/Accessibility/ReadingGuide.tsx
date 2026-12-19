'use client'

import React, { useEffect, useRef } from 'react'

/** Height of the clear band, in rem so it grows with accessible mode's text size. */
const BAND_REM = 4.5

/**
 A reading ruler: a clear band that follows the pointer while the rest of the
 page is gently dimmed, so the line being read stands out (helps readers with
 dyslexia, ADHD or low vision keep their place). It never takes clicks, and it
 hides itself while the pointer is outside the window or on a touch screen.
*/
export default function ReadingGuide() {
  const topRef = useRef<HTMLDivElement>(null)
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const top = topRef.current
    const bottom = bottomRef.current
    if (!top || !bottom) return
    let frame = 0
    let y = -1
    const paint = () => {
      frame = 0
      const rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16
      const half = (BAND_REM * rem) / 2
      const visible = y >= 0
      top.style.opacity = bottom.style.opacity = visible ? '1' : '0'
      top.style.height = `${Math.max(0, y - half)}px`
      bottom.style.top = `${y + half}px`
    }
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(paint)
    }
    const onMove = (e: PointerEvent) => {
      if (e.pointerType === 'touch') return
      y = e.clientY
      schedule()
    }
    const onLeave = () => {
      y = -1
      schedule()
    }
    window.addEventListener('pointermove', onMove, { passive: true })
    document.documentElement.addEventListener('pointerleave', onLeave)
    return () => {
      window.removeEventListener('pointermove', onMove)
      document.documentElement.removeEventListener('pointerleave', onLeave)
      if (frame) cancelAnimationFrame(frame)
    }
  }, [])

  return (
    <div aria-hidden="true" data-testid="a11y-reading-guide" className="lh-reading-guide">
      <div ref={topRef} className="lh-reading-guide-shade" style={{ top: 0, height: 0, opacity: 0 }} />
      <div ref={bottomRef} className="lh-reading-guide-shade lh-reading-guide-shade-bottom" style={{ top: '100%', bottom: 0, opacity: 0 }} />
    </div>
  )
}
