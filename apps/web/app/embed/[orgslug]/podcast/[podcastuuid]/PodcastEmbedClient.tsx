'use client'

import { useCallback, useRef, useState } from 'react'
import PodcastEmbed from '@components/Objects/Podcasts/PodcastEmbed'
import { useEmbedBridge, useEmbedUnavailable } from '@/lib/embed/useEmbedBridge'

export default function PodcastEmbedClient({ podcastUuid }: { podcastUuid: string }) {
  const containerRef = useRef<HTMLDivElement>(null)
  const [unavailable, setUnavailable] = useState(false)
  const id = `podcast_${podcastUuid}`
  // An episode playing to its end completes the embed (the bridge watches media).
  useEmbedBridge({ activityId: id, kind: 'podcast', ready: !unavailable, containerRef })
  useEmbedUnavailable(id, unavailable, 'podcast')
  const onUnavailable = useCallback(() => setUnavailable(true), [])

  return (
    <div ref={containerRef}>
      <PodcastEmbed podcastUuid={podcastUuid} onUnavailable={onUnavailable} />
    </div>
  )
}
