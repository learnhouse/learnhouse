// Votes and replies of a community thread: a refused vote goes back to what it
// was, and replies past the first page can be reached in the right order.

import { afterEach, describe, expect, test } from "bun:test";

import {
  COMMENTS_PAGE_SIZE,
  castVote,
  editsLeft,
  mergeCommentPages,
  nextCommentPage,
} from "../components/Objects/Communities/threadState.ts";
import {
  removeCommentUpvote,
  removeUpvote,
  upvoteComment,
  upvoteDiscussion,
} from "../services/communities/discussions.ts";

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

describe("vote requests", () => {
  const requests = [
    ["upvoteDiscussion", upvoteDiscussion],
    ["removeUpvote", removeUpvote],
    ["upvoteComment", upvoteComment],
    ["removeCommentUpvote", removeCommentUpvote],
  ];

  test.each(requests)("%s fails when the API refuses", async (_name, send) => {
    globalThis.fetch = async () => Response.json({ detail: "Not allowed here" }, { status: 403 });
    await expect(send("some_uuid", "token")).rejects.toMatchObject({ status: 403, detail: "Not allowed here" });
  });

  test.each(requests)("%s returns the API's answer", async (_name, send) => {
    globalThis.fetch = async () => Response.json({ vote_uuid: "vote_1" });
    expect(await send("some_uuid", "token")).toEqual({ vote_uuid: "vote_1" });
  });
});

describe("castVote", () => {
  const cast = async (current, send) => {
    const shown = [];
    const result = await castVote(current, (vote) => shown.push(vote), send).catch((error) => error);
    return { shown, result };
  };
  const refuse = async () => {
    throw new Error("refused");
  };

  test("shows the new vote at once and keeps it", async () => {
    const sent = [];
    const { shown, result } = await cast({ count: 4, hasVoted: false }, async (voted) => sent.push(voted));
    expect(shown).toEqual([{ count: 5, hasVoted: true }]);
    expect(result).toEqual({ count: 5, hasVoted: true });
    expect(sent).toEqual([true]);
  });

  test("a refused vote goes back to what it was", async () => {
    const { shown, result } = await cast({ count: 4, hasVoted: false }, refuse);
    expect(shown).toEqual([
      { count: 5, hasVoted: true },
      { count: 4, hasVoted: false },
    ]);
    expect(result.message).toBe("refused");
  });

  test("a refused removal goes back to what it was", async () => {
    const { shown } = await cast({ count: 4, hasVoted: true }, refuse);
    expect(shown).toEqual([
      { count: 3, hasVoted: false },
      { count: 4, hasVoted: true },
    ]);
  });

  test("the count never shows below zero", async () => {
    const { shown } = await cast({ count: 0, hasVoted: true }, async () => {});
    expect(shown).toEqual([{ count: 0, hasVoted: false }]);
  });
});

describe("reply pages", () => {
  const reply = (id, extra = {}) => ({
    id,
    comment_uuid: `comment_${id}`,
    creation_date: `2024-01-01 10:00:${String(id % 60).padStart(2, "0")}`,
    ...extra,
  });
  const page = (length) => Array.from({ length }, (_, i) => reply(i));
  const ids = (pages) => mergeCommentPages(pages).map((c) => c.id);

  test("asks for another page only after a full one", () => {
    expect(nextCommentPage(page(COMMENTS_PAGE_SIZE), [page(COMMENTS_PAGE_SIZE)])).toBe(2);
    expect(nextCommentPage(page(COMMENTS_PAGE_SIZE), [[], [], []])).toBe(4);
    expect(nextCommentPage(page(COMMENTS_PAGE_SIZE - 1), [[]])).toBeUndefined();
    expect(nextCommentPage([], [[]])).toBeUndefined();
  });

  test("stays within the page size the API accepts", () => {
    expect(COMMENTS_PAGE_SIZE).toBeLessThanOrEqual(100);
  });

  test("joins pages in order", () => {
    expect(ids([[reply(1), reply(2)], [reply(3)]])).toEqual([1, 2, 3]);
    expect(ids([])).toEqual([]);
  });

  test("a reply just posted stays last, and is not repeated when its page loads", () => {
    const posted = reply(9);
    expect(ids([[reply(1), reply(2), posted], [reply(3), reply(4)]])).toEqual([1, 2, 3, 4, 9]);
    expect(ids([[reply(1), reply(2), posted], [reply(3), posted]])).toEqual([1, 2, 3, 9]);
  });

  test("replies written at the same time are ordered by id", () => {
    const creation_date = "2024-01-01 10:00:00";
    expect(ids([[reply(2, { creation_date })], [reply(1, { creation_date })]])).toEqual([1, 2]);
  });
});

describe("editsLeft", () => {
  const post = (edit_count) => ({ author_id: 7, edit_count });

  test("counts down for the author", () => {
    expect(editsLeft(post(0), 7, false)).toBe(2);
    expect(editsLeft(post(2), 7, false)).toBe(0);
    expect(editsLeft(post(3), 7, false)).toBe(0);
  });

  test("has no limit for moderators, their own posts included", () => {
    expect(editsLeft(post(5), 7, true)).toBe(Infinity);
    expect(editsLeft(post(5), 8, true)).toBe(Infinity);
  });
});
