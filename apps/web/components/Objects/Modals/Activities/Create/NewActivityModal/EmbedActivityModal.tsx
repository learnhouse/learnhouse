import React, { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { INPUT } from '@components/Dashboard/Shared/DashKit/DashKit'
import { ActivityField, ModalFormActions, useModalFormId } from '../../activityFormKit'
import { ItemEmojiButton } from '@components/Dashboard/Pages/Course/EditCourseStructure/DraggableElements/ChapterEmojiButton'

function EmbedActivityModal({ submitActivity, chapterId, course }: any) {
  const { t } = useTranslation()
  const formId = useModalFormId()
  const [activityName, setActivityName] = useState('')
  const [emoji, setEmoji] = useState('')
  const [embedUrl, setEmbedUrl] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (isSubmitting) return
    setIsSubmitting(true)
    try {
      await submitActivity({
        name: activityName.trim(),
        chapter_id: chapterId,
        activity_type: 'TYPE_DYNAMIC',
        activity_sub_type: 'SUBTYPE_DYNAMIC_EMBED',
        content: { embed_url: embedUrl.trim() },
        published_version: 1,
        version: 1,
        course_id: course.id,
        ...(emoji ? { extra_metadata: { emoji } } : {}),
      })
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <form id={formId} onSubmit={handleSubmit} className="space-y-4">
      <ActivityField label={t('activities.modal.activity_name')} htmlFor="embed-activity-name">
        <div className="flex items-center gap-2">
          <ItemEmojiButton emoji={emoji} onChange={setEmoji} />
          <input
            id="embed-activity-name"
            autoFocus
            value={activityName}
            onChange={(e) => setActivityName(e.target.value)}
            type="text"
            required
            placeholder={t('activities.modal.enter_name')}
            className={INPUT}
          />
        </div>
      </ActivityField>
      <ActivityField
        label={t('activities.modal.embed_url')}
        htmlFor="embed-activity-url"
        hint={t('dashboard.courses.editor.activity_form.embed_hint')}
      >
        <input
          id="embed-activity-url"
          value={embedUrl}
          onChange={(e) => setEmbedUrl(e.target.value)}
          type="url"
          required
          placeholder="https://docs.google.com/document/d/..."
          className={INPUT}
        />
      </ActivityField>
      <ModalFormActions
        submitting={isSubmitting}
        canSubmit={!!activityName.trim() && !!embedUrl.trim()}
        label={t('activities.modal.create_activity')}
      />
    </form>
  )
}

export default EmbedActivityModal
