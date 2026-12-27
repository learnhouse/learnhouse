import { afterEach, describe, expect, mock, test } from 'bun:test'
import { Window } from 'happy-dom'

const win = new Window({ url: 'http://localhost/' })
Object.assign(globalThis, { window: win, document: win.document, IS_REACT_ACT_ENVIRONMENT: true })
mock.module('react-i18next', () => ({ useTranslation: () => ({ t: (key) => key }) }))
const { createElement, act } = await import('react')
const { createRoot } = await import('react-dom/client')
const { hasRichText, parseRichText } = await import('../lib/rich-text/parse.ts')
const { formatSelection } = await import('../lib/rich-text/format.ts')
const { default: RichText } = await import('../components/Objects/RichText/RichText.tsx')
const { default: RichTextField } = await import('../components/Objects/RichText/RichTextField.tsx')

const kinds = (text) => parseRichText(text).map((t) => t.type)

describe('text that was never markup stays as typed', () => {
  test.each([
    'What is 2*3*4?',
    'snake_case and __init__',
    '# of apples in 3 > 2 or a < b',
    '<b>bold</b> & <script>alert(1)</script>',
    'It costs $5 and $10',
    'Pick $5-$10, ($5)-($6) or $5,$6',
    'US$5 or A$7 or 5$',
    'Revenue ($) and cost ($)',
    'Price ($), quantity, total ($)',
    'Total ($) = price ($/kg) * 3, in $',
    'Between $5 and 10$ per unit',
    'Pay $5 (not 7$)',
    'The signs “$”, “€” and “$”, "$" or "$", \'$\' or \'$\', [$] or [$]',
    'Is the place $, $$ or $$$? ($$) or ($$)',
    'In bash, $1 and $2, "$@" or $2, "$#"',
    'echo $HOME/$PATH and $HOME',
    'echo ${HOME}/${USER}',
    "$('a').add($('b'))",
    'Which matches: ^a$|^b$ or (a)$|(b)$',
    'What does \\(\\d+\\) match? And \\[a-z\\]?',
    'sed matches \\(foo|bar\\)',
    'A lone ` backtick',
    'An empty $$ or an open ``` fence',
    'javascript:alert(1) and [x](javascript:alert(1))',
    'http:// and [label] (https)',
    '',
  ])('%j', (text) => {
    expect(hasRichText(text)).toBe(false)
    expect(parseRichText(text).map((t) => t.value).join('')).toBe(text)
  })
})

describe('the four forms', () => {
  test('inline math', () => {
    expect(parseRichText('Solve $x^2 = 4$, please')).toEqual([
      { type: 'text', value: 'Solve ' },
      { type: 'math', value: 'x^2 = 4', display: false, raw: '$x^2 = 4$' },
      { type: 'text', value: ', please' },
    ])
    expect(parseRichText('\\(a-b\\)')[0]).toMatchObject({ type: 'math', value: 'a-b', display: false })
    expect(kinds('$5 for $x$')).toEqual(['text', 'math'])
    expect(kinds('$a$, $b$ and ($c$)')).toEqual(['math', 'text', 'math', 'text', 'math', 'text'])
  })

  test.each([
    '$]0, 1[$', '$[0, 1)$', '$.5$', '$5$', '$5 + 10$', '$3 x 4$', '$2 sin 30$', '$10 kg$', "$f'$", '$(a, b)$', '$-1$',
    '$5 \\text{ and } 10$', '$1 if x = 1$', '$ABC$', '$distance / time$', '$$x$$', '\\(P(A|B)\\)', '\\(|x|\\)',
  ])('%s is a formula', (text) => {
    expect(kinds(text)).toEqual(['math'])
  })

  test('display math, over several lines too', () => {
    expect(parseRichText('$$\n\\frac{1}{2}\n$$')[0]).toMatchObject({ value: '\\frac{1}{2}', display: true })
    expect(parseRichText('\\[ x \\]')[0]).toMatchObject({ value: 'x', display: true })
  })

  test('code, which nothing else is read inside of', () => {
    expect(parseRichText('Run `echo $a$` now')[1]).toEqual({ type: 'code', value: 'echo $a$' })
    expect(parseRichText('```x = 1```')).toEqual([{ type: 'code', value: 'x = 1' }])
    expect(parseRichText('Output?\n```Python\nif x:\n    print("https://a.b")\n```\nPick one')).toEqual([
      { type: 'text', value: 'Output?\n' },
      { type: 'codeblock', language: 'python', value: 'if x:\n    print("https://a.b")' },
      { type: 'text', value: '\nPick one' },
    ])
  })

  test('links', () => {
    expect(parseRichText('[docs](https://a.b/c_(d))')).toEqual([{ type: 'link', href: 'https://a.b/c_(d)', label: 'docs' }])
    expect(parseRichText('(see https://a.b/c_(d)).')).toEqual([
      { type: 'text', value: '(see ' },
      { type: 'link', href: 'https://a.b/c_(d)', label: 'https://a.b/c_(d)' },
      { type: 'text', value: ').' },
    ])
  })

  test('Chinese and Japanese need no spaces around them', () => {
    expect(kinds('求$x$的值')).toEqual(['text', 'math', 'text'])
    expect(kinds('（$x$）')).toEqual(['text', 'math', 'text'])
    expect(parseRichText('见https://a.b/c。然后')[1]).toEqual({ type: 'link', href: 'https://a.b/c', label: 'https://a.b/c' })
  })

  test('in an answer, only a written link is a link', () => {
    expect(hasRichText('http://paypa1.example/login', false)).toBe(false)
    expect(parseRichText('http://a.b or $x$', false)).toEqual([
      { type: 'text', value: 'http://a.b or ' },
      { type: 'math', value: 'x', display: false, raw: '$x$' },
    ])
    expect(kinds('[docs](https://a.b)')).toEqual(['link'])
    expect(parseRichText('[docs](https://a.b)', false).map((t) => t.type)).toEqual(['link'])
  })

  test('long unclosed input is read quickly', () => {
    const started = performance.now()
    parseRichText('$x '.repeat(5000) + '\\('.repeat(2000) + '[a'.repeat(2000))
    parseRichText('https://a.b/' + ')'.repeat(20000))
    parseRichText('($) and '.repeat(5000))
    expect(performance.now() - started).toBeLessThan(1500)
  })
})

describe('formatSelection', () => {
  // The text after the edit, with the new selection between bars.
  const run = (marked, format, multiline) => {
    const [before, picked = '', after = ''] = marked.split('|')
    const value = before + picked + after
    const e = formatSelection(value, before.length, before.length + picked.length, format, multiline)
    const next = value.slice(0, e.from) + e.insert + value.slice(e.to)
    return next.slice(0, e.select[0]) + '|' + next.slice(...e.select) + '|' + next.slice(e.select[1])
  }

  test.each([
    ['Solve |x = 1| now', 'math', 'Solve $|x = 1|$ now'],
    ['Solve | x = 1 |', 'math', 'Solve $|x = 1|$'],
    ['Solve ||', 'math', 'Solve $|x^2|$'],
    ['Run |print()| now', 'code', 'Run `|print()|` now'],
    ['Run ||', 'code', 'Run `|code|`'],
    ['Output?\n|a = 1\nb = 2|', 'code', 'Output?\n```\n|a = 1\nb = 2|\n```'],
    ['Output? |a = 1\nb = 2| Pick', 'code', 'Output? \n```\n|a = 1\nb = 2|\n```\n Pick'],
    ['Output?\n||', 'code', 'Output?\n```\n|code|\n```'],
    ['See |the docs|', 'link', 'See [the docs](|https://|)'],
    ['See |https://a.b/c|', 'link', 'See [|link|](https://a.b/c)'],
  ])('%j as %s', (marked, format, expected) => {
    expect(run(marked, format)).toBe(expected)
  })

  test('a one-line field never gets a block', () => {
    expect(run('|a\nb|', 'code', false)).toBe('`|a b|`')
  })

  test('what it writes is read back as that form', () => {
    for (const [format, type] of [['math', 'math'], ['code', 'code']]) {
      const { insert } = formatSelection('', 0, 0, format)
      expect(kinds(insert)).toEqual([type])
    }
  })
})

describe('RichText', () => {
  let root
  const render = async (element) => {
    const host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    await act(async () => root.render(element))
    // Let KaTeX or the highlighter arrive.
    for (let i = 0; i < 20; i++) await act(async () => new Promise((r) => setTimeout(r, 10)))
    return host
  }
  afterEach(async () => {
    await act(async () => root.unmount())
    document.body.innerHTML = ''
  })

  test('renders a formula, and shows one that does not parse as typed', async () => {
    const host = await render(createElement(RichText, { text: 'Is $\\sqrt{2}$ or $\\frac{1$ right?' }))
    expect(host.querySelectorAll('.katex')).toHaveLength(1)
    expect(host.textContent).toContain('$\\frac{1$')
  })

  test('highlights a code block and keeps to inline elements', async () => {
    const host = await render(createElement(RichText, { text: 'a\n```js\nconst x = 1\n```' }))
    expect(host.querySelector('.hljs-keyword')?.textContent).toBe('const')
    expect(host.querySelector('div, p, pre')).toBeNull()
  })

  test('HTML is text, and a formula cannot carry a link', async () => {
    const host = await render(
      createElement(RichText, { text: '<img src=x onerror=alert(1)> $\\href{javascript:alert(1)}{x}$' })
    )
    expect(host.querySelector('img')).toBeNull()
    expect(host.querySelector('a')).toBeNull()
  })

  test('following a link does not pick the answer around it', async () => {
    const onClick = mock()
    const host = await render(
      createElement('div', { onClick, onKeyDown: onClick }, createElement(RichText, { text: 'https://a.b' }))
    )
    const link = host.querySelector('a')
    expect(link.getAttribute('rel')).toContain('noopener')
    await act(async () => {
      link.dispatchEvent(new win.MouseEvent('click', { bubbles: true }))
      link.dispatchEvent(new win.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    })
    expect(onClick).not.toHaveBeenCalled()
  })

  test('a field shows its text rendered until it is focused', async () => {
    const field = (text) => createElement(RichTextField, { text }, createElement('textarea', { defaultValue: text }))
    const host = await render(createElement('div', null, field('`x` is'), field('It costs $5')))
    const [rich, plain] = host.firstChild.children
    // Plain text is just the field.
    expect(plain.querySelector('[data-rich-text-rendered]')).toBeNull()
    expect(rich.querySelector('[data-rich-text-rendered] code').textContent).toBe('x')
    expect(rich.querySelector('button')).toBeNull()

    await act(async () => {
      rich.querySelector('[data-rich-text-rendered]').dispatchEvent(new win.MouseEvent('mousedown', { bubbles: true, cancelable: true }))
    })
    expect(document.activeElement).toBe(rich.querySelector('textarea'))
    expect(rich.querySelector('[data-rich-text-rendered]')).toBeNull()
    expect(rich.querySelectorAll('button')).toHaveLength(3)

    await act(async () => rich.querySelector('textarea').blur())
    expect(rich.querySelector('[data-rich-text-rendered] code')).not.toBeNull()
  })

  test('the page holds still until the click that leaves a field is over', async () => {
    const host = await render(
      createElement('div', null, createElement(RichTextField, { text: '$x$' }, createElement('textarea', { defaultValue: '$x$' })), createElement('button'))
    )
    const rendered = () => host.querySelector('[data-rich-text-rendered]')
    const button = [...host.querySelectorAll('button')].at(-1)
    await act(async () => host.querySelector('textarea').focus())
    await act(async () => {
      button.dispatchEvent(new win.MouseEvent('mousedown', { bubbles: true }))
      host.querySelector('textarea').blur()
    })
    expect(rendered()).toBeNull()
    await act(async () => {
      button.dispatchEvent(new win.MouseEvent('mouseup', { bubbles: true }))
      expect(rendered()).toBeNull()
      await new Promise((r) => setTimeout(r, 5))
    })
    expect(rendered()).not.toBeNull()
  })

  test('the rendered text of a field has no links to tab to', async () => {
    const text = 'See https://a.b and [c](https://d.e)'
    const host = await render(createElement(RichTextField, { text }, createElement('textarea', { defaultValue: text })))
    expect(host.querySelector('[data-rich-text-rendered]').textContent).toBe('See https://a.b and c')
    expect(host.querySelector('a')).toBeNull()
  })

  test('missing text renders nothing', async () => {
    const host = await render(createElement(RichText, { text: undefined }))
    expect(host.textContent).toBe('')
  })
})
