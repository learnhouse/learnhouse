import { afterEach, beforeAll, describe, expect, mock, test } from 'bun:test'
import fs from 'node:fs'
import path from 'node:path'
import { Window } from 'happy-dom'

/**
 * Everything that can be dragged can also be moved with single clicks or the
 * keyboard (WCAG 2.5.7 and 2.1.1), framed content has a name, and an image
 * without alt text is either flagged or marked decorative.
 */

const webRoot = path.resolve(import.meta.dirname, '..')
const read = (p) => fs.readFileSync(path.join(webRoot, p), 'utf8')

const win = new Window({ url: 'http://localhost/dash' })
for (const key of ['document', 'navigator', 'HTMLElement', 'Element', 'Node', 'Text', 'DocumentFragment', 'MutationObserver', 'getComputedStyle', 'MouseEvent', 'Event']) {
  globalThis[key] = win[key]
}
globalThis.window = win
globalThis.IS_REACT_ACT_ENVIRONMENT = true

mock.module('react-i18next', () => ({
  useTranslation: () => ({ t: (k, o) => `${k}|${o?.name ?? ''}${o?.position ? `|${o.position}/${o.total}` : ''}` }),
}))

const React = await import('react')
const { act } = React
const { createRoot } = await import('react-dom/client')
const { Schema } = await import('@tiptap/pm/model')
const { EditorState, NodeSelection, TextSelection } = await import('@tiptap/pm/state')
const { moveInList } = await import('../lib/a11y/reorder.ts')
const { moveBlock } = await import('../components/Objects/Editor/Extensions/DragHandle/moveBlock.ts')
const { IMAGE_EXTRA_ATTRS, imageNeedsAlt, resolveImageView } = await import('../components/Objects/Editor/Blocks/schema/blockAttrs.ts')
const { default: MoveButtons } = await import('../components/Objects/Accessibility/MoveButtons.tsx')

describe('moveInList', () => {
  test('moves one item and leaves the input alone', () => {
    const list = ['a', 'b', 'c']
    expect(moveInList(list, 0, 2)).toEqual(['b', 'c', 'a'])
    expect(moveInList(list, 2, 0)).toEqual(['c', 'a', 'b'])
    expect(list).toEqual(['a', 'b', 'c'])
  })
  test('ignores places outside the list', () => {
    expect(moveInList(['a', 'b'], 0, -1)).toEqual(['a', 'b'])
    expect(moveInList(['a', 'b'], 1, 2)).toEqual(['a', 'b'])
    expect(moveInList(['a', 'b'], 5, 0)).toEqual(['a', 'b'])
  })
})

describe('MoveButtons', () => {
  let root
  afterEach(() => {
    act(() => root?.unmount())
    document.body.innerHTML = ''
  })

  function List({ byIndex, disabled }) {
    const [items, setItems] = React.useState(['One', 'Two', 'Three'])
    return React.createElement(
      'ul',
      null,
      items.map((name, index) =>
        React.createElement(
          'li',
          { key: byIndex ? index : name },
          React.createElement(MoveButtons, { list: 'l', name, index, total: items.length, disabled, onMove: (to) => setItems(moveInList(items, index, to)) })
        )
      )
    )
  }
  const render = (props) => {
    const host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    act(() => root.render(React.createElement(List, props)))
  }
  const order = () => [...document.querySelectorAll('li')].map((li) => li.querySelector('button').getAttribute('aria-label').split('|')[1])
  const button = (label) => document.querySelector(`button[aria-label="${label}"]`)

  // Some lists key their rows by place, so the row is a new element after a move.
  for (const byIndex of [false, true]) {
    test(`a click moves one step and the focus follows the item (keys by ${byIndex ? 'index' : 'id'})`, () => {
      render({ byIndex })
      for (const expected of [['Two', 'One', 'Three'], ['Two', 'Three', 'One']]) {
        const down = button('accessibility.move_item_down|One')
        act(() => down.click())
        expect(order()).toEqual(expected)
        expect(document.activeElement?.getAttribute('aria-label')).toBe('accessibility.move_item_down|One')
      }
      // At the end: still focusable, says it is unavailable, does nothing.
      const last = button('accessibility.move_item_down|One')
      expect(last.getAttribute('aria-disabled')).toBe('true')
      act(() => last.click())
      expect(order()).toEqual(['Two', 'Three', 'One'])
    })
  }

  test('says where the item went', async () => {
    render({})
    act(() => button('accessibility.move_item_down|One').click())
    await new Promise((r) => setTimeout(r, 80))
    expect(document.querySelector('[role="status"]').textContent).toBe('accessibility.moved_to_position|One|2/3')
  })

  test('disabled buttons do nothing', () => {
    render({ disabled: true })
    act(() => button('accessibility.move_item_down|One').click())
    expect(order()).toEqual(['One', 'Two', 'Three'])
  })
})

describe('moveBlock', () => {
  const schema = new Schema({
    nodes: {
      doc: { content: 'block+' },
      paragraph: { content: 'text*', group: 'block', toDOM: () => ['p', 0] },
      box: { content: 'paragraph+', group: 'block', toDOM: () => ['div', 0] },
      atom: { group: 'block', atom: true, toDOM: () => ['hr'] },
      text: {},
    },
  })
  const p = (text) => schema.node('paragraph', null, text ? [schema.text(text)] : [])
  const doc = schema.node('doc', null, [p('one'), schema.node('box', null, [p('in'), p('side')]), schema.node('atom'), p('last')])
  const at = (pos, sel) => EditorState.create({ doc, selection: sel ?? TextSelection.create(doc, pos) })
  const names = (tr) => Array.from({ length: tr.doc.childCount }, (_, i) => tr.doc.child(i).textContent || tr.doc.child(i).type.name)

  test('moves the whole top-level block, from a cursor nested in it, and keeps the cursor', () => {
    const inside = 5 + 1 + 4 + 1 + 2 // in "side"
    const state = at(inside)
    expect(state.selection.$from.parent.textContent).toBe('side')
    const up = moveBlock(state, inside, 'up')
    expect(names(up)).toEqual(['inside', 'one', 'atom', 'last'])
    expect(up.selection.$from.parent.textContent).toBe('side')
    const down = moveBlock(state, inside, 'down')
    expect(names(down)).toEqual(['one', 'atom', 'inside', 'last'])
    expect(down.selection.$from.parent.textContent).toBe('side')
    expect(down.selection.$from.parentOffset).toBe(state.selection.$from.parentOffset)
  })

  test('a selected block stays selected', () => {
    const pos = doc.child(0).nodeSize + doc.child(1).nodeSize
    const tr = moveBlock(at(0, NodeSelection.create(doc, pos)), pos, 'down')
    expect(names(tr)).toEqual(['one', 'inside', 'last', 'atom'])
    expect(tr.selection.node?.type.name).toBe('atom')
  })

  test('stops at both ends of the page', () => {
    expect(moveBlock(at(1), 1, 'up')).toBeNull()
    const end = doc.content.size - 1
    expect(moveBlock(at(end), end, 'down')).toBeNull()
  })
})

describe('image alt text', () => {
  test('asks until the image is described or marked decorative', () => {
    expect(imageNeedsAlt({})).toBe(true)
    expect(imageNeedsAlt({ alt: '  ' })).toBe(true)
    expect(imageNeedsAlt({ alt: 'A chart' })).toBe(false)
    expect(imageNeedsAlt({ alt: '', decorative: true })).toBe(false)
    expect(imageNeedsAlt({ decorative: null })).toBe(true)
  })
  test('a decorative image is silent but keeps its description', () => {
    const attrs = { alt: 'A chart', decorative: true }
    expect(resolveImageView(attrs)).toMatchObject({ alt: '', decorative: true })
    expect(attrs.alt).toBe('A chart')
  })
  test('the choice survives HTML', () => {
    const spec = IMAGE_EXTRA_ATTRS.decorative
    expect(spec.renderHTML({ decorative: true })).toEqual({ 'data-decorative': 'true' })
    expect(spec.renderHTML({ decorative: null })).toEqual({})
    const el = document.createElement('img')
    expect(spec.parseHTML(el)).toBeNull()
    el.setAttribute('data-decorative', 'true')
    expect(spec.parseHTML(el)).toBe(true)
  })
})

describe('coverage across the app', () => {
  const files = []
  beforeAll(() => {
    const walk = (dir) => {
      for (const e of fs.readdirSync(path.join(webRoot, dir), { withFileTypes: true })) {
        if (e.name === 'node_modules' || e.name.startsWith('.')) continue
        const rel = path.join(dir, e.name)
        if (e.isDirectory()) walk(rel)
        else if (e.name.endsWith('.tsx')) files.push(rel)
      }
    }
    walk('app')
    walk('components')
  })

  test('every sortable list offers a way to move without dragging', () => {
    // Not mounted anywhere.
    const dead = ['components/Pages/CourseEdit/Draggables/']
    const missing = files.filter((f) => {
      if (dead.some((d) => f.startsWith(d))) return false
      const src = read(f)
      if (!/<Draggable[\s>]/.test(src)) return false
      return !/MoveButtons|common\.move_up|\.move_up'|onAssign/.test(src)
    })
    expect(missing).toEqual([])
  })

  test('every iframe has a title', () => {
    const untitled = files.filter((f) => (read(f).match(/<iframe\b[\s\S]*?(\/>|<\/iframe>)/g) ?? []).some((tag) => !/\btitle=/.test(tag)))
    expect(untitled).toEqual([])
  })
})
