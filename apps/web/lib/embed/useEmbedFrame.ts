'use client'

import { useEffect, useState, type RefObject } from 'react'
import { EMBED_HOST_SOURCE, isEmbedMessage } from '@/lib/embed/protocol'

export interface EmbedFrameState {
  /** The content height the embed reports, clamped to [min, max]; null until it reports one. */
  height: number | null
  /** The embed said it can't show anything here (missing, private, sold...). */
  unavailable: boolean
}

/**
 * Follows an embed shown in `frameRef` through its messages: the height of
 * its content (`resize`) and whether it has anything to show (`unavailable`).
 * Only messages from that iframe's own window count, so other frames on the
 * page can't drive it.
 */
export function useEmbedFrame(
  frameRef: RefObject<HTMLIFrameElement | null>,
  { min = 120, max = 4000 }: { min?: number; max?: number } = {}
): EmbedFrameState {
  const [state, setState] = useState<EmbedFrameState>({ height: null, unavailable: false })

  useEffect(() => {
    const frame = frameRef.current
    if (!frame || typeof window === 'undefined') return
    const onMessage = (event: MessageEvent) => {
      if (event.source !== frame.contentWindow || !isEmbedMessage(event.data)) return
      if (event.data.type === 'unavailable') {
        setState((s) => (s.unavailable ? s : { ...s, unavailable: true }))
        return
      }
      if (event.data.type !== 'resize') return
      const reported = Number(event.data.height)
      if (!Number.isFinite(reported) || reported <= 0) return
      const height = Math.min(max, Math.max(min, Math.ceil(reported)))
      setState((s) => (s.height === height ? s : { ...s, height }))
    }
    // An embed that spoke before this listener existed answers `hello` with
    // its size. Say it now (the frame may have loaded already) and on load.
    const hello = () => frame.contentWindow?.postMessage({ source: EMBED_HOST_SOURCE, type: 'hello' }, '*')
    window.addEventListener('message', onMessage)
    frame.addEventListener('load', hello)
    hello()
    return () => {
      window.removeEventListener('message', onMessage)
      frame.removeEventListener('load', hello)
    }
  }, [frameRef, min, max])

  return state
}
