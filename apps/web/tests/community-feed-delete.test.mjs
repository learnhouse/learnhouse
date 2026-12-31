// Deleting a thread from the community feed: the pages already loaded fill up
// again, so the rest of the threads can still be reached.

import { describe, expect, test } from "bun:test";
import { InfiniteQueryObserver, QueryClient } from "@tanstack/react-query";

import {
  PAGE_SIZE,
  nextFeedPage,
  removeFromFeed,
} from "../components/Objects/Communities/discussionFeed.ts";

const COMMUNITY = "community_1";
const feedKey = ["community", COMMUNITY, "discussions", "feed", "recent", null, 1];
const thread = (n) => ({ discussion_uuid: `discussion_${n}` });
const uuids = (data) => data.pages.flat().map((d) => d.discussion_uuid);

async function openFeed(total) {
  const threads = Array.from({ length: total }, (_, i) => thread(i + 1));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const feed = new InfiniteQueryObserver(client, {
    queryKey: feedKey,
    queryFn: async ({ pageParam }) => threads.slice((pageParam - 1) * PAGE_SIZE, pageParam * PAGE_SIZE),
    initialPageParam: 1,
    getNextPageParam: nextFeedPage(1),
    staleTime: 30_000,
  });
  const stop = feed.subscribe(() => {});
  await feed.refetch();
  const remove = async (n) => {
    threads.splice(threads.findIndex((d) => d.discussion_uuid === `discussion_${n}`), 1);
    await removeFromFeed(client, feedKey, COMMUNITY, `discussion_${n}`);
  };
  return { client, feed, remove, stop };
}

describe("deleting a thread", () => {
  test("keeps the next page within reach and skips no thread", async () => {
    const { feed, remove, stop } = await openFeed(PAGE_SIZE * 2 + 5);
    expect(feed.getCurrentResult().hasNextPage).toBe(true);

    await remove(3);
    expect(feed.getCurrentResult().hasNextPage).toBe(true);
    expect(uuids(feed.getCurrentResult().data)).toHaveLength(PAGE_SIZE);

    await feed.fetchNextPage();
    await feed.fetchNextPage();
    const seen = uuids(feed.getCurrentResult().data);
    expect(seen).toHaveLength(PAGE_SIZE * 2 + 4);
    expect(new Set(seen).size).toBe(seen.length);
    expect(seen).not.toContain("discussion_3");
    stop();
  });

  test("hides the thread at once, before the API answers", async () => {
    const { client, feed, remove, stop } = await openFeed(PAGE_SIZE + 1);
    const done = remove(1);
    expect(uuids(client.getQueryData(feedKey))).not.toContain("discussion_1");
    await done;
    expect(feed.getCurrentResult().hasNextPage).toBe(true);
    stop();
  });

  test("leaves other communities alone", async () => {
    const { client, remove, stop } = await openFeed(3);
    const other = ["community", "community_2", "discussions", "activity"];
    client.setQueryData(other, []);
    await remove(1);
    expect(client.getQueryState(other).isInvalidated).toBe(false);
    stop();
  });

  test("does nothing to a feed that has not loaded", async () => {
    const client = new QueryClient();
    await removeFromFeed(client, feedKey, COMMUNITY, "discussion_1");
    expect(client.getQueryData(feedKey)).toBeUndefined();
  });
});

test("the next page follows the one the feed was opened on", () => {
  const full = Array(PAGE_SIZE).fill(thread(1));
  expect(nextFeedPage(3)(full, [full])).toBe(4);
  expect(nextFeedPage(1)([thread(1)], [full, [thread(1)]])).toBeUndefined();
  expect(nextFeedPage(1)(null, [null])).toBeUndefined();
});
