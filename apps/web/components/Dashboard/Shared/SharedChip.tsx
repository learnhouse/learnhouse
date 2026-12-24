'use client'
import { useTranslation } from 'react-i18next'
import { UsersThree } from '@phosphor-icons/react'
import { Chip } from '@components/Dashboard/Shared/DashKit/DashKit'

/** Marks someone else's course or podcast that a user group put in this list. */
export default function SharedChip() {
  const { t } = useTranslation()
  return (
    <Chip tone="sky" icon={<UsersThree size={12} />}>
      {t('dashboard.shared')}
    </Chip>
  )
}
