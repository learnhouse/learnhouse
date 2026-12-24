'use client'

import React, { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Check, Copy } from '@phosphor-icons/react'
import { CodeTokenStyles, highlight } from './highlight'

export default function CodeBlock({ code, language }: { code: string; language: string }) {
  const { t } = useTranslation()
  const [copied, setCopied] = useState(false)
  // Highlighting is the expensive part of a streamed reply; only redo it when
  // this block's own text changes.
  const highlighted = useMemo(() => (code.length < 20_000 ? highlight(code, language) : null), [code, language])

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      // Clipboard can be blocked; nothing useful to tell the reader.
    }
  }

  return (
    <div className="lh-msg-code not-prose my-2 rounded-lg overflow-hidden bg-[#0d0d0d] text-xs">
      <div className="flex items-center justify-between px-4 h-8 border-b border-white/10">
        <span className="text-[11px] font-mono font-medium text-gray-400 lowercase">{language || t('messaging.rich.code')}</span>
        <button
          type="button"
          onClick={copy}
          className="inline-flex items-center gap-1 text-[11px] font-medium text-gray-400 hover:text-white transition-colors"
          aria-label={t('messaging.rich.copy_code')}
        >
          {copied ? <Check size={12} weight="bold" /> : <Copy size={12} />}
          {copied ? t('messaging.copied') : t('messaging.rich.copy')}
        </button>
      </div>
      <pre className="m-0 px-4 py-3 overflow-x-auto leading-relaxed" dir="ltr" style={{ fontFamily: "'JetBrainsMono', monospace" }}>
        <code className="hljs text-[0.8rem] text-white" style={{ fontFamily: "inherit" }}>{highlighted ?? code}</code>
      </pre>
      <CodeTokenStyles />
    </div>
  )
}
