import { NodeSelection, TextSelection, type EditorState, type Transaction } from '@tiptap/pm/state'

/**
 * Swaps a top-level block with its neighbour, keeping the selection on it.
 * `pos` is any position in the block. Null when there is nowhere to go.
 */
export function moveBlock(state: EditorState, pos: number, direction: 'up' | 'down'): Transaction | null {
  const { doc, selection } = state
  const index = doc.resolve(pos).index(0)
  const target = direction === 'up' ? index - 1 : index + 1
  if (index >= doc.childCount || target < 0 || target >= doc.childCount) return null

  let start = 0
  for (let i = 0; i < index; i++) start += doc.child(i).nodeSize
  const node = doc.child(index)
  const neighbour = doc.child(target)
  const to = direction === 'up' ? start - neighbour.nodeSize : start + neighbour.nodeSize

  const tr = state.tr.delete(start, start + node.nodeSize).insert(to, node)

  // The cursor travels with the block when it was inside it.
  const inside = selection.from >= start && selection.to <= start + node.nodeSize
  if (inside) {
    const shift = to - start
    tr.setSelection(
      selection instanceof NodeSelection
        ? NodeSelection.create(tr.doc, selection.from + shift)
        : TextSelection.between(tr.doc.resolve(selection.anchor + shift), tr.doc.resolve(selection.head + shift))
    )
  }
  return tr.scrollIntoView()
}
