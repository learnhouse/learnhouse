"use client"

import * as React from "react"
import * as DialogPrimitive from "@radix-ui/react-dialog"
import { X } from '@phosphor-icons/react'
import { useTranslation } from "react-i18next"

import { useSizeMorph } from './useSizeMorph'
import { cn } from "@/lib/utils"

const Dialog = DialogPrimitive.Root

const DialogTrigger = DialogPrimitive.Trigger

const DialogPortal = DialogPrimitive.Portal

const DialogClose = DialogPrimitive.Close

const DialogOverlay = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Overlay>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Overlay>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Overlay
    ref={ref}
    className={cn("lh-modal-overlay fixed inset-0 bg-black/30", className)}
    style={{ zIndex: 'var(--z-modal-backdrop)', willChange: 'opacity' }}
    {...props}
  />
))
DialogOverlay.displayName = DialogPrimitive.Overlay.displayName

const DialogCloseButton = () => {
  const { t } = useTranslation()
  return (
    <DialogPrimitive.Close
      className="absolute end-5 top-5 w-8 h-8 inline-flex items-center justify-center rounded-full text-neutral-400 hover:text-neutral-900 hover:bg-neutral-100 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/20 disabled:pointer-events-none"
      aria-label={t('modal.close_dialog')}
    >
      <X className="h-[17px] w-[17px]" />
      <span className="sr-only">{t('common.close')}</span>
    </DialogPrimitive.Close>
  )
}

/**
 * Grab handle for the phone bottom-sheet presentation (styles/mobile.css).
 * Dragging it down past a threshold dismisses the dialog the same way Escape
 * does, so every dialog's own close handling (onOpenChange, unsaved-change
 * guards on onEscapeKeyDown) still runs.
 */
const SheetHandle = ({ contentRef }: { contentRef: React.RefObject<HTMLDivElement | null> }) => {
  const startY = React.useRef<number | null>(null)
  const delta = React.useRef(0)

  const settle = (el: HTMLDivElement, transform: string) => {
    el.classList.remove('lh-sheet-dragging')
    el.classList.add('lh-sheet-settling')
    el.style.transform = transform
    window.setTimeout(() => el.classList.remove('lh-sheet-settling'), 260)
  }

  return (
    <div
      aria-hidden
      className="lh-sheet-handle"
      onPointerDown={(e) => {
        const el = contentRef.current
        if (!el || !window.matchMedia('(max-width: 767px)').matches) return
        startY.current = e.clientY
        delta.current = 0
        e.currentTarget.setPointerCapture(e.pointerId)
        el.classList.add('lh-sheet-dragging')
      }}
      onPointerMove={(e) => {
        const el = contentRef.current
        if (!el || startY.current === null) return
        delta.current = Math.max(0, e.clientY - startY.current)
        el.style.transform = `translateY(${delta.current}px)`
      }}
      onPointerUp={() => {
        const el = contentRef.current
        if (!el || startY.current === null) return
        startY.current = null
        if (delta.current < Math.min(140, el.offsetHeight * 0.3)) {
          settle(el, '')
          return
        }
        settle(el, 'translateY(100%)')
        window.setTimeout(() => {
          // Skip the exit keyframes: the sheet is already off screen.
          el.style.animation = 'none'
          document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
          // A dialog that vetoes Escape stays open; bring it back.
          window.setTimeout(() => {
            if (el.isConnected && el.dataset.state === 'open') {
              el.style.animation = ''
              settle(el, '')
            }
          }, 60)
        }, 200)
      }}
      onPointerCancel={() => {
        const el = contentRef.current
        startY.current = null
        if (el) settle(el, '')
      }}
    />
  )
}

/**
 * Opening a dialog puts the cursor in its first field. When it starts with a
 * button instead, the dialog itself takes the focus: a ring on "Cancel" reads
 * as a choice already made, and Enter must not press anything yet.
 */
const focusFieldOrDialog = (e: Event) => {
  const dialog = e.currentTarget as HTMLElement | null
  if (!dialog) return
  const first = dialog.querySelector<HTMLElement>(
    '[autofocus], input:not([type="hidden"]):not([disabled]), textarea:not([disabled]), select:not([disabled]), [contenteditable="true"], button:not([disabled]):not([data-dialog-close]), a[href]'
  )
  if (first && !/^(BUTTON|A)$/.test(first.tagName)) return
  e.preventDefault()
  dialog.focus({ preventScroll: true })
}

const DialogContent = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Content> & { hideClose?: boolean }
>(({ className, children, hideClose, ...props }, ref) => {
  const contentRef = React.useRef<HTMLDivElement | null>(null)
  const [content, setContent] = React.useState<HTMLDivElement | null>(null)
  useSizeMorph(content)
  const setRefs = React.useCallback(
    (node: HTMLDivElement | null) => {
      contentRef.current = node
      setContent(node)
      if (typeof ref === 'function') ref(node)
      else if (ref) ref.current = node
    },
    [ref]
  )
  return (
  // NOTE: Overlay and Content are rendered as direct, sibling children of
  // DialogPortal. Radix wraps *each* child in <Presence> so it can defer
  // unmount until the exit animation finishes. Wrapping them in a single
  // outer <div> would collapse that into one Presence that sees no animation
  // on itself → immediate unmount → no close animation.
  <DialogPortal>
    <DialogOverlay />
    <DialogPrimitive.Content
      ref={setRefs}
      // Centering uses the standalone `translate` CSS property (not `transform`)
      // so the keyframes can animate `scale` and `opacity` independently
      // without ever touching the centering translate. Keeps shrink-to-fit
      // sizing (`w-auto`) working with `position: fixed`.
      style={{
        zIndex: 'var(--z-modal)' as any,
        translate: '-50% -50%',
        willChange: 'scale, opacity',
        backfaceVisibility: 'hidden',
        WebkitBackfaceVisibility: 'hidden',
      }}
      onOpenAutoFocus={focusFieldOrDialog}
      onKeyDown={(e) => {
        // Prevent Radix from swallowing keystrokes (e.g. "D") inside form inputs
        const target = e.target as HTMLElement
        const tag = target.tagName
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable) {
          e.stopPropagation()
        }
      }}
      className={cn(
        "lh-modal-content outline-none fixed left-[50%] top-[50%] grid w-full max-w-lg gap-0 bg-white rounded-[26px] ring-1 ring-black/5 shadow-[0_40px_100px_-24px_rgba(0,0,0,0.35),0_8px_24px_-12px_rgba(0,0,0,0.12)]",
        className
      )}
      {...props}
    >
      <SheetHandle contentRef={contentRef} />
      {children}
      {!hideClose && <DialogCloseButton />}
    </DialogPrimitive.Content>
  </DialogPortal>
  )
})
DialogContent.displayName = DialogPrimitive.Content.displayName

const DialogHeader = ({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) => (
  <div
    className={cn(
      "flex flex-col space-y-0 text-center sm:text-start",
      className
    )}
    {...props}
  />
)
DialogHeader.displayName = "DialogHeader"

const DialogFooter = ({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) => (
  <div
    className={cn(
      "flex flex-col-reverse sm:flex-row sm:justify-end sm:space-x-3",
      className
    )}
    {...props}
  />
)
DialogFooter.displayName = "DialogFooter"

const DialogTitle = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Title>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Title>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Title
    ref={ref}
    className={cn(
      "text-lg font-semibold leading-tight tracking-tight text-gray-900",
      className
    )}
    {...props}
  />
))
DialogTitle.displayName = DialogPrimitive.Title.displayName

const DialogDescription = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Description>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Description>
>(({ className, ...props }, ref) => (
  <DialogPrimitive.Description
    ref={ref}
    className={cn("text-sm text-gray-500", className)}
    {...props}
  />
))
DialogDescription.displayName = DialogPrimitive.Description.displayName

export {
  Dialog,
  DialogPortal,
  DialogOverlay,
  DialogTrigger,
  DialogClose,
  DialogContent,
  DialogHeader,
  DialogFooter,
  DialogTitle,
  DialogDescription,
}
