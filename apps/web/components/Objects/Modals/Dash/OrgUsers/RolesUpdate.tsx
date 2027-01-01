'use client'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useOrg } from '@components/Contexts/OrgContext'
import FormLayout, {
  ButtonBlack,
  Flex,
  FormField,
  FormLabel,
} from '@components/Objects/StyledElements/Form/Form'
import * as Form from '@radix-ui/react-form'
import { FormMessage } from '@radix-ui/react-form'
import { updateUserRole } from '@services/organizations/orgs'
import { apiFetch } from '@services/utils/ts/requests'
import { getAPIUrl } from '@services/config/config'
import React, { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import toast from 'react-hot-toast'
import { BarLoader } from 'react-spinners'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { queryKeys } from '@/lib/query/keys'
import { getErrorMessage } from '@services/utils/ts/errorMessage'
import { useUpgradeModal } from '@components/Dashboard/Shared/PlanRestricted/UpgradeModalContext'

interface Props {
  user: any
  setRolesModal: any
  alreadyAssignedRole: any
}

function RolesUpdate(props: Props) {
  const { t } = useTranslation()
  const org = useOrg() as any
  const session = useLHSession() as any
  const access_token = session?.data?.tokens?.access_token;
  const queryClient = useQueryClient()
  const { handlePlanLimit } = useUpgradeModal()
  const [isSubmitting, setIsSubmitting] = React.useState(false)
  const [assignedRole, setAssignedRole] = React.useState(
    props.alreadyAssignedRole
  )
  const [error, setError] = React.useState(null) as any

  // Fetch available roles for the organization
  const { data: roles, error: rolesError } = useQuery({
    queryKey: queryKeys.org.roles(org?.id),
    queryFn: () => apiFetch(`${getAPIUrl()}roles/org/${org.id}`, access_token),
    enabled: !!(org?.id && access_token),
    staleTime: 60_000,
  })

  const handleAssignedRole = (event: React.ChangeEvent<any>) => {
    setError(null)
    setAssignedRole(event.target.value)
  }

  const handleSubmit = async (e: any) => {
    e.preventDefault()
    setIsSubmitting(true)
    const res = await updateUserRole(org.id, props.user.user.id, assignedRole,access_token)
    const toastId = toast.loading(t('roles.update_modal.updating'))
    if (res.status === 200) {
      await queryClient.invalidateQueries({ queryKey: queryKeys.org.users(org.id) })
      props.setRolesModal(false)
      toast.success(t('roles.update_modal.updated'), {id:toastId})
    } else {
      setIsSubmitting(false)
      // Promoting a user into an admin role can exceed the plan's admin-seat
      // cap → offer an upgrade instead of a dead-end error.
      if (handlePlanLimit(res, { source: 'user_role_change', feature: 'admin_seats', requiredPlan: 'standard' })) {
        toast.dismiss(toastId)
        props.setRolesModal(false)
      } else {
        setError(getErrorMessage(res.data?.detail, t('roles.update_modal.update_failed')))
        toast.error(t('roles.update_modal.update_failed'), {id:toastId})
      }
    }
  }

  useEffect(() => {}, [assignedRole])

  return (
    <div>
      <FormLayout onSubmit={handleSubmit}>
        <FormField name="course-visibility">
          {error ? (
            <div className="text-red-500 font-bold text-xs px-3 py-2 bg-red-100 rounded-md">
              {error}
            </div>
          ) : (
            ''
          )}
          <Flex className="items-baseline justify-between">
            <FormLabel>{t('roles.update_modal.roles')}</FormLabel>
            <FormMessage match="valueMissing">
              {t('roles.update_modal.choose_role')}
            </FormMessage>
          </Flex>
          <Form.Control asChild>
            <select
              onChange={handleAssignedRole}
              defaultValue={assignedRole}
              className="border border-gray-300 rounded-md p-2"
              required
              disabled={!roles || !!rolesError}
            >
              {!roles || rolesError ? (
                <option value="">{t('roles.update_modal.loading')}</option>
              ) : (
                <>
                  <option value="">{t('roles.update_modal.select')}</option>
                  {roles.map((role: any) => (
                    <option key={role.id} value={role.role_uuid || role.id}>
                      {role.name}
                    </option>
                  ))}
                </>
              )}
            </select>
          </Form.Control>
        </FormField>
        <div className="h-full"></div>
        <Flex className="mt-6 justify-end">
          <Form.Submit asChild>
            <ButtonBlack type="submit" className="mt-2.5">
              {isSubmitting ? (
                <BarLoader
                  cssOverride={{ borderRadius: 60 }}
                  width={60}
                  color="#ffffff"
                />
              ) : (
                t('roles.update_modal.submit')
              )}
            </ButtonBlack>
          </Form.Submit>
        </Flex>
      </FormLayout>
    </div>
  )
}

export default RolesUpdate
