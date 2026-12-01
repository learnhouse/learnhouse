// The top progress bar, driven by the router's pending state.

import { useRouterState } from '@tanstack/react-router'

export default function NextTopLoader({ color = '#2e2e2e', height = 3 }: { color?: string; height?: number; [k: string]: unknown }) {
  const pending = useRouterState({ select: (s) => s.status === 'pending' })
  return (
    <div
      aria-hidden
      style={{
        position: 'fixed', top: 0, left: 0, height, zIndex: 1600, background: color,
        width: pending ? '80%' : '0%', opacity: pending ? 1 : 0,
        transition: pending ? 'width 8s cubic-bezier(.1,.7,.1,1), opacity .1s' : 'width .2s, opacity .3s .2s',
      }}
    />
  )
}
