// Where the impersonation bar sits: top or bottom, at the start, middle or
// end of the screen. Kept per browser, so it stays put across pages and
// sessions. Horizontal sides are logical (start/end) so RTL pages mirror.

export type BarVertical = 'top' | 'bottom'
export type BarHorizontal = 'start' | 'center' | 'end'
export type BarPosition = { v: BarVertical; h: BarHorizontal }

export const BAR_POSITION_KEY = 'lh-impersonation-bar-position'
export const DEFAULT_BAR_POSITION: BarPosition = { v: 'top', h: 'center' }

const VERTICAL: readonly BarVertical[] = ['top', 'bottom']
const HORIZONTAL: readonly BarHorizontal[] = ['start', 'center', 'end']
type Physical = 'left' | 'center' | 'right'
const PHYSICAL: readonly Physical[] = ['left', 'center', 'right']

export function serializeBarPosition(p: BarPosition): string {
  return `${p.v}-${p.h}`
}

export function parseBarPosition(raw: string | null | undefined): BarPosition {
  const [v, h] = (raw ?? '').split('-')
  if ((VERTICAL as readonly string[]).includes(v) && (HORIZONTAL as readonly string[]).includes(h)) {
    return { v: v as BarVertical, h: h as BarHorizontal }
  }
  return DEFAULT_BAR_POSITION
}

function toPhysical(h: BarHorizontal, rtl: boolean): Physical {
  if (h === 'center') return 'center'
  return (h === 'start') !== rtl ? 'left' : 'right'
}

function toLogical(p: Physical, rtl: boolean): BarHorizontal {
  if (p === 'center') return 'center'
  return (p === 'left') !== rtl ? 'start' : 'end'
}

/** The slot a drag ends in: top or bottom half, left, middle or right third. */
export function positionFromPoint(x: number, y: number, width: number, height: number, rtl = false): BarPosition {
  const physical: Physical = x < width / 3 ? 'left' : x > (width * 2) / 3 ? 'right' : 'center'
  return { v: y < height / 2 ? 'top' : 'bottom', h: toLogical(physical, rtl) }
}

/** Arrow keys move the bar one slot; anything else returns null. */
export function nudgeBarPosition(p: BarPosition, key: string, rtl = false): BarPosition | null {
  if (key === 'ArrowUp') return p.v === 'top' ? null : { ...p, v: 'top' }
  if (key === 'ArrowDown') return p.v === 'bottom' ? null : { ...p, v: 'bottom' }
  if (key !== 'ArrowLeft' && key !== 'ArrowRight') return null
  const at = PHYSICAL.indexOf(toPhysical(p.h, rtl))
  const next = PHYSICAL[at + (key === 'ArrowLeft' ? -1 : 1)]
  return next ? { ...p, h: toLogical(next, rtl) } : null
}

export function readBarPosition(): BarPosition {
  try {
    return parseBarPosition(window.localStorage.getItem(BAR_POSITION_KEY))
  } catch {
    return DEFAULT_BAR_POSITION
  }
}

export function saveBarPosition(p: BarPosition): void {
  try {
    window.localStorage.setItem(BAR_POSITION_KEY, serializeBarPosition(p))
  } catch {
    /* private mode or storage full: the bar still moves for this page */
  }
}
