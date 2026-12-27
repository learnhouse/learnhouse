// Getting from a hover menu's trigger to its panel means crossing whatever
// lies between them. These rules tell a pointer on its way to the panel from
// one that has gone elsewhere.

interface Point { x: number; y: number }
interface Box { top: number; bottom: number; left: number; right: number }

/** How far off course a hand may be, in pixels. */
const SLACK = 12
/** How far above or below the panel a curved path may swing. */
const SWING = 60

/** Whether a pointer that left the trigger at `from` is still heading for the
 *  panel: inside the wedge between that point and the panel's near side, or
 *  outside it and getting closer, since hands move in curves. */
export function isHeadingTo(panel: Box, from: Point, last: Point, now: Point): boolean {
  const opensRight = panel.left + panel.right > 2 * from.x
  const side = opensRight ? 1 : -1
  const distance = ((opensRight ? panel.left : panel.right) - from.x) * side
  const travelled = (now.x - from.x) * side
  if (travelled < -SLACK) return false
  if (now.y < Math.min(panel.top, from.y) - SWING || now.y > Math.max(panel.bottom, from.y) + SWING) return false
  if (travelled > distance + SLACK) {
    // Past the near side, above or below the panel: only on the way back to it.
    if (now.x < panel.left || now.x > panel.right) return false
    return now.y < panel.top ? now.y > last.y : now.y < last.y
  }

  const progress = distance > 0 ? Math.min(Math.max(travelled / distance, 0), 1) : 1
  const top = from.y + (panel.top - from.y) * progress - SLACK
  const bottom = from.y + (panel.bottom - from.y) * progress + SLACK
  if (now.y >= top && now.y <= bottom) return true
  return (now.x - last.x) * side > Math.abs(now.y - last.y) * 0.3
}
