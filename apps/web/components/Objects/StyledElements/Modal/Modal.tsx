'use client'

import React from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowLeft } from '@phosphor-icons/react'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger, DialogFooter } from "@components/ui/dialog"
import { cn } from "@/lib/utils"
import { buttonClass } from "@components/Dashboard/Shared/DashKit/buttons"

type ModalSize = 'sm' | 'md' | 'lg' | 'xl' | 'full'

type ModalParams = {
  dialogTitle?: React.ReactNode
  dialogDescription?: React.ReactNode
  dialogContent: React.ReactNode
  dialogClose?: React.ReactNode | null
  dialogTrigger?: React.ReactNode
  addDefCloseButton?: boolean
  onOpenChange: (open: boolean) => void
  isDialogOpen?: boolean
  minHeight?: 'sm' | 'md' | 'lg' | 'xl' | 'no-min'
  minWidth?: 'sm' | 'md' | 'lg' | 'xl' | 'no-min'
  customHeight?: string
  customWidth?: string
  noPadding?: boolean
  /** Icon tile shown before the title. */
  icon?: React.ReactNode
  /** Shows a back arrow in place of the icon, for multi-step flows. */
  onBack?: () => void
  /** Extra controls on the end side of the header, before the close button. */
  headerActions?: React.ReactNode
  /** Footer pinned under the scrolling body (buttons, hints). */
  footer?: React.ReactNode
  /** Max-width preset. Leave unset to size to the content as before. */
  size?: ModalSize
  /** Blocks Escape, outside clicks and the close button, e.g. while saving. */
  preventClose?: boolean
  /** Close when the backdrop is clicked. Defaults to true. */
  closeOnOutsideClick?: boolean
  /**
   * Defaults to true. False skips the focus trap, scroll lock and aria-hiding
   * of the rest of the page (which rewrites lesson content attributes and makes
   * the lesson editor redraw the block that opened the dialog).
   */
  modal?: boolean
  className?: string
}

const MIN_HEIGHT: Record<string, string> = {
  sm: 'md:min-h-[300px]',
  md: 'md:min-h-[500px]',
  lg: 'md:min-h-[700px]',
  xl: 'md:min-h-[900px]',
}

const MIN_WIDTH: Record<string, string> = {
  sm: 'md:min-w-[600px]',
  md: 'md:min-w-[800px]',
  lg: 'md:min-w-[1000px]',
  xl: 'md:min-w-[1200px]',
}

const SIZE: Record<ModalSize, string> = {
  sm: 'md:w-[440px]',
  md: 'md:w-[600px]',
  lg: 'md:w-[800px]',
  xl: 'md:w-[1040px]',
  full: 'md:w-[92vw] md:h-[90vh]',
}

/**
 * No lines between header, body and footer while everything is in view; one
 * shows on the side where content is scrolled out of sight. Marked on the
 * dialog itself so scrolling doesn't render anything.
 */
function useScrollEdges() {
  return React.useCallback((body: HTMLDivElement | null) => {
    const dialog = body?.parentElement
    if (!body || !dialog) return
    const read = () => {
      dialog.toggleAttribute('data-scrolled', body.scrollTop > 1)
      dialog.toggleAttribute('data-more', body.scrollHeight - body.scrollTop - body.clientHeight > 1)
    }
    read()
    const sizes = new ResizeObserver(read)
    sizes.observe(body)
    for (const child of body.children) sizes.observe(child)
    body.addEventListener('scroll', read, { passive: true })
    return () => {
      sizes.disconnect()
      body.removeEventListener('scroll', read)
    }
  }, [])
}

/**
 * Going to another step of the same modal: the new content slides in from the
 * side it is on (from the end going in, from the start going back) while the
 * dialog glides to its new size.
 */
function useStepMotion(title: React.ReactNode, deep: boolean) {
  const headRef = React.useRef<HTMLDivElement | null>(null)
  const seen = React.useRef({ title, deep })
  React.useLayoutEffect(() => {
    const before = seen.current
    seen.current = { title, deep }
    const head = headRef.current
    const body = head?.closest('.lh-modal-content')?.querySelector<HTMLElement>('.lh-modal-body')
    if (!body || before.deep === deep || before.title === title) return
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const side = (deep ? 1 : -1) * (getComputedStyle(body).direction === 'rtl' ? -1 : 1)
    for (const [el, distance] of [[head, 14], [body, 28]] as const) {
      el?.animate?.(
        [
          { opacity: 0, transform: `translateX(${side * distance}px)` },
          { opacity: 1, transform: 'none' },
        ],
        { duration: 340, easing: 'cubic-bezier(0.32, 0.72, 0, 1)' }
      )
    }
  }, [title, deep])
  return headRef
}

const Modal = (params: ModalParams) => {
  const { t } = useTranslation()
  const { preventClose, closeOnOutsideClick = true } = params

  const bodyRef = useScrollEdges()
  const headRef = useStepMotion(params.dialogTitle, !!params.onBack)
  const hasFooter = params.footer || params.dialogClose || params.addDefCloseButton
  const hasHeader = params.dialogTitle || params.onBack || params.icon

  const handleOpenChange = (open: boolean) => {
    if (!open && preventClose) return
    params.onOpenChange(open)
  }

  return (
    <Dialog open={params.isDialogOpen} onOpenChange={handleOpenChange} modal={params.modal ?? true}>
      {params.dialogTrigger && (
        <DialogTrigger asChild>{params.dialogTrigger}</DialogTrigger>
      )}
      <DialogContent
        onInteractOutside={(e) => {
          if (preventClose || !closeOnOutsideClick) e.preventDefault()
        }}
        onEscapeKeyDown={(e) => {
          if (preventClose) e.preventDefault()
        }}
        hideClose={preventClose}
        className={cn(
          "group/modal flex flex-col",
          "w-[95vw] max-w-[95vw] max-h-[90vh]",
          "p-0 overflow-hidden",
          "sm:w-[90vw] sm:max-w-[90vw]",
          "md:w-auto md:max-w-[90vw] lg:max-w-[85vw] xl:max-w-[80vw]",
          params.size && SIZE[params.size],
          params.minHeight && MIN_HEIGHT[params.minHeight],
          params.minWidth && MIN_WIDTH[params.minWidth],
          params.customHeight,
          params.customWidth,
          params.className
        )}
      >
        {hasHeader ? (
          <DialogHeader className="shrink-0 flex flex-row items-start gap-3.5 ps-6 pe-16 pt-6 pb-4 border-b border-transparent text-start transition-colors group-data-[scrolled]/modal:border-neutral-200/70">
            {params.onBack ? (
              <button
                type="button"
                onClick={params.onBack}
                aria-label={t('common.back')}
                className="-ms-2 -mt-0.5 w-9 h-9 shrink-0 rounded-full inline-flex items-center justify-center text-neutral-500 hover:text-neutral-900 hover:bg-neutral-100 transition-colors"
              >
                <ArrowLeft size={17} className="rtl:rotate-180" />
              </button>
            ) : (
              params.icon && (
                <span className="w-10 h-10 shrink-0 rounded-xl bg-neutral-100 text-neutral-700 inline-flex items-center justify-center">
                  {params.icon}
                </span>
              )
            )}
            <div ref={headRef} className="min-w-0 flex-1">
              <DialogTitle className="text-[19px] font-semibold tracking-[-0.015em] text-neutral-900 leading-7">
                {params.dialogTitle}
              </DialogTitle>
              {params.dialogDescription && (
                <DialogDescription className="mt-0.5 text-sm text-neutral-500 leading-snug">
                  {params.dialogDescription}
                </DialogDescription>
              )}
            </div>
            {params.headerActions && <div className="flex items-center gap-2 shrink-0">{params.headerActions}</div>}
          </DialogHeader>
        ) : (
          <DialogTitle className="sr-only">{t('modal.dialog')}</DialogTitle>
        )}

        <div
          ref={bodyRef}
          className={cn(
            "lh-modal-body flex-1 min-h-0 overflow-y-auto overscroll-contain scrollbar-thin scrollbar-thumb-gray-200 scrollbar-track-transparent hover:scrollbar-thumb-gray-300",
            !params.noPadding && (hasHeader ? "px-6 pt-1 pb-6" : "p-6")
          )}
        >
          {params.dialogContent}
        </div>

        {hasFooter && (
          <DialogFooter className="shrink-0 px-6 py-4 border-t border-transparent transition-colors group-data-[more]/modal:border-neutral-200/70 flex flex-row items-center justify-end gap-2 sm:space-x-0">
            {params.footer}
            {params.dialogClose}
            {params.addDefCloseButton && (
              <button
                type="button"
                onClick={() => handleOpenChange(false)}
                className={buttonClass('primary', 'md')}
              >
                {t('common.close')}
              </button>
            )}
          </DialogFooter>
        )}
      </DialogContent>
    </Dialog>
  )
}

export default Modal
