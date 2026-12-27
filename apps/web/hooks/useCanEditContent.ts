import { useCallback } from 'react'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useOrg } from '@components/Contexts/OrgContext'
import { canEditContent, type ContentKind } from '@/lib/rbac/canEditContent'

/** `canEditContent` for the signed-in person in the current organization. */
export function useCanEditContent(kind: ContentKind) {
  const data = (useLHSession() as any)?.data
  const orgUuid = (useOrg() as any)?.org_uuid
  return useCallback(
    (item: Parameters<typeof canEditContent>[3]) => canEditContent(data, orgUuid, kind, item),
    [data, orgUuid, kind]
  )
}
