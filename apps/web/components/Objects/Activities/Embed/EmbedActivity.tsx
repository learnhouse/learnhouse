'use client'
import React, { useState } from 'react'
import { WarningCircle, Globe, FloppyDisk, SpinnerGap, ArrowSquareOut } from '@phosphor-icons/react'
import { updateActivity } from '@services/courses/activities'
import { useLHSession } from '@components/Contexts/LHSessionContext'
import { getErrorMessage } from '@services/utils/ts/errorMessage'
import toast from 'react-hot-toast'
import { toEmbedUrl } from '@/lib/media/embedUrl'
import { useUrlEmbedSandbox } from '@/lib/media/useUrlEmbedSandbox'
import { safeExternalUrl } from '@services/security/url'
import { useTranslation } from 'react-i18next'

// Video hosts letterbox well at 16:9; documents, forms and slides are made for
// a taller frame, which matters on a portrait phone.
const VIDEO_EMBED = /(youtube(-nocookie)?\.com|youtu\.be|vimeo\.com|loom\.com|wistia\.(com|net)|dailymotion\.com)/i

interface EmbedActivityProps {
  activity: any
  editable?: boolean
  style?: React.CSSProperties
}

function EmbedActivity({ activity, editable = false, style }: EmbedActivityProps) {
  const { t } = useTranslation()
  const session = useLHSession() as any
  const access_token = session?.data?.tokens?.access_token
  const embedUrl = activity.content?.embed_url || ''

  const [editUrl, setEditUrl] = useState(embedUrl)
  const [saving, setSaving] = useState(false)
  // The activity prop keeps the URL the editor opened with.
  const [savedUrl, setSavedUrl] = useState(embedUrl)

  const handleSaveUrl = async () => {
    const validatedUrl = safeExternalUrl(editUrl)
    if (!validatedUrl) {
      toast.error(t('activities.embed_activity.invalid_url'))
      return
    }
    setSaving(true)
    try {
      const res = await updateActivity(
        { content: { embed_url: validatedUrl } },
        activity.activity_uuid,
        access_token
      )
      if (!res.success) throw res
      setSavedUrl(validatedUrl)
      toast.success(t('activities.embed_activity.updated'))
    } catch (error: any) {
      toast.error(getErrorMessage(error?.data?.detail, t('activities.embed_activity.update_failed')))
    } finally {
      setSaving(false)
    }
  }

  const displayUrl = safeExternalUrl(editable ? editUrl : embedUrl)
  const iframeSrc = displayUrl ? toEmbedUrl(displayUrl) : ''
  const iframeSandbox = useUrlEmbedSandbox(iframeSrc)

  if (!displayUrl && !editable) {
    return (
      <div className="flex flex-col items-center justify-center py-20 gap-4">
        <WarningCircle size={40} className="text-red-400" />
        <p className="text-sm text-gray-600">{t('activities.embed_activity.no_url')}</p>
      </div>
    )
  }

  return (
    <div className="w-full px-0 py-1 sm:px-6 sm:py-6" style={style}>
      {editable && (
        <div className="mb-6 flex items-center gap-3">
          <Globe size={20} weight="duotone" className="text-cyan-400 flex-shrink-0" />
          <input
            type="url"
            value={editUrl}
            onChange={(e) => setEditUrl(e.target.value)}
            placeholder="https://docs.google.com/document/d/..."
            className="flex-1 h-9 px-3 text-sm rounded-lg bg-gray-50 border border-gray-200 outline-none focus:border-gray-300 focus:ring-1 focus:ring-gray-200 transition-colors"
          />
          <button
            onClick={handleSaveUrl}
            disabled={saving || !safeExternalUrl(editUrl) || editUrl.trim() === savedUrl}
            className="inline-flex items-center gap-2 h-9 px-4 text-sm font-medium text-white bg-black rounded-lg hover:bg-gray-800 transition-colors disabled:opacity-50 flex-shrink-0"
          >
            {saving ? (
              <SpinnerGap size={16} className="animate-spin" />
            ) : (
              <FloppyDisk size={16} />
            )}
            {t('common.save')}
          </button>
        </div>
      )}

      {displayUrl && !editable && !VIDEO_EMBED.test(iframeSrc) && (
        // Embedded pages are cramped on a phone; offer the real thing too.
        <div className="md:hidden mb-3 flex justify-end">
          <a
            href={displayUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="lh-press inline-flex h-11 items-center gap-1.5 rounded-full bg-gray-100 px-4 text-sm font-medium text-gray-700"
          >
            <ArrowSquareOut size={16} />
            {t('activities.resource.open')}
          </a>
        </div>
      )}

      {displayUrl ? (
        <div
          className={`w-full rounded-xl overflow-hidden nice-shadow aspect-video ${VIDEO_EMBED.test(iframeSrc) ? '' : 'max-md:aspect-[4/5]'}`}
        >
          {iframeSandbox && <iframe
            src={iframeSrc}
            className="w-full h-full border-0"
            allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; fullscreen"
            allowFullScreen
            sandbox={iframeSandbox}
          />}
        </div>
      ) : (
        <div className="flex flex-col items-center justify-center py-20 gap-3 rounded-xl border-2 border-dashed border-gray-200">
          <Globe size={32} weight="duotone" className="text-gray-300" />
          <p className="text-sm text-gray-400">{t('activities.embed_activity.enter_url_hint')}</p>
        </div>
      )}
    </div>
  )
}

export default EmbedActivity
