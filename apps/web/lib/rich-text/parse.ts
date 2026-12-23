/*
 The small markup authors can use in quiz questions, answers and assignment
 tasks: `code`, fenced code blocks, LaTeX math and links.

 These fields have always been plain text, so this is deliberately not
 Markdown: "2*3*4", "snake_case", "# of apples", "$5 and $10" and "a < b"
 have to keep reading exactly as they were typed. Anything that is not clearly
 one of the four forms stays text, and HTML is never interpreted.
*/

export type RichToken =
  | { type: 'text'; value: string }
  | { type: 'code'; value: string }
  | { type: 'codeblock'; value: string; language: string }
  /** `raw` is what the author typed, shown when the formula does not parse. */
  | { type: 'math'; value: string; display: boolean; raw: string }
  | { type: 'link'; href: string; label: string }

// Written as strings because of the named groups; \x60 is a backtick.
const FORMS = new RegExp(
  [
    // ```js
    // code
    // ```
    String.raw`\x60{3}(?<language>[\w+#.-]*)[ \t]*\n(?<fenced>[\s\S]*?)\n?[ \t]*\x60{3}`,
    // ```code``` on one line, then `code`
    String.raw`\x60{3}(?<flat>[^\x60\n]+)\x60{3}`,
    String.raw`\x60(?<code>[^\x60\n]+)\x60`,
    // Display math: $$...$$ and \[...\]
    String.raw`(?<!\$)\$\$(?<block>[^$]+)\$\$(?!\$)`,
    String.raw`\\\[(?<bracket>[\s\S]+?)\\\]`,
    // Inline math: \(...\) and $...$. A dollar only opens a formula after a
    // space or an opening mark, hugs its content on both sides, and never
    // closes in front of a digit or letter, so prices and $VARIABLES are safe.
    String.raw`\\\((?<paren>[^\n]+?)\\\)`,
    String.raw`(?<![^\s([{"'«“:;,=–—-])\$(?<inline>[^\s$](?:[^$\n]*[^\s$\\])?)\$(?![\w@#])`,
    // [label](https://...) and bare addresses
    String.raw`\[(?<label>[^[\]\n]+)\]\((?<href>https?://(?:[^\s()]|\([^\s()]*\))+)\)`,
    String.raw`(?<url>https?://[^\s<>"\x60]+)`,
  ].join('|'),
  'g'
)

// \( \) and \[ \] are also how a regular expression escapes its brackets, and
// programming quizzes are full of those.
const REGEX_LOOK = /\\[dwsb](?![a-z])|\.[*+?]|a-z|0-9/i

// Two dollar signs that are only money: "Cost ($) and price ($)", "“$” or “€”,
// not “$”". A formula never starts with a closing mark or ends with an opening
// one, except an interval such as ]0, 1[.
const BETWEEN_SYMBOLS = /^[)”’»"',]|^[\].](?![\w\\-])|[(“«]$/
// "Between $5 and 10$": two amounts with words in between and no LaTeX.
const BETWEEN_AMOUNTS = /^\d[^\\^_={}$]*\d$/
const PLAIN_WORD = /(?<!\p{L})(?!(?:sin|cos|tan|cot|log|ln|exp|max|min|mod)(?!\p{L}))\p{L}{2,}/u

function isMoney(latex: string): boolean {
  return BETWEEN_SYMBOLS.test(latex) || (BETWEEN_AMOUNTS.test(latex) && PLAIN_WORD.test(latex))
}

// "See https://example.com/a_(b)." ends before the full stop, not before the
// bracket that belongs to the address.
function trimUrl(url: string): string {
  let end = url.length
  let unopened = url.split(')').length - url.split('(').length
  while (end > 0) {
    const last = url[end - 1]
    if (/[.,;:!?'’”»*\]}]/.test(last)) end--
    else if (last === ')' && unopened > 0) {
      end--
      unopened--
    } else break
  }
  return url.slice(0, end)
}

function toToken(match: RegExpExecArray): RichToken | null {
  const raw = match[0]
  const g = match.groups ?? {}
  if (g.fenced !== undefined) return { type: 'codeblock', value: g.fenced, language: g.language.toLowerCase() }
  const code = g.flat ?? g.code
  if (code !== undefined) return { type: 'code', value: code }
  const latex = g.block ?? g.bracket ?? g.paren ?? g.inline
  if (latex !== undefined) {
    if (!latex.trim()) return null
    if ((g.block ?? g.inline) !== undefined && isMoney(latex.trim())) return null
    if ((g.bracket ?? g.paren) !== undefined && REGEX_LOOK.test(latex)) return null
    return { type: 'math', value: latex.trim(), display: (g.block ?? g.bracket) !== undefined, raw }
  }
  if (g.href !== undefined) return { type: 'link', href: g.href, label: g.label }
  const url = trimUrl(g.url)
  return /^https?:\/\/[^/]/.test(url) ? { type: 'link', href: url, label: url } : null
}

export function parseRichText(text: string): RichToken[] {
  const tokens: RichToken[] = []
  const pushText = (value: string) => {
    if (value) tokens.push({ type: 'text', value })
  }
  let from = 0
  let at = 0
  while (at < text.length) {
    FORMS.lastIndex = at
    const match = FORMS.exec(text)
    if (!match) break
    const token = toToken(match)
    if (!token) {
      // Not one of ours after all: leave its first character as text.
      at = match.index + 1
      continue
    }
    pushText(text.slice(from, match.index))
    tokens.push(token)
    // A bare address may have given back its closing punctuation.
    const isBareUrl = token.type === 'link' && match.groups?.url !== undefined
    from = at = match.index + (isBareUrl ? token.href.length : match[0].length)
  }
  pushText(text.slice(from))
  return tokens
}

/** Whether the text would look different from what the author typed. */
export function hasRichText(text: string): boolean {
  return parseRichText(text).some((token) => token.type !== 'text')
}
