import { describe, expect, test } from 'bun:test'
import { isHeadingTo } from '../lib/hoverIntent.ts'

// The account menu: trigger at the bottom of a 270px bar, panel past its edge.
const panel = { left: 278, right: 534, top: 28, bottom: 400 }
const from = { x: 120, y: 382 }
const mirrored = { left: 906, right: 1162, top: 28, bottom: 400 }

describe('isHeadingTo', () => {
  test('a straight line to any item in the panel is on course', () => {
    for (const y of [60, 200, 390]) {
      let last = from
      for (let i = 1; i <= 10; i++) {
        const now = { x: from.x + (300 - from.x) * (i / 10), y: from.y + (y - from.y) * (i / 10) }
        if (now.x <= panel.left) expect(isHeadingTo(panel, from, last, now)).toBe(true)
        last = now
      }
    }
  })

  test('outside the wedge counts while the pointer gets closer', () => {
    const beside = { x: 140, y: 250 }
    expect(isHeadingTo(panel, from, { x: 130, y: 255 }, beside)).toBe(true)
    expect(isHeadingTo(panel, from, { x: 140, y: 262 }, beside)).toBe(false)
  })

  test('up the bar, backwards or past the panel is off course', () => {
    expect(isHeadingTo(panel, from, from, { x: 120, y: 340 })).toBe(false)
    expect(isHeadingTo(panel, from, from, { x: 90, y: 382 })).toBe(false)
    expect(isHeadingTo(panel, from, from, { x: 200, y: 480 })).toBe(false)
  })

  test('under the panel counts only on the way back up to it', () => {
    expect(isHeadingTo(panel, from, { x: 320, y: 425 }, { x: 330, y: 418 })).toBe(true)
    expect(isHeadingTo(panel, from, { x: 320, y: 418 }, { x: 330, y: 425 })).toBe(false)
    expect(isHeadingTo(panel, from, { x: 560, y: 390 }, { x: 580, y: 380 })).toBe(false)
  })

  test('works for a panel that opens to the left', () => {
    const start = { x: 1320, y: 382 }
    expect(isHeadingTo(mirrored, start, start, { x: 1240, y: 300 })).toBe(true)
    expect(isHeadingTo(mirrored, start, start, { x: 1350, y: 382 })).toBe(false)
  })
})
