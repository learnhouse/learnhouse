/**
 * How long a dashboard page stays on screen while the next one loads, before a
 * placeholder takes over. Most pages arrive within it, so what people see is
 * one page turning into the next, not a flash of gray boxes in between.
 */
export const PAGE_HOLD_MS = 380

const holds = new Map<string, Promise<void>>()
let navigating = false

/** From here on, arriving somewhere is a navigation, not the first load. */
export function startHoldingPages() {
  navigating = true
}

/**
 * What a placeholder waits for before it shows: the same promise for every
 * attempt to render it for one page. Null on the server and on first load,
 * when there is no page to keep on screen.
 */
export function pageHold(page: string): Promise<void> | null {
  if (!navigating) return null
  let hold = holds.get(page)
  if (!hold) {
    hold = new Promise((resolve) => setTimeout(resolve, PAGE_HOLD_MS))
    holds.set(page, hold)
  }
  return hold
}

/** The navigation is over: the next one waits anew. */
export function releasePageHolds() {
  holds.clear()
}
