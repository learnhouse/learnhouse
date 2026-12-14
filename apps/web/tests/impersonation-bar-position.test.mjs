import { afterEach, beforeAll, describe, expect, mock, test } from "bun:test";
import { Window } from "happy-dom";

// The impersonation bar can be moved: dragged by its grip or nudged with the
// arrow keys to top/bottom and start/middle/end, and the spot is kept.

const win = new Window({ url: "https://acme.example.com/", width: 1200, height: 800 });
globalThis.window = win;
globalThis.document = win.document;
globalThis.navigator = win.navigator;
globalThis.CustomEvent = win.CustomEvent;
globalThis.HTMLElement = win.HTMLElement;
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const session = {
  session_uuid: "imp_a",
  status: "active",
  scope: "platform",
  mode: "full",
  allow_messaging: false,
  return_url: "/backoffice/organizations/2",
  target: { kind: "user", user_id: 2, label: "Ahmed", role_id: 1, role_label: "Admin" },
  org: { id: 2, name: "Manaus", slug: "manaus" },
};
let sessionValue = { status: "authenticated", data: { impersonation: session } };
mock.module("@components/Contexts/LHSessionContext", () => ({ useLHSession: () => sessionValue }));

let React, act, createRoot, Banner, imp, pos;
beforeAll(async () => {
  React = (await import("react")).default;
  ({ act } = await import("react"));
  ({ createRoot } = await import("react-dom/client"));
  Banner = (await import("../components/Impersonation/ImpersonationBanner.tsx")).default;
  imp = await import("../lib/auth/impersonation.ts");
  pos = await import("../lib/auth/impersonationBarPosition.ts");
  globalThis.fetch = async () => new Response(JSON.stringify({ active: true, session }), { status: 200 });
});

afterEach(() => {
  imp.resetImpersonationTabState();
  win.localStorage.clear();
  document.documentElement.dir = "";
  document.body.innerHTML = "";
});

async function mountBanner() {
  const el = document.createElement("div");
  document.body.appendChild(el);
  const root = createRoot(el);
  await act(async () => root.render(React.createElement(Banner)));
  return root;
}

const banner = () => document.querySelector('[data-testid="impersonation-banner"]');
const grip = () => document.querySelector('[data-testid="impersonation-move"]');
const key = (k) => act(async () => grip().dispatchEvent(new win.KeyboardEvent("keydown", { key: k, bubbles: true })));
const pointer = (type, x, y) =>
  act(async () =>
    grip().dispatchEvent(new win.PointerEvent(type, { bubbles: true, clientX: x, clientY: y, pointerId: 1, button: 0 })),
  );

describe("bar position helpers", () => {
  test("parse falls back to top center on anything unknown", () => {
    expect(pos.parseBarPosition("bottom-end")).toEqual({ v: "bottom", h: "end" });
    for (const raw of [null, undefined, "", "middle-center", "top-left", "bottom"]) {
      expect(pos.parseBarPosition(raw)).toEqual(pos.DEFAULT_BAR_POSITION);
    }
    expect(pos.serializeBarPosition({ v: "top", h: "start" })).toBe("top-start");
  });

  test("a drag ends in the half and third it was dropped in", () => {
    expect(pos.positionFromPoint(100, 100, 1200, 800)).toEqual({ v: "top", h: "start" });
    expect(pos.positionFromPoint(600, 700, 1200, 800)).toEqual({ v: "bottom", h: "center" });
    expect(pos.positionFromPoint(1100, 700, 1200, 800)).toEqual({ v: "bottom", h: "end" });
    // Right-to-left pages: the left edge is the end.
    expect(pos.positionFromPoint(100, 100, 1200, 800, true)).toEqual({ v: "top", h: "end" });
    expect(pos.positionFromPoint(1100, 100, 1200, 800, true)).toEqual({ v: "top", h: "start" });
  });

  test("arrow keys move one slot and stop at the edges", () => {
    const at = { v: "top", h: "center" };
    expect(pos.nudgeBarPosition(at, "ArrowDown")).toEqual({ v: "bottom", h: "center" });
    expect(pos.nudgeBarPosition(at, "ArrowUp")).toBeNull();
    expect(pos.nudgeBarPosition({ v: "bottom", h: "center" }, "ArrowDown")).toBeNull();
    expect(pos.nudgeBarPosition({ v: "bottom", h: "center" }, "ArrowUp")).toEqual(at);
    expect(pos.nudgeBarPosition(at, "ArrowLeft")).toEqual({ v: "top", h: "start" });
    expect(pos.nudgeBarPosition(at, "ArrowRight")).toEqual({ v: "top", h: "end" });
    expect(pos.nudgeBarPosition({ v: "top", h: "start" }, "ArrowLeft")).toBeNull();
    expect(pos.nudgeBarPosition({ v: "top", h: "end" }, "ArrowRight")).toBeNull();
    expect(pos.nudgeBarPosition(at, "Enter")).toBeNull();
    // Right-to-left: the left arrow heads for the end.
    expect(pos.nudgeBarPosition(at, "ArrowLeft", true)).toEqual({ v: "top", h: "end" });
    expect(pos.nudgeBarPosition({ v: "top", h: "start" }, "ArrowLeft", true)).toEqual(at);
  });

  test("read and save survive a storage that throws", () => {
    const original = win.localStorage;
    const broken = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("full"); } };
    Object.defineProperty(win, "localStorage", { configurable: true, value: broken });
    try {
      expect(pos.readBarPosition()).toEqual(pos.DEFAULT_BAR_POSITION);
      expect(() => pos.saveBarPosition({ v: "bottom", h: "end" })).not.toThrow();
    } finally {
      Object.defineProperty(win, "localStorage", { configurable: true, value: original });
    }
  });
});

describe("moving the impersonation bar", () => {
  test("starts at the top center", async () => {
    const root = await mountBanner();
    expect(banner().dataset.position).toBe("top-center");
    expect(banner().className).toContain("top-1.5");
    expect(grip().getAttribute("aria-label")).toBeTruthy();
    await act(async () => root.unmount());
  });

  test("arrow keys move it and the spot is kept", async () => {
    const root = await mountBanner();
    await key("ArrowDown");
    await key("ArrowRight");
    expect(banner().dataset.position).toBe("bottom-end");
    expect(banner().className).toContain("bottom-1.5");
    expect(banner().className).toContain("flex-col-reverse");
    expect(banner().className).toContain("items-end");
    expect(win.localStorage.getItem(pos.BAR_POSITION_KEY)).toBe("bottom-end");
    // Keys that don't move it leave it alone.
    await key("ArrowDown");
    await key("Enter");
    expect(banner().dataset.position).toBe("bottom-end");
    await act(async () => root.unmount());

    // A new page comes back where it was left.
    const again = await mountBanner();
    expect(banner().dataset.position).toBe("bottom-end");
    await act(async () => again.unmount());
  });

  test("dragging the grip snaps it to where it was dropped", async () => {
    const root = await mountBanner();
    await pointer("pointerdown", 600, 20);
    await pointer("pointermove", 150, 700);
    const pill = grip().parentElement;
    expect(pill.style.transform).toBe("translate(-450px, 680px)");
    await pointer("pointerup", 150, 700);
    expect(banner().dataset.position).toBe("bottom-start");
    expect(banner().className).toContain("items-start");
    expect(pill.style.transform).toBe("");
    expect(win.localStorage.getItem(pos.BAR_POSITION_KEY)).toBe("bottom-start");
    await act(async () => root.unmount());
  });

  test("a press without a drag, another pointer or a cancel changes nothing", async () => {
    const root = await mountBanner();
    await pointer("pointerdown", 600, 20);
    await pointer("pointerup", 601, 21);
    expect(banner().dataset.position).toBe("top-center");

    await pointer("pointermove", 100, 700); // no press first
    await pointer("pointerup", 100, 700);
    expect(banner().dataset.position).toBe("top-center");

    await pointer("pointerdown", 600, 20);
    await act(async () =>
      grip().dispatchEvent(new win.PointerEvent("pointermove", { bubbles: true, clientX: 100, clientY: 700, pointerId: 2 })),
    );
    await act(async () =>
      grip().dispatchEvent(new win.PointerEvent("pointerup", { bubbles: true, clientX: 100, clientY: 700, pointerId: 2 })),
    );
    expect(banner().dataset.position).toBe("top-center");

    await pointer("pointermove", 100, 700);
    await pointer("pointercancel", 100, 700);
    expect(grip().parentElement.style.transform).toBe("");
    await pointer("pointerup", 100, 700);
    expect(banner().dataset.position).toBe("top-center");

    // Only the main button drags.
    await act(async () =>
      grip().dispatchEvent(new win.PointerEvent("pointerdown", { bubbles: true, clientX: 600, clientY: 20, pointerId: 1, button: 2 })),
    );
    await pointer("pointerup", 100, 700);
    expect(banner().dataset.position).toBe("top-center");
    expect(win.localStorage.getItem(pos.BAR_POSITION_KEY)).toBeNull();
    await act(async () => root.unmount());
  });

  test("on an RTL page the left arrow goes to the end", async () => {
    document.documentElement.dir = "rtl";
    const root = await mountBanner();
    await key("ArrowLeft");
    expect(banner().dataset.position).toBe("top-end");
    await act(async () => root.unmount());
  });
});
