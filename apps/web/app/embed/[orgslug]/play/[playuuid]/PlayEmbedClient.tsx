'use client'

import { useCallback, useRef, useState } from 'react'
// Plays are EE: without it the stub reports the play unavailable.
import PlayEmbed from '@ee/components/Plays/embed/PlayEmbed'
import { postEmbedComplete, useEmbedBridge, useEmbedUnavailable } from '@/lib/embed/useEmbedBridge'

export default function PlayEmbedClient({ playgroundUuid }: { playgroundUuid: string }) {
  const containerRef = useRef<HTMLDivElement>(null)
  const [unavailable, setUnavailable] = useState(false)
  useEmbedBridge({ activityId: playgroundUuid, kind: 'play', ready: !unavailable, containerRef })
  useEmbedUnavailable(playgroundUuid, unavailable, 'play')
  const onUnavailable = useCallback(() => setUnavailable(true), [])
  const onComplete = useCallback(() => postEmbedComplete(playgroundUuid, 'play_passed', 'play'), [playgroundUuid])

  return (
    <div ref={containerRef}>
      <PlayEmbed playgroundUuid={playgroundUuid} onUnavailable={onUnavailable} onComplete={onComplete} />
    </div>
  )
}
