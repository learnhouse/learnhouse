'use client'
import React from 'react'
import { useKatex } from '@/hooks/useKatex'
import { cn } from '@/lib/utils'
import { parseRichText, type RichToken } from '@/lib/rich-text/parse'

/*
 Author-written text of a quiz or an assignment, with its code, math and links
 rendered (see lib/rich-text/parse for what counts as one).

 It lands inside <legend>, <label>, <p> and <h3>, so everything here is a
 <span>, code blocks included. KaTeX and the highlighter are only downloaded by
 text that needs them; until then, and when a formula does not parse, the
 reader sees what the author typed.
*/

const HighlightedCode = React.lazy(() => import('./HighlightedCode'))

const CODE_FONT = { fontFamily: "'JetBrainsMono', ui-monospace, monospace" }

function Formula({ token, katex }: { token: Extract<RichToken, { type: 'math' }>; katex: ReturnType<typeof useKatex> }) {
  const html = React.useMemo(() => {
    if (!katex) return null
    try {
      return katex.renderToString(token.value, { displayMode: token.display, strict: 'ignore', maxSize: 20 })
    } catch {
      return null
    }
  }, [katex, token])
  if (!html) return <>{token.raw}</>
  return (
    <span
      dir="ltr"
      className={cn('whitespace-normal', token.display && 'block max-w-full overflow-x-auto overflow-y-hidden')}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}

// Following a link must not pick the answer it is written in.
const stop = (e: React.SyntheticEvent) => e.stopPropagation()

const LINK = 'text-blue-600 underline decoration-blue-300 underline-offset-2 hover:decoration-blue-600'

export default function RichText({
  text,
  className,
  bareUrls = true,
  preview = false,
}: {
  text: string | null | undefined
  className?: string
  /** Whether an address is a link by itself: not in the answers of a quiz. */
  bareUrls?: boolean
  /** Links only look like links: they can't be followed, nor tabbed to. */
  preview?: boolean
}) {
  const source = String(text ?? '')
  const tokens = React.useMemo(() => parseRichText(source, bareUrls), [source, bareUrls])
  const katex = useKatex(tokens.some((token) => token.type === 'math'))

  return (
    <span className={cn('whitespace-pre-wrap break-words', className)}>
      {tokens.map((token, i) => {
        switch (token.type) {
          case 'text':
            return <React.Fragment key={i}>{token.value}</React.Fragment>
          case 'code':
            return (
              <code
                key={i}
                dir="ltr"
                style={CODE_FONT}
                className="rounded-md bg-neutral-500/10 px-1 py-0.5 text-[0.9em] font-medium"
              >
                {token.value}
              </code>
            )
          case 'codeblock':
            return (
              <span
                key={i}
                dir="ltr"
                style={CODE_FONT}
                className="my-1.5 block max-w-full overflow-x-auto whitespace-pre rounded-lg bg-[#0d0d0d] px-3 py-2.5 text-start text-xs font-normal leading-relaxed text-white select-text"
              >
                <React.Suspense fallback={token.value}>
                  <HighlightedCode code={token.value} language={token.language} />
                </React.Suspense>
              </span>
            )
          case 'math':
            return <Formula key={i} token={token} katex={katex} />
          case 'link':
            return preview ? (
              <span key={i} className={LINK}>
                {token.label}
              </span>
            ) : (
              <a
                key={i}
                href={token.href}
                target="_blank"
                rel="noopener noreferrer nofollow"
                onClick={stop}
                onKeyDown={stop}
                className={LINK}
              >
                {token.label}
              </a>
            )
        }
      })}
    </span>
  )
}
