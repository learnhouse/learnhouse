#!/usr/bin/env node
/*
 Writes styles/a11y-contrast.css: text colours that pass WCAG 2.1 AA (1.4.3,
 4.5:1) in the standard look, without touching anything else.

 Tailwind v4's palette is tuned for fills, so several of its text shades are
 too faint on the light surfaces we put them on: text-neutral-400 is 2.6:1 on
 white, text-green-600 3.2:1, text-amber-600 3.2:1. Rewriting ~1,500 class
 names would churn every screen; changing the palette would also darken
 borders, fills and dots.

 Tailwind looks a text colour up in `--text-color-*` before `--color-*`, so
 this file gives each failing shade its own text-only value:

   text-green-600  ->  color: var(--lh-ink-green-600, var(--color-green-600))

 `--lh-ink-*` is the same hue and chroma at the lightness that reaches 4.6:1
 on white, on the family's own 50/100 tints (badges), on neutral-50/100 (grey
 panels) and on the #eee segmented-control track. It is set only in the light theme; dark surfaces inside it
 (the dashboard sidebar, dark bars, tooltips, video, dark block themes) unset
 it, so their light greys stay light. The dark theme keeps its own ramp
 (dark.css). Borders (border-*), fills (bg-*), icons drawn with fill-/stroke-
 and hover/responsive ordering are untouched, because the utilities keep
 their names and their place in Tailwind's order.

 Placeholders get a lighter ink (4.5:1 on white and neutral-50) so they still
 read as hints. Faint alpha ink (text-black/40, text-white/40) gets a floor,
 and faint focus rings (ring-sky-500/40 …) are redrawn at 3:1 while focused.

 Run from apps/web:  bun scripts/a11y-contrast.mjs
 tests/accessibility.test.mjs fails when the output is stale.
*/
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const webRoot = path.resolve(import.meta.dirname, '..')
const OUT = path.join(webRoot, 'styles', 'a11y-contrast.css')

export const TARGET = 4.6
export const PLACEHOLDER_TARGET = 4.55
export const GREYS = ['neutral', 'gray', 'zinc', 'slate', 'stone']
export const HUES = [
  'red', 'orange', 'amber', 'yellow', 'lime', 'green', 'emerald', 'teal', 'cyan',
  'sky', 'blue', 'indigo', 'violet', 'purple', 'fuchsia', 'pink', 'rose',
]
/**
 Shades we give an ink. Greys: 400 and 500 are the "muted" and "secondary"
 text greys (300 is a divider and disabled shade). Hues: 500-700 are text
 shades; 400 and lighter are icon and fill shades (1.4.11 asks 3:1 of those,
 and darkening them would turn yellow stars brown).
*/
export const SHADES = { grey: ['400', '500'], hue: ['500', '600', '700'] }

/**
 Faint ink written as an alpha (text-black/40 on a light surface, text-white/40
 on a dark one) gets a readable floor. 25% and below stay as they are: those
 are separators and watermarks.
*/
export const ALPHA_FLOORS = {
  black: { alphas: [30, 35, 40, 45, 50, 55], floor: 58 },
  white: { alphas: [30, 35, 40, 45, 50, 55], floor: 62 },
}

/**
 Focus rings drawn faintly (a 2px ring at 15-50% alpha is about 1.2-1.8:1 on
 white). While the element has focus, each one is redrawn in the same hue at a
 strength that reaches 3:1 (WCAG 1.4.11 / 2.4.7). Listed by class name because
 the alpha lives in the class; tests/accessibility.test.mjs fails when the app
 uses a faint ring that is not here.
*/
export const FOCUS_RINGS = [
  'focus-visible:ring-sky-500/40', 'focus-visible:ring-sky-500/50', 'focus-visible:ring-sky-600/30', 'focus:ring-sky-500/40',
  'focus-within:ring-sky-500/50', 'group-focus-visible:ring-sky-500/40',
  'focus-visible:ring-neutral-900/10', 'focus-visible:ring-neutral-900/15', 'focus-visible:ring-neutral-900/20', 'focus-visible:ring-neutral-900/30',
  'focus:ring-neutral-900/10', 'focus:ring-neutral-900/15', 'focus-within:ring-neutral-900/15',
  'focus-visible:ring-gray-900/20', 'focus:ring-gray-900/10',
  'focus-visible:ring-black/20', 'focus-visible:ring-black/30', 'focus:ring-black/5', 'focus:ring-black/10', 'focus:ring-black/20',
  'focus-visible:ring-white/25', 'focus-visible:ring-white/40', 'focus-visible:ring-white/50', 'focus:ring-white/20',
  'focus-visible:ring-current/20', 'focus-visible:ring-current/30',
  'focus-visible:ring-teal-500/30', 'focus-visible:ring-teal-500/40', 'focus:ring-teal-500/15',
  'focus-visible:ring-violet-500/40', 'focus:ring-violet-500/30', 'focus:ring-violet-400/50', 'focus-within:ring-violet-500/30',
  'focus-within:ring-violet-400/40', 'focus-within:ring-violet-300/40', 'focus:ring-purple-500/30', 'focus-within:ring-purple-500/30',
  'focus-visible:ring-rose-500/40', 'focus-visible:ring-rose-600/20', 'focus:ring-rose-500/25', 'focus:ring-rose-500/30', 'focus:ring-rose-400/40',
  'focus:ring-red-500/30', 'focus-visible:ring-orange-500/50', 'focus-visible:ring-green-500/40',
]

/** Design tokens that are text colours in disguise: token -> palette colour. */
export const TOKENS = {
  'lh-fg-muted': 'neutral-500',
  'lh-fg-subtle': 'neutral-400',
  'lh-success': 'emerald-600',
  'lh-warning': 'amber-500',
  'lh-danger': 'rose-600',
  'lh-info': 'sky-600',
}

/**
 Surfaces that are dark in the light theme. Inside them the original shades
 are the readable ones. Kept in step with the high-contrast island list in
 accessibility.css.
*/
export const ISLANDS = [
  '.bg-black', '.bg-neutral-800', '.bg-neutral-900', '.bg-neutral-950', '.bg-gray-800', '.bg-gray-900', '.bg-gray-950',
  '.bg-zinc-800', '.bg-zinc-900', '.bg-zinc-950', '.bg-slate-800', '.bg-slate-900', '.bg-slate-950', '.bg-stone-900',
  '.bg-lh-ink', '.bg-lh-ink-reading', '.bg-lh-ink-ai',
  '.bg-black\\/60', '.bg-black\\/70', '.bg-black\\/75', '.bg-black\\/80', '.bg-black\\/85', '.bg-black\\/90', '.bg-black\\/95',
  "[class*='bg-neutral-900/']", "[class*='bg-neutral-950/']", "[class*='bg-[#0']", "[class*='bg-[#1']",
  '.video-js', "[data-radix-popper-content-wrapper] [role='tooltip']", '.lh-dash-sidebar', '.lh-dark-island',
  ".lh-bt[data-lh-bt-tone='dark']",
]

// ─── colour maths (OKLCH -> linear sRGB -> WCAG luminance) ─────────────────

export function readPalette(css = fs.readFileSync(path.join(webRoot, 'node_modules', 'tailwindcss', 'theme.css'), 'utf8')) {
  const pal = {}
  for (const m of css.matchAll(/--color-([a-z]+)-(\d+):\s*oklch\(([\d.]+)%\s+([\d.]+)\s+([\d.]+|none)\)/g)) {
    ;(pal[m[1]] ||= {})[m[2]] = [Number(m[3]) / 100, Number(m[4]), m[5] === 'none' ? 0 : Number(m[5])]
  }
  return pal
}

function linear([L, C, H]) {
  const h = (H * Math.PI) / 180
  const a = C * Math.cos(h)
  const b = C * Math.sin(h)
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
  const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
  const s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3
  return [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ]
}
const inGamut = (c) => linear(c).every((v) => v >= -1e-4 && v <= 1 + 1e-4)
export function luminance(c) {
  const [r, g, b] = linear(c).map((v) => Math.min(1, Math.max(0, v)))
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}
export function contrast(a, b) {
  const x = luminance(a)
  const y = luminance(b)
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)
}
const WHITE = [1, 0, 0]
/** bg-lh-track (neutral-200 at 60%): the segmented-control and tab track, about #eee. */
export const TRACK = [0.949, 0, 0]

/** Same hue, lightness lowered (chroma trimmed to stay in sRGB) until it reaches `target` on every surface. */
export function inkFor(color, surfaces, target = TARGET) {
  const worst = (c) => Math.min(...surfaces.map((s) => contrast(c, s)))
  if (worst(color) >= target) return null
  const fit = (L) => {
    let C = color[1]
    while (C > 0 && !inGamut([L, C, color[2]])) C -= 0.002
    return [L, Math.max(0, C), color[2]]
  }
  let lo = 0.15
  let hi = color[0]
  for (let i = 0; i < 40; i++) {
    const mid = (lo + hi) / 2
    if (worst(fit(mid)) >= target) lo = mid
    else hi = mid
  }
  return fit(lo)
}

const fmt = ([L, C, H]) => `oklch(${(L * 100).toFixed(1)}% ${C.toFixed(3)} ${C < 0.0005 ? 'none' : H.toFixed(3)})`

export function inks(pal = readPalette()) {
  const out = []
  const surfaces = (fam) => [WHITE, pal[fam]['50'], pal[fam]['100'], pal.neutral['50'], pal.neutral['100'], TRACK]
  for (const fam of [...GREYS, ...HUES]) {
    if (!pal[fam]) continue
    for (const shade of GREYS.includes(fam) ? SHADES.grey : SHADES.hue) {
      const base = pal[fam][shade]
      if (!base) continue
      const ink = inkFor(base, surfaces(fam))
      const placeholder = GREYS.includes(fam) ? inkFor(base, [WHITE, pal.neutral['50']], PLACEHOLDER_TARGET) : null
      if (ink) out.push({ name: `${fam}-${shade}`, ink: fmt(ink), placeholder: placeholder && fmt(placeholder) })
    }
  }
  return out
}

const FOCUS_SELECTOR = {
  'focus-visible': (c) => `.${c}:focus-visible`,
  focus: (c) => `.${c}:focus`,
  'focus-within': (c) => `.${c}:focus-within`,
  'group-focus-visible': (c) => `.${c}:is(:where(.group):focus-visible *)`,
}
const escapeClass = (c) => c.replace(/[:/.]/g, (ch) => `\\${ch}`)

/** The strong colour for one faint ring class, or null when it is not faint. */
export function strongRing(cls, pal = readPalette()) {
  const m = cls.match(/^(group-focus-visible|focus-visible|focus-within|focus):ring-(white|black|current|([a-z]+)-(\d+))\/(\d+)$/)
  if (!m || Number(m[5]) >= 60) return null
  const [, variant, colour, fam, shade] = m
  let value
  if (colour === 'white') value = 'color-mix(in oklab, var(--color-white) 85%, transparent)'
  else if (colour === 'current') value = 'color-mix(in oklab, currentColor 60%, transparent)'
  else if (colour === 'black' || (GREYS.includes(fam) && Number(shade) >= 700)) value = `color-mix(in oklab, var(--color-${colour}) 55%, transparent)`
  else {
    // The first shade of the hue, from its own, that reaches 3:1 on white.
    const steps = ['300', '400', '500', '600', '700', '800'].filter((s) => Number(s) >= Number(shade))
    const pick = steps.find((s) => pal[fam]?.[s] && contrast(pal[fam][s], WHITE) >= 3) || '800'
    value = `var(--color-${fam}-${pick})`
  }
  return { selector: FOCUS_SELECTOR[variant](escapeClass(cls)), value }
}

export function build(pal = readPalette()) {
  const list = inks(pal)
  const byName = new Map(list.map((i) => [i.name, i]))
  const greys = list.filter((i) => GREYS.includes(i.name.split('-')[0]))
  const L = []
  L.push('/* Generated by scripts/a11y-contrast.mjs: do not edit. Text colours, faint ink and focus rings that pass WCAG AA. */')
  L.push('')
  L.push('@theme inline {')
  for (const i of list) {
    L.push(`  --text-color-${i.name}: var(--lh-ink-${i.name}, var(--color-${i.name}));`)
    if (i.placeholder) L.push(`  --placeholder-color-${i.name}: var(--lh-hint-${i.name}, var(--color-${i.name}));`)
  }
  for (const [token, colour] of Object.entries(TOKENS)) {
    if (byName.has(colour)) L.push(`  --text-color-${token}: var(--lh-ink-${colour}, var(--color-${colour}));`)
  }
  L.push('}')
  L.push('')
  // Light surfaces kept light inside the dark theme (dark.css section 6) need them too.
  L.push("html:not([data-theme='dark']),\nhtml[data-theme='dark'] :is(.lh-keep-light, [data-lh-user-content]) {")
  for (const i of list) {
    L.push(`  --lh-ink-${i.name}: ${i.ink};`)
    if (i.placeholder) L.push(`  --lh-hint-${i.name}: ${i.placeholder};`)
  }
  L.push('}')
  L.push('')
  L.push('/* High contrast brings its own, darker greys (accessibility.css). */')
  L.push('html[data-a11y-contrast] {')
  for (const i of greys) {
    L.push(`  --lh-ink-${i.name}: initial;`)
    if (i.placeholder) L.push(`  --lh-hint-${i.name}: initial;`)
  }
  L.push('}')
  L.push('')
  L.push('/* Faint alpha ink: a readable floor. In the utilities layer, after Tailwind, so hover and focus variants still win. */')
  L.push('@layer utilities {')
  for (const [colour, { alphas, floor }] of Object.entries(ALPHA_FLOORS)) {
    L.push(`  ${alphas.map((a) => `.text-${colour}\\/${a}`).join(', ')} {`)
    L.push(`    color: color-mix(in oklab, var(--color-${colour}) ${floor}%, transparent);`)
    L.push('  }')
  }
  L.push('}')
  L.push('')
  L.push('/* Faint focus rings: the same hue at 3:1 while focused. */')
  L.push('@layer utilities {')
  for (const cls of FOCUS_RINGS) {
    const ring = strongRing(cls, pal)
    if (ring) L.push(`  ${ring.selector} { --tw-ring-color: ${ring.value}; }`)
  }
  L.push('}')
  L.push('')
  L.push('/* Dark surfaces inside the light theme keep the original shades. */')
  L.push(`html:not([data-theme='dark']) :is(\n  ${ISLANDS.join(',\n  ')}\n) {`)
  for (const i of list) {
    L.push(`  --lh-ink-${i.name}: initial;`)
    if (i.placeholder) L.push(`  --lh-hint-${i.name}: initial;`)
  }
  L.push('}')
  L.push('')
  return L.join('\n')
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const css = build()
  fs.writeFileSync(OUT, css)
  console.log(`wrote ${path.relative(webRoot, OUT)} (${inks().length} inks, ${css.length} bytes)`)
}
