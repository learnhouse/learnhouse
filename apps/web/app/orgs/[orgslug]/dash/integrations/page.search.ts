import { Plug } from '@phosphor-icons/react'
import type { SearchMeta } from '@/lib/dashboard-search/types'

export const searchMeta: SearchMeta = {
  id: 'dash.integrations',
  titleKey: 'dashboard.integrations.title',
  descriptionKey: 'dashboard.search.entries.integrations.description',
  keywordsKey: 'dashboard.search.entries.integrations.keywords',
  icon: Plug,
  href: '/dash/integrations',
  group: 'settings',
  requiresOrgAdmin: true,
}
