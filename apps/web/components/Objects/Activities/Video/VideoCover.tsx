'use client'

import React from 'react'
import { Play } from '@phosphor-icons/react'

interface VideoCoverProps {
  imageUrl: string
  /** Accessible name of the play button, e.g. "Play video: Intro". */
  playLabel: string
  /** Shown over the image, top left. */
  title?: string
  onPlay: () => void
  /** Hover, focus or touch: warm the player before the press. */
  onWarm?: () => void
  onImageLoad?: React.ReactEventHandler<HTMLImageElement>
  onImageError?: React.ReactEventHandler<HTMLImageElement>
}

/**
 * Click-to-play cover for a video: its image, the title and a play button.
 * The player itself mounts once pressed, so a lesson that is never played
 * never loads it.
 */
export default function VideoCover({ imageUrl, playLabel, title, onPlay, onWarm, onImageLoad, onImageError }: VideoCoverProps) {
  return (
    <button
      type="button"
      onClick={onPlay}
      onPointerEnter={onWarm}
      onFocus={onWarm}
      onTouchStart={onWarm}
      aria-label={playLabel}
      className="group absolute inset-0 block h-full w-full overflow-hidden bg-[#0d0d0e] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-white/70"
    >
      <img
        src={imageUrl}
        alt=""
        decoding="async"
        fetchPriority="high"
        onLoad={onImageLoad}
        onError={onImageError}
        className="absolute inset-0 h-full w-full object-cover transition-transform duration-500 group-hover:scale-[1.015] motion-reduce:transition-none"
      />
      <span className="absolute inset-0 bg-gradient-to-t from-black/55 via-black/10 to-black/30" />
      {title && (
        <span className="absolute inset-x-5 top-4 line-clamp-2 text-start text-base font-semibold text-white [text-shadow:0_1px_2px_rgb(0_0_0/0.5)] sm:inset-x-7 sm:top-6 sm:text-xl">
          {title}
        </span>
      )}
      <span className="absolute inset-0 flex items-center justify-center">
        <span className="grid size-16 place-items-center rounded-full bg-white/15 text-white shadow-[inset_0_1px_0_rgb(255_255_255/0.18),0_8px_24px_rgb(0_0_0/0.35)] ring-1 ring-white/25 backdrop-blur-md transition-transform duration-200 group-hover:scale-105 group-active:scale-95 sm:size-20">
          <Play size={28} weight="fill" className="translate-x-[1px]" />
        </span>
      </span>
    </button>
  )
}
