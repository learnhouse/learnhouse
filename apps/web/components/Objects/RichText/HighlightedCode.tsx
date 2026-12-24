'use client'
import React from 'react'
import { CodeTokenStyles, highlight } from '@components/Messaging/Rich/highlight'

/** Highlighted code, for RichText. In its own file so that the highlighter and
    its languages are only downloaded by text that has a code block. */
export default function HighlightedCode({ code, language }: { code: string; language: string }) {
  const highlighted = React.useMemo(() => (code.length < 20_000 ? highlight(code, language) : null), [code, language])
  return (
    <code className="lh-msg-code" style={{ fontFamily: 'inherit' }}>
      {highlighted ?? code}
      <CodeTokenStyles />
    </code>
  )
}
