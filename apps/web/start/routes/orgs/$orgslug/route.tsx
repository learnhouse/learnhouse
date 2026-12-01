// Org shell, the Start counterpart of app/orgs/[orgslug]/layout.tsx: org
// context, language sync, toasts, signup completion, affiliate capture, demo
// bar and footer. Unknown slugs are a 404.

import { Suspense } from 'react'
import { createFileRoute, notFound, Outlet } from '@tanstack/react-router'
import { createServerFn } from '@tanstack/react-start'
import { OrgProvider } from '@components/Contexts/OrgContext'
import OrgLanguageSync from '@components/Contexts/OrgLanguageSync'
import NextTopLoader from 'nextjs-toploader'
import Toast from '@components/Objects/StyledElements/Toast/Toast'
import Footer from '@components/Footer/Footer'
import CompleteSignupFields from '@components/Auth/CompleteSignupFields'
import AffiliateRefCapture from '@ee/components/Payments/Affiliates/AffiliateRefCapture'
import DemoInstanceBar from '@ee/components/DemoInstance/DemoInstanceBar'
import { getOrganizationContextInfo } from '@services/organizations/orgs'
import { getOrgFaviconMediaDirectory, getOrgSquareLogoMediaDirectory } from '@services/media/media'
import { isOrgNotFound } from '@/lib/org.server'
import { orgScriptsAllowedOnRequest } from '@/lib/orgScripts'

const getOrgShell = createServerFn({ method: 'GET' })
  .validator((orgslug: string) => orgslug)
  .handler(async ({ data: orgslug }) => {
    let org: any = null
    try {
      org = await getOrganizationContextInfo(orgslug, { revalidate: 86400, tags: ['organizations'] })
    } catch (error) {
      if (isOrgNotFound(error)) return { notFound: true as const }
      // API outages are swallowed so the client can still render and retry.
    }
    const general = org?.config?.config?.customization?.general || org?.config?.config?.general || {}
    const favicon = general.favicon_image ? getOrgFaviconMediaDirectory(org.org_uuid, general.favicon_image) : undefined
    const apple = general.square_logo_image ? getOrgSquareLogoMediaDirectory(org.org_uuid, general.square_logo_image) : favicon
    return {
      notFound: false as const,
      name: (org?.name as string | undefined) ?? null,
      favicon: favicon ?? null,
      apple: apple ?? null,
      allowOrgScripts: await orgScriptsAllowedOnRequest(),
    }
  })

export const Route = createFileRoute('/orgs/$orgslug')({
  staleTime: 5 * 60 * 1000,
  loader: async ({ params }) => {
    const shell = await getOrgShell({ data: params.orgslug })
    if (shell.notFound) throw notFound()
    return shell
  },
  head: ({ loaderData }) => ({
    meta: loaderData?.name ? [{ name: 'apple-mobile-web-app-title', content: loaderData.name }] : [],
    links: [
      { rel: 'manifest', href: '/manifest.webmanifest' },
      ...(loaderData?.favicon ? [{ rel: 'icon', href: loaderData.favicon }] : []),
      ...(loaderData?.apple ? [{ rel: 'apple-touch-icon', href: loaderData.apple }] : []),
    ],
  }),
  component: OrgLayout,
})

function OrgLayout() {
  const { orgslug } = Route.useParams()
  const { allowOrgScripts } = Route.useLoaderData()
  return (
    <div>
      <OrgProvider orgslug={orgslug}>
        <OrgLanguageSync />
        <NextTopLoader color="#2e2e2e" initialPosition={0.3} height={4} easing="ease" speed={500} showSpinner={false} />
        <Toast />
        <CompleteSignupFields />
        <Suspense fallback={null}>
          <AffiliateRefCapture />
        </Suspense>
        <Outlet />
        <DemoInstanceBar />
        <Footer allowOrgScripts={allowOrgScripts} />
      </OrgProvider>
    </div>
  )
}
