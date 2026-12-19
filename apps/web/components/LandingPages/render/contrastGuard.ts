'use client'

/*
 Text on landing pages always reaches WCAG AA (1.4.3), whatever colours the
 template, the org's brand or the author picked.

 Templates colour small labels with theme tokens ($accent, $primary), and an
 adopted template's primary becomes the org's live brand colour, so contrast is
 only known in the browser. After each paint this walks the page's text
 (paragraphs, headings, stats, step numbers, stars), finds the solid background
 actually behind each one and, when the pair is below 4.5:1 (3:1 for large
 text), moves that text's colour toward black or white, keeping its hue, just
 far enough to pass. Text over a photo or a gradient is left alone: its
 background is not one colour.

 The adjustment is inline on the element and undone before every run, so an
 edit or a theme change starts from the author's colour again.
*/

import React from 'react'

export type RGB = [number, number, number]

const TEXT_SELECTOR =
  '.lhp-text, .lhp-h, .lhp-stat-value, .lhp-stat-label, .lhp-step-n, .lhp-stars, .lhp-card-title, .lhp-card-text, .lhp-more, .lhp-btn'
const MARK = 'data-lhp-ink'

function channel(c: number): number {
  const v = c / 255
  return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
}

export function luminance([r, g, b]: RGB): number {
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)
}

export function contrastRatio(a: RGB, b: RGB): number {
  const x = luminance(a)
  const y = luminance(b)
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)
}

/** WCAG large text: 24px, or 18.66px (14pt) bold. */
export function requiredRatio(fontSizePx: number, fontWeight: number): number {
  return fontSizePx >= 24 || (fontSizePx >= 18.66 && fontWeight >= 700) ? 3 : 4.5
}

/**
 The text colour moved toward black (on a light background) or white (on a
 dark one), in small steps, until it reaches `need`. Null when it already
 passes.
*/
export function inkFor(fg: RGB, bg: RGB, need: number): RGB | null {
  if (contrastRatio(fg, bg) >= need) return null
  const target: RGB = luminance(bg) > 0.18 ? [0, 0, 0] : [255, 255, 255]
  for (let t = 0.04; t <= 1.0001; t += 0.04) {
    const mixed = fg.map((c, i) => Math.round(c + (target[i] - c) * t)) as RGB
    if (contrastRatio(mixed, bg) >= need) return mixed
  }
  return target
}

/** "rgb(…)" / "rgba(…)" from getComputedStyle; anything else goes through a 1×1 canvas. */
let probe: CanvasRenderingContext2D | null | undefined
export function parseColor(value: string): { rgb: RGB; alpha: number } | null {
  const m = value.match(/^rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:\s*[,/]\s*([\d.]+%?))?\s*\)$/)
  if (m) {
    const a = m[4] === undefined ? 1 : m[4].endsWith('%') ? Number(m[4].slice(0, -1)) / 100 : Number(m[4])
    return { rgb: [Number(m[1]), Number(m[2]), Number(m[3])], alpha: a }
  }
  if (typeof document === 'undefined') return null
  if (probe === undefined) {
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 1
    probe = canvas.getContext('2d', { willReadFrequently: true })
  }
  if (!probe) return null
  probe.clearRect(0, 0, 1, 1)
  probe.fillStyle = '#000'
  probe.fillStyle = value
  probe.fillRect(0, 0, 1, 1)
  const [r, g, b, a] = probe.getImageData(0, 0, 1, 1).data
  return { rgb: [r, g, b], alpha: a / 255 }
}

/** The one solid colour behind `el`, or null when a photo or gradient is in the way. */
function backgroundOf(el: Element): RGB | null {
  let node: Element | null = el
  while (node) {
    const s = getComputedStyle(node)
    if (s.backgroundImage && s.backgroundImage !== 'none') return null
    const bg = parseColor(s.backgroundColor)
    if (bg && bg.alpha >= 0.95) return bg.rgb
    if (bg && bg.alpha > 0.05) return null // translucent layer: not one colour
    node = node.parentElement
  }
  return [255, 255, 255]
}

export function guardTextContrast(root: HTMLElement): number {
  root.querySelectorAll<HTMLElement>(`[${MARK}]`).forEach((el) => {
    el.style.removeProperty('color')
    el.removeAttribute(MARK)
  })
  let changed = 0
  root.querySelectorAll<HTMLElement>(TEXT_SELECTOR).forEach((el) => {
    if (!el.textContent?.trim() || el.isContentEditable) return
    const s = getComputedStyle(el)
    const fg = parseColor(s.color)
    if (!fg || fg.alpha < 0.95) return
    const bg = backgroundOf(el)
    if (!bg) return
    const ink = inkFor(fg.rgb, bg, requiredRatio(parseFloat(s.fontSize) || 16, Number(s.fontWeight) || 400))
    if (!ink) return
    el.style.setProperty('color', `rgb(${ink[0]} ${ink[1]} ${ink[2]})`)
    el.setAttribute(MARK, '')
    changed++
  })
  return changed
}

/**
 Runs after every paint of the page (doc, theme or scheme change) and again,
 debounced, when content arrives later (course cards, data blocks).
*/
export function useTextContrastGuard(root: React.RefObject<HTMLElement | null>, deps: unknown[]) {
  React.useEffect(() => {
    const el = root.current
    if (!el) return
    let frame = requestAnimationFrame(() => guardTextContrast(el))
    let timer: ReturnType<typeof setTimeout> | undefined
    // Only new or removed nodes: our own colour changes are attributes and do not retrigger.
    const observer = typeof MutationObserver === 'undefined' ? null : new MutationObserver(() => {
      clearTimeout(timer)
      timer = setTimeout(() => {
        cancelAnimationFrame(frame)
        frame = requestAnimationFrame(() => guardTextContrast(el))
      }, 150)
    })
    observer?.observe(el, { childList: true, subtree: true })
    return () => {
      cancelAnimationFrame(frame)
      clearTimeout(timer)
      observer?.disconnect()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
}
