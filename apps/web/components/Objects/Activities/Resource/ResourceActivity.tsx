'use client'
import React from 'react'
import { useTranslation } from 'react-i18next'
import { WarningCircle, SquaresFour, Microphone, Lightning, GraduationCap, ArrowSquareOut, Garage } from '@phosphor-icons/react'
import { isEmbedKind, resourceFrameUrl, resourceLinkUrl, type ResourceKind } from '@/lib/library/resourceEmbed'
import ResourceFrame from '@components/Objects/Activities/Resource/ResourceFrame'

const KIND_META: Partial<Record<ResourceKind, { labelKey: string; icon: any; color: string }>> = {
  course: { labelKey: 'activities.resource.kind_course', icon: GraduationCap, color: 'text-blue-500' },
  podcast: { labelKey: 'activities.resource.kind_podcast', icon: Microphone, color: 'text-violet-500' },
  community: { labelKey: 'activities.resource.kind_community', icon: Garage, color: 'text-emerald-500' },
  board: { labelKey: 'activities.resource.kind_board', icon: SquaresFour, color: 'text-indigo-500' },
  playground: { labelKey: 'activities.resource.kind_playground', icon: Lightning, color: 'text-amber-500' },
}

interface ResourceActivityProps {
  activity: any
  orgslug: string
  style?: React.CSSProperties
}

function ResourceActivity({ activity, orgslug, style }: ResourceActivityProps) {
  const { t } = useTranslation()
  const [unavailable, setUnavailable] = React.useState(false)
  const kind = (activity.content?.resource_type || '') as ResourceKind
  const resourceUuid = activity.content?.resource_uuid || ''
  const meta = KIND_META[kind]
  const frameUrl = meta ? resourceFrameUrl(kind, resourceUuid, orgslug) : null
  const linkUrl = meta ? resourceLinkUrl(kind, resourceUuid, orgslug) : null

  if (!meta || !frameUrl) {
    return (
      <div className="flex flex-col items-center justify-center py-20 gap-4">
        <WarningCircle size={40} className="text-red-400" />
        <p className="text-sm text-gray-600">{t('activities.resource.no_resource')}</p>
      </div>
    )
  }

  const Icon = meta.icon

  return (
    <div className="w-full px-0 py-1 sm:px-6 sm:py-6" style={style}>
      <div className="mb-3 sm:mb-4 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Icon size={20} weight="duotone" className={`${meta.color} flex-shrink-0`} />
          <span className="text-sm font-medium text-gray-600">{t(meta.labelKey)}</span>
        </div>
        {linkUrl && (
          <a
            href={linkUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-gray-500 hover:text-gray-800 transition-colors max-md:h-11 max-md:px-4 max-md:-me-1 max-md:rounded-full max-md:bg-gray-100 max-md:text-sm max-md:text-gray-700"
          >
            <ArrowSquareOut size={14} />
            {t('activities.resource.open')}
          </a>
        )}
      </div>

      {/* Plays and podcasts size themselves to what they show. Whole pages get
          most of the screen, leaving room on a phone to scroll past (dvh tracks
          the collapsing browser toolbars). */}
      {unavailable ? (
        // The embed has nothing to show here (private, deleted...): the link above still opens it.
        <div className="flex items-center gap-3 rounded-xl bg-white px-4 py-3 nice-shadow">
          <Icon size={22} className="flex-shrink-0 text-gray-400" />
          <p className="truncate text-sm font-semibold text-gray-900">{activity.name}</p>
        </div>
      ) : (
        <ResourceFrame
          key={frameUrl}
          src={frameUrl}
          title={activity.name}
          autoHeight={isEmbedKind(kind)}
          className="h-[75vh] min-h-[480px] max-md:h-[72dvh] max-md:min-h-[420px]"
          onUnavailable={() => setUnavailable(true)}
        />
      )}
    </div>
  )
}

export default ResourceActivity
