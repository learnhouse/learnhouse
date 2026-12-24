'use client'
import React, { useState } from 'react'
import Link from 'next/link'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { Eye, GearSix, PencilSimple, Warning } from '@phosphor-icons/react'
import { Eyebrow, Panel, Skeleton, StatusDot, buttonClass, formatRelative } from '@/design'
import { useOrg } from '@components/Contexts/OrgContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import useAdminStatus from '@components/Hooks/useAdminStatus'
import { MonoField } from '@components/Dashboard/Pages/Org/Developers/devKit'
import { AgentMark, AgentPicker, AgentSteps, agentFromClientName, type Agent } from '@components/Dashboard/Pages/Org/OrgEditMCP/agentClients'
import { getUriWithOrg } from '@services/config/config'
import { getMCPSettings, listMCPConnections, type MCPConnection } from '@services/mcp/mcp'
import { LogoTile } from './brandLogos'

const SHOWN = 4

/** Connecting Claude and other AI agents: pick one, follow its steps, see what is connected. */
export default function AgentsPanel() {
  const { t } = useTranslation()
  const org = useOrg() as any
  const session = useLHSession() as any
  const token: string | undefined = session?.data?.tokens?.access_token
  const { canManageOrg } = useAdminStatus()
  const [agent, setAgent] = useState<Agent>('claude')

  // Admins see everyone's connected apps, others their own.
  const scope = canManageOrg ? 'org' : 'mine'
  const ready = !!(org?.id && token)
  const settingsQ = useQuery({
    queryKey: ['org', org?.id, 'mcp', 'settings'],
    queryFn: () => getMCPSettings(org.id, token as string),
    enabled: ready,
    retry: false,
  })
  const connectionsQ = useQuery<MCPConnection[]>({
    queryKey: ['org', org?.id, 'mcp', 'connections', scope],
    queryFn: () => listMCPConnections(org.id, scope, token as string),
    enabled: ready,
    retry: false,
  })

  const settings = settingsQ.data
  const connections = Array.isArray(connectionsQ.data) ? connectionsQ.data : []
  const manageHref = getUriWithOrg(org?.slug ?? '', canManageOrg ? '/dash/developers/mcp' : '/account/ai-apps')
  const closed = settings && (!settings.server_enabled || !settings.enabled)

  return (
    <Panel as="section" aria-labelledby="integrations-agents" className="overflow-hidden">
      <div className="px-5 pt-5 sm:px-6 sm:pt-6 flex flex-col gap-4">
        <div>
          <h2 id="integrations-agents" className="text-base font-semibold text-neutral-900">
            {t('dashboard.integrations.agents.title')}
          </h2>
          <p className="mt-0.5 text-sm text-neutral-500 max-w-2xl">{t('dashboard.integrations.agents.description')}</p>
        </div>
        {!closed && <AgentPicker value={agent} onChange={setAgent} />}
      </div>

      {closed ? (
        <div className="p-5 sm:p-6 flex flex-wrap items-center gap-3">
          <p className="flex-1 min-w-60 flex items-start gap-2 text-sm text-neutral-600">
            <Warning size={16} weight="fill" className="text-amber-500 shrink-0 mt-0.5" />
            {t(settings.server_enabled ? 'dashboard.mcp.org_disabled' : 'dashboard.mcp.server_disabled')}
          </p>
          {canManageOrg && settings.server_enabled && (
            <Link href={manageHref} className={buttonClass('primary', 'sm')}>
              {t('dashboard.integrations.agents.turn_on')}
            </Link>
          )}
        </div>
      ) : (
        <div className="p-5 sm:p-6 grid grid-cols-1 @2xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)] gap-x-10 gap-y-7">
          <AgentSteps agent={agent} url={settings?.mcp_url ?? ''} />
          <div className="flex flex-col gap-5 min-w-0">
            {settings ? (
              <MonoField label={t('dashboard.integrations.agents.address')} value={settings.mcp_url} />
            ) : settingsQ.isError ? (
              <p className="text-sm text-neutral-500">{t('dashboard.integrations.agents.address_error')}</p>
            ) : (
              <Skeleton className="h-16 w-full" />
            )}
            <div className="flex flex-col gap-2.5">
              <Eyebrow as="h3">{t('dashboard.integrations.agents.can_title')}</Eyebrow>
              <ul className="flex flex-col gap-2 text-sm text-neutral-700">
                <Can icon={<Eye size={15} />}>{t('dashboard.integrations.agents.can_read')}</Can>
                <Can icon={<PencilSimple size={15} />}>{t('dashboard.integrations.agents.can_write')}</Can>
                {canManageOrg && <Can icon={<GearSix size={15} />}>{t('dashboard.integrations.agents.can_admin')}</Can>}
              </ul>
              <p className="text-xs text-neutral-500 leading-relaxed">{t('dashboard.integrations.agents.role_note')}</p>
            </div>
          </div>
        </div>
      )}

      <Connected
        connections={connections}
        loading={connectionsQ.isLoading}
        everyone={scope === 'org'}
        manageHref={manageHref}
        hidden={connectionsQ.isError || (!!closed && connections.length === 0)}
      />
    </Panel>
  )
}

function Can({ icon, children }: { icon: React.ReactNode; children: React.ReactNode }) {
  return (
    <li className="flex items-start gap-2.5">
      <span className="mt-0.5 text-neutral-400 shrink-0">{icon}</span>
      {children}
    </li>
  )
}

function Connected({
  connections,
  loading,
  everyone,
  manageHref,
  hidden,
}: {
  connections: MCPConnection[]
  loading: boolean
  everyone: boolean
  manageHref: string
  hidden: boolean
}) {
  const { t, i18n } = useTranslation()
  if (hidden) return null

  if (loading || connections.length === 0) {
    return (
      <div className="border-t border-neutral-100 px-5 sm:px-6 py-3.5 text-sm text-neutral-500">
        {loading ? <Skeleton className="h-5 w-48" /> : t('dashboard.integrations.agents.none')}
      </div>
    )
  }

  const detail = (c: MCPConnection) => {
    const who = [c.user?.first_name, c.user?.last_name].filter(Boolean).join(' ') || c.user?.username
    const used = c.last_used_at ? formatRelative(new Date(c.last_used_at * 1000).toISOString(), i18n.language) : null
    return [
      everyone && who ? t('dashboard.mcp.connected_by', { name: who }) : null,
      used ? t('dashboard.integrations.agents.used', { when: used }) : t('dashboard.integrations.agents.never_used'),
    ]
      .filter(Boolean)
      .join(' · ')
  }

  return (
    <div className="border-t border-neutral-100">
      <div className="px-5 sm:px-6 pt-4 pb-1 flex items-center justify-between gap-3">
        <h3 className="flex items-center gap-2 text-sm font-semibold text-neutral-900">
          <StatusDot status="success" />
          {t('dashboard.integrations.agents.connected', { count: connections.length })}
        </h3>
        <Link href={manageHref} className={buttonClass('ghost', 'sm')}>
          {t(connections.length > SHOWN ? 'dashboard.integrations.actions.see_all' : 'dashboard.integrations.actions.manage')}
        </Link>
      </div>
      <ul className="px-5 sm:px-6 pb-4 grid grid-cols-1 @xl:grid-cols-2 gap-x-10">
        {connections.slice(0, SHOWN).map((c) => (
          <li key={c.grant_uuid} className="flex items-center gap-3 py-2 min-w-0">
            <LogoTile>
              <AgentMark agent={agentFromClientName(c.client_name || '')} size={20} />
            </LogoTile>
            <div className="min-w-0">
              <p className="text-sm font-medium text-neutral-900 truncate">{c.client_name}</p>
              <p className="text-xs text-neutral-500 truncate first-letter:uppercase">{detail(c)}</p>
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}
