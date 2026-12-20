// Ask AI streaming client (services/ai/ai.ts): events reach their callbacks,
// and a learner who stops an answer (its AbortSignal) gets onAbort, never an
// error message.

import { afterEach, describe, expect, test } from "bun:test";
import {
  sendActivityAIChatMessage,
  sendActivityAIChatMessageStream,
  startActivityAIChatSession,
  startActivityAIChatSessionStream,
} from "../services/ai/ai.ts";

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

describe("editor activity chat error responses", () => {
  test("gives the UI a readable message for a structured 503", async () => {
    globalThis.fetch = async () => Response.json({
      detail: { code: "ai_unavailable", message: "The AI provider is temporarily unavailable." },
    }, { status: 503 });

    for (const response of [
      await startActivityAIChatSession("hi", "token", "a1"),
      await sendActivityAIChatMessage("more", "c1", "a1", "token"),
    ]) {
      expect(response.success).toBe(false);
      expect(response.errorMessage).toBe("The AI provider is temporarily unavailable.");
    }
  });

  test("uses the status when the proxy did not send JSON", async () => {
    globalThis.fetch = async () => new Response("<html>Unavailable</html>", { status: 503 });
    const response = await startActivityAIChatSession("hi", "token", "a1");
    expect(response.success).toBe(false);
    expect(response.errorMessage).toBe("HTTP error 503");
  });
});

const frame = (event) => new TextEncoder().encode(`data: ${JSON.stringify(event)}\n\n`);

// A response whose body sends `frames`, then stays open until aborted when
// `hang` is true.
function sseResponse(frames, { hang = false, signal } = {}) {
  const body = new ReadableStream({
    start(controller) {
      for (const f of frames) controller.enqueue(frame(f));
      if (!hang) controller.close();
      signal?.addEventListener("abort", () =>
        controller.error(new DOMException("The operation was aborted.", "AbortError"))
      );
    },
  });
  return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

function recorder() {
  const calls = [];
  const cb = (name) => (arg) => calls.push([name, arg]);
  return {
    calls,
    callbacks: {
      onStart: cb("start"),
      onChunk: cb("chunk"),
      onComplete: cb("done"),
      onFollowUps: cb("follow_ups"),
      onCredits: cb("credits"),
      onError: cb("error"),
      onAbort: cb("abort"),
    },
  };
}

describe("activity chat stream", () => {
  test("delivers start, chunks, done, follow-ups and credits in order", async () => {
    globalThis.fetch = async () =>
      sseResponse([
        { type: "start", aichat_uuid: "c1" },
        { type: "chunk", content: "Hel" },
        { type: "chunk", content: "lo" },
        { type: "done", aichat_uuid: "c1", activity_uuid: "a1" },
        { type: "follow_ups", follow_up_suggestions: ["Why?"] },
        { type: "credits", credits: 1 },
      ]);
    const { calls, callbacks } = recorder();
    await startActivityAIChatSessionStream("hi", "a1", "token", callbacks);
    expect(calls.map(([n]) => n)).toEqual(["start", "chunk", "chunk", "done", "follow_ups", "credits"]);
    expect(calls[1][1] + calls[2][1]).toBe("Hello");
  });

  test("stopping mid-answer reports an abort, not an error", async () => {
    const controller = new AbortController();
    let sentSignal;
    globalThis.fetch = async (_url, init) => {
      sentSignal = init.signal;
      return sseResponse([{ type: "start", aichat_uuid: "c1" }, { type: "chunk", content: "Part" }], {
        hang: true,
        signal: init.signal,
      });
    };
    const { calls, callbacks } = recorder();
    const done = sendActivityAIChatMessageStream("more", "c1", "a1", "token", {
      ...callbacks,
      onChunk: (chunk) => {
        calls.push(["chunk", chunk]);
        controller.abort();
      },
    }, controller.signal);
    await done;
    expect(sentSignal).toBe(controller.signal);
    expect(calls.map(([n]) => n)).toEqual(["start", "chunk", "abort"]);
  });

  test("stopping before the response arrives reports an abort", async () => {
    const controller = new AbortController();
    controller.abort();
    globalThis.fetch = async (_url, init) => {
      if (init.signal?.aborted) throw new DOMException("The operation was aborted.", "AbortError");
      return sseResponse([]);
    };
    const { calls, callbacks } = recorder();
    await startActivityAIChatSessionStream("hi", "a1", "token", callbacks, controller.signal);
    expect(calls).toEqual([["abort", undefined]]);
  });

  test("a failed request is still an error", async () => {
    globalThis.fetch = async () => {
      throw new TypeError("Failed to fetch");
    };
    const { calls, callbacks } = recorder();
    await sendActivityAIChatMessageStream("hi", "c1", "a1", "token", callbacks);
    expect(calls).toEqual([["error", "Failed to fetch"]]);
  });
});
