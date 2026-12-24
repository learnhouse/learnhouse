'use client'

import React from 'react'
import { lowlight } from '@components/Objects/Editor/editorLowlight'

type HastNode = { type: string; value?: string; tagName?: string; properties?: any; children?: HastNode[] }

function toReact(nodes: HastNode[] | undefined, keyPrefix = ''): React.ReactNode[] {
  return (nodes || []).map((node, i) => {
    const key = `${keyPrefix}${i}`
    if (node.type === 'text') return node.value
    if (node.type === 'element') {
      const cls = node.properties?.className
      return (
        <span key={key} className={Array.isArray(cls) ? cls.join(' ') : cls}>
          {toReact(node.children, `${key}-`)}
        </span>
      )
    }
    return null
  })
}

// Code as highlighted spans, or null when it can't be parsed.
export function highlight(code: string, language: string): React.ReactNode[] | null {
  try {
    const tree = language && lowlight.registered(language)
      ? lowlight.highlight(language, code)
      : lowlight.highlightAuto(code)
    return toReact(tree.children as HastNode[])
  } catch {
    return null
  }
}

// Token colours on the dark code background, for anything inside .lh-msg-code.
export function CodeTokenStyles() {
  return (
    <style jsx global>{`
      .lh-msg-code .hljs-comment, .lh-msg-code .hljs-quote { color: #616161; }
      .lh-msg-code .hljs-variable, .lh-msg-code .hljs-template-variable, .lh-msg-code .hljs-attribute,
      .lh-msg-code .hljs-attr, .lh-msg-code .hljs-tag, .lh-msg-code .hljs-name, .lh-msg-code .hljs-regexp,
      .lh-msg-code .hljs-link, .lh-msg-code .hljs-selector-id, .lh-msg-code .hljs-selector-class { color: #f98181; }
      .lh-msg-code .hljs-number, .lh-msg-code .hljs-meta, .lh-msg-code .hljs-built_in, .lh-msg-code .hljs-literal,
      .lh-msg-code .hljs-type, .lh-msg-code .hljs-params { color: #fbbc88; }
      .lh-msg-code .hljs-string, .lh-msg-code .hljs-symbol, .lh-msg-code .hljs-bullet { color: #b9f18d; }
      .lh-msg-code .hljs-title, .lh-msg-code .hljs-section { color: #faf594; }
      .lh-msg-code .hljs-keyword, .lh-msg-code .hljs-selector-tag { color: #70cff8; }
      .lh-msg-code .hljs-emphasis { font-style: italic; }
      .lh-msg-code .hljs-strong { font-weight: 700; }
    `}</style>
  )
}
