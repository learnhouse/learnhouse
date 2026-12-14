'use client'

import React, { useEffect, useRef } from 'react'
import { useEmbedFrame } from '@/lib/embed/useEmbedFrame'

const ALLOW = 'accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; fullscreen'

interface ResourceFrameProps {
  src: string
  title?: string
  /**
   * Grow to the height the page inside reports (play and podcast embeds do),
   * so it reads as part of the page instead of a box that scrolls.
   */
  autoHeight?: boolean
  /** Height before the page inside reports one (autoHeight only). */
  initialHeight?: number
  /** Size of a fixed-height frame (when not autoHeight). */
  className?: string
  /** The page inside has nothing to show here (show something else instead). */
  onUnavailable?: () => void
}

/** A Library resource shown inside a page: a lesson's library block, a Resource activity. */
export default function ResourceFrame({ src, title, autoHeight = false, initialHeight = 480, className = '', onUnavailable }: ResourceFrameProps) {
  const frameRef = useRef<HTMLIFrameElement>(null)
  const { height, unavailable } = useEmbedFrame(frameRef, { min: 160 })
  useEffect(() => {
    if (unavailable) onUnavailable?.()
  }, [unavailable, onUnavailable])

  return (
    <div
      className={`w-full overflow-hidden rounded-xl bg-white nice-shadow ${autoHeight ? 'transition-[height] duration-200' : className}`}
      style={autoHeight ? { height: height ?? initialHeight } : undefined}
    >
      <iframe
        ref={frameRef}
        src={src}
        title={title}
        className="block h-full w-full border-0"
        allow={ALLOW}
        allowFullScreen
      />
    </div>
  )
}
