import { describe, expect, test } from 'bun:test'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'

// Every side panel can be made wider or narrower from its inner edge
// (Dashboard/Shared/PanelResizeHandle.tsx), so none is left at a fixed size.
const root = join(import.meta.dir, '..')
const walk = (d) =>
  readdirSync(d).flatMap((f) => {
    const p = join(d, f)
    return statSync(p).isDirectory() ? (f === 'node_modules' ? [] : walk(p)) : p.endsWith('.tsx') ? [p] : []
  })

describe('side panels', () => {
  test('each one has a handle', () => {
    const panels = ['app', 'components'].flatMap((d) => walk(join(root, d))).filter((f) => readFileSync(f, 'utf8').includes('lh-side-sheet'))
    expect(panels.length).toBeGreaterThan(2)
    const fixed = panels.filter((f) => !/<PanelResizeHandle|usePanelWidth\(/.test(readFileSync(f, 'utf8')))
    expect(fixed).toEqual([])
  })

  test('the page makes room for exactly the width of the panel beside it', () => {
    const panel = readFileSync(join(root, 'components/Objects/Activities/ActivityPreview/ActivitySidePanel.tsx'), 'utf8')
    expect(panel).toContain("'calc(var(--lh-aside) + var(--lh-page-gap))'")
    expect(panel).toContain('md:w-(--lh-aside)')
  })
})
