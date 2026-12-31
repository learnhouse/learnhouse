'use client'
import React from 'react'
import dynamic from 'next/dynamic'
import { useRouter } from 'next/navigation'
import { useOrg } from '@components/Contexts/OrgContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import useAIFeature from '@components/Hooks/useAIFeature'
import { getUriWithOrg } from '@services/config/config'
import { COURSE_START_PATH, useCourseStartEnabled } from '@ee/components/Courses/courseStart'

const AICourseCreationModal = dynamic(() => import('@ee/components/Objects/Modals/Course/Create/AICourse/AICourseCreationModal'), { ssr: false })

/** Whether the org may create courses with AI, and whether it turned that off. */
export function useAICourseAccess(): { canUse: boolean; turnedOff: boolean } {
  const org = useOrg() as any
  const ai = org?.config?.config?.resolved_features?.ai
  const creatorOn = useAIFeature('course_builder')
  const startOn = useCourseStartEnabled()
  const on = creatorOn && startOn
  return { canUse: ai?.enabled === true && on, turnedOff: ai?.available !== false && !on }
}

/** Creating a course with AI: the AI course creator (render ``modal`` for
 *  it), or the page an edition starts courses on. */
export function useAICourse(onClose: () => void) {
  const router = useRouter()
  const org = useOrg() as any
  const session = useLHSession() as any
  const [open, setOpen] = React.useState(false)

  const start = () => {
    if (COURSE_START_PATH) router.push(getUriWithOrg(org?.slug, COURSE_START_PATH))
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
