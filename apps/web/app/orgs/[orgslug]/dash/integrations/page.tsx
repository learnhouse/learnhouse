import { Metadata } from 'next'
import { getOrgOr404 } from '@/lib/org.server'
import IntegrationsPage from '@components/Dashboard/Pages/Integrations/IntegrationsPage'

export async function generateMetadata(props: { params: Promise<{ orgslug: string }> }): Promise<Metadata> {
  const { orgslug } = await props.params
  const org = await getOrgOr404(orgslug)

  return {
    title: 'Integrations | ' + org.name,
    description: `Connect ${org.name} to other tools`,
    robots: { index: false, follow: false },
  }
}

export default function Page() {
  return <IntegrationsPage />
}
