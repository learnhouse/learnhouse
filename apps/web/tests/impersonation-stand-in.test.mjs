import { afterEach, beforeAll, describe, expect, mock, test } from "bun:test";
import { Window } from "happy-dom";

// In an org only staff belong to, the badge acts as "LearnHouse": unlike a
// role preview, it can move between read-only and full access.

const win = new Window({ url: "https://acme.example.com/" });
globalThis.window = win;
globalThis.document = win.document;
globalThis.navigator = win.navigator;
globalThis.CustomEvent = win.CustomEvent;
globalThis.HTMLElement = win.HTMLElement;
globalThis.Node = win.Node;
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let sessionValue = { data: null, status: "unauthenticated" };
mock.module("@components/Contexts/LHSessionContext", () => ({ useLHSession: () => sessionValue }));

let React, act, createRoot, Banner, imp, root;
beforeAll(async () => {
  React = (await import("react")).default;
  ({ act } = await import("react"));
  ({ createRoot } = await import("react-dom/client"));
  Banner = (await import("../components/Impersonation/ImpersonationBanner.tsx")).default;
  imp = await import("../lib/auth/impersonation.ts");
});

afterEach(async () => {
  await act(async () => root.unmount());
  imp.resetImpersonationTabState();
  document.body.innerHTML = "";
});

async function openBadge(target) {
  const session = {
    session_uuid: "imp_1", status: "active", mode: "full", scope: "platform", can_full: true, allow_messaging: false,
    target: { kind: "role", user_id: null, role_id: 1, role_label: "Admin", ...target },
    org: { id: 1, name: "Acme", slug: "acme" },
  };
  globalThis.fetch = async (url) =>
    new Response(JSON.stringify(String(url).includes("targets")
      ? { members: [], roles: [{ id: 1, name: "Admin", custom: false }] }
      : { active: true, session }), { status: 200 });
  sessionValue = { data: { impersonation: session }, status: "authenticated" };
  const el = document.createElement("div");
  document.body.appendChild(el);
  root = createRoot(el);
  await act(async () => root.render(React.createElement(Banner)));
  await act(async () => document.querySelector('[aria-haspopup="menu"]').click());
  await act(async () => { await new Promise((r) => setTimeout(r, 250)); });
  return {
    text: document.querySelector('[data-testid="impersonation-banner"]').textContent,
    readOnlyToggle: [...document.querySelectorAll("button")].find((b) => b.textContent.includes("impersonation.read_only")),
    adminPill: document.querySelector('[data-testid="impersonation-role-1"]'),
  };
}

describe("impersonation badge in an org only staff belong to", () => {
  test("the stand-in shows its role and can change mode", async () => {
    const { text, readOnlyToggle, adminPill } = await openBadge({ label: "LearnHouse", stand_in: true });
    expect(text).toContain("LearnHouse");
    expect(text).toContain("Admin");
    expect(readOnlyToggle.disabled).toBe(false);
    expect(adminPill.disabled).toBe(false);
  });

  test("a role preview stays read-only", async () => {
    const { readOnlyToggle, adminPill } = await openBadge({ label: "Admin (preview)", stand_in: false });
    expect(readOnlyToggle.disabled).toBe(true);
    expect(adminPill.disabled).toBe(true);
  });
});
