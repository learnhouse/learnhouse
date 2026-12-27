'use client'

import React from 'react'
import { cn } from '@/lib/utils'

/**
 * "What do you want to make?" inside a <Modal>: a white card per
 * choice, with the icon the product already uses for it on a white tile, over
 * that choice's own soft color and pattern.
 */
export function ModalChoices({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cn('grid grid-cols-2 gap-3 sm:gap-3.5', className)}>{children}</div>
}

export type ChoicePattern = 'dots' | 'grid' | 'ruled' | 'diagonal' | 'rings' | 'plus' | 'waves' | 'checks' | 'cubes' | 'zigzag'

/** Card color: "r g b" for the wash and the pattern, a class for the icon. */
export const CHOICE_TONES = {
  sky: { rgb: '14 165 233', icon: 'text-sky-600' },
  violet: { rgb: '139 92 246', icon: 'text-violet-600' },
  emerald: { rgb: '16 185 129', icon: 'text-emerald-600' },
  amber: { rgb: '245 158 11', icon: 'text-amber-600' },
  rose: { rgb: '244 63 94', icon: 'text-rose-600' },
  cyan: { rgb: '6 182 212', icon: 'text-cyan-600' },
  indigo: { rgb: '99 102 241', icon: 'text-indigo-600' },
  red: { rgb: '239 68 68', icon: 'text-red-600' },
  blue: { rgb: '59 130 246', icon: 'text-blue-600' },
  lime: { rgb: '132 204 22', icon: 'text-lime-600' },
} as const

export type ChoiceTone = keyof typeof CHOICE_TONES

const tile = (tone: string, size: [number, number], alpha: number, path: string) => {
  const color = `rgb(${tone.split(' ').join(',')})`
  const svg = `<svg xmlns='http://www.w3.org/2000/svg' width='${size[0]}' height='${size[1]}' viewBox='0 0 ${size[0]} ${size[1]}'><path d='${path}' fill='none' stroke='${color}' stroke-opacity='${alpha}' stroke-width='1.2' stroke-linecap='round' stroke-linejoin='round'/></svg>`
  return { backgroundImage: `url("data:image/svg+xml,${encodeURIComponent(svg)}")`, backgroundSize: `${size[0]}px ${size[1]}px` }
}

function patternStyle(pattern: ChoicePattern, tone: string): React.CSSProperties {
  const ink = (alpha: number) => `rgb(${tone} / ${alpha})`
  switch (pattern) {
    case 'dots':
      return { backgroundImage: `radial-gradient(circle, ${ink(0.5)} 1.3px, transparent 1.4px)`, backgroundSize: '12px 12px' }
    case 'grid':
      return { backgroundImage: `linear-gradient(${ink(0.24)} 1px, transparent 1px), linear-gradient(90deg, ${ink(0.24)} 1px, transparent 1px)`, backgroundSize: '15px 15px' }
    case 'ruled':
      return { backgroundImage: `repeating-linear-gradient(0deg, transparent 0 9px, ${ink(0.3)} 9px 10px)` }
    case 'diagonal':
      return { backgroundImage: `repeating-linear-gradient(135deg, transparent 0 6px, ${ink(0.3)} 6px 7px)` }
    case 'rings':
      return { backgroundImage: `repeating-radial-gradient(circle at 50% 62%, transparent 0 11px, ${ink(0.32)} 11px 12px)` }
    case 'checks':
      return { backgroundImage: `conic-gradient(${ink(0.16)} 25%, transparent 0 50%, ${ink(0.16)} 0 75%, transparent 0)`, backgroundSize: '20px 20px' }
    case 'plus':
      return tile(tone, [18, 18], 0.5, 'M9 6v6M6 9h6')
    case 'waves':
      return tile(tone, [24, 10], 0.42, 'M0 5c4 0 4-3.5 6-3.5S10 5 12 5s4 3.5 6 3.5S20 5 24 5')
    case 'cubes':
      return tile(tone, [24, 28], 0.34, 'M12 0v14M12 14 0 21M12 14l12 7M0 7l12 7L24 7M0 7v14M24 7v14M0 21l12 7 12-7M0 7l12-7 12 7')
    case 'zigzag':
      return tile(tone, [16, 11], 0.42, 'M0 8.5 4 3.5l4 5 4-5 4 5')
  }
}

type ModalChoiceProps = Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, 'title'> & {
  tone: ChoiceTone
  pattern: ChoicePattern
  icon: React.ElementType
  title: React.ReactNode
  description?: React.ReactNode
  /** Corner of the card: a plan badge, a count. */
  badge?: React.ReactNode
  /** Twice as wide, for the most used choices. */
  wide?: boolean
}

export function ModalChoice({ tone, pattern, icon: Icon, title, description, badge, wide, className, ...props }: ModalChoiceProps) {
  const { rgb, icon: iconClass } = CHOICE_TONES[tone]
  const fade = 'radial-gradient(130% 120% at 50% 0%, #000 30%, transparent 100%)'
  return (
    <button
      type="button"
      className={cn(
        'lh-choice group relative flex w-full flex-col overflow-hidden rounded-2xl bg-white text-start nice-shadow focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-neutral-900/25 disabled:pointer-events-none disabled:opacity-50',
        wide && 'col-span-2',
        className
      )}
      {...props}
    >
      <span
        className={cn('relative flex w-full shrink-0 items-center justify-center overflow-hidden', wide ? 'h-28' : 'h-24')}
        style={{ backgroundColor: `rgb(${rgb} / 0.07)` }}
        aria-hidden="true"
      >
        <span className="absolute inset-0 opacity-60" style={{ ...patternStyle(pattern, rgb), maskImage: fade, WebkitMaskImage: fade }} />
        <span
          className={cn(
            'relative flex items-center justify-center rounded-2xl bg-white shadow-[0_1px_2px_rgba(0,0,0,0.05)] ring-1 ring-neutral-900/[0.06] transition-transform duration-300 ease-lh-out group-hover:-translate-y-0.5 motion-reduce:transform-none',
            wide ? 'size-14' : 'size-12',
            iconClass
          )}
        >
          <Icon size={wide ? 28 : 24} weight="duotone" />
        </span>
      </span>
      {badge && <span className="absolute end-2.5 top-2.5 z-[1]">{badge}</span>}
      <span className="relative block w-full flex-1 px-3.5 pb-3.5 pt-3">
        <span className="block truncate text-[13.5px] font-semibold tracking-tight text-neutral-900">{title}</span>
        {description && <span className="mt-0.5 line-clamp-2 text-xs leading-snug text-neutral-500">{description}</span>}
      </span>
    </button>
  )
}
