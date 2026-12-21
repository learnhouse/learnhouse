/*
 Blocks an optional edition adds, kept when this build has no editor for them.

 A page can hold a block whose extension is not installed here: the edition
 that added it is gone, or the page came from another install. The editor
 throws away a document holding a node type its schema lacks, so each such
 type gets a stand-in: it keeps every attribute exactly as stored, shows
 nothing, and is never offered for new content. Mirrors KEPT in
 apps/api/src/services/courses/activities/content_nodes.py.
*/
import { Node } from '@tiptap/core'
import type { AnyExtension } from '@tiptap/core'

export const KEPT_NODES: Record<string, readonly string[]> = {
  diagram: ['title', 'data'],
  scene3d: ['title', 'data'],
}

const readAttrs = (el: HTMLElement): Record<string, unknown> => {
  try {
    const v = JSON.parse(el.getAttribute('data-lh-kept-attrs') || '{}')
    return v && typeof v === 'object' && !Array.isArray(v) ? v : {}
  } catch {
    return {}
  }
}

function keptNode(name: string, attrs: readonly string[]) {
  return Node.create({
    name,
    group: 'block',
    atom: true,
    selectable: true,
    draggable: true,
    addAttributes() {
      return Object.fromEntries(
        attrs.map((key) => [key, { default: null, parseHTML: (el: HTMLElement) => readAttrs(el)[key] ?? null, renderHTML: () => ({}) }]),
      )
    },
    parseHTML() {
      return [{ tag: `div[data-lh-kept="${name}"]` }]
    },
    renderHTML({ node }) {
      const stored = Object.fromEntries(attrs.filter((key) => node.attrs[key] != null).map((key) => [key, node.attrs[key]]))
      return ['div', { 'data-lh-kept': name, 'data-lh-kept-attrs': JSON.stringify(stored), hidden: 'hidden' }]
    },
  })
}

/** Stand-ins for the kept node types none of `installed` provides. */
export function keptNodes(installed: AnyExtension[]): AnyExtension[] {
  const have = new Set(installed.map((ext) => ext.name))
  return Object.entries(KEPT_NODES)
    .filter(([name]) => !have.has(name))
    .map(([name, attrs]) => keptNode(name, attrs))
}
