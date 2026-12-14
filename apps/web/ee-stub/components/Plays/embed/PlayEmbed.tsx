'use client'
// OSS stub: plays require Enterprise Edition. The embed shows nothing and
// tells the page around it, which shows the play as a card instead.
import { useEffect } from 'react'

export interface PlayEmbedProps {
  playgroundUuid: string
  onUnavailable?: () => void
  onComplete?: () => void
}

export default function PlayEmbed({ onUnavailable }: PlayEmbedProps) {
  useEffect(() => {
    onUnavailable?.()
  }, [onUnavailable])
  return null
}
