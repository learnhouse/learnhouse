import type { EditorState, Transaction } from '@tiptap/pm/state'
import { checkDocument, type A11yIssue, type IssueCode } from './a11yChecks'

const MAX_HEADING = 6

/**
 * Changes a heading's level and moves the headings under it by the same
 * amount, so the section keeps its shape.
 */
function moveSection(tr: Transaction, pos: number, level: number) {
  const start = tr.doc.nodeAt(pos)
  if (!start) return
  const was = Number(start.attrs.level) || 1
  let done = false
  tr.doc.descendants((node, at) => {
    if (done || at < pos || node.type.name !== 'heading') return !done
    const current = Number(node.attrs.level) || 1
    if (at > pos && current <= was) {
      done = true
      return false
    }
    tr.setNodeAttribute(at, 'level', Math.min(MAX_HEADING, Math.max(2, current + level - was)))
    return false
  })
}

/** Puts a typed answer where the issue says it belongs. */
function writeField(state: EditorState, tr: Transaction, issue: A11yIssue, value: string): boolean {
  const { field, pos } = issue
  if (!field) return false
  if (issue.to !== undefined) {
    // Text: a link's characters, or everything inside a button.
    const isButton = state.doc.nodeAt(pos)?.type.name === 'button'
    const from = isButton ? pos + 1 : pos
    const marks = isButton ? [] : (state.doc.nodeAt(pos)?.marks ?? [])
    tr.replaceWith(from, issue.to, state.schema.text(value, marks))
    return true
  }
  const current = state.doc.nodeAt(pos)?.attrs[field.attr]
  let next: unknown = value
  if (field.key && field.index !== undefined) {
    next = (current as any[]).map((entry, i) => (i === field.index ? { ...entry, [field.key!]: value } : entry))
  } else if (field.key) {
    next = { ...(current as object), [field.key]: value }
  }
  tr.setNodeAttribute(pos, field.attr, next)
  return true
}

export type FixInput = { value?: string; decorative?: boolean; checked?: boolean }

/**
 * The change that settles an issue, or null when the page moved on since the
 * list was made (someone else may be editing) or there is nothing to apply.
 */
export function fixIssue(state: EditorState, id: string, input: FixInput = {}): Transaction | null {
  const issue = checkDocument(state.doc).find((i) => i.id === id)
  if (!issue) return null
  const { tr, schema } = state
  const { pos } = issue

  if (input.checked) return issue.source ? tr.setNodeAttribute(pos, 'a11yChecked', issue.source) : null
  if (input.decorative) return issue.field?.attr === 'alt' ? tr.setNodeAttribute(pos, 'decorative', true) : null
  if (issue.field) {
    const value = input.value?.trim().slice(0, 500)
    return value && writeField(state, tr, issue, value) ? tr : null
  }

  switch (issue.code) {
    case 'heading_h1':
    case 'heading_skip':
      moveSection(tr, pos, issue.level ?? 2)
      return tr
    case 'heading_empty':
      return tr.setNodeMarkup(pos, schema.nodes.paragraph, null)
    case 'fake_heading': {
      const node = state.doc.nodeAt(pos)!
      tr.removeMark(pos + 1, pos + node.nodeSize - 1, schema.marks.bold)
      return tr.setNodeMarkup(pos, schema.nodes.heading, { level: issue.level ?? 2 })
    }
    case 'table_no_header': {
      const row = state.doc.nodeAt(pos)!.firstChild!
      row.forEach((cell, offset) => void tr.setNodeMarkup(pos + 2 + offset, schema.nodes.tableHeader, cell.attrs))
      return tr
    }
    case 'low_contrast':
      return tr.removeMark(pos, issue.to!, schema.marks[issue.mark!])
    default:
      return null
  }
}

const ONE_CLICK: Partial<Record<IssueCode, string>> = {
  heading_h1: 'heading',
  heading_skip: 'heading',
  heading_empty: 'normal_text',
  fake_heading: 'make_heading',
  table_no_header: 'header_row',
  low_contrast: 'remove_color',
}

/** The name of the fix that needs nothing typed, or null when there is none. */
export const oneClickFix = (issue: A11yIssue): string | null =>
  issue.mark === 'textEffect' ? 'remove_effect' : (ONE_CLICK[issue.code] ?? null)
