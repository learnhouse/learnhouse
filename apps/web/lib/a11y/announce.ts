// One polite live region for the whole page, for changes a screen reader user
// would otherwise miss (an item moved, a file assigned).
let region: HTMLElement | null = null

export function announce(message: string) {
  if (typeof document === 'undefined' || !message) return
  if (!region?.isConnected) {
    region = document.createElement('div')
    region.setAttribute('role', 'status')
    region.setAttribute('aria-live', 'polite')
    region.className = 'sr-only'
    document.body.appendChild(region)
  }
  const target = region
  // Emptied first, so the same sentence twice is read twice.
  target.textContent = ''
  window.setTimeout(() => {
    target.textContent = message
  }, 50)
}
