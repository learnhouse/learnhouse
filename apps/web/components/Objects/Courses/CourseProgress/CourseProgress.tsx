import React, { useState, useEffect } from 'react'
import { Check, Square, ArrowRight, Folder, FileText, Video, Layers, BookOpenCheck, Package, Puzzle, Globe, Radio, Zap } from 'lucide-react'
import { MarkdownLogo } from '@phosphor-icons/react'
import { getUriWithOrg } from '@services/config/config'
import Link from 'next/link'
import { useTranslation } from 'react-i18next'
import Modal from '@components/Objects/StyledElements/Modal/Modal'
import { ChapterEmoji, ItemEmoji } from '@components/Objects/Courses/ChapterEmoji/ChapterEmoji'

interface CourseProgressProps {
  course: any
  orgslug: string
  isOpen: boolean
  onClose: () => void
  trailData: any
}

const CourseProgress: React.FC<CourseProgressProps> = ({ course, orgslug, isOpen, onClose, trailData }) => {
  const { t } = useTranslation()
  const [completedActivities, setCompletedActivities] = useState(0)
  const [totalActivities, setTotalActivities] = useState(0)

  useEffect(() => {
    let total = 0
    let completed = 0

    ;(course.chapters ?? []).forEach((chapter: any) => {
      (chapter.activities ?? []).forEach((activity: any) => {
        total++
        if (isActivityDone(activity)) {
          completed++
        }
      })
    })

    setTotalActivities(total)
    setCompletedActivities(completed)
  }, [course])

  const isActivityDone = (activity: any) => {
    const cleanCourseUuid = course.course_uuid?.replace('course_', '');
    const run = trailData?.runs?.find(
      (run: any) => {
        const cleanRunCourseUuid = run.course?.course_uuid?.replace('course_', '');
        return cleanRunCourseUuid === cleanCourseUuid;
      }
    );
    if (run) {
      return run.steps.find((step: any) => step.activity_id === activity.id)
    }
    return false
  }

  const getActivityTypeIcon = (activityType: string, activitySubType?: string) => {
    if (activitySubType === 'SUBTYPE_DYNAMIC_MARKDOWN') return <MarkdownLogo size={16} className="text-gray-400" />
    if (activitySubType === 'SUBTYPE_DYNAMIC_EMBED') return <Globe size={16} className="text-gray-400" />
    switch (activityType) {
      case 'TYPE_VIDEO':
        return <Video size={16} className="text-gray-400" />
      case 'TYPE_DOCUMENT':
        return <FileText size={16} className="text-gray-400" />
      case 'TYPE_DYNAMIC':
        return <Layers size={16} className="text-gray-400" />
      case 'TYPE_ASSIGNMENT':
        return <BookOpenCheck size={16} className="text-gray-400" />
      case 'TYPE_SCORM':
        return <Package size={16} className="text-gray-400" />
      case 'TYPE_LIVE_SESSION':
        return <Radio size={16} className="text-gray-400" />
      case 'TYPE_PLAY':
        return <Zap size={16} className="text-gray-400" />
      case 'TYPE_CUSTOM':
        return <Puzzle size={16} className="text-gray-400" />
      default:
        return <FileText size={16} className="text-gray-400" />
    }
  }

  const dialogContent = (
    <div className="space-y-4">
      {(course.chapters ?? []).map((chapter: any) => (
        <div key={chapter.chapter_uuid} className="bg-gray-50 rounded-lg overflow-hidden">
          <div className="px-4 py-3 bg-gray-100 font-semibold text-gray-700 flex items-center space-x-2">
            <Folder size={16} className="text-gray-400" />
            <span><ChapterEmoji chapter={chapter} />{chapter.name}</span>
          </div>
          <div className="divide-y divide-gray-100">
            {(chapter.activities ?? []).map((activity: any) => {
              const activityId = activity.activity_uuid.replace('activity_', '')
              const courseId = course.course_uuid.replace('course_', '')
              return (
                <Link
                  key={activity.activity_uuid}
                  href={getUriWithOrg(orgslug, '') + `/course/${courseId}/activity/${activityId}`}
                >
                  <div className="px-4 py-3 hover:bg-gray-100 transition-colors flex items-center group">
                    <div className="flex items-center space-x-3 flex-1">
                      {isActivityDone(activity) ? (
                        <div className="relative">
                          <Square size={18} className="stroke-[2] text-teal-600" />
                          <Check size={18} className="stroke-[2.5] text-teal-600 absolute top-0 start-0" />
                        </div>
                      ) : (
                        <Square size={18} className="stroke-[2] text-gray-300" />
                      )}
                      <div className="flex items-center space-x-2">
                        <ItemEmoji
                          item={activity}
                          className="w-4 text-center"
                          fallback={getActivityTypeIcon(activity.activity_type, activity.activity_sub_type)}
                        />
                        <span className="text-gray-700 group-hover:text-gray-900">
                          {activity.name}
                        </span>
                      </div>
                    </div>
                    <ArrowRight size={16} className="text-gray-400 group-hover:text-gray-600" />
                  </div>
                </Link>
              )
            })}
          </div>
        </div>
      ))}
    </div>
  )

  return (
    <Modal
      isDialogOpen={isOpen}
      onOpenChange={onClose}
      dialogContent={dialogContent}
      dialogTitle={t('course.progress_dialog.title')}
      dialogDescription={t('course.progress_dialog.activities_completed', { completed: completedActivities, total: totalActivities })}
      minWidth="md"
    />
  )
}

export default CourseProgress 