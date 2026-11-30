// Tag revalidations reach every web process (cache-handler.js + lib/cache/tagSync.cjs).
// Before, revalidateTag only cleared the pod that served /api/revalidate, so the
// others kept old data until their TTL expired.

import { describe, expect, test } from "bun:test";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { createTagSync, normalizeRedisUrl, CHANNEL, HASH } = require("../lib/cache/tagSync.cjs");

// A tiny in-memory Redis: shared hash + pub/sub, enough for the sync logic.
function makeBus() {
  const hash = new Map();
  const subscribers = new Set();
  const client = () => {
    const handlers = {};
    const c = {
      on(event, fn) {
        (handlers[event] ||= []).push(fn);
        if (event === "ready") queueMicrotask(() => fn());
        return c;
      },
      async subscribe(channel) {
        subscribers.add({ channel, deliver: (raw) => (handlers.message || []).forEach((fn) => fn(channel, raw)) });
      },
      async hgetall(key) {
        return key === HASH ? Object.fromEntries(hash) : {};
      },
      multi() {
        const ops = [];
        const m = {
          hset: (k, f, v) => (ops.push(() => hash.set(f, v)), m),
          expire: () => m,
          publish: (ch, raw) => (ops.push(() => [...subscribers].filter((s) => s.channel === ch).forEach((s) => s.deliver(raw))), m),
          exec: async () => ops.forEach((op) => op()),
        };
        return m;
      },
      emit(event, ...args) {
        (handlers[event] || []).forEach((fn) => fn(...args));
      },
    };
    return c;
  };
  return { connect: () => ({ pub: client(), sub: client() }), hash };
}

const tick = () => new Promise((r) => setTimeout(r, 5));

describe("cross-process tag revalidation", () => {
  test("a revalidation in one process is applied in the others, not echoed back", async () => {
    const bus = makeBus();
    const appliedA = [];
    const appliedB = [];
    const a = createTagSync({ connect: bus.connect, apply: (t, d) => appliedA.push([t, d]) });
    const b = createTagSync({ connect: bus.connect, apply: (t, d) => appliedB.push([t, d]) });
    a.start();
    b.start();
    await tick();
    a.publish(["courses"], {});
    await tick();
    expect(appliedB).toEqual([[["courses"], {}]]);
    expect(appliedA).toEqual([]);
    expect(bus.hash.has("courses")).toBe(true);
  });

  test("a process that reconnects catches up on what it missed", async () => {
    const bus = makeBus();
    let clock = 1000;
    const a = createTagSync({ connect: bus.connect, apply: () => {}, now: () => clock });
    a.start();
    await tick();
    clock = 2000;
    a.publish(["podcasts"], undefined);
    await tick();
    const late = [];
    clock = 1500; // started before the publish, so the publish is newer
    const b = createTagSync({ connect: bus.connect, apply: (t) => late.push(t), now: () => clock });
    b.start();
    await tick();
    expect(late).toEqual([["podcasts"]]);
  });

  test("without Redis nothing is published and nothing throws", () => {
    const s = createTagSync({ connect: () => null, apply: () => {} });
    s.start();
    expect(() => s.publish(["courses"], {})).not.toThrow();
  });

  test("a Redis that fails to connect or errors only warns, once", async () => {
    const warnings = [];
    const s = createTagSync({
      connect: () => {
        throw new Error("ECONNREFUSED");
      },
      apply: () => {},
      warn: (m) => warnings.push(m),
    });
    s.start();
    s.publish(["courses"], {});
    expect(warnings.length).toBe(1);
  });

  test("malformed messages are ignored", () => {
    const applied = [];
    const s = createTagSync({ connect: () => null, apply: (t) => applied.push(t) });
    s.receive("not json");
    s.receive(JSON.stringify({ tags: "courses" }));
    s.receive(JSON.stringify({ tags: ["courses"], origin: s.origin }));
    expect(applied).toEqual([]);
    s.receive(JSON.stringify({ tags: ["courses"], origin: "other", at: 1 }));
    expect(applied).toEqual([["courses"]]);
  });

  test("uses a dedicated channel and hash", () => {
    expect(CHANNEL).toBe("lh:next-cache:tags");
    expect(HASH).toBe("lh:next-cache:tags");
  });
});

describe("Redis URL", () => {
  test("a non-numeric database path falls back to database 0, like the API's client", () => {
    expect(normalizeRedisUrl("redis://redis:6379/learnhouse")).toBe("redis://redis:6379");
    expect(normalizeRedisUrl("redis://redis:6379/3")).toBe("redis://redis:6379/3");
    expect(normalizeRedisUrl("rediss://host.example:6379")).toBe("rediss://host.example:6379");
    expect(normalizeRedisUrl("")).toBe("");
    expect(normalizeRedisUrl(undefined)).toBe(undefined);
    expect(normalizeRedisUrl("not a url")).toBe("not a url");
  });
});

describe("cache-handler.js", () => {
  // Fails loudly if a Next upgrade moves the file-system cache we extend.
  test("extends Next's file-system cache and marks tags in Next's shared manifest", async () => {
    delete process.env.LEARNHOUSE_REDIS_CONNECTION_STRING;
    const Handler = require("../cache-handler.js");
    const FileSystemCache = require("next/dist/server/lib/incremental-cache/file-system-cache").default;
    const { areTagsStale } = require("next/dist/server/lib/incremental-cache/tags-manifest.external");
    expect(Object.getPrototypeOf(Handler.prototype)).toBe(FileSystemCache.prototype);
    const before = Date.now() - 1;
    await Handler.prototype.revalidateTag.call(Object.create(Handler.prototype), ["tag-sync-test"], {});
    expect(areTagsStale(["tag-sync-test"], before)).toBe(true);
  });

  test("keeps Next's 2 MB limit for fetch entries", async () => {
    const Handler = require("../cache-handler.js");
    const self = Object.create(Handler.prototype);
    const big = { kind: "FETCH", data: { body: "x".repeat(2 * 1024 * 1024 + 10) } };
    await expect(Handler.prototype.set.call(self, "k", big, { fetchCache: true })).resolves.toBeUndefined();
  });
});
