/*
 Pure helpers for the selection menu (unit tested): a word-level diff, word
 counts and the deep link to a passage.
*/

export type DiffPart = { kind: 'same' | 'add' | 'del'; text: string }

/** Word-level diff (LCS over tokens that keep their trailing whitespace). */
export function wordDiff(before: string, after: string): DiffPart[] {
  const tok = (s: string) => s.match(/\S+\s*|\s+/g) ?? []
  const a = tok(before)
  const b = tok(after)
  // Long passages: skip the quadratic table and show replace-all.
  if (a.length * b.length > 250_000) {
    return [
      ...(before ? [{ kind: 'del' as const, text: before }] : []),
      ...(after ? [{ kind: 'add' as const, text: after }] : []),
    ]
  }
  const norm = (s: string) => s.trim()
  const dp: number[][] = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0))
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      dp[i][j] = norm(a[i]) === norm(b[j]) ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1])
    }
  }
  const out: DiffPart[] = []
  const push = (kind: DiffPart['kind'], text: string) => {
    const last = out[out.length - 1]
    if (last && last.kind === kind) last.text += text
    else out.push({ kind, text })
  }
  let i = 0
  let j = 0
  while (i < a.length && j < b.length) {
    if (norm(a[i]) === norm(b[j])) {
      push('same', b[j])
      i++
      j++
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      push('del', a[i++])
    } else {
      push('add', b[j++])
    }
  }
  while (i < a.length) push('del', a[i++])
  while (j < b.length) push('add', b[j++])
  return out
}

export function countWords(text: string): { words: number; chars: number } {
  const trimmed = (text || '').trim()
  // Count CJK characters as words: they are not space separated.
  const cjk = (trimmed.match(/[぀-ヿ㐀-鿿가-힯]/g) || []).length
  const latin = trimmed.replace(/[぀-ヿ㐀-鿿가-힯]/g, ' ').split(/\s+/).filter(Boolean).length
  return { words: latin + cjk, chars: trimmed.length }
}

/**
 * Link straight to a passage of the learner page with a URL text fragment
 * (#:~:text=…), which browsers scroll to and highlight. Long selections use
 * the start,end form.
 */
export function passageLink(pageUrl: string, text: string): string {
  const clean = (text || '').replace(/\s+/g, ' ').trim()
  if (!clean) return pageUrl
  const enc = (s: string) => encodeURIComponent(s).replace(/-/g, '%2D')
  const words = clean.split(' ')
  const fragment = words.length > 8 ? `${enc(words.slice(0, 4).join(' '))},${enc(words.slice(-4).join(' '))}` : enc(clean)
  return `${pageUrl.split('#')[0]}#:~:text=${fragment}`
}
