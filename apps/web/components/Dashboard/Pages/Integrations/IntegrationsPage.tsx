'use client'
import React, { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { MagnifyingGlass, Plug, PlugsConnected, Robot } from '@phosphor-icons/react'
import { Button, DashPage, DashPageHeader, EmptyState, Panel, SearchInput, SegmentedControl, Toolbar } from '@/design'
import { useIsOrgStaff } from '@components/Hooks/useIsOrgStaff'
import { AGENTS, useAgentName } from '@ee/components/Dashboard/Pages/Org/OrgEditMCP/agentClients'
import AgentsPanel from '@ee/components/Dashboard/Pages/Integrations/AgentsPanel'
import { brandName } from './brandLogos'
import { INTEGRATIONS, type IntegrationEntry } from './catalog'
import IntegrationRow from './IntegrationRow'
import { isMaybeConnected, type IntegrationState } from './types'
import { useIntegrationStates } from './useIntegrationStates'

type Filter = 'all' | 'connected'

const isConnected = (state: IntegrationState) => state.status === 'on' || state.status === 'attention'

/** Everything LearnHouse connects to, on one page: AI agents first, then the rest by what it is for. */
export default function IntegrationsPage() {
  const { t } = useTranslation()
  const staff = useIsOrgStaff()
  const states = useIntegrationStates()
  const agentName = useAgentName()
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<Filter>('all')

  const groups = useMemo(
    () =>
      INTEGRATIONS.map(({ group, entries }) => ({
        group,
        entries: entries.filter((e) => (staff || e.forTeachers) && (e.available?.() ?? true)),
      })),
    [staff]
  )
  const stateOf = (entry: IntegrationEntry): IntegrationState => states[entry.key] ?? { status: 'off' }

  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
  const found = (...texts: string[]) => {
    const text = texts.join(' ').toLowerCase()
    return words.every((word) => text.includes(word))
  }
  const matches = (group: string, entry: IntegrationEntry) =>
    found(
      t(`dashboard.integrations.groups.${group}.title`),
      t(`dashboard.integrations.items.${entry.key}.name`),
      t(`dashboard.integrations.items.${entry.key}.description`),
      entry.keywords ?? '',
      ...(entry.worksWith ?? []).map(brandName)
    )
  // The agents are not in the list: a search for one points back up to them.
  const agentFound = words.length > 0 && found(t('dashboard.integrations.agents.title'), 'mcp', ...AGENTS.map(agentName))

  const all = groups.flatMap((g) => g.entries)
  const connected = all.filter((e) => isConnected(stateOf(e))).length
  const shown = groups
    .map(({ group, entries }) => ({
      group,
      entries: entries.filter((e) => matches(group, e) && (filter === 'all' || isMaybeConnected(stateOf(e)))),
    }))
    .filter((g) => g.entries.length > 0)

  return (
    <DashPage className="@container">
      <DashPageHeader
        breadcrumbs={[{ label: t('dashboard.integrations.title'), href: '/dash/integrations', icon: <Plug size={14} weight="fill" /> }]}
        title={t('dashboard.integrations.title')}
        subtitle={t('dashboard.integrations.subtitle')}
      />

      <AgentsPanel />

      {/* Someone who only teaches sees a handful: nothing to search or filter. */}
      {staff && (
        <Toolbar
          className="mt-3"
          end={
            <SegmentedControl<Filter>
              value={filter}
              onChange={setFilter}
              ariaLabel={t('dashboard.integrations.filter.label')}
              options={[
                { key: 'all', label: t('dashboard.integrations.filter.all') },
                { key: 'connected', label: t('dashboard.integrations.filter.connected'), count: connected },
              ]}
            />
          }
        >
          <SearchInput className="@4xl:max-w-md" value={query} onChange={setQuery} placeholder={t('dashboard.integrations.search')} />
        </Toolbar>
      )}

      {shown.length > 0 ? (
        <div className="flex flex-col gap-8 pt-1">
          {shown.map(({ group, entries }) => (
            <section
              key={group}
              aria-labelledby={`integrations-${group}`}
              className="grid grid-cols-1 @4xl:grid-cols-[14rem_minmax(0,1fr)] gap-x-10 gap-y-3"
            >
              <div className="@4xl:pt-4">
                <h2 id={`integrations-${group}`} className="text-sm font-semibold text-neutral-900">
                  {t(`dashboard.integrations.groups.${group}.title`)}
                </h2>
                <p className="mt-0.5 text-[13px] leading-relaxed text-neutral-500">{t(`dashboard.integrations.groups.${group}.description`)}</p>
              </div>
              <Panel as="ul" divided>
                {entries.map((entry) => (
                  <IntegrationRow key={entry.key} entry={entry} state={stateOf(entry)} />
                ))}
              </Panel>
            </section>
          ))}
        </div>
      ) : (
        <Panel>
          {agentFound ? (
            <EmptyState
              icon={<Robot size={22} />}
              title={t('dashboard.integrations.empty.agent_title')}
              description={t('dashboard.integrations.empty.agent_description')}
              action={
                <Button
                  variant="secondary"
                  onClick={() => {
                    setQuery('')
                    document.getElementById('integrations-agents')?.scrollIntoView({ block: 'center' })
                  }}
                >
                  {t('dashboard.integrations.empty.agent_action')}
                </Button>
              }
            />
          ) : words.length > 0 ? (
            <EmptyState
              icon={<MagnifyingGlass size={22} />}
              title={t('dashboard.integrations.empty.search_title', { query: query.trim() })}
              description={t('dashboard.integrations.empty.search_description')}
              action={
                <Button
                  variant="secondary"
                  onClick={() => {
                    setQuery('')
                    setFilter('all')
                  }}
                >
                  {t('dashboard.integrations.empty.show_all')}
                </Button>
              }
            />
          ) : (
            <EmptyState
              icon={<PlugsConnected size={22} />}
              title={t('dashboard.integrations.empty.connected_title')}
              description={t('dashboard.integrations.empty.connected_description')}
              action={
                <Button variant="secondary" onClick={() => setFilter('all')}>
                  {t('dashboard.integrations.empty.show_all')}
                </Button>
              }
            />
          )}
        </Panel>
      )}
    </DashPage>
  )
}
