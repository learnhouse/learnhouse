'use client'

import React from 'react'
import { useTranslation } from 'react-i18next'
import { CircleNotch, ImageSquare, Trash, UploadSimple } from '@phosphor-icons/react'
import { buttonClass } from '@components/Dashboard/Shared/DashKit/buttons'
import { constructAcceptValue } from '@/lib/constants'

const ACCEPT = constructAcceptValue(['jpg', 'png', 'webp'])

interface VideoThumbnailFieldProps {
  /** The author's thumbnail, or null when there is none. */
  value: string | null
  /** What learners see without one (YouTube's image, the course image…). */
  fallbackUrl?: string | null
  /** Upload and save; resolves once done. Errors are the caller's to report. */
  onUpload: (_file: File) => Promise<unknown>
  onRemove: () => Promise<unknown>
  /** Smaller layout for block popovers. */
  compact?: boolean
  /** An upload the caller tracks itself (e.g. the editor's upload queue). */
  uploading?: boolean
  error?: string | null
}

/**
 * Pick the image that stands for a video: shown before it plays and on its
 * card. Saves as soon as a file is picked or removed.
 */
export default function VideoThumbnailField({
  value,
  fallbackUrl,
  onUpload,
  onRemove,
  compact = false,
  uploading = false,
  error = null,
}: VideoThumbnailFieldProps) {
  const { t } = useTranslation()
  const inputRef = React.useRef<HTMLInputElement>(null)
  const [running, setRunning] = React.useState<null | 'upload' | 'remove'>(null)
  const busy = uploading ? 'upload' : running
  const preview = value || fallbackUrl || null

  const run = async (kind: 'upload' | 'remove', job: () => Promise<unknown>) => {
    setRunning(kind)
    try {
      await job()
    } finally {
      setRunning(null)
    }
  }

  return (
    <div className={compact ? 'flex flex-col gap-2.5' : 'flex items-start gap-4'}>
      <div
        className={`relative aspect-video shrink-0 overflow-hidden rounded-lg bg-neutral-100 ring-1 ring-inset ring-neutral-200 ${
          compact ? 'w-full' : 'w-40'
        }`}
      >
        {preview ? (
          <img src={preview} alt="" className={`h-full w-full object-cover ${value ? '' : 'opacity-70'}`} />
        ) : (
          <span className="absolute inset-0 grid place-items-center text-neutral-400">
            <ImageSquare size={22} weight="duotone" />
          </span>
        )}
        {!value && (
          <span className="absolute start-1.5 top-1.5 rounded-md bg-white/90 px-1.5 py-0.5 text-[10px] font-semibold text-neutral-600 shadow-sm">
            {t('activities.thumbnail.default', 'Default')}
          </span>
        )}
      </div>
      <div className="flex min-w-0 flex-col gap-2">
        {!compact && (
          <div>
            <p className="text-sm font-semibold text-neutral-800">{t('activities.thumbnail.title', 'Thumbnail')}</p>
            <p className="text-xs leading-snug text-neutral-500">
              {t('activities.thumbnail.hint', 'Shown before the video plays and on its card in the course. A 16:9 image works best.')}
            </p>
          </div>
        )}
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            className={buttonClass('secondary', 'sm')}
            disabled={!!busy}
            aria-busy={busy === 'upload' || undefined}
            onClick={() => inputRef.current?.click()}
          >
            {busy === 'upload' ? <CircleNotch size={12} className="animate-spin" /> : <UploadSimple size={12} />}
            {value ? t('activities.thumbnail.replace', 'Replace') : t('activities.thumbnail.upload', 'Upload image')}
          </button>
          {value && (
            <button
              type="button"
              className={buttonClass('danger-ghost', 'sm')}
              disabled={!!busy}
              aria-busy={busy === 'remove' || undefined}
              onClick={() => run('remove', onRemove)}
            >
              {busy === 'remove' ? <CircleNotch size={12} className="animate-spin" /> : <Trash size={12} />}
              {t('activities.thumbnail.remove', 'Remove')}
            </button>
          )}
        </div>
        {error && (
          <p role="alert" className="text-xs text-rose-600">
            {error}
          </p>
        )}
        <input
          ref={inputRef}
          type="file"
          accept={ACCEPT}
          className="hidden"
          aria-label={t('activities.thumbnail.upload', 'Upload image')}
          onChange={(e) => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (file) void run('upload', () => onUpload(file))
          }}
        />
      </div>
    </div>
  )
}
