'use client'
import React from 'react'
import { useTranslation } from 'react-i18next'
import { CircleNotch, Eye, Warning } from '@phosphor-icons/react'

/** Someone else saved the page while it was edited here: which version stays.
 *  Opens under the bar it is in. */
export default function ConflictPrompt({
  author,
  busy,
  onKeepMine,
  onTakeTheirs,
  onShowChanges,
}: {
  author?: string | null
  /** Their version is being read. */
  busy: boolean
  onKeepMine: () => void
  onTakeTheirs: () => void
  onShowChanges?: () => void
}) {
  const { t } = useTranslation()
  return (
    <div data-testid="editor-conflict" className="absolute top-full end-0 mt-2 w-72 bg-white rounded-lg shadow-xl border border-gray-200 p-4 z-50">
      <div className="flex items-start gap-2 mb-3">
        <Warning className="text-amber-500 flex-shrink-0 mt-0.5" size={18} />
        <div>
          <h4 className="font-semibold text-gray-900 text-sm">{t('editor.versioning.conflict.title')}</h4>
          <p className="text-xs text-gray-600 mt-1">
            {t('editor.versioning.conflict.editing_notice', { author: author || t('editor.versioning.conflict.another_teacher') })}
          </p>
        </div>
      </div>
      <div className="space-y-2">
        <button
          type="button"
          className="w-full px-3 py-2.5 text-sm font-medium text-white bg-sky-600 hover:bg-sky-700 rounded-lg transition-colors"
          onClick={onKeepMine}
          disabled={busy}
        >
          {t('editor.versioning.conflict.overwrite_mine')}
        </button>
        <button
          type="button"
          className="w-full px-3 py-2.5 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 rounded-lg border border-gray-200 transition-colors"
          onClick={onTakeTheirs}
          disabled={busy}
        >
          {t('editor.versioning.conflict.discard_mine')}
        </button>
        {onShowChanges && (
          <button
            type="button"
            className="w-full px-3 py-2 text-xs font-medium text-sky-600 hover:text-sky-700 hover:underline transition-colors flex items-center justify-center gap-1"
            onClick={onShowChanges}
            disabled={busy}
          >
            {busy ? <CircleNotch size={12} className="animate-spin" /> : <Eye size={12} />}
            {t('editor.versioning.conflict.show_changes')}
          </button>
        )}
      </div>
    </div>
  )
}
