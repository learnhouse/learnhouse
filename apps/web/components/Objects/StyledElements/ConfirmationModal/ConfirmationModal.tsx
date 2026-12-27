'use client'
import React from 'react'
import Modal from '@components/Objects/StyledElements/Modal/Modal'
import { useTranslation } from 'react-i18next'
import { Button } from '@/design'

type ModalParams = {
  confirmationMessage: string
  confirmationButtonText: string
  /** Label while the confirmed action runs. Defaults to the normal label. */
  pendingButtonText?: string
  dialogTitle: string
  functionToExecute: any
  dialogTrigger?: React.ReactNode
  status?: 'warning' | 'info'
  buttonid?: string
  /** Window event that opens the modal, for a second trigger rendered elsewhere on the page. */
  openOnEvent?: string
}

const ConfirmationModal = (params: ModalParams) => {
  const { t } = useTranslation()
  const [isDialogOpen, setIsDialogOpen] = React.useState(false)
  const [isPending, setIsPending] = React.useState(false)
  React.useEffect(() => {
    if (!params.openOnEvent) return
    const open = () => setIsDialogOpen(true)
    window.addEventListener(params.openOnEvent, open)
    return () => window.removeEventListener(params.openOnEvent!, open)
  }, [params.openOnEvent])
  const isWarning = params.status === 'warning'

  // Confirmed actions can be slow: submitting an assignment saves every
  // pending answer and then grades it server-side. The modal used to close the
  // instant you clicked, leaving the user staring at an unchanged page with no
  // sign anything was happening, free to click through and fire it again. So
  // wait for the action: the button shows it is working and can't be clicked
  // twice, and the modal stays up until it finishes. `await` on a non-promise
  // is a no-op, so callers that pass a synchronous function behave as before.
  //
  // The modal always closes once the action settles, success or failure. Many
  // confirm handlers report their own errors with a toast and never throw, and
  // the few that let a network error propagate previously still closed the
  // modal. Keeping it open on an unexpected throw would strand those on a modal
  // with no message, so close either way and let the handler's toast speak.
  const handleConfirm = React.useCallback(async () => {
    if (isPending) return
    setIsPending(true)
    try {
      await params.functionToExecute()
    } catch {
      // The confirmed action owns its own error reporting.
    } finally {
      setIsPending(false)
      setIsDialogOpen(false)
    }
  }, [params, isPending])

  return (
    <Modal
      isDialogOpen={isDialogOpen}
      // Don't let an outside click or Esc dismiss the modal mid-action: the
      // work is already in flight, and hiding it just recreates the "did that
      // do anything?" moment this pending state exists to remove.
      onOpenChange={(open: boolean) => {
        if (!open && isPending) return
        setIsDialogOpen(open)
      }}
      dialogTrigger={params.dialogTrigger}
      size="sm"
      preventClose={isPending}
      dialogTitle={params.dialogTitle}
      dialogContent={<p className="text-sm leading-relaxed text-neutral-500">{params.confirmationMessage}</p>}
      footer={
        <>
          <Button onClick={() => setIsDialogOpen(false)} disabled={isPending}>
            {t('common.cancel')}
          </Button>
          <Button
            id={params.buttonid}
            variant={isWarning ? 'danger' : 'primary'}
            onClick={handleConfirm}
            loading={isPending}
            aria-busy={isPending}
          >
            {isPending ? params.pendingButtonText || params.confirmationButtonText : params.confirmationButtonText}
          </Button>
        </>
      }
    />
  )
}

export default ConfirmationModal
