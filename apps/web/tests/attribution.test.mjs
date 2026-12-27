import { afterEach, describe, expect, test } from 'bun:test'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { Window } from 'happy-dom'
import attribution from '../scripts/attribution.js'
import { COPYRIGHT, softwareNotice } from '../lib/copyright'

const { FILES, MOUNTS, checkAttribution, sourceChecksum, writeGuard, writeReport } = attribution
const webDir = path.join(import.meta.dir, '..')
const guard = fs.readFileSync(path.join(webDir, 'scripts', 'attribution-guard.js'), 'utf8')

const cleanups = []
afterEach(() => {
  while (cleanups.length) cleanups.pop()()
})

// A copy of just the files the check looks at.
function copyOfApp() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lh-attribution-'))
  cleanups.push(() => fs.rmSync(dir, { recursive: true, force: true }))
  for (const file of [...FILES, ...MOUNTS.map((m) => m.file), 'scripts/attribution.lock.json']) {
    fs.mkdirSync(path.dirname(path.join(dir, file)), { recursive: true })
    fs.copyFileSync(path.join(webDir, file), path.join(dir, file))
  }
  return dir
}

describe('the badge checksums', () => {
  test('match the files in the repository', () => {
    expect(checkAttribution()).toEqual([])
  })

  test('report a changed, a missing and an unmounted file', () => {
    const dir = copyOfApp()
    expect(checkAttribution(dir)).toEqual([])
    fs.appendFileSync(path.join(dir, 'components/Objects/Watermark.tsx'), '\n// changed\n')
    fs.rmSync(path.join(dir, 'lib/branding.ts'))
    const layout = path.join(dir, MOUNTS[0].file)
    fs.writeFileSync(layout, fs.readFileSync(layout, 'utf8').replace(MOUNTS[0].contains, 'null'))
    expect(checkAttribution(dir)).toEqual([
      'components/Objects/Watermark.tsx was changed',
      'lib/branding.ts is missing',
      `${MOUNTS[0].file} no longer has ${MOUNTS[0].contains}`,
    ])
  })

  test('ignore Windows line endings', () => {
    const dir = copyOfApp()
    const file = path.join(dir, 'lib/branding.ts')
    fs.writeFileSync(file, fs.readFileSync(file, 'utf8').replace(/\r?\n/g, '\r\n'))
    expect(checkAttribution(dir)).toEqual([])
  })

  test('the report counts the problems and tells one source from another', () => {
    const dir = copyOfApp()
    const shipped = writeReport(dir)
    expect(shipped).toEqual({ changed: 0, source: expect.stringMatching(/^[0-9a-f]{8}$/) })
    expect(JSON.parse(fs.readFileSync(path.join(dir, 'public/attribution.json'), 'utf8'))).toEqual(shipped)
    // Any source file counts, not only the badge's.
    fs.writeFileSync(path.join(dir, 'lib/extra.ts'), 'export const x = 1\n')
    const extra = writeReport(dir)
    expect(extra.changed).toBe(0)
    expect(extra.source).not.toBe(shipped.source)
    // Enterprise code, tests and generated text don't.
    for (const folder of ['ee', 'tests', 'locales/generated']) {
      fs.mkdirSync(path.join(dir, folder), { recursive: true })
      fs.writeFileSync(path.join(dir, folder, 'a.ts'), 'export {}\n')
    }
    expect(sourceChecksum(dir)).toBe(extra.source)
    fs.rmSync(path.join(dir, 'lib/copyright.ts'))
    expect(writeReport(dir).changed).toBe(1)
  })

  test('one file with two problems counts once', () => {
    const dir = copyOfApp()
    fs.writeFileSync(path.join(dir, 'app/layout.tsx'), 'export default null\n')
    expect(checkAttribution(dir)).toHaveLength(2)
    expect(writeReport(dir).changed).toBe(1)
  })

  test('files that are already right are not written again, and a failed write is not fatal', () => {
    const dir = copyOfApp()
    writeGuard(dir)
    writeReport(dir)
    const files = ['attribution.js', 'attribution.json'].map((name) => path.join(dir, 'public', name))
    const long = new Date('2020-01-01')
    files.forEach((file) => fs.utimesSync(file, long, long))
    writeGuard(dir)
    writeReport(dir)
    files.forEach((file) => expect(fs.statSync(file).mtimeMs).toBe(long.getTime()))
    // Nothing can be written over a folder, on any system.
    files.forEach((file) => {
      fs.rmSync(file)
      fs.mkdirSync(file)
    })
    expect(() => [writeGuard(dir), writeReport(dir)]).not.toThrow()
  })

  test('a missing lock file is a problem, not a crash', () => {
    const dir = copyOfApp()
    fs.rmSync(path.join(dir, 'scripts/attribution.lock.json'))
    expect(checkAttribution(dir)).toHaveLength(1)
  })

  test('the served guard is written from its source, over any edit', () => {
    const dir = copyOfApp()
    fs.writeFileSync(path.join(dir, 'public/attribution.js'), '')
    expect(writeGuard(dir)).toBe(true)
    expect(fs.readFileSync(path.join(dir, 'public/attribution.js'), 'utf8')).toBe(guard)
  })
})

// The guard in a small DOM. happy-dom has no layout, so sizes are given.
function page({ path: url = '/courses', mode = 'oss', api = { mode: 'oss' }, badge = true, framed = false } = {}) {
  const window = new Window({ url: `https://school.example${url}`, width: 1200, height: 800 })
  const { document } = window
  if (framed) Object.defineProperty(window, 'top', { value: {} })
  if (mode) document.documentElement.setAttribute('data-lh-mode', mode)
  window.HTMLElement.prototype.getBoundingClientRect = function () {
    const shown = this.isConnected && window.getComputedStyle(this).display !== 'none'
    const [width, height] = shown ? [160, 36] : [0, 0]
    const left = parseFloat(this.style.left) || 1000
    return { width, height, left, top: 700, right: left + width, bottom: 700 + height }
  }
  const original = document.createElement('a')
  original.setAttribute('data-lh-badge', '')
  original.setAttribute('href', 'https://www.learnhouse.app/?source=in-app')
  original.innerHTML = '<p>Made with</p><img alt="LearnHouse">'
  if (badge) document.body.appendChild(original)

  let tick = null
  const requests = []
  const fetch = async (address) => {
    requests.push(address)
    if (!api) throw new Error('offline')
    return { ok: true, json: async () => api }
  }
  new Function('window', 'document', 'location', 'getComputedStyle', 'fetch', 'setTimeout', 'setInterval', guard)(
    window, document, window.location, window.getComputedStyle.bind(window), fetch,
    (fn) => fn(), (fn) => { tick = fn },
  )
  if (!tick) window.dispatchEvent(new window.Event('load'))
  cleanups.push(() => window.close())

  const copies = () => [...document.body.children].filter((el) => el.style.position === 'fixed' && el !== original)
  const wait = async (checks = 4) => {
    for (let i = 0; i < checks; i++) {
      tick?.()
      await new Promise((resolve) => setImmediate(resolve))
    }
  }
  return { window, document, original, copies, wait, requests }
}

describe('the badge guard', () => {
  test('does nothing while the badge is there', async () => {
    const p = page()
    await p.wait()
    expect(p.copies()).toHaveLength(0)
    expect(p.requests).toHaveLength(0)
  })

  test('puts a copy on a page without the badge, and only one', async () => {
    const p = page({ badge: false })
    await p.wait(8)
    expect(p.copies()).toHaveLength(1)
    expect(p.requests).toEqual(['/api/v1/instance/info'])
  })

  test.each([
    ['display: none', (el) => { el.style.display = 'none' }],
    ['visibility: hidden', (el) => { el.style.visibility = 'hidden' }],
    ['opacity: 0', (el) => { el.style.opacity = '0' }],
    ['moved off the screen', (el) => { el.style.left = '-9999px' }],
    ['emptied', (el) => { el.innerHTML = '' }],
    ['link changed', (el) => { el.setAttribute('href', 'https://example.com') }],
  ])('covers a badge hidden with %s', async (_name, hide) => {
    const p = page()
    hide(p.original)
    await p.wait()
    expect(p.copies()).toHaveLength(1)
  })

  test('comes back when the copy is removed or hidden', async () => {
    const p = page({ badge: false })
    await p.wait()
    p.copies()[0].remove()
    await p.wait(1)
    expect(p.copies()).toHaveLength(1)
    p.copies()[0].style.setProperty('display', 'none', 'important')
    await p.wait(1)
    expect(p.copies()[0].style.display).toBe('block')
  })

  test('the copy leaves the chat corner free, like the badge does', async () => {
    const p = page({ badge: false })
    await p.wait()
    expect(p.copies()[0].style.cssText).toContain('inset-inline-end: 32px')
    const dock = p.document.createElement('div')
    dock.setAttribute('data-chat-dock', '')
    dock.getClientRects = () => [{}]
    p.document.body.appendChild(dock)
    await p.wait(1)
    expect(p.copies()[0].style.cssText).toContain('inset-inline-start: 32px')
    // Closed on phones: no box, so the corner is free again.
    dock.getClientRects = () => []
    await p.wait(1)
    expect(p.copies()[0].style.cssText).toContain('inset-inline-end: 32px')
  })

  test('steps aside once the original is back', async () => {
    const p = page({ badge: false })
    await p.wait()
    p.document.body.appendChild(p.original)
    await p.wait(1)
    expect(p.copies()).toHaveLength(0)
  })

  test.each(['saas', 'ee'])('leaves %s sites alone', async (mode) => {
    const p = page({ badge: false, mode })
    await p.wait()
    expect(p.copies()).toHaveLength(0)
    expect(p.requests).toHaveLength(0)
  })

  test('believes the API over a page that fell back to the community edition', async () => {
    const p = page({ badge: false, api: { mode: 'ee' } })
    await p.wait()
    expect(p.copies()).toHaveLength(0)
  })

  test('shows nothing when the edition is unknown, and stops asking', async () => {
    const p = page({ badge: false, api: null })
    await p.wait(12)
    expect(p.copies()).toHaveLength(0)
    expect(p.requests).toHaveLength(5)
  })

  test.each(['/dash/courses', '/login', '/editor/course/x', '/board/x', '/embed/a/course/b', '/course/a/activity/b/edit'])(
    'leaves %s alone',
    async (url) => {
      const p = page({ badge: false, path: url })
      await p.wait()
      expect(p.copies()).toHaveLength(0)
    },
  )

  test('in a frame, watches the pages made to be framed', async () => {
    const embedded = page({ badge: false, framed: true, path: '/course/a?x=1&chrome=none' })
    await embedded.wait()
    expect(embedded.copies()).toHaveLength(1)
    const other = page({ badge: false, framed: true, path: '/course/a' })
    await other.wait()
    expect(other.copies()).toHaveLength(0)
  })

  test.each(['/', '/boards', '/course/a/activity/b', '/newsletter', '/courses?chrome=none'])('watches %s', async (url) => {
    const p = page({ badge: false, path: url })
    await p.wait()
    expect(p.copies()).toHaveLength(1)
  })
})

describe('the copyright notice', () => {
  test('covers the software, not what an organization publishes', () => {
    for (const mode of ['oss', 'saas', 'ee', undefined]) {
      expect(softwareNotice(mode)).toContain(`LearnHouse software ${COPYRIGHT} `)
      expect(softwareNotice(mode)).toContain('Page content belongs to its owner.')
    }
  })

  test('names AGPL-3.0 everywhere but in Enterprise builds', () => {
    expect(softwareNotice('oss')).toContain('AGPL-3.0')
    expect(softwareNotice('saas')).toContain('AGPL-3.0')
    expect(softwareNotice('ee')).not.toContain('AGPL')
  })
})
