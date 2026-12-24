'use client'
import React from 'react'

type Katex = { renderToString: (_tex: string, _opts: Record<string, unknown>) => string }

let katexModule: Katex | null = null
let katexLoading: Promise<Katex | null> | null = null

function loadKatex(): Promise<Katex | null> {
  if (katexModule) return Promise.resolve(katexModule)
  katexLoading ??= Promise.all([import('katex'), import('katex/dist/katex.min.css').catch(() => null)])
    .then(([m]) => {
      katexModule = ((m as any).default ?? m) as Katex
      return katexModule
    })
    .catch(() => null)
  return katexLoading
}

/**
 * KaTeX and its stylesheet, loaded on first use: null until they arrive. Pass
 * false while there is no formula to show, and nothing is downloaded.
 */
export function useKatex(needed = true): Katex | null {
  const [mod, setMod] = React.useState<Katex | null>(katexModule)
  React.useEffect(() => {
    if (mod || !needed) return
    let alive = true
    loadKatex().then((m) => alive && setMod(m))
    return () => {
      alive = false
    }
  }, [mod, needed])
  return mod
}
