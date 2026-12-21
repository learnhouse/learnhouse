'use client'
import React from 'react'
import dynamic from 'next/dynamic'
import { useRouter } from 'next/navigation'
import { useOrg } from '@components/Contexts/OrgContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import useAIFeature from '@components/Hooks/useAIFeature'
import { getUriWithOrg } from '@services/config/config'
import { COURSES_START_IN_ATLAS, COURSE_START_PATH } from '@ee/components/Atlas/courseStart'

const AICourseCreationModal = dynamic(() => import('./AICourse/AICourseCreationModal'), { ssr: false })

/** Whether the org may create courses with AI, and whether it turned that off. */
export function useAICourseAccess(): { canUse: boolean; turnedOff: boolean } {
  const org = useOrg() as any
  const ai = org?.config?.config?.resolved_features?.ai
  const creatorOn = useAIFeature('course_builder')
  const atlasOn = useAIFeature('atlas')
  const on = creatorOn && (atlasOn || !COURSES_START_IN_ATLAS)
  return { canUse: ai?.enabled === true && on, turnedOff: ai?.available !== false && !on }
}

/** Creating a course with AI: a trip to Atlas, or the AI course creator where
 *  there is no Atlas (render ``modal`` for it). */
export function useAICourse(onClose: () => void) {
  const router = useRouter()
  const org = useOrg() as any
  const session = useLHSession() as any
  const [open, setOpen] = React.useState(false)

  const start = () => {
    if (COURSES_START_IN_ATLAS) router.push(getUriWithOrg(org?.slug, COURSE_START_PATH))
    else setOpen(true)
  }
  const modal =
    open && org?.id ? (
      <AICourseCreationModal
        isOpen
        onClose={() => {
          setOpen(false)
          onClose()
        }}
        orgId={org.id}
        orgslug={org.slug}
        accessToken={session?.data?.tokens?.access_token}
      />
    ) : null
  return { start, modal }
}
