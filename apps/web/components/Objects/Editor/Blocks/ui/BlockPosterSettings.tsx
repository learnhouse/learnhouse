'use client'

import React from 'react'
import { useTranslation } from 'react-i18next'
import VideoThumbnailField from '@components/Objects/Activities/Video/VideoThumbnailField'
import { useBlockUpload } from '../media/useBlockUpload'
import { uploadErrorText } from '../media/uploadMessages'

interface BlockPosterSettingsProps {
  /** The current poster's URL, or null when the block has none. */
  posterUrl: string | null
  activityUuid: string | undefined
  accessToken: string | undefined
  /** Write the uploaded image block to the node, or null to remove it. */
  onChange: (_poster: unknown) => void
}

/**
 * Poster picker for video blocks and video embeds. The image is uploaded as
 * an image block and stored on the node, so it travels with the content.
 */
export default function BlockPosterSettings({ posterUrl, activityUuid, accessToken, onChange }: BlockPosterSettingsProps) {
  const { t } = useTranslation()
  const upload = useBlockUpload({ kind: 'image', activityUuid, accessToken, onUploaded: onChange })
  const { task, rejection } = upload

  const error = rejection
    ? uploadErrorText(t, { code: rejection.code, kind: 'image', fileSize: rejection.fileSize })
    : task?.status === 'error'
      ? uploadErrorText(t, { code: task.errorCode, kind: 'image', error: task.error })
      : null

  return (
    <>
      <p className="text-[11px] leading-snug text-neutral-400">
        {t('editor.blocks_v2.video_thumbnail_hint', 'Shown before the video plays.')}
      </p>
      <VideoThumbnailField
        compact
        value={posterUrl}
        fallbackUrl={task?.previewUrl ?? null}
        uploading={!!task && task.status !== 'error'}
        error={error}
        onUpload={async (file) => {
          upload.start(file)
        }}
        onRemove={async () => onChange(null)}
      />
    </>
  )
}
