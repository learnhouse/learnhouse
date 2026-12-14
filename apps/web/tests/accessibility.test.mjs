import { afterEach, beforeEach, describe, expect, test } from 'bun:test'
import fs from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import { Window } from 'happy-dom'

/**
 * Accessible mode (lib/a11y/preferences.ts): the pre-paint script must agree
 * with the library, the stylesheet must stay scoped to the reader's own
 * attributes, the generated text-size rules must cover every px size the app
 * uses, every string must exist in all 22 locales, each page has one <main>
 * after its navigation, and "single-key shortcuts off" really stops them.
 */

const webRoot = path.resolve(import.meta.dirname, '..')
const read = (p) => fs.readFileSync(path.join(webRoot, p), 'utf8')

function walk(dir, exts, out = []) {
  const abs = path.join(webRoot, dir)
  if (!fs.existsSync(abs)) return out
  for (const entry of fs.readdirSync(abs, { withFileTypes: true })) {
    if (entry.name === 'node_modules' || entry.name.startsWith('.')) continue
    const rel = path.join(dir, entry.name)
    if (entry.isDirectory()) walk(rel, exts, out)
    else if (exts.some((e) => entry.name.endsWith(e))) out.push(rel)
  }
  return out
}

// A DOM for the library and the shortcuts provider.
const domWindow = new Window({ url: 'http://localhost/dash' })
for (const key of ['document', 'navigator', 'HTMLElement', 'Element', 'Node', 'CustomEvent', 'Event', 'KeyboardEvent', 'localStorage', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame']) {
  if (domWindow[key] !== undefined && globalThis[key] === undefined) globalThis[key] = domWindow[key]
}
globalThis.window ??= domWindow
// Bun has its own Event classes; happy-dom only dispatches its own.
for (const key of ['Event', 'CustomEvent', 'KeyboardEvent']) globalThis[key] = domWindow[key]
globalThis.IS_REACT_ACT_ENVIRONMENT = true

const lib = await import('../lib/a11y/preferences.ts')
const {
  A11Y_STORAGE_KEY,
  DEFAULT_A11Y_PREFS,
  RECOMMENDED_A11Y_PREFS,
  TEXT_SCALES,
  a11yAttributes,
  applyA11yPrefs,
  effectiveA11yPrefs,
  hasAdjustments,
  isDefaultA11yPrefs,
  parseA11yPrefs,
  readStoredA11yPrefs,
  storeA11yPrefs,
  withEnabled,
} = lib

/** Runs a11y-init.js against a fake document; returns the attributes it set. */
function runInit({ stored, pathname = '/dash', throws = false }) {
  const attrs = {}
  const ctx = {
    location: { pathname },
    localStorage: {
      getItem: (k) => {
        if (throws) throw new Error('blocked')
        return k === 'lh:a11y' ? (stored ?? null) : null
      },
    },
    document: { documentElement: { setAttribute: (k, v) => (attrs[k] = v) } },
    JSON,
    String,
  }
  vm.runInNewContext(read('public/a11y-init.js'), ctx)
  return attrs
}

/** What the library would paint, without the absent (null) attributes. */
const libAttrs = (prefs) => Object.fromEntries(Object.entries(a11yAttributes(prefs)).filter(([, v]) => v !== null))

describe('preferences model', () => {
  test('parse keeps valid fields and drops everything else', () => {
    expect(parseA11yPrefs(null)).toEqual(DEFAULT_A11Y_PREFS)
    expect(parseA11yPrefs('on')).toEqual(DEFAULT_A11Y_PREFS)
    expect(parseA11yPrefs([true])).toEqual(DEFAULT_A11Y_PREFS)
    const p = parseA11yPrefs({ enabled: true, textScale: 125, font: 'reading', highContrast: 'yes', textSpacing: true, extra: 1 })
    expect(p.enabled).toBe(true)
    expect(p.textScale).toBe(125)
    expect(p.font).toBe('reading')
    expect(p.highContrast).toBe(false)
    expect(p.textSpacing).toBe(true)
    expect('extra' in p).toBe(false)
    expect(parseA11yPrefs({ textScale: 175, font: 'comic' })).toEqual(DEFAULT_A11Y_PREFS)
  })

  test('the first switch-on brings the recommended set, later ones the reader setup', () => {
    expect(withEnabled(DEFAULT_A11Y_PREFS, true)).toEqual(RECOMMENDED_A11Y_PREFS)
    const own = { ...DEFAULT_A11Y_PREFS, enabled: true, captions: true }
    const off = withEnabled(own, false)
    expect(off).toEqual({ ...own, enabled: false })
    expect(withEnabled(off, true)).toEqual(own)
  })

  test('nothing applies while the mode is off', () => {
    const kept = { ...RECOMMENDED_A11Y_PREFS, enabled: false }
    expect(effectiveA11yPrefs(kept)).toEqual(DEFAULT_A11Y_PREFS)
    expect(libAttrs(kept)).toEqual({})
    expect(hasAdjustments(kept)).toBe(true)
    expect(isDefaultA11yPrefs(kept)).toBe(false)
    expect(isDefaultA11yPrefs({ ...DEFAULT_A11Y_PREFS })).toBe(true)
  })

  test('recommended set keeps single-key shortcuts and adds no layout-heavy extras', () => {
    expect(RECOMMENDED_A11Y_PREFS.disableSingleKeyShortcuts).toBe(false)
    expect(RECOMMENDED_A11Y_PREFS.textSpacing).toBe(false)
    expect(RECOMMENDED_A11Y_PREFS.readingGuide).toBe(false)
    expect(TEXT_SCALES).toContain(RECOMMENDED_A11Y_PREFS.textScale)
  })

  test('store, read back and paint', () => {
    window.localStorage.clear()
    const p = { ...RECOMMENDED_A11Y_PREFS, font: 'legible' }
    storeA11yPrefs(p)
    expect(readStoredA11yPrefs()).toEqual(p)
    applyA11yPrefs(p)
    const root = document.documentElement
    expect(root.getAttribute('data-a11y')).toBe('')
    expect(root.getAttribute('data-a11y-text')).toBe('112')
    expect(root.getAttribute('data-a11y-font')).toBe('legible')
    expect(root.getAttribute('data-a11y-contrast')).toBe('high')
    applyA11yPrefs({ ...p, enabled: false })
    expect(root.hasAttribute('data-a11y')).toBe(false)
    expect(root.hasAttribute('data-a11y-contrast')).toBe(false)
    // The standard look is not stored at all.
    storeA11yPrefs({ ...DEFAULT_A11Y_PREFS })
    expect(window.localStorage.getItem(A11Y_STORAGE_KEY)).toBe(null)
    window.localStorage.setItem(A11Y_STORAGE_KEY, '{not json')
    expect(readStoredA11yPrefs()).toEqual(DEFAULT_A11Y_PREFS)
  })
})

describe('a11y-init.js', () => {
  test('paints exactly what the library paints, for every setting', () => {
    const samples = [
      RECOMMENDED_A11Y_PREFS,
      { ...DEFAULT_A11Y_PREFS, enabled: true },
      { ...DEFAULT_A11Y_PREFS, enabled: true, textScale: 150, font: 'reading', textSpacing: true, largeCursor: true },
      { ...RECOMMENDED_A11Y_PREFS, enabled: false },
      ...TEXT_SCALES.map((textScale) => ({ ...DEFAULT_A11Y_PREFS, enabled: true, textScale })),
      ...['default', 'legible', 'reading'].map((font) => ({ ...DEFAULT_A11Y_PREFS, enabled: true, font })),
      ...Object.keys(DEFAULT_A11Y_PREFS)
        .filter((k) => typeof DEFAULT_A11Y_PREFS[k] === 'boolean' && k !== 'enabled')
        .map((k) => ({ ...DEFAULT_A11Y_PREFS, enabled: true, [k]: true })),
    ]
    for (const prefs of samples) {
      expect({ prefs, attrs: runInit({ stored: JSON.stringify(prefs) }) }).toEqual({ prefs, attrs: libAttrs(prefs) })
    }
  })

  test('nothing for no choice, bad JSON, blocked storage or embeds', () => {
    expect(runInit({ stored: null })).toEqual({})
    expect(runInit({ stored: '{oops' })).toEqual({})
    expect(runInit({ stored: JSON.stringify(RECOMMENDED_A11Y_PREFS), throws: true })).toEqual({})
    expect(runInit({ stored: JSON.stringify(RECOMMENDED_A11Y_PREFS), pathname: '/embed/acme/course/1' })).toEqual({})
    expect(runInit({ stored: JSON.stringify({ enabled: true, textScale: 999, font: 'x' }) })).toEqual({ 'data-a11y': '' })
  })

  test('agrees with the library and is inlined before hydration', () => {
    const src = read('lib/a11y/preferences.ts')
    const key = src.match(/A11Y_STORAGE_KEY = '([^']+)'/)[1]
    expect(read('public/a11y-init.js')).toContain(`'${key}'`)
    expect(src).toContain('/^\\/embed\\//')
    expect(read('public/a11y-init.js')).toContain('/^\\/embed\\//')
    for (const name of Object.keys(a11yAttributes(DEFAULT_A11Y_PREFS))) {
      expect({ name, inInit: read('public/a11y-init.js').includes(`'${name}'`) }).toEqual({ name, inInit: true })
    }
    expect(read('app/layout.tsx')).toContain('file="/a11y-init.js"')
    expect(read('lib/headScripts.ts')).toContain("read('a11y-init.js')")
  })
})

/** Top-level rules of a stylesheet as { media, selectors }, comments stripped. */
function cssRules(css) {
  css = css.replace(/\/\*[\s\S]*?\*\//g, '')
  const out = []
  const walkBlock = (text, media) => {
    let i = 0
    while (i < text.length) {
      const open = text.indexOf('{', i)
      if (open < 0) break
      const head = text.slice(i, open).trim()
      let depth = 1
      let j = open + 1
      while (j < text.length && depth > 0) {
        if (text[j] === '{') depth++
        else if (text[j] === '}') depth--
        j++
      }
      const body = text.slice(open + 1, j - 1)
      if (head.startsWith('@media')) walkBlock(body, head)
      else if (head) out.push({ media, selectors: splitSelectors(head) })
      i = j
    }
  }
  walkBlock(css, null)
  return out
}

function splitSelectors(list) {
  const parts = []
  let depth = 0
  let cur = ''
  for (const ch of list) {
    if (ch === '(') depth++
    if (ch === ')') depth--
    if (ch === ',' && depth === 0) {
      parts.push(cur.trim())
      cur = ''
    } else cur += ch
  }
  if (cur.trim()) parts.push(cur.trim())
  return parts
}

describe('styles/accessibility.css', () => {
  test('every rule is the reader’s choice, the skip links, the reading guide or an OS request', () => {
    const rules = cssRules(read('styles/accessibility.css'))
    expect(rules.length).toBeGreaterThan(20)
    for (const { media, selectors } of rules) {
      const osRequest = media === '@media (prefers-reduced-motion: reduce)' || media === '@media (forced-colors: active)'
      for (const sel of selectors) {
        const scoped = /^html\[data-a11y(-[a-z]+)?(=['"][a-z0-9]+['"])?\]/.test(sel) || /^\.lh-(skip-link|reading-guide)/.test(sel)
        expect({ media, sel, ok: scoped || osRequest }).toEqual({ media, sel, ok: true })
      }
    }
  })

  test('is loaded after dark mode, with the generated text sizes', () => {
    const globals = read('styles/globals.css')
    expect(globals.indexOf('@import "./accessibility.css"')).toBeGreaterThan(globals.indexOf('@import "./dark.css"'))
    expect(globals).toContain('@import "./a11y-text.css"')
  })

  test('never follows the OS color scheme', () => {
    expect(read('styles/accessibility.css')).not.toMatch(/prefers-color-scheme/)
  })
})

const gen = await import('../scripts/a11y-text-scale.mjs')
const React = (await import('react')).default
const { act } = await import('react')
const { createRoot } = await import('react-dom/client')
const { ShortcutsProvider, useShortcut } = await import('../lib/shortcuts/ShortcutsContext.tsx')

describe('styles/a11y-text.css (generated)', () => {

  test('is up to date with scripts/a11y-text-scale.mjs', () => {
    expect(read('styles/a11y-text.css')).toBe(gen.build())
  })

  test('covers every px text size and responsive variant the app uses', () => {
    const sizes = new Set(gen.pxSizes())
    const variants = new Set(gen.VARIANTS.map(([v]) => v))
    const missing = []
    for (const file of [...walk('app', ['.tsx', '.ts']), ...walk('components', ['.tsx', '.ts']), ...walk('design', ['.tsx', '.ts'])]) {
      for (const m of read(file).matchAll(/(?:^|[\s"'`])((?:[a-z0-9-]+:)*)text-\[([0-9.]+)px\]/g)) {
        const px = Number(m[2])
        const responsive = m[1].split(':').filter(Boolean).filter((v) => /^(max-)?(sm|md|lg|xl|2xl)$/.test(v))
        if (px <= gen.MAX_PX && !sizes.has(px)) missing.push(`${file}: ${px}px`)
        for (const v of responsive) if (!variants.has(v)) missing.push(`${file}: ${v}:`)
      }
    }
    expect(missing).toEqual([])
  })

  test('scales every px design token', () => {
    const css = read('styles/a11y-text.css')
    for (const [name] of gen.pxTokens()) expect(css).toContain(`.text-lh-${name} {`)
  })
})

const contrastGen = await import('../scripts/a11y-contrast.mjs')

describe('styles/a11y-contrast.css (generated)', () => {
  const pal = contrastGen.readPalette()
  const parse = (s) => {
    const m = s.match(/oklch\(([\d.]+)% ([\d.]+) ([\d.]+|none)\)/)
    return [Number(m[1]) / 100, Number(m[2]), m[3] === 'none' ? 0 : Number(m[3])]
  }
  const WHITE = [1, 0, 0]

  test('is up to date with scripts/a11y-contrast.mjs and loaded for everyone', () => {
    expect(read('styles/a11y-contrast.css')).toBe(contrastGen.build())
    const globals = read('styles/globals.css')
    expect(globals.indexOf('@import "./a11y-contrast.css"')).toBeGreaterThan(globals.indexOf('@import "./dark.css"'))
  })

  test('every text ink reaches AA on white, its own tints and the grey panels', () => {
    const low = []
    for (const i of contrastGen.inks(pal)) {
      const fam = i.name.split('-')[0]
      const surfaces = [WHITE, pal[fam]['50'], pal[fam]['100'], pal.neutral['50'], pal.neutral['100'], contrastGen.TRACK]
      const worst = Math.min(...surfaces.map((s) => contrastGen.contrast(parse(i.ink), s)))
      if (worst < 4.5) low.push(`${i.name}: ${worst.toFixed(2)}`)
      if (i.placeholder && contrastGen.contrast(parse(i.placeholder), WHITE) < 4.5) low.push(`${i.name} placeholder`)
    }
    expect(low).toEqual([])
  })

  test('faint alpha ink is floored at a readable strength', () => {
    // black over white, white over neutral-800 (the lightest dark surface we put white ink on)
    const grey = (v) => { const c = v / 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4 }
    const ratio = (a, b) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)
    const { black, white } = contrastGen.ALPHA_FLOORS
    expect(ratio(grey(255 * (1 - black.floor / 100)), 1)).toBeGreaterThanOrEqual(4.5)
    const bg = 38
    expect(ratio(grey(255 * (white.floor / 100) + bg * (1 - white.floor / 100)), grey(bg))).toBeGreaterThanOrEqual(4.5)
    const css = read('styles/a11y-contrast.css')
    for (const a of black.alphas) expect(css).toContain(`.text-black\\/${a}`)
  })

  test('every faint focus ring the app draws is strengthened to 3:1', () => {
    const listed = new Set(contrastGen.FOCUS_RINGS)
    const missing = new Set()
    for (const file of [...walk('app', ['.tsx', '.ts']), ...walk('components', ['.tsx', '.ts']), ...walk('design', ['.tsx', '.ts']), ...walk('lib', ['.tsx', '.ts']), ...walk('ee', ['.tsx', '.ts'])]) {
      for (const m of read(file).matchAll(/(?:^|[\s"'`])((?:group-)?focus(?:-visible|-within)?:ring-(?:white|black|current|[a-z]+-\d+)\/(\d+))/g)) {
        if (Number(m[2]) < 60 && !listed.has(m[1])) missing.add(m[1])
      }
    }
    expect([...missing]).toEqual([])
    const css = read('styles/a11y-contrast.css')
    for (const cls of contrastGen.FOCUS_RINGS) {
      const ring = contrastGen.strongRing(cls, pal)
      expect(css).toContain(ring.selector)
      const shade = ring.value.match(/var\(--color-([a-z]+)-(\d+)\)/)
      if (shade) expect(contrastGen.contrast(pal[shade[1]][shade[2]], WHITE)).toBeGreaterThanOrEqual(3)
    }
  })

  test('no text shade that fails on white is left without an ink', () => {
    const inked = new Set(contrastGen.inks(pal).map((i) => i.name))
    const missing = []
    for (const fam of [...contrastGen.GREYS, ...contrastGen.HUES]) {
      const shades = contrastGen.GREYS.includes(fam) ? contrastGen.SHADES.grey : contrastGen.SHADES.hue
      for (const s of shades) {
        if (contrastGen.contrast(pal[fam][s], WHITE) < 4.5 && !inked.has(`${fam}-${s}`)) missing.push(`${fam}-${s}`)
      }
    }
    expect(missing).toEqual([])
  })

  test('dark surfaces in the light theme keep the original shades, like high contrast does', () => {
    const hc = read('styles/accessibility.css')
    const block = hc.slice(hc.indexOf('/* Islands:'), hc.indexOf('/* Dark: brighter'))
    const islands = block.slice(block.indexOf(':is(') + 4, block.indexOf(') {')).split(',').map((s) => s.trim()).filter(Boolean)
    for (const sel of islands) expect(contrastGen.ISLANDS).toContain(sel)
  })
})

describe('icons', () => {
  test('Phosphor icons are decorative by default, from the root providers', () => {
    expect(read('lib/a11y/icons.ts')).toContain("'aria-hidden': true")
    expect(read('components/Providers.tsx')).toContain('<IconContext.Provider value={ICON_DEFAULTS}>')
    // A nested provider replaces the value: it must keep the default.
    for (const file of [...walk('app', ['.tsx']), ...walk('components', ['.tsx'])]) {
      const src = read(file)
      if (!src.includes('IconContext.Provider') || file.endsWith('Providers.tsx')) continue
      expect(`${file}: ${/\.\.\.ICON_DEFAULTS/.test(src)}`).toBe(`${file}: true`)
    }
  })

  test('an icon that carries its own label opts back in (aria-hidden={false})', () => {
    const missing = []
    for (const file of [...walk('app', ['.tsx']), ...walk('components', ['.tsx']), ...walk('design', ['.tsx'])]) {
      const src = read(file)
      const names = new Set()
      for (const m of src.matchAll(/import\s*\{([^}]*)\}\s*from\s*['"]@phosphor-icons\/react['"]/g)) {
        for (const part of m[1].split(',')) {
          const alias = part.trim().split(' as ').pop().trim()
          if (/^[A-Z]/.test(alias)) names.add(alias)
        }
      }
      if (!names.size) continue
      for (const m of src.matchAll(/<([A-Z][A-Za-z0-9]*)(\s[^<>]*?)(?=\/?>)/gs)) {
        if (!names.has(m[1])) continue
        if (/\baria-label(ledby)?=|\balt=|role=["']img/.test(m[2]) && !/aria-hidden/.test(m[2])) missing.push(`${file}: <${m[1]}>`)
      }
    }
    expect(missing).toEqual([])
  })
})

describe('strings', () => {
  const locales = fs.readdirSync(path.join(webRoot, 'locales')).filter((f) => f.endsWith('.json'))
  const en = JSON.parse(read('locales/en.json')).accessibility

  test('every accessibility key the code uses exists in English', () => {
    const used = new Set()
    for (const file of [...walk('app', ['.tsx', '.ts']), ...walk('components', ['.tsx', '.ts'])]) {
      for (const m of read(file).matchAll(/t\(\s*['"`]accessibility\.([a-z_]+)['"`]/g)) used.add(m[1])
    }
    expect(used.size).toBeGreaterThan(40)
    expect([...used].filter((k) => !(k in en))).toEqual([])
  })

  test('all 22 locales carry every key, translated and non-empty', () => {
    expect(locales.length).toBe(22)
    for (const file of locales) {
      const strings = JSON.parse(read(`locales/${file}`)).accessibility ?? {}
      expect({ file, keys: Object.keys(strings).sort() }).toEqual({ file, keys: Object.keys(en).sort() })
      for (const [k, v] of Object.entries(strings)) expect({ file, k, ok: typeof v === 'string' && v.trim().length > 0 }).toEqual({ file, k, ok: true })
    }
  })
})

describe('landmarks', () => {
  test('the root layout has no <main>; skip links come first', () => {
    const layout = read('app/layout.tsx')
    expect(layout).not.toMatch(/<main[\s>]/)
    expect(layout.indexOf('<SkipLinks />')).toBeGreaterThan(-1)
    expect(layout.indexOf('<SkipLinks />')).toBeLessThan(layout.indexOf('{children}'))
  })

  test('each shell renders its content in MainContent', () => {
    for (const file of [
      'app/orgs/[orgslug]/(withmenu)/layout.tsx',
      'app/orgs/[orgslug]/dash/ClientAdminLayout.tsx',
      'app/editor/layout.tsx',
      'app/(hub)/layout.tsx',
      'app/embed/[orgslug]/layout.tsx',
      'app/orgs/[orgslug]/lti/layout.tsx',
      'app/backoffice/(dashboard)/layout.tsx',
      'app/home/layout.tsx',
      'app/oauth/layout.tsx',
      'app/board/layout.tsx',
      'app/payments/layout.tsx',
    ]) {
      expect({ file, ok: read(file).includes('<MainContent') }).toEqual({ file, ok: true })
    }
  })

  test('<main> appears only in shells that never sit inside another one', () => {
    const allowed = new Set([
      'components/Objects/Accessibility/MainContent.tsx',
      'components/Auth/AuthLayout.tsx',
      'components/Auth/AuthUI.tsx',
      'components/License/LicenseLockedScreen.tsx',
      'app/not-found.tsx',
    ])
    const hits = [...walk('app', ['.tsx']), ...walk('components', ['.tsx'])].filter((f) => /<main[\s>]/.test(read(f)))
    expect(hits.filter((f) => !allowed.has(f))).toEqual([])
  })
})

describe('single-key shortcuts off', () => {
  let root
  let host
  const runs = []
  function Probe() {
    useShortcut({ id: 'next', keys: 'j', label: 'Next', group: 'page', run: () => runs.push('j') })
    useShortcut({ id: 'chord', keys: 'g c', label: 'Courses', group: 'navigation', run: () => runs.push('g c') })
    useShortcut({ id: 'down', keys: 'arrowdown', label: 'Down', group: 'page', run: () => runs.push('down') })
    return null
  }
  const press = (key) => act(async () => window.dispatchEvent(new window.KeyboardEvent('keydown', { key, bubbles: true })))

  beforeEach(async () => {
    runs.length = 0
    window.localStorage.clear()
    applyA11yPrefs({ ...DEFAULT_A11Y_PREFS })
    host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => root.render(React.createElement(ShortcutsProvider, null, React.createElement(Probe))))
  })
  afterEach(async () => {
    await act(async () => root.unmount())
    host.remove()
    applyA11yPrefs({ ...DEFAULT_A11Y_PREFS })
  })

  test('fire normally', async () => {
    await press('j')
    await press('g')
    await press('c')
    await press('ArrowDown')
    expect(runs).toEqual(['j', 'g c', 'down'])
  })

  test('stop when accessible mode turns them off; named keys keep working', async () => {
    applyA11yPrefs({ ...DEFAULT_A11Y_PREFS, enabled: true, disableSingleKeyShortcuts: true })
    await press('j')
    await press('g')
    await press('c')
    await press('ArrowDown')
    expect(runs).toEqual(['down'])
  })

  test('come back when the mode is off again', async () => {
    applyA11yPrefs({ ...DEFAULT_A11Y_PREFS, enabled: false, disableSingleKeyShortcuts: true })
    await press('j')
    expect(runs).toEqual(['j'])
  })

  test('every other single-key listener checks the setting', () => {
    for (const file of [
      'components/Dashboard/Shared/DashKit/DashKit.tsx',
      'components/Dashboard/Pages/Users/UserPanel/UserPanel.tsx',
      'components/Messaging/Sidebar/ConversationSidebar.tsx',
    ]) {
      expect({ file, ok: read(file).includes("a11yActive('disableSingleKeyShortcuts')") }).toEqual({ file, ok: true })
    }
  })
})
