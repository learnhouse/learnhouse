export type RichFormat = 'code' | 'math' | 'link'

/** Replace `from`..`to` with `insert`, then select `select` in the result. */
export interface RichEdit {
  from: number
  to: number
  insert: string
  select: [number, number]
}

/**
 * The edit that formats a selection the way lib/rich-text/parse reads it. With
 * nothing selected it writes a small example and selects it, ready to be typed
 * over. Code on lines of its own becomes a block where the field has lines.
 */
export function formatSelection(
  value: string,
  start: number,
  end: number,
  format: RichFormat,
  multiline = true
): RichEdit {
  const selected = value.slice(start, end)
  const wrap = (before: string, inner: string, after: string, pick = inner, offset = before.length): RichEdit => ({
    from: start,
    to: end,
    insert: before + inner + after,
    select: [start + offset, start + offset + pick.length],
  })

  if (format === 'math') {
    // A space next to a dollar sign would make it a price again.
    return wrap('$', selected.trim() || 'x^2', '$')
  }

  if (format === 'link') {
    const url = 'https://'
    if (/^https?:\/\/\S+$/.test(selected.trim())) return wrap('[', 'link', `](${selected.trim()})`)
    const label = selected || 'link'
    return wrap(`[${label}](`, url, ')')
  }

  const lineStart = value.lastIndexOf('\n', start - 1) + 1
  const lineEnd = value.indexOf('\n', end) === -1 ? value.length : value.indexOf('\n', end)
  const ownLine = lineStart > 0 && !value.slice(lineStart, start).trim() && !value.slice(end, lineEnd).trim()
  if (multiline && (selected.includes('\n') || (ownLine && !selected))) {
    const before = value.slice(lineStart, start).trim() ? '\n```\n' : '```\n'
    const after = value.slice(end, lineEnd).trim() ? '\n```\n' : '\n```'
    return wrap(before, selected.replace(/^\n+|\n+$/g, '') || 'code', after)
  }
  return wrap('`', selected.replace(/\n/g, ' ') || 'code', '`')
}
