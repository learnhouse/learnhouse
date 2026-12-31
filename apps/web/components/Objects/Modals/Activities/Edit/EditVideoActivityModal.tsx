'use client'
import React, { useEffect, useState } from 'react'
import { CreditsIcon } from '@ee/components/Objects/AI/CreditCost'
import { useAICreditPrices } from '@ee/components/Hooks/useAICredits'
import BarLoader from 'react-spinners/BarLoader'
import { AIButton } from '@components/Objects/AI/AIBrand'
import { constructAcceptValue } from '@/lib/constants'
import { isFeatureAvailable } from '@services/plans/plans'
import CaptionsSettings, {
  type CaptionsValue,
  EMPTY_CAPTIONS,
} from '@ee/components/Objects/Activities/Video/CaptionsSettings'
import ChaptersSettings, { type ChaptersMeta } from '@ee/components/Objects/Activities/Video/ChaptersSettings'
import VideoThumbnailField from '@components/Objects/Activities/Video/VideoThumbnailField'
import { resolveActivityThumbnail, resolveVideoCardImage } from '@components/Objects/Activities/Video/videoSource'
import {
  getActivity,
  removeVideoThumbnail,
  setVideoThumbnail,
  updateHostedVideoActivity,
  updateExternalVideoActivity,
  updateVideoCaptions,
} from '@services/courses/activities'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { useOrg } from '@components/Contexts/OrgContext'
import toast from 'react-hot-toast'
import { mutate } from 'swr'
import { useTranslation } from 'react-i18next'
import { Button, INPUT } from '@components/Dashboard/Shared/DashKit/DashKit'
import { FilePicker, ModalFormActions, useModalFormId } from '../activityFormKit'
import { VideoLinkField, VideoTrimFields } from '@components/Objects/Activities/Video/VideoSourceFields'
import type { VideoLinkMatch } from '@components/Objects/Activities/Video/providers/registry'

const SUPPORTED_FILES = constructAcceptValue(['mp4', 'webm'])

interface VideoDetails {
  startTime: number
  endTime: number | null
  autoplay: boolean
  muted: boolean
}

interface EditVideoActivityModalProps {
  activity: any
  courseUuid?: string
  orgSlug?: string
  onClose: () => void
}

function EditVideoActivityModal({ activity, courseUuid, onClose }: EditVideoActivityModalProps) {
  const { t } = useTranslation()
  const org = useOrg() as any
  const { estimate: estimateCredits } = useAICreditPrices()
  const formId = useModalFormId()
  const session = useLHSession() as any
  const access_token = session?.data?.tokens?.access_token
  const isYouTube = activity.activity_sub_type === 'SUBTYPE_VIDEO_YOUTUBE'

  const [name, setName] = useState(activity.name || '')
  const [youtubeUrl, setYoutubeUrl] = useState('')
  const [linkMatch, setLinkMatch] = useState<VideoLinkMatch | null>(null)
  const [storedType, setStoredType] = useState<string>('youtube')
  const [videoFile, setVideoFile] = useState<File | null>(null)
  const [videoDetails, setVideoDetails] = useState<VideoDetails>({
    startTime: 0,
    endTime: null,
    autoplay: true,
    muted: false,
  })
  const [isLoading, setIsLoading] = useState(true)
  const [isSubmitting, setIsSubmitting] = useState(false)

  // --- AI captions state (hosted video only) ---
  const [captions, setCaptions] = useState<CaptionsValue>(EMPTY_CAPTIONS)
  const [capStatus, setCapStatus] = useState<string | null>(null)
  const [isSavingCaptions, setIsSavingCaptions] = useState(false)
  const [chaptersMeta, setChaptersMeta] = useState<ChaptersMeta | null>(null)
  const [hasReadyCaptions, setHasReadyCaptions] = useState(false)
  const [thumbnailFile, setThumbnailFile] = useState<string | null>(null)

  useEffect(() => {
    async function loadActivity() {
      const data = await getActivity(activity.activity_uuid, null, access_token)
      if (data?.details) {
        setVideoDetails({
          startTime: data.details.startTime ?? 0,
          endTime: data.details.endTime ?? null,
          autoplay: data.details.autoplay ?? true,
          muted: data.details.muted ?? false,
        })
      }
      if (data?.content?.uri) {
        setYoutubeUrl(data.content.uri)
      }
      setStoredType(data?.content?.type || 'youtube')
      setChaptersMeta(data?.extra_metadata?.chapters || null)
      setThumbnailFile(data?.extra_metadata?.thumbnail?.filename || null)
      const caps = data?.extra_metadata?.captions
      setHasReadyCaptions(!!caps?.languages?.some((l: any) => l?.status === 'ready'))
      if (caps) {
        setCapStatus(caps.status || null)
        setCaptions({
          enabled: !!caps.enabled,
          sourceLang: caps.source_language || 'auto',
          languages: (caps.languages || []).map((l: any) => ({
            code: l.code,
            label: l.label || l.code,
            status: l.status,
          })),
        })
      }
      setIsLoading(false)
    }
    loadActivity()
  }, [activity.activity_uuid])

  // The thumbnail saves on its own, as soon as an image is picked or removed.
  const thumbIds = {
    orgUuid: org?.org_uuid,
    courseUuid: courseUuid && !courseUuid.startsWith('course_') ? `course_${courseUuid}` : courseUuid,
    activityUuid: activity.activity_uuid,
  }
  const thumbnailUrl = resolveActivityThumbnail({ extra_metadata: { thumbnail: { filename: thumbnailFile } } }, thumbIds)
  const thumbnailFallback = isYouTube
    ? resolveVideoCardImage({ activity_sub_type: activity.activity_sub_type, content: { uri: youtubeUrl, type: storedType } }, thumbIds)
    : null
  const saveThumbnail = async (job: () => Promise<any>, done: string) => {
    const res = await job()
    if (res?.success === false) {
      toast.error(res?.data?.detail || t('activities.thumbnail.failed', 'Couldn’t save the thumbnail'))
      return
    }
    setThumbnailFile(res?.data?.extra_metadata?.thumbnail?.filename || null)
    toast.success(done)
    mutate((key: string) => typeof key === 'string' && key.includes('/courses/org_slug/'))
  }

  const saveCaptions = async () => {
    setIsSavingCaptions(true)
    const toastId = toast.loading(t('activities.edit_modal.saving_captions'))
    try {
      const res = await updateVideoCaptions(
        activity.activity_uuid,
        {
          enabled: captions.enabled,
          source_language: captions.sourceLang,
          languages: captions.languages.map((l) => ({ code: l.code, label: l.label })),
        },
        access_token
      )
      if (res?.success === false) {
        toast.error(res?.data?.detail || t('activities.edit_modal.save_captions_failed'), { id: toastId })
      } else {
        toast.success(
          captions.enabled ? t('activities.edit_modal.captions_queued') : t('activities.edit_modal.captions_disabled'),
          { id: toastId }
        )
        setCapStatus(res?.data?.status || (captions.enabled ? 'queued' : 'idle'))
      }
    } catch {
      toast.error(t('activities.edit_modal.save_captions_failed'), { id: toastId })
    } finally {
      setIsSavingCaptions(false)
    }
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setIsSubmitting(true)

    const toastId = toast.loading(t('activities.edit_modal.updating_video'))
    try {
      let res: any
      if (isYouTube) {
        res = await updateExternalVideoActivity(
          activity.activity_uuid,
          linkMatch?.sourceUrl || youtubeUrl,
          videoDetails,
          access_token,
          name !== activity.name ? name : undefined,
          // Only sent when the link moved to another service.
          linkMatch && linkMatch.provider !== storedType ? linkMatch.provider : undefined,
        )
      } else {
        res = await updateHostedVideoActivity(
          activity.activity_uuid,
          videoDetails,
          access_token,
          name !== activity.name ? name : undefined,
          videoFile,
        )
      }

      if (res?.success === false) {
        toast.error(t('activities.edit_modal.update_video_failed'), { id: toastId })
      } else {
        toast.success(t('activities.edit_modal.video_updated'), { id: toastId })
        mutate((key: string) => typeof key === 'string' && key.includes('/courses/org_slug/'))
        onClose()
      }
    } catch {
      toast.error(t('activities.edit_modal.update_video_failed'), { id: toastId })
    } finally {
      setIsSubmitting(false)
    }
  }

  if (isLoading) {
    return (
      <div className="flex justify-center items-center py-12">
        <BarLoader color="#6b7280" width={120} />
      </div>
    )
  }

  return (
    <form id={formId} onSubmit={handleSubmit} className="space-y-4">

      <div className="rounded-xl ring-1 ring-inset ring-neutral-200 p-4 space-y-4">
        <div className="space-y-1.5">
          <label className="text-sm font-semibold text-neutral-800">{t('activities.modal.activity_name')}</label>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            type="text"
            required
            placeholder={t('activities.modal.enter_name')}
            className={INPUT}
          />
        </div>

        {isYouTube ? (
          <div className="space-y-1.5">
            <label className="text-sm font-semibold text-neutral-800">{t('activities.modal.video_link', 'Video link')}</label>
            <VideoLinkField value={youtubeUrl} onChange={setYoutubeUrl} onMatch={setLinkMatch} />
          </div>
        ) : (
          <div className="space-y-1.5">
            <label className="text-sm font-semibold text-neutral-800">{t('activities.edit_modal.replace_video')}</label>
            <FilePicker
              accept={SUPPORTED_FILES}
              file={videoFile}
              onChange={setVideoFile}
              title={t('dashboard.courses.editor.activity_form.video_title')}
              hint={t('activities.edit_modal.keep_current_video')}
            />
          </div>
        )}
      </div>

      <div className="rounded-xl ring-1 ring-inset ring-neutral-200 p-4">
        <VideoThumbnailField
          value={thumbnailUrl}
          fallbackUrl={thumbnailFallback}
          onUpload={(file) =>
            saveThumbnail(() => setVideoThumbnail(activity.activity_uuid, file, access_token), t('activities.thumbnail.saved', 'Thumbnail saved'))
          }
          onRemove={() =>
            saveThumbnail(() => removeVideoThumbnail(activity.activity_uuid, access_token), t('activities.thumbnail.removed', 'Thumbnail removed'))
          }
        />
      </div>

      <div className="rounded-xl ring-1 ring-inset ring-neutral-200 p-4 space-y-4">
        <h3 className="text-sm font-semibold text-neutral-800">{t('activities.modal.video_settings')}</h3>
        <VideoTrimFields
          start={videoDetails.startTime}
          end={videoDetails.endTime}
          onChange={(trim) => setVideoDetails({ ...videoDetails, ...trim })}
        />

        <div className="flex items-center gap-5 pt-1">
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={videoDetails.autoplay}
              onChange={(e) => setVideoDetails({ ...videoDetails, autoplay: e.target.checked })}
              className="accent-neutral-900"
            />
            <span className="text-sm text-neutral-600">{t('activities.modal.autoplay')}</span>
          </label>
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={videoDetails.muted}
              onChange={(e) => setVideoDetails({ ...videoDetails, muted: e.target.checked })}
              className="accent-neutral-900"
            />
            <span className="text-sm text-neutral-600">{t('activities.modal.start_muted')}</span>
          </label>
        </div>
      </div>

      {!isYouTube && isFeatureAvailable('ai') && (
        <div className="space-y-2">
          <CaptionsSettings value={captions} onChange={setCaptions} status={capStatus} />
          <div className="flex items-center justify-end gap-3">
            {captions.enabled && estimateCredits('captions') != null && (
              <span className="inline-flex items-center gap-1 text-[12px] text-neutral-500">
                <CreditsIcon size={11} />
                {t('ai_credits.captions.per_minute', {
                  count: estimateCredits('captions') ?? 0,
                  defaultValue: 'About {{count}} credits per minute of video, plus each translation',
                })}
              </span>
            )}
            {captions.enabled ? (
              <AIButton size="sm" onClick={saveCaptions} loading={isSavingCaptions}>
                {t('activities.edit_modal.generate_captions')}
              </AIButton>
            ) : (
              <Button variant="primary" size="sm" onClick={saveCaptions} loading={isSavingCaptions}>
                {t('common.save')}
              </Button>
            )}
          </div>
          <ChaptersSettings
            activityUuid={activity.activity_uuid}
            accessToken={access_token}
            initial={chaptersMeta}
            hasCaptions={hasReadyCaptions}
          />
        </div>
      )}

      <ModalFormActions
        submitting={isSubmitting}
        canSubmit={!!name.trim() && (!isYouTube || !!linkMatch)}
        label={t('common.save_changes')}
      />
    </form>
  )
}

export default EditVideoActivityModal
