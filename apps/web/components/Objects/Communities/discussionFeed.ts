import type { InfiniteData, QueryClient, QueryKey } from '@tanstack/react-query'
import type { DiscussionWithAuthor } from '@services/communities/discussions'

export const PAGE_SIZE = 20

/** The page after the loaded ones; a page that isn't full is the last. */
export const nextFeedPage = (startPage: number) => (last: unknown, pages: unknown[]) =>
  Array.isArray(last) && last.length >= PAGE_SIZE ? startPage + pages.length : undefined

/**
 * Takes a deleted thread out of the feed at once, then reloads the loaded
 * pages: the threads after it move up one place, so without that the last page
 * looks like the end and the next one would skip a thread.
 */
export function removeFromFeed(
  queryClient: QueryClient,
  feedKey: QueryKey,
  communityUuid: string,
  discussionUuid: string
): Promise<void> {
  queryClient.setQueryData<InfiniteData<DiscussionWithAuthor[]>>(feedKey, (old) =>
    old
      ? {
          ...old,
          pages: old.pages.map((page) =>
            (Array.isArray(page) ? page : []).filter((d) => d.discussion_uuid !== discussionUuid)
          ),
        }
      : old
  )
  // Every view of this community's threads, and their activity.
  return queryClient.invalidateQueries({ queryKey: ['community', communityUuid, 'discussions'] })
}
