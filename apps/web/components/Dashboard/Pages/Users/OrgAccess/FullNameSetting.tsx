'use client'
import React from 'react'
import toast from 'react-hot-toast'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { IdentificationCard } from '@phosphor-icons/react'
import { useOrg } from '@components/Contexts/OrgContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import useAdminStatus from '@components/Hooks/useAdminStatus'
import { SectionCard } from '@components/Dashboard/Shared/DashKit/DashKit'
import { Switch } from '@components/ui/switch'
import { readRequireFullName, updateOrgSignupFieldsConfig } from '@services/settings/org'
import { revalidateTags } from '@services/utils/ts/requests'
import { queryKeys } from '@/lib/query/keys'

/** Ask every member for a first and a last name (certificates print both). */
export default function FullNameSetting() {
  const { t } = useTranslation()
  const org = useOrg() as any
  const session = useLHSession() as any
  const queryClient = useQueryClient()
  const { rights } = useAdminStatus()
  const [saving, setSaving] = React.useState(false)
  // Shows a change at once, and survives the org payload being briefly stale after it.
  const [override, setOverride] = React.useState<boolean | null>(null)

  async function change(value: boolean) {
    const previous = override
    setOverride(value)
    setSaving(true)
    try {
      await updateOrgSignupFieldsConfig(org.id, { require_full_name: value }, session?.data?.tokens?.access_token)
      await revalidateTags(['organizations'], org.slug)
      queryClient.invalidateQueries({ queryKey: queryKeys.org.detail(org.slug) })
      toast.success(t('dashboard.users.signup_fields.saved'))
    } catch {
      setOverride(previous)
      toast.error(t('dashboard.users.signup_fields.save_error'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <SectionCard
      icon={<IdentificationCard size={18} />}
      title={t('dashboard.users.signup_fields.full_name_title')}
      description={t('dashboard.users.signup_fields.full_name_description')}
      actions={
        <Switch
          checked={override ?? readRequireFullName(org)}
          disabled={saving || rights?.organizations?.action_update !== true}
          onCheckedChange={change}
          aria-label={t('dashboard.users.signup_fields.full_name_title')}
        />
      }
    />
  )
}
