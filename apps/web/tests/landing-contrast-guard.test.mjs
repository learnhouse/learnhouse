import { describe, expect, test } from 'bun:test'
import { Window } from 'happy-dom'

/**
 * Landing pages keep every text at WCAG AA against what is actually behind it
 * (components/LandingPages/render/contrastGuard.ts): template tokens and an
 * org's live brand colour are only known in the browser.
 */

const domWindow = new Window({ url: 'http://localhost/' })
globalThis.window = domWindow
globalThis.document = domWindow.document
globalThis.getComputedStyle = domWindow.getComputedStyle.bind(domWindow)
globalThis.HTMLElement = domWindow.HTMLElement
globalThis.Element = domWindow.Element

const { contrastRatio, requiredRatio, inkFor, parseColor, guardTextContrast } = await import('../components/LandingPages/render/contrastGuard.ts')

const hex = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16))

describe('colour maths', () => {
  test('contrast ratio matches WCAG', () => {
    expect(contrastRatio([0, 0, 0], [255, 255, 255])).toBeCloseTo(21, 5)
    expect(contrastRatio(hex('#767676'), [255, 255, 255])).toBeGreaterThanOrEqual(4.5)
  })

  test('large text needs 3:1, everything else 4.5:1', () => {
    expect(requiredRatio(24, 400)).toBe(3)
    expect(requiredRatio(19, 700)).toBe(3)
    expect(requiredRatio(19, 400)).toBe(4.5)
    expect(requiredRatio(12, 600)).toBe(4.5)
  })

  test('a passing colour is left alone', () => {
    expect(inkFor([20, 20, 20], [255, 255, 255], 4.5)).toBeNull()
  })

  test('a faint label darkens on a light background, keeping its hue', () => {
    // The Academy template's gold eyebrow on its cream page: 2.75:1.
    const gold = hex('#c08a3e')
    const cream = hex('#f7f4ee')
    const ink = inkFor(gold, cream, 4.5)
    expect(contrastRatio(ink, cream)).toBeGreaterThanOrEqual(4.5)
    // Still warm: red above blue, as in the original.
    expect(ink[0]).toBeGreaterThan(ink[2])
  })

  test('a faint label lightens on a dark background', () => {
    const ink = inkFor(hex('#3a3f46'), hex('#0b0d10'), 4.5)
    expect(contrastRatio(ink, hex('#0b0d10'))).toBeGreaterThanOrEqual(4.5)
  })

  test('parses computed colours', () => {
    expect(parseColor('rgb(1, 2, 3)')).toEqual({ rgb: [1, 2, 3], alpha: 1 })
    expect(parseColor('rgba(1, 2, 3, 0.5)')).toEqual({ rgb: [1, 2, 3], alpha: 0.5 })
    expect(parseColor('rgb(1 2 3 / 50%)')).toEqual({ rgb: [1, 2, 3], alpha: 0.5 })
  })
})

describe('guardTextContrast', () => {
  function page(html) {
    const root = document.createElement('div')
    root.innerHTML = html
    document.body.replaceChildren(root)
    return root
  }

  test('fixes faint text on a solid background, then undoes it before the next run', () => {
    const root = page('<section style="background-color: rgb(247, 244, 238)"><p class="lhp-text" style="color: rgb(192, 138, 62); font-size: 12px">Online academy</p></section>')
    expect(guardTextContrast(root)).toBe(1)
    const p = root.querySelector('p')
    expect(p.hasAttribute('data-lhp-ink')).toBe(true)
    const fixed = parseColor(getComputedStyle(p).color).rgb
    expect(contrastRatio(fixed, [247, 244, 238])).toBeGreaterThanOrEqual(4.5)
    // A theme change re-runs from the author's colour.
    p.setAttribute('style', 'color: rgb(20, 20, 20); font-size: 12px')
    p.removeAttribute('data-lhp-ink')
    expect(guardTextContrast(root)).toBe(0)
  })

  test('leaves text over a photo and passing text alone', () => {
    const root = page(
      '<section style="background-image: url(x.jpg)"><p class="lhp-text" style="color: rgb(255, 255, 255)">Over a photo</p></section>' +
        '<section style="background-color: rgb(255, 255, 255)"><h2 class="lhp-h" style="color: rgb(20, 20, 20)">Fine</h2></section>'
    )
    expect(guardTextContrast(root)).toBe(0)
  })
})
