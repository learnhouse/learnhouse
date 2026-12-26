import React from 'react'
import { Browsers, PlayCircle, FileText, Backpack, MarkdownLogo, Globe, Package, Cube, VideoCamera, Lightning } from '@phosphor-icons/react'
import dynamic from 'next/dynamic'
import DynamicCanvaModal from './NewActivityModal/DynamicActivityModal'
import MarkdownModal from './NewActivityModal/MarkdownActivityModal'
import EmbedModal from './NewActivityModal/EmbedActivityModal'
import VideoModal from './NewActivityModal/VideoActivityModal'
import DocumentPdfModal from './NewActivityModal/DocumentActivityModal'
import Assignment from './NewActivityModal/AssignmentActivityModal'
import ResourceModal from '@ee/components/Objects/Modals/Activities/Create/NewActivityModal/ResourceActivityModal'
import { useOrg } from '@components/Contexts/OrgContext'
import { useTranslation } from 'react-i18next'
import { ModalChoice, ModalChoices, type ChoicePattern, type ChoiceTone } from '@components/Objects/StyledElements/Modal/ModalChoices'
import PlanBadge from '@components/Dashboard/Shared/PlanRestricted/PlanBadge'
import { useUpgradeModal } from '@components/Dashboard/Shared/PlanRestricted/UpgradeModalContext'
import { getOptionalFeatureState } from '@services/features/optionalFeatures'
import { getDeploymentMode } from '@services/config/config'
import type { PlanLevel } from '@services/plans/plans'
import { isFeatureAvailable } from '@services/plans/plans'

// Live sessions and SCORM authoring live in the Enterprise (ee) package (`@ee` resolves to a
// no-op stub in open-source builds); load it lazily (the card is also
// feature-gated, so it only appears when the feature is enabled).
const LiveSessionActivityModal = dynamic(() => import('@ee/components/LiveSessions/LiveSessionActivityModal'), { ssr: false })
const ScormActivityModal = dynamic(
  () => import('@ee/components/Modals/ScormActivityModal'),
  { ssr: false }
)
// Plays are Enterprise too (Pro plan and up on SaaS).
const PlayActivityModal = dynamic(() => import('@ee/components/Plays/course/PlayActivityModal'), { ssr: false })

export type ActivityTypeCard = {
  key: string
  icon: React.ElementType
  labelKey: string
  descriptionKey: string
  // Icon tile colors in the form's header.
  tone: string
  // The picker card.
  card: { tone: ChoiceTone; pattern: ChoicePattern; wide?: boolean }
  // English fallbacks while a type's strings are not in every locale yet.
  labelDefault?: string
  descriptionDefault?: string
}

// One line each, so the picker tells teachers what they get before they click.
export const activityTypes: ActivityTypeCard[] = [
  {
    key: 'dynamic',
    icon: Browsers,
    labelKey: 'dashboard.courses.structure.activity.types.dynamic_page',
    descriptionKey: 'dashboard.courses.editor.activity_types.dynamic',
    tone: 'bg-sky-50 text-sky-600',
    card: { tone: 'sky', pattern: 'dots', wide: true },
  },
  {
    key: 'video',
    icon: PlayCircle,
    labelKey: 'dashboard.courses.structure.activity.types.video',
    descriptionKey: 'dashboard.courses.editor.activity_types.video',
    tone: 'bg-violet-50 text-violet-600',
    card: { tone: 'violet', pattern: 'diagonal', wide: true },
  },
  {
    key: 'documentpdf',
    icon: FileText,
    labelKey: 'dashboard.courses.structure.activity.types.document',
    descriptionKey: 'dashboard.courses.editor.activity_types.document',
    tone: 'bg-emerald-50 text-emerald-600',
    card: { tone: 'emerald', pattern: 'ruled' },
  },
  {
    key: 'assignments',
    icon: Backpack,
    labelKey: 'dashboard.courses.structure.activity.types.assignments',
    descriptionKey: 'dashboard.courses.editor.activity_types.assignment',
    tone: 'bg-amber-50 text-amber-600',
    card: { tone: 'amber', pattern: 'checks' },
  },
  {
    key: 'markdown',
    icon: MarkdownLogo,
    labelKey: 'dashboard.courses.structure.activity.types.markdown',
    descriptionKey: 'dashboard.courses.editor.activity_types.markdown',
    tone: 'bg-rose-50 text-rose-600',
    card: { tone: 'rose', pattern: 'plus' },
  },
  {
    key: 'embed',
    icon: Globe,
    labelKey: 'dashboard.courses.structure.activity.types.embed',
    descriptionKey: 'dashboard.courses.editor.activity_types.embed',
    tone: 'bg-cyan-50 text-cyan-600',
    card: { tone: 'cyan', pattern: 'waves' },
  },
  {
    key: 'resource',
    icon: Cube,
    labelKey: 'dashboard.courses.structure.activity.types.resource',
    descriptionKey: 'dashboard.courses.editor.activity_types.resource',
    tone: 'bg-indigo-50 text-indigo-600',
    card: { tone: 'indigo', pattern: 'grid' },
  },
]

// Live session card, only shown when the org has live sessions enabled.
export const liveSessionActivityType: ActivityTypeCard = {
  key: 'livesession',
  icon: VideoCamera,
  labelKey: 'dashboard.courses.structure.activity.types.livesession',
  descriptionKey: 'dashboard.courses.editor.activity_types.livesession',
  tone: 'bg-red-50 text-red-600',
  card: { tone: 'red', pattern: 'rings' },
}

// SCORM authoring card, only shown when the org has the SCORM feature enabled.
export const scormActivityType: ActivityTypeCard = {
  key: 'scorm',
  icon: Package,
  labelKey: 'dashboard.courses.structure.activity.types.scorm',
  descriptionKey: 'dashboard.courses.editor.activity_types.scorm',
  tone: 'bg-blue-50 text-blue-600',
  card: { tone: 'blue', pattern: 'cubes' },
}

// Play card: a step-by-step play from the org's Plays, run inside the course.
// Shown when Plays are on; with a plan badge (and the upgrade prompt) when
// the plan doesn't include them.
export const playActivityType: ActivityTypeCard = {
  key: 'play',
  icon: Lightning,
  labelKey: 'play_activity.type_label',
  descriptionKey: 'play_activity.type_description',
  labelDefault: 'Play',
  descriptionDefault: 'A step-by-step play from your Plays, completed by passing it.',
  tone: 'bg-amber-50 text-amber-600',
  card: { tone: 'lime', pattern: 'zigzag' },
}

export function getActivityType(key: string): ActivityTypeCard | undefined {
  return [...activityTypes, liveSessionActivityType, scormActivityType, playActivityType].find((a) => a.key === key)
}

function NewActivityModal({
  closeModal,
  submitActivity,
  submitFileActivity,
  submitExternalVideo,
  chapterId,
  course,
  orgslug,
  selectedView,
  setSelectedView,
  onLiveSessionCreated,
  onPlayActivityCreated,
}: any) {
  const { t } = useTranslation()
  const org = useOrg() as any
  const { showUpgrade } = useUpgradeModal()
  const scormEnabled = org?.config?.config?.resolved_features?.scorm?.enabled === true

  const liveSessionsEnabled = org?.config?.config?.resolved_features?.live_sessions?.enabled === true
  const plays = getOptionalFeatureState(org?.config?.config?.resolved_features?.playgrounds)
  const playsLocked = plays.status === 'locked'
  // Plays is Enterprise code: OSS has no plan to upgrade to (getUpgradeUrl() is
  // null), so the card is hidden there like Live sessions and SCORM.
  const playsHidden = plays.status === 'off' || (playsLocked && getDeploymentMode() === 'oss')

  const visibleActivityTypes = [
    // A shared resource comes from the library.
    ...activityTypes.filter((a) => a.key !== 'resource' || isFeatureAvailable('folders')),
    ...(liveSessionsEnabled ? [liveSessionActivityType] : []),
    ...(scormEnabled ? [scormActivityType] : []),
    ...(!playsHidden ? [playActivityType] : []),
  ]

  return (
    <>
      {selectedView === 'home' && (
        <ModalChoices className="sm:grid-cols-4">
          {visibleActivityTypes.map((activity) => {
            const locked = activity.key === 'play' && playsLocked
            return (
              <ModalChoice
                key={activity.key}
                {...activity.card}
                icon={activity.icon}
                title={activity.labelDefault ? t(activity.labelKey, activity.labelDefault) : t(activity.labelKey)}
                description={activity.descriptionDefault ? t(activity.descriptionKey, activity.descriptionDefault) : t(activity.descriptionKey)}
                badge={
                  locked ? (
                    <PlanBadge currentPlan={'free' as PlanLevel} requiredPlan={(plays.upgradePlan ?? 'pro') as PlanLevel} alwaysShow />
                  ) : undefined
                }
                onClick={() =>
                  locked
                    ? showUpgrade({ source: 'new_activity_play', feature: 'playgrounds', requiredPlan: plays.upgradePlan ?? 'pro' })
                    : setSelectedView(activity.key)
                }
              />
            )
          })}
        </ModalChoices>
      )}

      {selectedView !== 'home' && (
        <div>
          {selectedView === 'dynamic' && (
            <DynamicCanvaModal
              submitActivity={submitActivity}
              chapterId={chapterId}
              course={course}
            />
          )}

          {selectedView === 'video' && (
            <VideoModal
              submitFileActivity={submitFileActivity}
              submitExternalVideo={submitExternalVideo}
              chapterId={chapterId}
              course={course}
            />
          )}

          {selectedView === 'documentpdf' && (
            <DocumentPdfModal
              submitFileActivity={submitFileActivity}
              chapterId={chapterId}
              course={course}
            />
          )}

          {selectedView === 'assignments' && (
            <Assignment
              submitActivity={submitActivity}
              chapterId={chapterId}
              course={course}
              closeModal={closeModal}
            />
          )}

          {selectedView === 'markdown' && (
            <MarkdownModal
              submitActivity={submitActivity}
              chapterId={chapterId}
              course={course}
            />
          )}

          {selectedView === 'embed' && (
            <EmbedModal
              submitActivity={submitActivity}
              chapterId={chapterId}
              course={course}
            />
          )}

          {selectedView === 'resource' && (
            <ResourceModal
              submitActivity={submitActivity}
              chapterId={chapterId}
              course={course}
              orgslug={orgslug}
            />
          )}

          {selectedView === 'livesession' && (
            <LiveSessionActivityModal
              chapterId={chapterId}
              course={course}
              onCreated={onLiveSessionCreated ?? closeModal}
            />
          )}

          {selectedView === 'play' && !playsLocked && (
            <PlayActivityModal
              course={course}
              chapterId={chapterId}
              onCreated={onPlayActivityCreated ?? closeModal}
            />
          )}

          {selectedView === 'scorm' && (
            <ScormActivityModal
              course={course}
              chapterId={chapterId}
              closeModal={closeModal}
              onImportComplete={closeModal}
            />
          )}
        </div>
      )}
    </>
  )
}

export default NewActivityModal
