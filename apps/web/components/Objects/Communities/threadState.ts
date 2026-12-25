import type { DiscussionCommentWithAuthor, DiscussionWithAuthor } from '@services/communities/discussions'

// ---- votes ----

export interface VoteState {
  count: number
  hasVoted: boolean
}

/**
 * Adds or removes a vote: shows the result at once, then asks the API. When
 * the API refuses, the vote goes back to what it was and the error is thrown.
 */
export async function castVote(
  current: VoteState,
  show: (_vote: VoteState) => void,
  send: (_hasVoted: boolean) => Promise<unknown>
): Promise<VoteState> {
  const hasVoted = !current.hasVoted
  const next = { count: Math.max(0, current.count + (hasVoted ? 1 : -1)), hasVoted }
  show(next)
  try {
    await send(hasVoted)
  } catch (error) {
    show(current)
    throw error
  }
  return next
}

// ---- replies ----

/** The most the API returns at once. */
export const COMMENTS_PAGE_SIZE = 100

export const nextCommentPage = (last: unknown[], pages: unknown[]) =>
  last.length >= COMMENTS_PAGE_SIZE ? pages.length + 1 : undefined

/**
 * Loaded pages as one list, in the API's order. A reply posted before every
 * page is loaded sits in the cache early, then comes again with its own page.
 */
export function mergeCommentPages(pages: DiscussionCommentWithAuthor[][]): DiscussionCommentWithAuthor[] {
  const unique = new Map(pages.flat().map((c) => [c.comment_uuid, c]))
  return [...unique.values()].sort((a, b) =>
    a.creation_date === b.creation_date ? a.id - b.id : a.creation_date < b.creation_date ? -1 : 1
  )
}

// ---- editing ----

export const MAX_EDITS = 2

/** Authors may edit a post twice; moderators as often as they like. The API enforces the same rule. */
export function editsLeft(
  discussion: Pick<DiscussionWithAuthor, 'author_id' | 'edit_count'>,
  userId: number | undefined,
  canManage: boolean
): number {
  if (canManage || discussion.author_id !== userId) return Infinity
  return Math.max(0, MAX_EDITS - (discussion.edit_count || 0))
}
