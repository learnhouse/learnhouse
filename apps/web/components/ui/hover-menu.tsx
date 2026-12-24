"use client"

import * as React from "react"
import * as Portal from "@radix-ui/react-portal"
import { cn } from "@/lib/utils"
import { isHeadingTo } from "@/lib/hoverIntent"

const OPEN_DELAY = 50
/** On its way to the panel, the pointer may pause this long. */
const REST_DELAY = 250
/** Off course, it has this long to come back. */
const STRAY_DELAY = 120
/** Slipping out of the panel is easy, so that gets longer. */
const PANEL_LEAVE_DELAY = 250

// There is one pointer, so these are shared by every menu on the page.
/** The open menu the pointer has left but may still be heading for. Triggers
 *  it crosses meanwhile wait their turn in `next`. */
let transit: { next: (() => void) | null } | null = null
/** A menu kept open by a click; hovering doesn't replace it. */
let pinned: object | null = null

interface HoverMenuProps {
  children: React.ReactNode
  content: React.ReactNode
  contentClassName?: string
  align?: "start" | "center" | "end"
  /** Element whose inline-end edge the flyout opens from, instead of the
   *  trigger's. Lets small triggers inside a sidebar open past its edge. */
  anchorRef?: React.RefObject<HTMLElement | null>
}

const HoverMenu = React.forwardRef<HTMLDivElement, HoverMenuProps>(
  ({ children, content, contentClassName, align = "start", anchorRef }, ref) => {
    const triggerRef = React.useRef<HTMLDivElement>(null)
    const panelRef = React.useRef<HTMLDivElement>(null)
    React.useImperativeHandle(ref, () => panelRef.current as HTMLDivElement)
    const [isOpen, setIsOpen] = React.useState(false)
    const [isPinned, setIsPinned] = React.useState(false)
    // Anchored on `left` in LTR and on `right` in RTL. Anchoring from the edge
    // the menu grows away from means we don't need to know its width before it
    // renders, which is what a naive `left: rect.left - width` would require.
    const [position, setPosition] = React.useState<
      { top: number; left: number; right?: undefined } | { top: number; right: number; left?: undefined } | null
    >(null)
    const openTimerRef = React.useRef<number | undefined>(undefined)
    const stopTransitRef = React.useRef<(() => void) | null>(null)

    const updatePosition = React.useCallback(() => {
      if (triggerRef.current) {
        const rect = triggerRef.current.getBoundingClientRect()
        let top = rect.top

        if (align === "end") {
          top = rect.bottom
        } else if (align === "center") {
          top = rect.top + rect.height / 2
        }

        // The flyout opens toward the inline end: right of the trigger in LTR,
        // left of it in RTL. Read direction from the DOM rather than a hook;
        // this only runs on hover, so it is always client-side and always sees
        // the direction the user is actually looking at.
        const isRTL = document.documentElement.dir === 'rtl'
        const edge = anchorRef?.current?.getBoundingClientRect() ?? rect

        setPosition(
          isRTL
            ? { top, right: window.innerWidth - edge.left + 8 } // 8px gap
            : { top, left: edge.right + 8 }
        )
      }
    }, [align, anchorRef])

    const open = React.useCallback(() => {
      updatePosition()
      setIsOpen(true)
    }, [updatePosition])

    /** Follows a pointer that left the trigger or the panel, and closes the
     *  menu once it is clearly not coming (back) to the panel. */
    const startTransit = React.useCallback((event: React.MouseEvent, leftPanel: boolean) => {
      stopTransitRef.current?.()
      const mine: NonNullable<typeof transit> = { next: null }
      const from = { x: event.clientX, y: event.clientY }
      let last = from
      let strayed = leftPanel

      const stop = () => {
        window.clearTimeout(timer)
        document.removeEventListener("mousemove", onMove)
        stopTransitRef.current = null
        if (transit === mine) transit = null
      }
      const finish = () => {
        stop()
        setIsOpen(false)
        mine.next?.()
      }
      const onMove = (move: MouseEvent) => {
        const now = { x: move.clientX, y: move.clientY }
        const panel = panelRef.current?.getBoundingClientRect()
        // Over the panel, even with a tooltip in between, it has arrived.
        if (panel && now.x >= panel.left && now.x <= panel.right && now.y >= panel.top && now.y <= panel.bottom) {
          strayed = false
          window.clearTimeout(timer)
          return
        }
        const heading = !leftPanel && !!panel && isHeadingTo(panel, from, last, now)
        last = now
        if (!heading && strayed) return
        strayed = !heading
        window.clearTimeout(timer)
        timer = window.setTimeout(finish, heading ? REST_DELAY : STRAY_DELAY)
      }

      let timer = window.setTimeout(finish, leftPanel ? PANEL_LEAVE_DELAY : REST_DELAY)
      document.addEventListener("mousemove", onMove)
      stopTransitRef.current = stop
      transit = mine
    }, [])

    const handleTriggerEnter = () => {
      if (stopTransitRef.current) return stopTransitRef.current()
      if (isOpen || pinned) return
      if (transit) transit.next = open
      else openTimerRef.current = window.setTimeout(open, OPEN_DELAY)
    }
    const handleTriggerLeave = (event: React.MouseEvent) => {
      window.clearTimeout(openTimerRef.current)
      if (transit?.next === open) transit.next = null
      if (isOpen && !isPinned) startTransit(event, false)
    }
    const handlePanelLeave = (event: React.MouseEvent) => {
      if (isOpen && !isPinned) startTransit(event, true)
    }
    // A click on a trigger that isn't a link keeps its menu open; another one
    // closes it.
    const handleTriggerClick = (event: React.MouseEvent) => {
      if ((event.target as Element).closest("a")) return
      window.clearTimeout(openTimerRef.current)
      if (isPinned) setIsOpen(false)
      else open()
      setIsPinned(!isPinned)
    }

    React.useEffect(() => {
      if (!isPinned) return
      const me = {}
      pinned = me
      const close = () => {
        setIsPinned(false)
        setIsOpen(false)
      }
      const onPointerDown = (event: PointerEvent) => {
        const target = event.target as Node
        if (!panelRef.current?.contains(target) && !triggerRef.current?.contains(target)) close()
      }
      const onKeyDown = (event: KeyboardEvent) => {
        if (event.key === "Escape") close()
      }
      document.addEventListener("pointerdown", onPointerDown, true)
      document.addEventListener("keydown", onKeyDown)
      return () => {
        document.removeEventListener("pointerdown", onPointerDown, true)
        document.removeEventListener("keydown", onKeyDown)
        if (pinned === me) pinned = null
      }
    }, [isPinned])

    React.useEffect(() => {
      return () => {
        window.clearTimeout(openTimerRef.current)
        stopTransitRef.current?.()
      }
    }, [])

    // Don't render portal until we have a position
    const shouldRenderPortal = position !== null

    return (
      <>
        <div
          ref={triggerRef}
          onMouseEnter={handleTriggerEnter}
          onMouseLeave={handleTriggerLeave}
          onClick={handleTriggerClick}
        >
          {children}
        </div>
        {shouldRenderPortal && (
          <Portal.Root>
            <div
              ref={panelRef}
              onMouseEnter={() => stopTransitRef.current?.()}
              onMouseLeave={handlePanelLeave}
              // Choosing something lets go of a menu kept open by a click.
              onClick={() => setIsPinned(false)}
              style={{
                position: 'fixed',
                top: position.top,
                ...(position.left !== undefined ? { left: position.left } : { right: position.right }),
                transform: align === "end" ? "translateY(-100%)" : align === "center" ? "translateY(-50%)" : undefined,
              }}
              className={cn(
                "z-modal-backdrop pointer-events-none transition-opacity duration-150",
                isOpen ? "opacity-100 pointer-events-auto" : "opacity-0",
                contentClassName
              )}
            >
              {/* Invisible bridge to prevent gap issues */}
              <div className="absolute -start-2 top-0 bottom-0 w-2" />
              {content}
            </div>
          </Portal.Root>
        )}
      </>
    )
  }
)
HoverMenu.displayName = "HoverMenu"

interface HoverMenuContentProps {
  children: React.ReactNode
  className?: string
}

const HoverMenuContent = React.forwardRef<HTMLDivElement, HoverMenuContentProps>(
  ({ children, className }, ref) => {
    return (
      <div
        ref={ref}
        className={cn(
          "min-w-[200px] rounded-lg border bg-[#0f0f10] border-white/10 shadow-xl shadow-black/30 py-1",
          className
        )}
      >
        {children}
      </div>
    )
  }
)
HoverMenuContent.displayName = "HoverMenuContent"

interface HoverMenuItemProps {
  children: React.ReactNode
  className?: string
  onClick?: () => void
  asChild?: boolean
}

const HoverMenuItem = React.forwardRef<HTMLDivElement, HoverMenuItemProps>(
  ({ children, className, onClick, asChild }, ref) => {
    if (asChild) {
      return (
        <div ref={ref} className={cn("hover-menu-item", className)}>
          {children}
        </div>
      )
    }

    return (
      <div
        ref={ref}
        onClick={onClick}
        className={cn(
          "px-3 py-2 text-sm text-white/70 hover:text-white hover:bg-white/[0.08] cursor-pointer transition-colors",
          className
        )}
      >
        {children}
      </div>
    )
  }
)
HoverMenuItem.displayName = "HoverMenuItem"

interface HoverMenuLabelProps {
  children: React.ReactNode
  className?: string
}

const HoverMenuLabel = React.forwardRef<HTMLDivElement, HoverMenuLabelProps>(
  ({ children, className }, ref) => {
    return (
      <div
        ref={ref}
        className={cn(
          "px-3 py-2 text-xs font-medium text-white/50",
          className
        )}
      >
        {children}
      </div>
    )
  }
)
HoverMenuLabel.displayName = "HoverMenuLabel"

const HoverMenuSeparator = React.forwardRef<HTMLDivElement, { className?: string }>(
  ({ className }, ref) => {
    return (
      <div
        ref={ref}
        className={cn("my-1 h-px bg-white/10", className)}
      />
    )
  }
)
HoverMenuSeparator.displayName = "HoverMenuSeparator"

export {
  HoverMenu,
  HoverMenuContent,
  HoverMenuItem,
  HoverMenuLabel,
  HoverMenuSeparator,
}
