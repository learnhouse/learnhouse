'use client'
import { useEffect } from 'react'
import { useOrg } from '@components/Contexts/OrgContext'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useCourse } from '@components/Contexts/CourseContext'
import { forgetCourse, recordCourseVisit } from '@/lib/dash/recentCourses'

/** Puts the course being edited at the top of the sidebar's recent courses. */
export function RecordCourseVisit() {
  const orgId = (useOrg() as any)?.id
  const userId = (useLHSession() as any)?.data?.user?.id
  const course = (useCourse() as any)?.courseStructure
  const { course_uuid, name, thumbnail_image } = course ?? {}
  useEffect(() => {
    recordCourseVisit(orgId, userId, { course_uuid, name, thumbnail_image })
  }, [orgId, userId, course_uuid, name, thumbnail_image])
  return null
}

/** Takes out a course that no longer exists. */
export function ForgetCourse({ courseUuid }: { courseUuid: string }) {
  const orgId = (useOrg() as any)?.id
  const userId = (useLHSession() as any)?.data?.user?.id
  useEffect(() => forgetCourse(orgId, userId, courseUuid), [orgId, userId, courseUuid])
  return null
}
