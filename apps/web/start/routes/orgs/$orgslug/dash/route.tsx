// Dashboard shell, the Start counterpart of app/orgs/[orgslug]/dash/layout.tsx.
// Client-rendered: the dashboard is behind sign-in, never indexed (the server
// sends X-Robots-Tag: noindex, see start/start.ts), and every panel fetches
// with the user's token, so server rendering would only add a round trip.

import { createFileRoute, Outlet } from '@tanstack/react-router'
import ClientAdminLayout from '@/app/orgs/[orgslug]/dash/ClientAdminLayout'
import AdminStrings from '@components/Contexts/AdminStrings'
import Loading from '@/app/orgs/[orgslug]/dash/loading'
import { loadAdminStrings } from '@/lib/i18n'

export const Route = createFileRoute('/orgs/$orgslug/dash')({
  ssr: false,
  pendingComponent: Loading,
  // The admin dictionary loads with the route, so <AdminStrings> never
  // suspends: a committed Suspense fallback holds the page back ~300 ms
  // (React's reveal throttle) even when the strings arrive in time.
  loader: () => loadAdminStrings(),
  head: () => ({
    meta: [{ title: 'LearnHouse Dashboard' }, { name: 'robots', content: 'noindex, nofollow' }],
  }),
  component: DashLayout,
})

function DashLayout() {
  const params = Route.useParams()
  return (
    <AdminStrings>
      <ClientAdminLayout params={params}>
        <Outlet />
      </ClientAdminLayout>
    </AdminStrings>
  )
}
