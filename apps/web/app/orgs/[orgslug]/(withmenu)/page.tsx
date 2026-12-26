import { Metadata } from 'next'
import { getSeoContext } from '@/lib/seo/context.server'
import { buildListMetadata, seoAlternates } from '@/lib/seo/pageMetadata'
import { verificationMetadata } from '@/lib/seo/meta'
import { fetchPublishedLanding } from '@ee/lib/seo/landingData.server'

import HomeClient from './home-client'

type MetadataProps = {
  params: Promise<{ orgslug: string }>
  searchParams: Promise<{ [key: string]: string | string[] | undefined }>
}

// Home: org defaults, robots switch and search engine verification tags.
export async function generateMetadata(props: MetadataProps): Promise<Metadata> {
  const { orgslug } = await props.params
  const ctx = await getSeoContext(orgslug)
  // The published home's own search and sharing settings (page builder → Page).
  const own: { title?: string; description?: string; image?: string; noindex?: boolean } | undefined = (await fetchPublishedLanding(orgslug, ''))?.doc?.page
  const alternateTypes = await seoAlternates(ctx, { indexable: !own?.noindex, markdown: '/index.md', feed: '/' })
  const metadata = await buildListMetadata({ ctx, name: own?.title || 'Home', path: '/', description: own?.description, image: own?.image, noindex: !!own?.noindex, alternateTypes })
  const verification = verificationMetadata(ctx.seo)
  return verification ? { ...metadata, verification } : metadata
}

const OrgHomePage = async (params: any) => {
  const orgslug = (await params.params).orgslug
  return <HomeClient orgslug={orgslug} />
}

export default OrgHomePage
