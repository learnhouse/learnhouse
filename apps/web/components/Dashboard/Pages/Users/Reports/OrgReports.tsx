'use client'
import React from 'react'
import Link from 'next/link'
import dayjs from 'dayjs'
import relativeTime from 'dayjs/plugin/relativeTime'
import toast from 'react-hot-toast'
import { useTranslation } from 'react-i18next'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowSquareOut, Check, Flag, ShieldWarning, Trash, X } from '@phosphor-icons/react'
import { useOrg } from '@components/Contexts/OrgContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import useAdminStatus from '@components/Hooks/useAdminStatus'
import { Button, Chip, EmptyState, SegmentedControl, type ChipTone } from '@components/Dashboard/Shared/DashKit/DashKit'
import ConfirmationModal from '@components/Objects/StyledElements/ConfirmationModal/ConfirmationModal'
import { getUriWithOrg } from '@services/config/config'
import { queryKeys } from '@/lib/query/keys'
import {
  decideReport,
  getReports,
  type ReportDecision,
  type ReportItem,
  type ReportPerson,
  type ReportReason,
  type ReportStatus,
} from '@services/moderation/reports'

dayjs.extend(relativeTime)

const PAGE_SIZE = 20
const STATUSES: ReportStatus[] = ['open', 'resolved', 'dismissed']
const REASON_TONE: Record<ReportReason, ChipTone> = {
  spam: 'amber',
  harassment: 'rose',
  hate: 'rose',
  sexual: 'rose',
  violence: 'rose',
  self_harm: 'violet',
  other: 'neutral',
}
const K = 'dashboard.users.settings.reports'

/**
 * Users → Reports. What members reported (discussions, replies, messages and
 * people) for the org's admins to resolve, remove or dismiss. Closing one
 * report closes every open report on the same thing, server-side.
 */
export default function OrgReports() {
  const { t } = useTranslation()
  const org = useOrg() as { id?: number; slug?: string } | null
  const session = useLHSession() as any
  const token: string | undefined = session?.data?.tokens?.access_token
  const { canManageOrg, loading: rolesLoading } = useAdminStatus()
  const queryClient = useQueryClient()
  const [status, setStatus] = React.useState<ReportStatus>('open')
  const [page, setPage] = React.useState(1)
  const [busy, setBusy] = React.useState<string | null>(null)
  const orgId = org?.id ?? 0

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: [...queryKeys.org.reports(orgId), status, page] as const,
    queryFn: () => getReports(orgId, status, page, PAGE_SIZE, token as string),
    enabled: !!orgId && !!token && canManageOrg,
  })

  const decide = async (report: ReportItem, decision: ReportDecision) => {
    setBusy(report.report_uuid)
    try {
      await decideReport(report.report_uuid, decision, token as string)
      toast.success(
        decision.remove_content ? t(`${K}.toast.removed`) : t(`${K}.toast.${decision.status}`)
      )
      await queryClient.invalidateQueries({ queryKey: queryKeys.org.reports(orgId) })
    } catch {
      toast.error(t(`${K}.toast.error`))
    } finally {
      setBusy(null)
    }
  }

  if (!rolesLoading && !canManageOrg) {
    return (
      <div className="bg-white rounded-2xl nice-shadow">
        <EmptyState icon={<ShieldWarning size={22} />} title={t(`${K}.not_admin_title`)} description={t(`${K}.not_admin_body`)} />
      </div>
    )
  }

  const items = data?.items ?? []
  const pages = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE))

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SegmentedControl
          ariaLabel={t(`${K}.filter_label`)}
          value={status}
          onChange={(next) => {
            setStatus(next)
            setPage(1)
          }}
          options={STATUSES.map((key) => ({
            key,
            label: t(`${K}.status.${key}`),
            count: key === status && data ? data.total : undefined,
          }))}
        />
      </div>

      {isLoading || rolesLoading ? (
        <div className="bg-white nice-shadow rounded-2xl divide-y divide-neutral-100 animate-pulse" aria-busy="true">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="px-5 py-4 space-y-2">
              <div className="h-4 w-40 rounded bg-neutral-100" />
              <div className="h-3 w-full max-w-md rounded bg-neutral-100/70" />
            </div>
          ))}
        </div>
      ) : isError ? (
        <div className="bg-white rounded-2xl nice-shadow">
          <EmptyState
            icon={<ShieldWarning size={22} />}
            title={t(`${K}.error_title`)}
            action={
              <Button size="sm" onClick={() => refetch()}>
                {t(`${K}.retry`)}
              </Button>
            }
          />
        </div>
      ) : items.length === 0 ? (
        <div className="bg-white rounded-2xl nice-shadow">
          <EmptyState
            icon={<Flag size={22} />}
            title={t(status === 'open' ? `${K}.empty_open_title` : `${K}.empty_closed_title`)}
            description={status === 'open' ? t(`${K}.empty_open_body`) : undefined}
          />
        </div>
      ) : (
        <ul className="bg-white nice-shadow rounded-2xl divide-y divide-neutral-100">
          {items.map((report) => (
            <ReportRow
              key={report.report_uuid}
              report={report}
              orgslug={org?.slug ?? ''}
              busy={busy === report.report_uuid}
              disabled={busy !== null}
              onDecide={(decision) => decide(report, decision)}
            />
          ))}
        </ul>
      )}

      {pages > 1 && (
        <div className="flex items-center justify-end gap-2 text-sm text-neutral-500">
          <span className="tabular-nums">{t(`${K}.page_of`, { page, pages })}</span>
          <Button size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            {t(`${K}.previous`)}
          </Button>
          <Button size="sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>
            {t(`${K}.next`)}
          </Button>
        </div>
      )}
    </div>
  )
}

function personName(person: ReportPerson | null, fallback: string) {
  if (!person) return fallback
  const full = `${person.first_name ?? ''} ${person.last_name ?? ''}`.trim()
  return full ? `${full} (@${person.username})` : `@${person.username}`
}

function ReportRow({
  report,
  orgslug,
  busy,
  disabled,
  onDecide,
}: {
  report: ReportItem
  orgslug: string
  busy: boolean
  disabled: boolean
  onDecide: React.Dispatch<ReportDecision>
}) {
  const { t } = useTranslation()
  const { community_uuid, discussion_uuid } = report.context ?? {}
  const discussionHref =
    community_uuid && discussion_uuid
      ? getUriWithOrg(
          orgslug,
          `/community/${community_uuid.replace('community_', '')}/discussion/${discussion_uuid.replace('discussion_', '')}`
        )
      : null
  const unknown = t(`${K}.unknown_user`)
  const isOpen = report.status === 'open'

  return (
    <li className="px-4 sm:px-5 py-4 flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Chip tone={REASON_TONE[report.reason] ?? 'neutral'}>{t(`${K}.reasons.${report.reason}`)}</Chip>
        <Chip>{t(`${K}.targets.${report.target_type}`)}</Chip>
        {isOpen && report.report_count > 1 && (
          <Chip tone="sky">{t(`${K}.open_count`, { count: report.report_count })}</Chip>
        )}
        {!isOpen && (
          <Chip tone={report.status === 'resolved' ? 'emerald' : 'neutral'}>{t(`${K}.status.${report.status}`)}</Chip>
        )}
        <span className="ms-auto text-xs text-neutral-400" title={report.creation_date}>
          {dayjs(report.creation_date).fromNow()}
        </span>
      </div>

      {report.content_snapshot ? (
        <blockquote className="text-sm text-neutral-700 whitespace-pre-wrap break-words line-clamp-6 border-s-2 border-neutral-200 ps-3">
          {report.content_snapshot}
        </blockquote>
      ) : (
        <p className="text-sm text-neutral-500 italic">
          {t(report.target_type === 'user' ? `${K}.about_person` : `${K}.no_snapshot`)}
        </p>
      )}

      {report.details && (
        <p className="text-sm text-neutral-600">
          <span className="font-semibold text-neutral-800">{t(`${K}.details`)}</span> {report.details}
        </p>
      )}

      <dl className="grid gap-1 text-xs text-neutral-500 sm:grid-cols-2">
        <div className="min-w-0 truncate">
          <dt className="inline font-semibold text-neutral-700">{t(`${K}.reported_user`)}</dt>{' '}
          <dd className="inline">{personName(report.target_user, unknown)}</dd>
        </div>
        <div className="min-w-0 truncate">
          <dt className="inline font-semibold text-neutral-700">{t(`${K}.reporter`)}</dt>{' '}
          <dd className="inline">{personName(report.reporter, unknown)}</dd>
        </div>
      </dl>

      {!isOpen && report.resolution_note && (
        <p className="text-xs text-neutral-500">
          <span className="font-semibold text-neutral-700">{t(`${K}.note`)}</span> {report.resolution_note}
        </p>
      )}

      {(isOpen || discussionHref) && (
        <div className="flex flex-wrap items-center gap-2">
          {discussionHref && (
            <Link
              href={discussionHref}
              target="_blank"
              className="inline-flex items-center gap-1 text-xs font-semibold text-neutral-600 hover:text-neutral-900 me-auto"
            >
              <ArrowSquareOut size={14} />
              {t(`${K}.view_discussion`)}
            </Link>
          )}
          {isOpen && (
            <div className="flex flex-wrap items-center gap-2 ms-auto">
              <Button size="sm" icon={<X size={14} />} disabled={disabled} onClick={() => onDecide({ status: 'dismissed' })}>
                {t(`${K}.actions.dismiss`)}
              </Button>
              <Button
                size="sm"
                icon={<Check size={14} />}
                loading={busy}
                disabled={disabled}
                onClick={() => onDecide({ status: 'resolved' })}
              >
                {t(`${K}.actions.resolve`)}
              </Button>
              {report.target_type !== 'user' && (
                <ConfirmationModal
                  status="warning"
                  dialogTitle={t(`${K}.remove_confirm_title`)}
                  confirmationMessage={t(`${K}.remove_confirm_body`)}
                  confirmationButtonText={t(`${K}.actions.remove`)}
                  functionToExecute={() => onDecide({ status: 'resolved', remove_content: true })}
                  dialogTrigger={
                    <Button size="sm" variant="danger" icon={<Trash size={14} />} disabled={disabled}>
                      {t(`${K}.actions.remove`)}
                    </Button>
                  }
                />
              )}
            </div>
          )}
        </div>
      )}
    </li>
  )
}
