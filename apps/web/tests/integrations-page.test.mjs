// The Integrations page lists every connection from one catalog: each entry
// needs its words, one place it is set up, and a state that says what is true.

import { describe, expect, test } from "bun:test";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { INTEGRATIONS } from "../components/Dashboard/Pages/Integrations/catalog.ts";
import { blockedState, countState, isLiveToken, isMaybeConnected } from "../components/Dashboard/Pages/Integrations/types.ts";
import { AGENTS, agentFromClientName } from "../components/Dashboard/Pages/Org/OrgEditMCP/agentClients.tsx";

const webDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const locale = (lang) => JSON.parse(readFileSync(path.join(webDir, `locales/${lang}.json`), "utf8")).dashboard;
const entries = INTEGRATIONS.flatMap((g) => g.entries);

describe("integrations catalog", () => {
  for (const lang of ["en", "ar"]) {
    test(`every group, entry and agent has its words in ${lang}`, () => {
      const { integrations, mcp } = locale(lang);
      for (const { group } of INTEGRATIONS) {
        expect(integrations.groups[group]?.title, group).toBeTruthy();
        expect(integrations.groups[group]?.description, group).toBeTruthy();
      }
      for (const { key, action } of entries) {
        expect(integrations.items[key]?.name, key).toBeTruthy();
        expect(integrations.items[key]?.description, key).toBeTruthy();
        if (action) expect(integrations.actions[action], key).toBeTruthy();
      }
      for (const agent of AGENTS) expect(mcp.agents[agent], agent).toBeTruthy();
    });
  }

  test("each entry is listed once and opens a page that exists", () => {
    const keys = entries.map((e) => e.key);
    expect(new Set(keys).size).toBe(keys.length);
    const dash = path.join(webDir, "app/orgs/[orgslug]");
    for (const { key, href } of entries) {
      const parts = href.split("?")[0].split("/").filter(Boolean);
      // The last part can be a tab of a [subpage] route.
      const candidates = [parts, [...parts.slice(0, -1), "[subpage]"]];
      expect(candidates.some((p) => existsSync(path.join(dash, ...p, "page.tsx"))), `${key}: ${href}`).toBe(true);
    }
  });
});

describe("integration state", () => {
  const open = { loading: false, requiredPlan: null };
  const read = { isLoading: false, isError: false };

  test("a plan gate wins over everything else and names the plan", () => {
    const gate = { loading: false, reason: "plan", requiredPlan: "business" };
    expect(blockedState(gate, false, { isLoading: true, isError: false }, "pro")).toEqual({ status: "locked", requiredPlan: "business" });
    expect(blockedState({ ...gate, requiredPlan: null }, true, read, "pro")).toEqual({ status: "locked", requiredPlan: "pro" });
  });

  test("a refused read means admins only, a failed one is an error", () => {
    expect(blockedState(open, true, { isLoading: false, isError: true, error: { status: 403 } }, "pro")).toEqual({ status: "admin_only" });
    expect(blockedState(open, true, { isLoading: false, isError: true, error: { status: 500 } }, "pro")).toEqual({ status: "error" });
  });

  test("an open gate leaves the state to the integration", () => {
    expect(blockedState(open, true, read, "pro")).toBeNull();
    expect(countState(0)).toEqual({ status: "off" });
    expect(countState(2)).toEqual({ status: "on", count: 2 });
  });

  test("an expired API token no longer counts", () => {
    const now = Date.parse("2026-06-15T12:00:00Z");
    const token = (expires_at, is_active = true) => ({ is_active, expires_at });
    expect(isLiveToken(token(null), now)).toBe(true);
    expect(isLiveToken(token("2026-06-16T00:00:00Z"), now)).toBe(true);
    expect(isLiveToken(token("2026-06-14T00:00:00Z"), now)).toBe(false);
    expect(isLiveToken(token("not a date"), now)).toBe(false);
    expect(isLiveToken(token(null, false), now)).toBe(false);
  });

  test("the connected list keeps what could not be checked", () => {
    const kept = ["on", "attention", "loading", "error"];
    const left = ["ready", "off", "locked", "disabled", "admin_only"];
    for (const status of kept) expect(isMaybeConnected({ status }), status).toBe(true);
    for (const status of left) expect(isMaybeConnected({ status }), status).toBe(false);
  });
});

test("a connected app is recognised by the name it registers with", () => {
  expect(agentFromClientName("Claude Code (learnhouse)")).toBe("claude_code");
  expect(agentFromClientName("Claude")).toBe("claude");
  expect(agentFromClientName("ChatGPT")).toBe("chatgpt");
  expect(agentFromClientName("Codex")).toBe("codex");
  expect(agentFromClientName("Visual Studio Code")).toBe("vscode");
  expect(agentFromClientName("Grok Build")).toBe("cursor");
  expect(agentFromClientName("Cursor")).toBe("cursor");
  expect(agentFromClientName("Some other app")).toBe("other");
});
