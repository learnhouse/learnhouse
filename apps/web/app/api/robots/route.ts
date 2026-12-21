import { NextRequest, NextResponse } from 'next/server'
import { getOrganizationContextInfo } from '@services/organizations/orgs'
import { getOrgSeoConfig } from '@/lib/seo/utils'
import { buildRobotsTxt } from '@/lib/seo/robots'
import { llmsEnabled, type OrgSeoConfig } from '@/lib/seo/meta'

function getBaseUrlFromRequest(request: NextRequest): string {
  const host = request.headers.get('host') || 'localhost'
  const proto = request.headers.get('x-forwarded-proto') || (host.startsWith('localhost') ? 'http' : 'https')
  return `${proto}://${host}/`
}

export async function GET(request: NextRequest) {
  const orgSlug = request.headers.get('X-Robots-Orgslug')

  if (!orgSlug) {
    return NextResponse.json(
      { error: 'Missing X-Robots-Orgslug header' },
      { status: 400 }
    )
  }

  const baseUrl = getBaseUrlFromRequest(request)

  const org = await getOrganizationContextInfo(orgSlug, { revalidate: 300, tags: ['organizations'] }).catch(() => null)
  const seo = getOrgSeoConfig(org) as OrgSeoConfig
  const robotsTxt = buildRobotsTxt({
    sitemapUrl: `${baseUrl}sitemap.xml`,
    seo,
    llmsUrl: llmsEnabled(seo) ? `${baseUrl}llms.txt` : undefined,
  })

  return new NextResponse(robotsTxt, {
    headers: {
      'Content-Type': 'text/plain; charset=utf-8',
      'Cache-Control': 'public, s-maxage=3600, stale-while-revalidate=86400',
    },
  })
}
