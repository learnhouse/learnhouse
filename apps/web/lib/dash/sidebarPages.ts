import type { PlanLevel } from '@services/plans/plans'

// The dashboard sidebar is one bar for everyone, from a single learner to a
// company: what you make, who it is for, and how it is doing. A page is
// listed when the organization has it, so a small plan gets a short bar and a
// large one the same bar with more in it. Nothing waits behind a menu.

/** In sidebar order; Courses leads the first section. Keys are stored with
 *  favorites: don't rename them. */
export const SIDEBAR_SECTIONS = {
  create: ['paths', 'assignments', 'playgrounds', 'boards', 'podcasts', 'library'],
  people: ['users', 'my_team', 'training', 'communities', 'live_sessions'],
  grow: ['analytics', 'newsletter', 'payments', 'companies', 'integrations'],
} as const

export type SidebarSectionKey = keyof typeof SIDEBAR_SECTIONS
export type SidebarPageKey = (typeof SIDEBAR_SECTIONS)[SidebarSectionKey][number]

/** The section an optional feature belongs to. The library is stored as `folders`. */
export function sectionOf(feature: string): SidebarSectionKey {
  const key = feature === 'folders' ? 'library' : feature
  const sections = Object.keys(SIDEBAR_SECTIONS) as SidebarSectionKey[]
  return sections.find((s) => (SIDEBAR_SECTIONS[s] as readonly string[]).includes(key)) ?? 'create'
}

/** Plans for one person and the few they share with. */
export const isSoloPlan = (plan: PlanLevel) => plan === 'free' || plan === 'personal' || plan === 'personal-family'
