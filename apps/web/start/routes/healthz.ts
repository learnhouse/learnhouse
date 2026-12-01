// Liveness/readiness for the Start pods. Probes hit the pod directly; the
// ingress never routes /healthz here (see start/lib/servedPaths.ts).
import { createFileRoute } from '@tanstack/react-router'

export const Route = createFileRoute('/healthz')({
  server: {
    handlers: {
      GET: () => new Response('ok', { headers: { 'Content-Type': 'text/plain', 'Cache-Control': 'no-store' } }),
    },
  },
})
