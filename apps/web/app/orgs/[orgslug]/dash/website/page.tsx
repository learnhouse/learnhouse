import { getOrgOr404 } from '@/lib/org.server'
import { Metadata } from 'next'
import WebsiteClient from './client'

type MetadataProps = { params: Promise<{ orgslug: string }> }

export async function generateMetadata(props: MetadataProps): Promise<Metadata> {
  const params = await props.params
  const org = await getOrgOr404(params.orgslug)
  return { title: 'Website | ' + org.name, robots: { index: false, follow: false } }
}

export default function WebsitePage() {
  return <WebsiteClient />
}
