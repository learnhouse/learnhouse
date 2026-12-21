import type { MessagingEvent } from '@services/messaging/messaging'

type Open = (onEvent: (event: MessagingEvent) => void, signal: AbortSignal) => Promise<void>

/**
 * One message stream for all tabs of the browser.
 *
 * Over HTTP/1.1 a browser opens at most six connections to one address. A
 * stream per tab used them all up after a few tabs, and every other request
 * then waited forever. So the tabs elect a leader (Web Locks API), as the
 * notification stream does: it holds the stream and relays its events to the
 * others. When it closes, the next tab takes over.
 *
 * Resolves or rejects as `open` does; a tab that is not the leader waits.
 */
export async function sharedMessagingStream(
  key: string,
  open: Open,
  onEvent: (event: MessagingEvent) => void,
  signal: AbortSignal
): Promise<void> {
  const locks = typeof navigator === 'undefined' ? undefined : navigator.locks
  if (!locks?.request || typeof BroadcastChannel === 'undefined') return open(onEvent, signal)

  const name = `lh-messaging-stream:${key}`
  const me = Math.random().toString(36).slice(2)
  const channel = new BroadcastChannel(name)
  let leading = false
  let hello: MessagingEvent | null = null
  channel.onmessage = ({ data }: MessageEvent) => {
    if (data?.kind === 'join') {
      // A tab that just opened: it missed the greeting.
      if (leading && hello) channel.postMessage({ kind: 'hello', event: hello, to: data.from })
    } else if (leading) {
      return
    } else if (data?.kind === 'event' || (data?.kind === 'hello' && data.to === me)) {
      onEvent(data.event)
    }
  }
  channel.postMessage({ kind: 'join', from: me })
  try {
    await locks.request(name, { signal }, async () => {
      leading = true
      await open((event) => {
        if (event.type === 'hello') hello = event
        onEvent(event)
        channel.postMessage({ kind: 'event', event })
      }, signal)
    })
  } finally {
    leading = false
    channel.close()
  }
}
