'use client'

import React, { lazy, Suspense, useState } from 'react'
import { preconnect } from 'react-dom'
import { youTubeThumbnailUrl } from './videoSource'
import { useA11yActive } from '@components/Contexts/AccessibilityContext'
import VideoCover from './VideoCover'

// The YouTube player (iframe + its ~1 MB of scripts) only loads on demand.
const loadYouTube = () => import('react-youtube')
const YouTube = lazy(loadYouTube)

type YouTubeEvent = { data: number; target: any }

interface YouTubeFacadeProps {
  videoId: string
  /** Accessible name of the play button, e.g. "Play video: Intro". */
  playLabel: string
  title?: string
  /** The author's thumbnail, shown instead of YouTube's own. */
  imageUrl?: string | null
  playerVars: Record<string, string | number | undefined>
  /** Mount the real player straight away (activity set to autoplay). */
  eager?: boolean
  onReady?: (_event: { target: any }) => void
  onStateChange?: (_event: YouTubeEvent) => void
  onPlaybackRateChange?: (_event: YouTubeEvent) => void
}

// youtube-nocookie: YouTube sets no tracking cookies until the learner plays.
const PRIVACY_HOST = 'https://www.youtube-nocookie.com'

/**
 * Click-to-load YouTube: the author's thumbnail (else the video's own) and a
 * play button until the learner presses play, then the real embed, already
 * playing. Saves the multi-megabyte iframe on every page view that never
 * plays the video.
 */
export default function YouTubeFacade({ videoId, playLabel, title, imageUrl, playerVars, eager = false, onReady, onStateChange, onPlaybackRateChange }: YouTubeFacadeProps) {
  // Accessible mode: an eager player waits for a press instead of starting by
  // itself, and captions are on from the start (cc_load_policy).
  const a11y = useA11yActive()
  const autoStart = !(eager && a11y.stopAutoplay)
  const [active, setActive] = useState(eager)
  const [thumb, setThumb] = useState<'maxres' | 'hq'>('maxres')

  if (!imageUrl) preconnect('https://i.ytimg.com')

  // Hovering warms the connections and the player chunk, so the press is quick.
  const warm = () => {
    preconnect('https://www.youtube.com')
    preconnect(PRIVACY_HOST)
    preconnect('https://www.google.com')
    void loadYouTube()
  }

  if (!videoId) return <div className="absolute inset-0 bg-[#0d0d0e]" />

  if (active) {
    return (
      <Suspense fallback={<div className="absolute inset-0 animate-pulse bg-[#0d0d0e]" />}>
        <YouTube
          className="absolute inset-0 h-full w-full"
          iframeClassName="h-full w-full"
          title={title}
          opts={{ host: PRIVACY_HOST, width: '100%', height: '100%', playerVars: { ...playerVars, autoplay: autoStart ? 1 : 0, ...(a11y.captions ? { cc_load_policy: 1 } : {}) } } as any}
          videoId={videoId}
          onReady={(event: { target: any }) => {
            onReady?.(event)
            // A press already happened; start even where autoplay is blocked.
            if (!eager && autoStart) event.target.playVideo?.()
          }}
          onStateChange={onStateChange}
          onPlaybackRateChange={onPlaybackRateChange}
        />
      </Suspense>
    )
  }

  return (
    <VideoCover
      imageUrl={imageUrl || youTubeThumbnailUrl(videoId, thumb)}
      playLabel={playLabel}
      title={title}
      onPlay={() => setActive(true)}
      onWarm={warm}
      onImageLoad={(e) => {
        // A missing maxres thumbnail comes back as a 120px grey placeholder.
        if (!imageUrl && thumb === 'maxres' && e.currentTarget.naturalWidth <= 120) setThumb('hq')
      }}
      onImageError={() => !imageUrl && thumb === 'maxres' && setThumb('hq')}
    />
  )
}
