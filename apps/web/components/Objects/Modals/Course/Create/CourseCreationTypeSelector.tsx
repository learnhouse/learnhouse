'use client'
import React from 'react'
import { PencilLine, Lock, UploadSimple } from '@phosphor-icons/react'
import { useTranslation } from 'react-i18next'
import PlanBadge from '@components/Dashboard/Shared/PlanRestricted/PlanBadge'
import { PlanLevel, isFeatureAvailable } from '@services/plans/plans'
import { AIMark } from '@components/Objects/AI/AIBrand'
import { useOrg } from '@components/Contexts/OrgContext'
import AIFeatureOffNotice from '@ee/components/Objects/AI/AIFeatureOffNotice'
import { useAICourseAccess } from './useAICourse'

interface CourseCreationTypeSelectorProps {
  onSelectType: (type: 'scratch' | 'ai' | 'migrate') => void
  currentPlan: PlanLevel
}

function CourseCreationTypeSelector({ onSelectType, currentPlan }: CourseCreationTypeSelectorProps) {
  const { t } = useTranslation()
  const org = useOrg() as any
  const rf = org?.config?.config?.resolved_features
  // Off in Settings > AI: the card stays, greyed, with a short note instead of an upsell.
  const { canUse: canUseAI, turnedOff } = useAICourseAccess()
  const withAI = isFeatureAvailable('ai')

  return (
    <div className="sm:min-w-[650px] py-2">
      <div className={`grid grid-cols-1 gap-3 sm:gap-4 ${withAI ? 'sm:grid-cols-3' : 'sm:grid-cols-2'}`}>
        {/* Start from scratch option */}
        <button
          onClick={() => onSelectType('scratch')}
          className="group flex flex-col items-center p-6 max-sm:p-4 rounded-xl border-2 border-gray-200 bg-white hover:border-black hover:shadow-lg transition-all duration-200"
        >
          <div className="w-14 h-14 rounded-full bg-gray-50 flex items-center justify-center mb-4 max-sm:mb-2 max-sm:w-11 max-sm:h-11 shrink-0 group-hover:bg-gray-100 transition-colors">
            <PencilLine size={28} className="text-gray-600" />
          </div>
          <h3 className="font-semibold text-gray-900 mb-1">
            {t('courses.create.from_scratch')}
          </h3>
          <p className="text-sm text-gray-500 text-center">
            {t('courses.create.from_scratch_description')}
          </p>
        </button>

        {/* Start with AI option */}
        {withAI && (
          <button
            data-testid="course-create-ai"
            onClick={() => canUseAI && onSelectType('ai')}
            disabled={!canUseAI}
            className={`group flex flex-col items-center p-6 max-sm:p-4 rounded-xl border-2 transition-all duration-200 ${
              canUseAI
                ? 'border-gray-200 bg-white hover:border-purple-500 hover:shadow-lg cursor-pointer'
                : 'border-gray-100 bg-gray-50 cursor-not-allowed opacity-60'
            }`}
          >
            {canUseAI ? (
              <AIMark size={56} alt="" className="mb-4 max-sm:mb-2 max-sm:!w-11 max-sm:!h-11" />
            ) : (
              <div className="w-14 h-14 rounded-full flex items-center justify-center mb-4 max-sm:mb-2 max-sm:w-11 max-sm:h-11 shrink-0 bg-gray-100">
                <Lock size={28} className="text-gray-400" />
              </div>
            )}
            <div className="flex items-center gap-2 mb-1">
              <h3 className={`font-semibold ${canUseAI ? 'text-gray-900' : 'text-gray-500'}`}>
                {t('courses.create.with_ai')}
              </h3>
              {!turnedOff && (
                <PlanBadge currentPlan={currentPlan} requiredPlan={(rf?.ai?.required_plan || 'standard') as PlanLevel} size="sm" feature="ai" />
              )}
            </div>
            {turnedOff && <AIFeatureOffNotice compact className="mb-1.5" />}
            <p className={`text-sm text-center ${canUseAI ? 'text-gray-500' : 'text-gray-400'}`}>
              {t('courses.create.with_ai_description')}
            </p>
          </button>
        )}

        {/* Start from existing content option */}
        <button
          onClick={() => onSelectType('migrate')}
          className="group flex flex-col items-center p-6 max-sm:p-4 rounded-xl border-2 border-gray-200 bg-white hover:border-black hover:shadow-lg transition-all duration-200"
        >
          <div className="w-14 h-14 rounded-full bg-emerald-50 flex items-center justify-center mb-4 max-sm:mb-2 max-sm:w-11 max-sm:h-11 shrink-0 group-hover:bg-emerald-100 transition-colors">
            <UploadSimple size={28} className="text-emerald-600" />
          </div>
          <h3 className="font-semibold text-gray-900 mb-1">
            {t('courses.create.from_existing')}
          </h3>
          <p className="text-sm text-gray-500 text-center">
            {t('courses.create.from_existing_description')}
          </p>
        </button>
      </div>
    </div>
  )
}

export default CourseCreationTypeSelector
