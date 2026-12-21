import { describe, expect, test } from 'bun:test'
import fs from 'node:fs'
import path from 'node:path'

/**
 * The editor's accessibility check: what it finds, what it leaves alone, and
 * that each fix settles its issue without touching the rest of the page.
 */

const webRoot = path.resolve(import.meta.dirname, '..')
const read = (p) => fs.readFileSync(path.join(webRoot, p), 'utf8')

const { Schema } = await import('@tiptap/pm/model')
const { EditorState } = await import('@tiptap/pm/state')
const checks = await import('../components/Objects/Editor/Accessibility/a11yChecks.ts')
const { fixIssue, oneClickFix } = await import('../components/Objects/Editor/Accessibility/a11yFixes.ts')
const { NEW_ATTR_DEFAULTS } = await import('../components/Objects/Editor/Blocks/schema/blockAttrs.ts')
const { checkDocument, contrast, countProblems, isUrlText, isVagueText, isWeakAlt, RULES } = checks

const atom = (...attrs) => ({ group: 'block', atom: true, attrs: Object.fromEntries(attrs.map((a) => [a, { default: null }])) })
const schema = new Schema({
  nodes: {
    doc: { content: 'block+' },
    text: { group: 'inline' },
    dynamicVariable: { group: 'inline', inline: true, atom: true },
    paragraph: { group: 'block', content: 'inline*', attrs: { textAlign: { default: null } } },
    heading: { group: 'block', content: 'inline*', attrs: { level: { default: 1 } } },
    callout: { group: 'block', content: 'block+' },
    table: { group: 'block', content: 'tableRow+' },
    tableRow: { content: '(tableCell | tableHeader)*' },
    tableCell: { content: 'block+', attrs: { colspan: { default: 1 } } },
    tableHeader: { content: 'block+', attrs: { colspan: { default: 1 } } },
    button: { group: 'block', content: 'text*', attrs: { link: { default: '' } } },
    blockImage: atom('blockObject', 'unsplash_url', 'alt', 'decorative', 'caption'),
    gallery: atom('images'),
    imageCompare: atom('before', 'after'),
    expHotspot: atom('imageUrl', 'imageObject', 'title'),
    chart: atom('data', 'title'),
    blockEmbed: atom('embedUrl', 'embedSourceUrl', 'embedCode', 'caption', 'a11yChecked'),
    blockH5P: atom('h5pUrl', 'title'),
    blockAudio: atom('blockObject', 'caption', 'transcript'),
    blockVideo: atom('blockObject', 'caption', 'a11yChecked'),
    blockPDF: atom('blockObject', 'caption', 'a11yChecked'),
    youtube: atom('src'),
  },
  marks: {
    bold: {},
    link: { attrs: { href: {} } },
    textColor: { attrs: { color: {} } },
    highlight: { attrs: { color: {}, style: { default: 'fill' } } },
    textEffect: { attrs: { effect: {} } },
  },
})

const text = (value, ...marks) => ({ type: 'text', text: value, marks: marks.map(([type, attrs]) => ({ type, attrs })) })
const p = (...content) => ({ type: 'paragraph', content: content.map((c) => (typeof c === 'string' ? text(c) : c)) })
const h = (level, value) => ({ type: 'heading', attrs: { level }, content: value ? [text(value)] : [] })
const block = (type, attrs) => ({ type, attrs })
const link = (value, href = 'https://example.org') => text(value, ['link', { href }])
const file = (name, id = 'block_1') => ({ block_uuid: id, content: { file_name: name } })

const docOf = (...content) => schema.nodeFromJSON({ type: 'doc', content })
const codes = (...content) => checkDocument(docOf(...content)).map((i) => i.code)

/** Applies a fix and returns the page it leaves. */
function fixed(content, code, input) {
  const state = EditorState.create({ doc: docOf(...content) })
  const issue = checkDocument(state.doc).find((i) => i.code === code)
  expect(issue?.code).toBe(code)
  const tr = fixIssue(state, issue.id, input)
  expect(tr).not.toBeNull()
  tr.doc.check()
  return tr.doc
}

describe('images', () => {
  test('need alt text unless decorative; an empty block is not an image yet', () => {
    expect(codes(block('blockImage', { blockObject: file('a.png') }))).toEqual(['image_no_alt'])
    expect(codes(block('blockImage', { blockObject: file('a.png'), alt: 'A heart' }))).toEqual([])
    expect(codes(block('blockImage', { blockObject: file('a.png'), decorative: true }))).toEqual([])
    expect(codes(block('blockImage', {}))).toEqual([])
  })
  test('a file name or "image" is no description', () => {
    for (const alt of ['IMG_2041.jpg', 'diagram-final.PNG', 'image', 'Screenshot 12', 'DSC_001']) expect(isWeakAlt(alt)).toBe(true)
    for (const alt of ['Image of a heart', 'Photo of the 1969 landing', 'Figure', 'A chart of sales.']) expect(isWeakAlt(alt)).toBe(false)
  })
  test('each gallery and comparison image is its own issue', () => {
    const images = [{ id: '1', url: '/a.png' }, { id: '2', url: '/b.png', alt: 'B' }, { id: '3', url: '/c.png' }]
    const found = checkDocument(docOf(block('gallery', { images }), block('imageCompare', { before: { url: '/a' }, after: { url: '/b' } })))
    expect(found.map((i) => i.code)).toEqual(Array(4).fill('image_no_alt'))
    expect(new Set(found.map((i) => i.id)).size).toBe(4)
  })
  test('answers land on the right image', () => {
    const image = fixed([p('x'), block('blockImage', { blockObject: file('a.png') })], 'image_no_alt', { value: '  A heart ' })
    expect(image.child(1).attrs.alt).toBe('A heart')
    expect(fixed([block('blockImage', { blockObject: file('a.png') })], 'image_no_alt', { decorative: true }).child(0).attrs.decorative).toBe(true)
    const images = [{ id: '1', url: '/a.png', alt: 'A' }, { id: '2', url: '/b.png', caption: 'Keep' }]
    expect(fixed([block('gallery', { images })], 'image_no_alt', { value: 'B' }).child(0).attrs.images).toEqual([images[0], { ...images[1], alt: 'B' }])
    expect(fixed([block('imageCompare', { before: { url: '/a', label: 'L' }, after: { url: '/b', alt: 'x' } })], 'image_no_alt', { value: 'B' }).child(0).attrs.before).toEqual({ url: '/a', label: 'L', alt: 'B' })
  })
  test('an image activity is described by its title', () => {
    expect(codes(block('expHotspot', { imageUrl: 'https://x.org/a.png', title: '' }))).toEqual(['activity_image_no_title'])
    expect(codes(block('expHotspot', { imageUrl: '', title: '' }))).toEqual([])
  })
})

describe('headings', () => {
  const levels = (doc) => {
    const out = []
    doc.descendants((n) => void (n.type.name === 'heading' && out.push(n.attrs.level)))
    return out
  }
  test('start at 2 and go down one at a time', () => {
    expect(codes(h(2, 'A'), h(3, 'B'), h(2, 'C'), h(3, 'D'))).toEqual([])
    expect(codes(h(3, 'A'))).toEqual(['heading_skip'])
    expect(codes(h(2, 'A'), h(4, 'B'))).toEqual(['heading_skip'])
    expect(codes(h(1, 'A'), h(2, 'B'))).toEqual(['heading_h1'])
    expect(codes(h(2, ''))).toEqual(['heading_empty'])
  })
  test('a heading moves with the section under it, and no further', () => {
    expect(levels(fixed([h(1, 'A'), h(2, 'B'), h(3, 'C'), h(1, 'D'), h(2, 'E')], 'heading_h1'))).toEqual([2, 3, 4, 1, 2])
    expect(levels(fixed([h(2, 'A'), h(4, 'B'), h(5, 'C'), h(2, 'D')], 'heading_skip'))).toEqual([2, 3, 4, 2])
  })
  test('an empty heading becomes a paragraph', () => {
    expect(fixed([h(2, ''), p('x')], 'heading_empty').child(0).type.name).toBe('paragraph')
  })
  test('a bold line posing as a heading', () => {
    const bold = (value) => p(text(value, ['bold']))
    expect(codes(bold('The four chambers'), p('The heart has four.'))).toEqual(['fake_heading'])
    expect(codes(bold('Remember this.'), p('x'))).toEqual([])
    expect(codes(bold('Street 1'), bold('City'))).toEqual([])
    expect(codes(bold('Last line'))).toEqual([])
    expect(codes({ type: 'callout', content: [bold('Note'), p('x')] })).toEqual([])
    const doc = fixed([h(2, 'A'), bold('The four chambers'), p('x')], 'fake_heading')
    expect(doc.child(1).toJSON()).toEqual({ type: 'heading', attrs: { level: 3 }, content: [{ type: 'text', text: 'The four chambers' }] })
  })
})

describe('tables', () => {
  const cell = (type, value) => ({ type, content: [p(value)] })
  const table = (...rows) => ({ type: 'table', content: rows.map((cells) => ({ type: 'tableRow', content: cells.map(([t, v]) => cell(t, v)) })) })
  test('need a header row or a header column', () => {
    const c = 'tableCell'
    const th = 'tableHeader'
    expect(codes(table([[c, 'a'], [c, 'b']], [[c, '1'], [c, '2']]))).toEqual(['table_no_header'])
    expect(codes(table([[th, 'a'], [th, 'b']], [[c, '1'], [c, '2']]))).toEqual([])
    expect(codes(table([[th, 'a'], [c, 'b']], [[th, '1'], [c, '2']]))).toEqual([])
    const doc = fixed([p('x'), table([[c, 'a'], [c, 'b']], [[c, '1'], [c, '2']])], 'table_no_header')
    const kinds = []
    doc.child(1).forEach((row) => row.forEach((x) => void kinds.push(x.type.name)))
    expect(kinds).toEqual([th, th, c, c])
  })
})

describe('links and buttons', () => {
  test('text that says nothing on its own, in any language', () => {
    for (const s of ['Click here', 'here!', 'Read more →', 'Cliquez ici', 'اضغط هنا', 'こちら', '点击这里', 'Подробнее…', '→']) expect(isVagueText(s)).toBe(true)
    for (const s of ['Read the syllabus', 'Here is the plan', 'WHO guidelines', '[1]']) expect(isVagueText(s)).toBe(false)
  })
  test('a long address', () => {
    expect(isUrlText('https://example.org/a/very/long/path')).toBe(true)
    expect(isUrlText('example.org')).toBe(false)
  })
  test('a link split by styling is read as one', () => {
    const href = 'https://example.org'
    expect(codes(p(text('Read ', ['link', { href }]), text('the plan', ['bold'], ['link', { href }])))).toEqual([])
    expect(codes(p(text('Click ', ['link', { href }]), text('here', ['bold'], ['link', { href }])))).toEqual(['vague_link'])
    expect(codes(p(link('here'), { type: 'dynamicVariable', marks: [{ type: 'link', attrs: { href } }] }))).toEqual([])
  })
  test('new text keeps the link and the words around it', () => {
    const doc = fixed([p('See ', link('here'), ' now')], 'vague_link', { value: 'the plan' })
    expect(doc.textContent).toBe('See the plan now')
    expect(doc.child(0).child(1).marks[0].attrs.href).toBe('https://example.org')
  })
  test('buttons need text too', () => {
    expect(codes({ type: 'button' })).toEqual(['button_no_text'])
    expect(codes({ type: 'button', content: [text('Click here')] })).toEqual(['vague_link'])
    expect(fixed([p('x'), { type: 'button' }, p('y')], 'button_no_text', { value: 'Start' }).textContent).toBe('xStarty')
    expect(fixed([{ type: 'button', content: [text('here')] }], 'vague_link', { value: 'Start' }).textContent).toBe('Start')
  })
})

describe('contrast', () => {
  const colored = (color, highlight) => p(text('word', ['textColor', { color }], ...(highlight ? [['highlight', highlight]] : [])))
  test('every plain text color passes on white', () => {
    for (const color of Object.keys(checks.TEXT_HEX)) expect({ color, codes: codes(colored(color)) }).toEqual({ color, codes: [] })
  })
  test('a color on a highlight can fail', () => {
    expect(codes(colored('pink', { color: 'pink', style: 'fill' }))).toEqual(['low_contrast'])
    expect(codes(colored('gray', { color: 'gray', style: 'marker' }))).toEqual(['low_contrast'])
    expect(codes(colored('pink', { color: 'pink', style: 'underline' }))).toEqual([])
    const doc = fixed([colored('pink', { color: 'pink', style: 'fill' })], 'low_contrast')
    expect(doc.child(0).child(0).marks.map((m) => m.type.name)).toEqual(['highlight'])
  })
  test('pale gradients fail', () => {
    const fx = (effect) => p(text('word', ['textEffect', { effect }]))
    expect(codes(fx('gradient-sunset'))).toEqual(['low_contrast'])
    expect(codes(fx('gradient-aurora'))).toEqual([])
    expect(codes(fx('wavy'))).toEqual([])
    expect(fixed([fx('gradient-ocean')], 'low_contrast').child(0).child(0).marks).toEqual([])
  })
  test('the ratio is the WCAG one', () => {
    expect(contrast('#000000', '#ffffff')).toBe(21)
    expect(contrast('#777777', '#ffffff')).toBeCloseTo(4.48, 2)
  })
  test('the colors are those of the stylesheet', () => {
    const css = read('components/Objects/Editor/Blocks/blocks.css')
    for (const [c, hex] of Object.entries(checks.TEXT_HEX)) expect(css).toContain(`.lh-text-${c} { color: ${hex};`)
    for (const [c, hex] of Object.entries(checks.FILL_HEX)) expect(css).toContain(`.lh-hl-fill.lh-hl-${c} { background: ${hex};`)
    for (const [c, hex] of Object.entries(checks.MARKER_HEX)) expect(css).toContain(`.lh-hl-${c} { --lh-hl: ${hex};`)
    for (const [fx, stops] of Object.entries(checks.GRADIENT_HEX)) {
      const rule = css.match(new RegExp(`\\.lh-fx-${fx} \\{[^}]*linear-gradient\\(([^;]*)\\);`))[1]
      expect(rule.match(/#[0-9a-f]{6}/g)).toEqual(stops)
    }
  })
})

describe('media', () => {
  test('audio needs a transcript', () => {
    expect(codes(block('blockAudio', { blockObject: file('a.mp3') }))).toEqual(['audio_no_transcript'])
    expect(codes(block('blockAudio', { blockObject: file('a.mp3'), transcript: 'Hello' }))).toEqual([])
  })
  test('frames and charts need a name', () => {
    expect(codes(block('blockEmbed', { embedUrl: 'https://figma.com/x' }))).toEqual(['embed_no_title'])
    expect(codes(block('blockEmbed', {}))).toEqual([])
    expect(fixed([block('blockEmbed', { embedUrl: 'https://figma.com/x' })], 'embed_no_title', { value: 'Mockup' }).child(0).attrs.caption).toBe('Mockup')
    expect(codes(block('blockH5P', { h5pUrl: 'https://h5p.org/x' }))).toEqual(['embed_no_title'])
    expect(codes(block('chart', { data: { series: [{}] } }))).toEqual(['chart_no_title'])
  })
  test('captions and PDFs are questions, settled per file', () => {
    const found = checkDocument(docOf(block('blockVideo', { blockObject: file('a.mp4') }), block('blockPDF', { blockObject: file('a.pdf') }), block('blockEmbed', { embedUrl: 'https://www.youtube.com/embed/x', caption: 'Talk' })))
    expect(found.map((i) => i.code)).toEqual(['video_captions', 'pdf_review', 'video_captions'])
    expect(countProblems(found)).toBe(0)
    const doc = fixed([block('blockVideo', { blockObject: file('a.mp4', 'block_9') })], 'video_captions', { checked: true })
    expect(doc.child(0).attrs.a11yChecked).toBe('block_9')
    expect(checkDocument(doc)).toEqual([])
    expect(codes(block('blockVideo', { blockObject: file('b.mp4', 'block_10'), a11yChecked: 'block_9' }))).toEqual(['video_captions'])
  })
  test('the blocks can store that answer', () => {
    for (const type of ['blockVideo', 'blockPDF', 'blockEmbed']) expect(NEW_ATTR_DEFAULTS[type]).toHaveProperty('a11yChecked', null)
  })
})

describe('fixes', () => {
  test('a stale issue or an empty answer changes nothing', () => {
    const state = EditorState.create({ doc: docOf(block('blockImage', { blockObject: file('a.png') })) })
    const [issue] = checkDocument(state.doc)
    expect(fixIssue(state, 'image_no_alt:99:alt', { value: 'x' })).toBeNull()
    expect(fixIssue(state, issue.id, { value: '  ' })).toBeNull()
    expect(fixIssue(state, issue.id)).toBeNull()
  })
})

describe('strings', () => {
  const locales = fs.readdirSync(path.join(webRoot, 'locales')).filter((f) => f.endsWith('.json'))
  const flat = (o, at = '') => Object.entries(o).flatMap(([k, v]) => (typeof v === 'object' ? flat(v, `${at}${k}.`) : [[`${at}${k}`, v]]))
  const en = JSON.parse(read('locales/en.json')).editor.a11y_check

  test('every rule and fix is explained in English', () => {
    expect(Object.keys(en.rules).sort()).toEqual(Object.keys(RULES).sort())
    const fixes = Object.keys(RULES).map((code) => oneClickFix({ code })).filter(Boolean)
    expect([...new Set([...fixes, oneClickFix({ code: 'low_contrast', mark: 'textEffect' })])].sort()).toEqual(Object.keys(en.fixes).sort())
  })
  test('all 22 locales have every string with its placeholders', () => {
    expect(locales.length).toBe(22)
    const holes = (s) => (s.match(/\{\{\w+\}\}/g) ?? []).sort()
    for (const name of locales) {
      const strings = Object.fromEntries(flat(JSON.parse(read(`locales/${name}`)).editor.a11y_check ?? {}))
      for (const [key, value] of flat(en)) {
        expect({ name, key, ok: !!strings[key]?.trim(), holes: holes(strings[key] ?? '') }).toEqual({ name, key, ok: true, holes: holes(value) })
      }
    }
  })
})
