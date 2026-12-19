import React from 'react'

/**
 * A place in the editor header that a side panel docks its button in (through
 * a portal). Watched, because the header remounts when the editor switches to
 * live editing.
 */
export function useHeaderSlot(id: string): HTMLElement | null {
  const [slot, setSlot] = React.useState<HTMLElement | null>(null)
  React.useEffect(() => {
    const find = () => setSlot(document.getElementById(id))
    find()
    const observer = new MutationObserver(find)
    observer.observe(document.body, { childList: true, subtree: true })
    return () => observer.disconnect()
  }, [id])
  return slot
}

const OPENED = 'lh-editor-side-panel'

/** The floating panels share one spot: opening one closes the others. */
export function useExclusivePanel(id: string, open: boolean, close: () => void) {
  const closeRef = React.useRef(close)
  React.useEffect(() => {
    closeRef.current = close
  })
  React.useEffect(() => {
    if (!open) return
    window.dispatchEvent(new CustomEvent(OPENED, { detail: id }))
    const onOpened = (e: Event) => {
      if ((e as CustomEvent).detail !== id) closeRef.current()
    }
    window.addEventListener(OPENED, onOpened)
    return () => window.removeEventListener(OPENED, onOpened)
  }, [id, open])
}
