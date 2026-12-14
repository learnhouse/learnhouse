import { afterEach, beforeAll, describe, expect, test } from "bun:test";
import { Window } from "happy-dom";

// A browser for React effects and window messages.
const domWindow = new Window({ url: "http://localhost/" });
for (const key of ["window", "document", "navigator", "HTMLElement", "Element", "Node", "Text", "MessageEvent", "Event", "MutationObserver"]) {
  globalThis[key] = key === "window" ? domWindow : domWindow[key];
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
globalThis.ResizeObserver = class {
  observe() {}
  disconnect() {}
};
globalThis.IntersectionObserver = class {
  observe() {}
  disconnect() {}
};
globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 0);
globalThis.cancelAnimationFrame = (id) => clearTimeout(id);

let React, act, createRoot, useEmbedFrame, useEmbedBridge, useEmbedUnavailable, postEmbedComplete;
beforeAll(async () => {
  React = await import("react");
  act = React.act;
  ({ createRoot } = await import("react-dom/client"));
  ({ useEmbedFrame } = await import("../lib/embed/useEmbedFrame.ts"));
  ({ useEmbedBridge, useEmbedUnavailable, postEmbedComplete } = await import("../lib/embed/useEmbedBridge.ts"));
});

let root = null;
afterEach(() => {
  act(() => root?.unmount());
  root = null;
});

function mount(element) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => root.render(element));
  return host;
}

// An iframe stand-in: its own window, and load listeners.
function fakeFrame() {
  const sent = [];
  const listeners = {};
  return {
    sent,
    contentWindow: { postMessage: (msg, origin) => sent.push({ msg, origin }) },
    addEventListener: (type, fn) => (listeners[type] = fn),
    removeEventListener: (type) => delete listeners[type],
    load: () => listeners.load?.(),
  };
}

const send = (data, source) => act(() => window.dispatchEvent(new MessageEvent("message", { data, source })));
const fromEmbed = (type, extra = {}) => ({ source: "learnhouse", version: 1, type, activityId: "playground_1", ...extra });

describe("useEmbedFrame (the page that shows an embed)", () => {
  function Probe({ frame, onState }) {
    const state = useEmbedFrame({ current: frame }, { min: 160, max: 900 });
    onState(state);
    return null;
  }

  test("follows the height its own iframe reports, clamped", () => {
    const frame = fakeFrame();
    let state;
    mount(React.createElement(Probe, { frame, onState: (s) => (state = s) }));
    expect(state).toEqual({ height: null, unavailable: false });

    send(fromEmbed("resize", { height: 512.2 }), frame.contentWindow);
    expect(state.height).toBe(513);
    send(fromEmbed("resize", { height: 20 }), frame.contentWindow);
    expect(state.height).toBe(160);
    send(fromEmbed("resize", { height: 99999 }), frame.contentWindow);
    expect(state.height).toBe(900);
  });

  test("ignores other windows, other sources and bad heights", () => {
    const frame = fakeFrame();
    let state;
    mount(React.createElement(Probe, { frame, onState: (s) => (state = s) }));
    send(fromEmbed("resize", { height: 400 }), {});
    send({ source: "other", type: "resize", height: 400 }, frame.contentWindow);
    send(fromEmbed("resize", { height: "tall" }), frame.contentWindow);
    send(fromEmbed("resize", { height: -5 }), frame.contentWindow);
    send(fromEmbed("unavailable"), {});
    expect(state).toEqual({ height: null, unavailable: false });
  });

  test("notes when the embed has nothing to show", () => {
    const frame = fakeFrame();
    let state;
    mount(React.createElement(Probe, { frame, onState: (s) => (state = s) }));
    send(fromEmbed("unavailable"), frame.contentWindow);
    expect(state.unavailable).toBe(true);
  });

  test("says hello at once and when the iframe loads, so an embed that spoke first reports its size", () => {
    const frame = fakeFrame();
    mount(React.createElement(Probe, { frame, onState: () => {} }));
    const hello = { msg: { source: "learnhouse-host", type: "hello" }, origin: "*" };
    expect(frame.sent).toEqual([hello]);
    frame.load();
    expect(frame.sent).toEqual([hello, hello]);
  });
});

describe("useEmbedBridge (the embed itself)", () => {
  function framed() {
    const posted = [];
    Object.defineProperty(window, "parent", { value: { postMessage: (msg, origin) => posted.push({ msg, origin }) }, configurable: true });
    return posted;
  }
  afterEach(() => Object.defineProperty(window, "parent", { value: window, configurable: true }));

  function Embed({ id, kind, unavailable = false }) {
    const ref = React.useRef(null);
    useEmbedBridge({ activityId: id, kind, ready: true, containerRef: ref });
    useEmbedUnavailable(id, unavailable, kind);
    return React.createElement("div", { ref });
  }

  test("a resource embed says it is ready, with its kind, and answers hello", () => {
    const posted = framed();
    mount(React.createElement(Embed, { id: "playground_1", kind: "play" }));
    expect(posted[0]).toMatchObject({ msg: { source: "learnhouse", type: "ready", activityId: "playground_1", kind: "play" }, origin: "*" });
    expect(posted[1].msg).toMatchObject({ type: "resize", kind: "play" });

    const count = posted.length;
    send({ source: "learnhouse-host", type: "hello" }, window.parent);
    expect(posted.slice(count).map((p) => p.msg.type)).toEqual(["ready", "resize"]);
  });

  test("unavailable and complete carry the kind too", () => {
    const posted = framed();
    mount(React.createElement(Embed, { id: "podcast_1", kind: "podcast", unavailable: true }));
    expect(posted.some((p) => p.msg.type === "unavailable" && p.msg.kind === "podcast")).toBe(true);
    postEmbedComplete("playground_1", "play_passed", "play");
    expect(posted.at(-1).msg).toMatchObject({ type: "complete", reason: "play_passed", kind: "play", activityId: "playground_1" });
  });

  test("an activity embed sends no kind", () => {
    const posted = framed();
    mount(React.createElement(Embed, { id: "activity_1" }));
    expect(posted[0].msg.kind).toBeUndefined();
    postEmbedComplete("activity_1", "scrolled_to_end");
    expect(posted.at(-1).msg.kind).toBeUndefined();
  });

  test("not framed: nothing is sent", () => {
    Object.defineProperty(window, "parent", { value: window, configurable: true });
    const spy = [];
    const original = window.postMessage;
    window.postMessage = (...args) => spy.push(args);
    mount(React.createElement(Embed, { id: "playground_1", kind: "play", unavailable: true }));
    postEmbedComplete("playground_1", "play_passed", "play");
    window.postMessage = original;
    expect(spy).toEqual([]);
  });
});
