import { afterEach, beforeEach, describe, expect, test } from "bun:test";
import { sharedMessagingStream } from "../lib/messaging/sharedStream";

const tick = () => new Promise((r) => setTimeout(r, 20));

// Web Locks for one process: the holder keeps the lock until its work ends.
function fakeLocks() {
  const queues = new Map();
  return {
    request(name, { signal }, work) {
      const before = queues.get(name) ?? Promise.resolve();
      const run = before.then(() => {
        if (signal.aborted) throw new DOMException("gone", "AbortError");
        return work();
      });
      queues.set(name, run.catch(() => {}));
      return run;
    },
  };
}

// A stream that stays open until its signal aborts.
function stream() {
  const opened = [];
  const open = (onEvent, signal) =>
    new Promise((resolve) => {
      opened.push(onEvent);
      onEvent({ type: "hello" });
      signal.addEventListener("abort", () => resolve());
    });
  return { opened, open };
}

describe("one message stream for every tab", () => {
  const before = Object.getOwnPropertyDescriptor(navigator, "locks");
  beforeEach(() => Object.defineProperty(navigator, "locks", { value: fakeLocks(), configurable: true }));
  afterEach(() => (before ? Object.defineProperty(navigator, "locks", before) : delete navigator.locks));

  test("only the first tab connects, the others get its events, and the next one takes over", async () => {
    const { opened, open } = stream();
    const got = [[], []];
    const stop = [new AbortController(), new AbortController()];
    const key = `1:${Math.random()}`;
    const first = sharedMessagingStream(key, open, (e) => got[0].push(e.type), stop[0].signal);
    await tick();
    const second = sharedMessagingStream(key, open, (e) => got[1].push(e.type), stop[1].signal);
    await tick();
    expect(opened.length).toBe(1);
    expect(got[1]).toEqual(["hello"]); // greeted although it came later

    opened[0]({ type: "typing" });
    await tick();
    expect(got).toEqual([["hello", "typing"], ["hello", "typing"]]);

    stop[0].abort();
    await first;
    await tick();
    expect(opened.length).toBe(2);
    stop[1].abort();
    await second;
  });

  test("without Web Locks a tab streams on its own", async () => {
    Object.defineProperty(navigator, "locks", { value: undefined, configurable: true });
    const { opened, open } = stream();
    const stop = new AbortController();
    const run = sharedMessagingStream("k", open, () => {}, stop.signal);
    expect(opened.length).toBe(1);
    stop.abort();
    await run;
  });
});
