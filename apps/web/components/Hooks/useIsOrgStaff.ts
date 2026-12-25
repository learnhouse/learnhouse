import { useLHSession } from '@components/Contexts/LHSessionContext'
import useAdminStatus from './useAdminStatus'

/** Admins and maintainers. The organization-wide areas (members, payments,
 *  newsletter, website, settings, developers) are theirs: the API refuses
 *  everyone else, so an instructor only sees the teaching side. */
export function useIsOrgStaff(): boolean {
  const session = useLHSession() as any
  const { canManageOrg, rights } = useAdminStatus()
  return canManageOrg || rights?.organizations?.action_read === true || session?.data?.user?.is_backoffice_staff === true
}
