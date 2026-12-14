import { getAPIUrl } from '@services/config/config'
import { RequestBodyWithAuthHeader, apiFetch, errorHandling } from '@services/utils/ts/requests'

// Reports members file on discussions, replies, messages and people, as the
// org's admins review them (API: /moderation/reports).

export type ReportStatus = 'open' | 'resolved' | 'dismissed'
export type ReportTargetType = 'discussion' | 'comment' | 'message' | 'user'
export type ReportReason = 'spam' | 'harassment' | 'hate' | 'sexual' | 'violence' | 'self_harm' | 'other'

export type ReportPerson = {
  user_uuid: string
  username: string
  first_name: string
  last_name: string
  avatar_image: string
}

export type ReportItem = {
  report_uuid: string
  status: ReportStatus
  reason: ReportReason
  details: string | null
  target_type: ReportTargetType
  target_uuid: string
  content_snapshot: string | null
  creation_date: string
  resolved_at: string | null
  resolution_note: string | null
  reporter: ReportPerson | null
  target_user: ReportPerson | null
  report_count: number
  context: { community_uuid?: string | null; discussion_uuid?: string | null }
}

export type ReportPage = { items: ReportItem[]; total: number }

export type ReportDecision = {
  status: Exclude<ReportStatus, 'open'>
  note?: string
  remove_content?: boolean
}

const base = () => `${getAPIUrl()}moderation/reports`

export const getReports = (orgId: number, status: ReportStatus, page: number, limit: number, token: string): Promise<ReportPage> =>
  apiFetch(`${base()}?${new URLSearchParams({ org_id: String(orgId), status, page: String(page), limit: String(limit) })}`, token)

export const decideReport = async (reportUuid: string, decision: ReportDecision, token: string): Promise<ReportItem> =>
  errorHandling(await fetch(`${base()}/${encodeURIComponent(reportUuid)}`, RequestBodyWithAuthHeader('PUT', decision, null, token)))
