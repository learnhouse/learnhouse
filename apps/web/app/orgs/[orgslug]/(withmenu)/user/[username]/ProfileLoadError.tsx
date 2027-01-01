'use client'
import { useTranslation } from 'react-i18next'

export default function ProfileLoadError() {
  const { t } = useTranslation()
  return (
    <div className="max-w-6xl mx-auto px-4 py-8">
      <div className="bg-white rounded-2xl nice-shadow p-6">
        <p className="text-sm text-rose-600">{t('user.profile.load_error')}</p>
      </div>
    </div>
  )
}
